from django.http.response import Http404
from rdflib import URIRef
from rdflib.namespace import RDF
from .utils import _is_valid_uri
from .sparql_builder import InvalidBoolValue, InvalidNumberValue, InvalidURI, create_select_query, create_construct_query, create_context_query, create_gephi_query
from .search import _escape_sparql_string
from .sparql_client import parse_turtle_result
from django.http import HttpResponse, JsonResponse
import io, zipfile
import csv
import networkx as nx
from itertools import combinations
from .search import _escape_sparql_string, _group_non_latin_chars
import json

QUERY_TYPES = {"select", "selectqueryonly", "construct", "constructqueryonly", "context", "gephi", "entities"}


def validate_query_graph(query_graph):
   if not isinstance(query_graph, dict) or query_graph.get("queryType") not in QUERY_TYPES:
      raise ValueError("Unsupported query type")
   nodes = query_graph.get("nodes")
   if not isinstance(nodes, dict) or query_graph.get("main") not in nodes:
      raise ValueError("Invalid query graph")
   for node in nodes.values():
      if (
         not isinstance(node, dict)
         or not _is_valid_uri(node.get("type"))
         or not isinstance(node.get("predicates"), list)
         or not isinstance(node.get("filter"), list)
      ):
         raise ValueError("Invalid graph node")
      for predicate in node["predicates"]:
         if (
            not isinstance(predicate, dict)
            or predicate.get("target") not in nodes
            or not _is_valid_uri(predicate.get("type"))
         ):
            raise ValueError("Invalid graph predicate")
      _validate_filter_entries(node["filter"])


def _validate_filter_entries(filter_entries):
   for filter_entry in filter_entries:
      if not isinstance(filter_entry, dict):
         raise ValueError("Invalid graph filter")
      filter_type = filter_entry.get("filterType")
      if filter_type == "OR":
         nested_filters = filter_entry.get("filter")
         if not isinstance(nested_filters, list):
            raise ValueError("Invalid graph filter group")
         _validate_filter_entries(nested_filters)
         continue
      if filter_type != "predicate":
         raise ValueError("Unsupported graph filter type")
      predicate = filter_entry.get("predicate")
      if not isinstance(predicate, dict) or not _is_valid_uri(predicate.get("pred")):
         raise ValueError("Invalid graph filter predicate")
      _validate_filter_value(filter_entry)


def _validate_filter_value(filter_entry):
   object_type = filter_entry.get("objectType")
   if object_type is None:
      return
   filter_values = filter_entry.get("filterValues")
   if object_type == "bool":
      if not isinstance(filter_values, dict) or not isinstance(filter_values.get("value"), bool):
         raise ValueError("Invalid boolean graph filter")
   elif object_type == "string":
      if not isinstance(filter_values, list) or not all(isinstance(value, str) for value in filter_values):
         raise ValueError("Invalid string graph filter")
   elif object_type == "freeText":
      if not isinstance(filter_values, str):
         raise ValueError("Invalid full-text graph filter")
   elif object_type == "number":
      if not isinstance(filter_values, dict):
         raise ValueError("Invalid numeric graph filter")
      for bound in ("userMinValue", "userMaxValue"):
         value = filter_values.get(bound)
         if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError("Invalid numeric graph filter")
   else:
      raise ValueError("Unsupported graph object filter type")

def new_var(sparql_variables: set, type_uri:str, pred_uri:str=None, node_id=None):
   if not _is_valid_uri(type_uri):
      return False

   var = "?var_"
   type_ = type_uri.split("/")[-1]   
   type_ = type_.replace(" ", "")
   var += type_

   if pred_uri is not None and _is_valid_uri(pred_uri):
      pred = pred_uri.split("/")[-1]
      pred = pred.replace(" ", "").replace("-", "").replace("#", "")
      var += pred

   enumeration = 2
   enumerated_var = var
   while enumerated_var in sparql_variables:
      enumerated_var = var
      enumerated_var += str(enumeration)
      enumeration += 1

   var = enumerated_var   
   sparql_variables.add(var)
   return var


def _archive_filename(type_name, used_names):
   """Return a portable, non-path ZIP member name for an RDF type."""
   local_name = str(type_name).rsplit("/", 1)[-1]
   filename = "".join(
      character if character.isalnum() or character in ".-_" else "_"
      for character in local_name
   ).strip("._") or "type"
   candidate = f"{filename}.csv"
   suffix = 2
   while candidate in used_names:
      candidate = f"{filename}-{suffix}.csv"
      suffix += 1
   used_names.add(candidate)
   return candidate


def create_entity_tables(turtle_data):
   rdf_graph = parse_turtle_result(turtle_data)

   entities_by_type = {}
   columns_by_type = {}
   for type_ in rdf_graph.objects(predicate=RDF.type, unique=True):
      type_str = str(type_).split("/")[-1]
      entities_by_type[type_str] = []
      columns_by_type[type_str] = set()
      for entity in rdf_graph.subjects(predicate=RDF.type, object=type_, unique=True):
         entity_data = {"uri": str(entity)}
         columns_by_type[type_str].add("uri")
         for pred in  rdf_graph.predicates(entity):
            pred_str = str(pred).split("/")[-1]

            objects = [str(obj) for obj in rdf_graph.objects(entity, pred)]
            if len(objects) == 1:            
               entity_data[pred_str] = objects[0]
            else:
               entity_data[pred_str] = objects
            columns_by_type[type_str].add(pred_str)
         entities_by_type[type_str].append(entity_data)

   with io.BytesIO() as zip_buffer:
      with zipfile.ZipFile(zip_buffer, 'w') as zip_file:
         archive_names = set()
         for type_ in columns_by_type:
            sorted_columns = sorted(list(columns_by_type[type_]))
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=sorted_columns)
            writer.writeheader()
            writer.writerows(entities_by_type[type_])
            
            zip_file.writestr(_archive_filename(type_, archive_names), output.getvalue())

      zip_buffer.seek(0)
      response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
      response['Content-Disposition'] = 'attachment; filename="gephi.zip"'
      return response
   raise Http404

def create_filter_entries(filter_list, sparql_variables, id_to_sparql_variable, node_id, type_uri, use_filter=True):
   construct_triples = []
   body_triples = []
   filter_triples = []
   for filter_entry in filter_list:
      if filter_entry["filterType"] == "predicate":
         pred = filter_entry["predicate"]["pred"]
         if not _is_valid_uri(pred):
            raise InvalidURI(f"invalid uri {pred}")
         obj = new_var(sparql_variables, type_uri, pred)
         new_triple = f"{id_to_sparql_variable[node_id]} <{pred}> {obj} . \n"
         construct_triples.append(new_triple)

         filter_ = False
         if "objectType" in filter_entry:
            if filter_entry["objectType"] == "bool":
               if type(filter_entry["filterValues"]["value"]) != bool:
                  raise InvalidBoolValue(f"expected True or False got {filter_entry['filterValues']['value']}")
               if use_filter:
                  new_triple += f"filter({obj} = {filter_entry['filterValues']['value']})\n"
                  filter_ = True
            elif filter_entry["objectType"] == "string":
               if use_filter:
                  if 'filterValues' in filter_entry and filter_entry['filterValues']:
                     str_filter = f" || ".join(f"STR({obj}) = '{_escape_sparql_string(str_entry)}'" for str_entry in filter_entry['filterValues'])
                     new_triple += f"filter ({str_filter})\n"
                     filter_ = True
            elif filter_entry["objectType"] == "freeText":
               if use_filter:
                  if 'filterValues' in filter_entry and filter_entry['filterValues']:
                     search_pattern = filter_entry['filterValues'].replace("'", '"')
                     search_pattern = _group_non_latin_chars(search_pattern)
                     search_pattern = _escape_sparql_string(search_pattern)

                     new_triple = f"{id_to_sparql_variable[node_id]} text:query ('{search_pattern}') . \n"
                     new_triple += f"{id_to_sparql_variable[node_id]} <{pred}> {obj} . \n"
                     filter_ = True
            elif filter_entry["objectType"] == "number":
               if use_filter:
                  if "userMinValue" in filter_entry["filterValues"]:
                     if type(filter_entry["filterValues"]["userMinValue"]) == int or type(filter_entry["filterValues"]["userMinValue"]) == float:
                        new_triple += f"filter({obj} >= {filter_entry['filterValues']['userMinValue']})"
                        filter_ = True
                     else: 
                        raise InvalidNumberValue(f"value min: expected float or int value got {filter_entry['filterValues']['userMinValue']} of type {type(filter_entry['filterValues']['userMinValue'])}")
                  if "userMaxValue" in filter_entry["filterValues"]:
                     if type(filter_entry["filterValues"]["userMaxValue"]) == int or type(filter_entry["filterValues"]["userMaxValue"]) == float:
                        new_triple += f"filter({obj} <= {filter_entry['filterValues']['userMaxValue']})"
                        filter_ = True
                     else:
                        raise InvalidNumberValue(f"value max: expected float or int value got {filter_entry['filterValues']['userMaxValue']} of type {type(filter_entry['filterValues']['userMaxValue'])}")
            else:
               raise ValueError("Unsupported object type")

         if filter_:
            filter_triples.append(new_triple)
         else:
            body_triples.append(new_triple)
      elif filter_entry["filterType"] == "OR":
         construct_child_triples, child_triples, child_filter = create_filter_entries(filter_entry["filter"], sparql_variables, id_to_sparql_variable, node_id, type_uri)
         union = " UNION ".join(f"{{ {triple} }}\n" for triple in child_triples)
         union_filter = " UNION ".join(f"{{ {triple} }}\n" for triple in child_filter)
         
         construct_triples.extend(construct_child_triples)
         body_triples.append(union) 
         filter_triples.append(union_filter)
      else:
         raise ValueError("Unsupported filter type")
   return construct_triples, body_triples, filter_triples

def create_triple(query_graph, use_filter=True, context_query=False):
   sparql_variables = set()
   id_to_sparql_variable = {}
   sub_obj_to_pred = {}
   construct_triples = []
   body_triples = []
   filter_triples = []

   # create variables for nodes
   for node_id in query_graph["nodes"]:
      type_uri = query_graph["nodes"][node_id]["type"]
      if node_id == query_graph["main"]:
         id_to_sparql_variable[node_id] = "?entity"
      elif node_id not in id_to_sparql_variable:
         id_to_sparql_variable[node_id] = new_var(sparql_variables, query_graph["nodes"][node_id]["type"])

      if _is_valid_uri(type_uri):
         type_triple = f'{id_to_sparql_variable[node_id]} <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{type_uri}> . \n'
         construct_triples.append(type_triple)
         body_triples.append(type_triple)
         if context_query:
            return construct_triples, body_triples
      else:
         raise InvalidURI(f'invalid uri {type_uri}')
    
      # create variables for predicates
      if "predicates" in query_graph["nodes"][node_id]:
         for pred in query_graph["nodes"][node_id]["predicates"]:
            target = pred["target"]
            if (node_id, pred["target"]) not in sub_obj_to_pred:
               obj_var =  new_var(sparql_variables, type_uri, pred["type"])
               sub_obj_to_pred[(node_id, target)] = {"var": obj_var, "uris": []}
            if _is_valid_uri(pred["type"]):
               sub_obj_to_pred[(node_id, target)]["uris"].append(pred["type"])


   for (sub, obj), pred in sub_obj_to_pred.items():
      if len(pred["uris"]) == 1:
         new_triple = f"{id_to_sparql_variable[sub]} <{pred['uris'][0]}> {id_to_sparql_variable[obj]} . \n"
         construct_triples.append(new_triple)
         body_triples.append(new_triple)
      else:
         new_triple = f"{id_to_sparql_variable[sub]} {pred['var']} {id_to_sparql_variable[obj]} . \n"
         construct_triples.append(new_triple)
         new_triple += f"filter({' || '.join(pred['var'] + '=' + f'<{uri}>' for uri in pred['uris'])})\n"
         filter_triples.append(new_triple)

   for node_id in query_graph["nodes"]:
      type_uri = query_graph["nodes"][node_id]["type"]
      child_construct_triples, child_body_triples, child_filter_triples = create_filter_entries(query_graph["nodes"][node_id]["filter"], sparql_variables, id_to_sparql_variable, node_id, type_uri, use_filter)
      construct_triples.extend(child_construct_triples)
      body_triples.extend(child_body_triples)
      filter_triples.extend(child_filter_triples)

   filter_triples.extend(body_triples)

   return construct_triples, filter_triples


def execute_query_graph(query_graph):
   validate_query_graph(query_graph)
   if query_graph["queryType"] == "select":
      _, body_triples = create_triple(query_graph)
      return JsonResponse(create_select_query(body_triples)) 

   elif query_graph["queryType"] == "selectqueryonly":
      _, body_triples = create_triple(query_graph)
      return JsonResponse({"query": create_select_query(body_triples, no_results=True)})

   elif query_graph["queryType"] == "construct":
      construct_triples, body_triples = create_triple(query_graph)
      result = create_construct_query(construct_triples, body_triples)
      response = HttpResponse(result, content_type="application/octet-stream")
      response['Content-Disposition'] = 'attachment; filename="query_result.ttl"'
      return response

   elif query_graph["queryType"] == "constructqueryonly":
      construct_triples, body_triples = create_triple(query_graph)
      return JsonResponse({"query": create_construct_query(construct_triples, body_triples, no_results=True)})

   elif query_graph["queryType"] == "context":
      _, type_triples = create_triple(query_graph, context_query=True)
      _, triples_without_filter = create_triple(query_graph, use_filter=False)
      _, triples_with_filter = create_triple(query_graph)
      return create_context_query(type_triples, triples_without_filter, triples_with_filter)

   elif query_graph["queryType"] == "gephi":
      construct_triples, body_triples = create_triple(query_graph)
      triples = create_construct_query(construct_triples, body_triples)
      return create_gephi_graph(query_graph, triples)
   elif query_graph["queryType"] == "entities":
      construct_triples, body_triples = create_triple(query_graph)
      turtle_data = create_construct_query(construct_triples, body_triples)
      return create_entity_tables(turtle_data)

   else:
      raise ValueError("Unsupported query type")


def create_gephi_graph(query_graph, triples):
   nodes = {}
   edges = []
   unique_edges = set()
   edge_type = None
   node_type = None

   rdf_graph = parse_turtle_result(triples)
   if len(rdf_graph) == 0:
      raise Http404
   
   id_to_rdf_type = {}
   id_to_var_name = {}
   nx_graph = nx.Graph()
   
   for index, node in enumerate(query_graph["nodes"]):
      id_to_rdf_type[node] = query_graph["nodes"][node]["type"]
      id_to_var_name[node] = f"?var_{index}"
      nx_graph.add_node(node)
      if "gephinode" in query_graph["nodes"][node]:
         node_type = node

      if "gephiedge" in query_graph["nodes"][node]:
         edge_type = node
   
      for pred in query_graph["nodes"][node]["predicates"]:
         id_to_rdf_type[pred["id"]] = {"type": pred["type"], "source": node, "target": pred["target"]}
         nx_graph.add_edge(node, pred["target"], id=pred["id"])

   if edge_type is None or node_type is None:
      raise Http404
   path = nx.shortest_path(nx_graph, edge_type, node_type)

   for edge_node in rdf_graph.subjects(RDF.type, URIRef(id_to_rdf_type[path[0]]), unique=True):
      triple_vars = ""
      counting_select = ""
      for node_index in range(0, len(path)-1):
         node_1 = path[node_index]
         node_2 = path[node_index+1]
         edge = nx_graph[node_1][node_2]["id"]
         pred = id_to_rdf_type[edge]["type"]


         if not _is_valid_uri(pred):
            raise Http404

         source_node = id_to_rdf_type[edge]["source"]
         target_node = id_to_rdf_type[edge]["target"]

         if node_index != 0: # dont count start end end nodes of the path
            counting_select += f"(count(distinct {id_to_var_name[source_node]}) as {id_to_var_name[source_node]}_count) "


         if source_node == path[0]:
            triple_vars += f"<{edge_node}> <{pred}> {id_to_var_name[target_node]} .\n"
         elif target_node == path[0]:            
            triple_vars += f"{id_to_var_name[source_node]} <{pred}> <{edge_node}> .\n"
         else:
            triple_vars += f"{id_to_var_name[source_node]} <{pred}> {id_to_var_name[target_node]} .\n"

      if not _is_valid_uri(str(edge_node)):
         raise Http404

      query = f"""select distinct {id_to_var_name[path[-1]]} where 
      {{
         {triple_vars}
      }}
      """

      entities = (entity[0] for entity in rdf_graph.query(query))

      if counting_select:
         counting_query = f"""
         select {counting_select} where {{
            {triple_vars}
         }}
         """
         counting = list(rdf_graph.query(counting_query))

      for entity in entities:
         if entity not in nodes:
            entity_data = {"Id": entity}
            for pred in rdf_graph.predicates(subject=entity, unique=True):
               objs = " ".join([str(obj) for obj in rdf_graph.objects(subject=entity, predicate=pred)])
               entity_data[str(pred)] = objs
            nodes[entity] = entity_data

      if entities:
         pairs = list(combinations([str(entity) for entity in entities], 2))
         for pair in pairs:
            edge_data = {"Source": pair[0], "Target": pair[1], "Type": "Undirected", "pred": edge_node}
            for pred in rdf_graph.predicates(subject=edge_node):
               objs = " ".join([str(obj) for obj in rdf_graph.objects(subject=edge_node, predicate=pred)])
               edge_data[str(pred)] = objs
            edges.append(edge_data)
            unique_edges.add((pair[0], pair[1], edge_node))

   def to_csv_str(csv_list):
      output = io.StringIO()
      keys = set()
      for entry in csv_list:
         keys.update(entry.keys())

      writer = csv.DictWriter(output, fieldnames=sorted(keys))
      writer.writeheader()
      writer.writerows(csv_list)
      return output.getvalue()

   with io.BytesIO() as zip_buffer:
      with zipfile.ZipFile(zip_buffer, 'w') as zip_file:
         zip_file.writestr('nodes.csv', to_csv_str(nodes.values()))
         zip_file.writestr('edges.csv', to_csv_str(edges))

      zip_buffer.seek(0)
      response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
      response['Content-Disposition'] = 'attachment; filename="gephi.zip"'
      return response

         
   

   
