from http.client import InvalidURL
from SPARQLWrapper import TURTLE, JSON, JSONLD
from rdflib import Literal
from django.http import Http404, HttpResponse, JsonResponse
from .search import _escape_sparql_string
from .utils import _is_valid_uri
from .sparql_client import execute_sparql
import io, zipfile
import csv
from itertools import count



def new_var(variable_index):
    return f"?var_{next(variable_index)}"

class UnsupportedNumberOfFilterEntries(Exception):
    def __init__(self, message):
        super().__init__(message)

class InvalidBoolValue(ValueError):
    def __init__(self, message):
        super().__init__(message)

class InvalidNumberValue(ValueError):
    def __init__(self, message):
        super().__init__(message)

class InvalidURI(ValueError):
    def __init__(self, message):
        super().__init__(message)


QUERY_TYPES = {"select", "construct", "context", "gephi"}


def validate_query_tree(tree):
    if not isinstance(tree, dict) or tree.get("queryType") not in QUERY_TYPES:
        raise ValueError("Unsupported query type")
    if not _is_valid_uri(tree.get("type")) or not isinstance(tree.get("children"), list):
        raise ValueError("Invalid query tree")
    _validate_children(tree["children"])


def _validate_children(children):
    for child in children:
        if not isinstance(child, dict) or child.get("type") not in {"predicate", "backlinks", "OR"}:
            raise ValueError("Invalid filter entry")
        if child["type"] in {"predicate", "backlinks"} and not _is_valid_uri(child.get("predUri")):
            raise ValueError("Invalid predicate URI")
        if not isinstance(child.get("children"), list):
            raise ValueError("Invalid filter children")
        _validate_filter_value(child)
        _validate_children(child["children"])


def _validate_filter_value(child):
    object_type = child.get("objectType")
    if object_type is None:
        return
    if object_type not in {"number", "bool", "string", "variable"}:
        raise ValueError("Unsupported object filter type")

    if object_type == "number":
        for bound in ("min", "max"):
            value = child.get(bound)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
                raise ValueError("Invalid numeric filter")
    elif object_type == "bool":
        value = child.get("value")
        if value is not None and not isinstance(value, bool):
            raise ValueError("Invalid boolean filter")
    elif object_type == "string":
        values = child.get("value")
        if values is not None and (
            not isinstance(values, list) or not all(isinstance(value, str) for value in values)
        ):
            raise ValueError("Invalid string filter")
    elif object_type == "variable":
        values = child.get("value")
        if values is not None and (
            not isinstance(values, list)
            or not all(isinstance(value, dict) and _is_valid_uri(value.get("value")) for value in values)
        ):
            raise ValueError("Invalid URI filter")


def create_select_query(body_triples, no_results = False):
    body_triples = ''.join(body_triples)

    query = f"""
    PREFIX text: <http://jena.apache.org/text#>
    
    select * where {{
        {body_triples}
    }}"""

    if no_results:
        return query

    return execute_sparql(query, JSON)


def create_construct_query(construct_triples, body_triples, no_results = False):
    construct_triples = ''.join(construct_triples)
    body_triples = ''.join(body_triples)

    query = f"""
    PREFIX text: <http://jena.apache.org/text#>
    
    construct {{        
        {construct_triples}
    }}  where {{
        {body_triples}
    }}"""

    if no_results:
        return query

    return execute_sparql(query, TURTLE)


def create_context_query(type_triples, triples_without_filter, triples_with_filter):
    type_triples = ''.join(type_triples)
    query = f"""
    PREFIX text: <http://jena.apache.org/text#>

    select (count(distinct ?entity) as ?count) where {{
        {type_triples}
    }}"""

    all_entities = execute_sparql(query, JSON)

    triples_without_filter = ''.join(triples_without_filter)
    query = f"""
    PREFIX text: <http://jena.apache.org/text#>

    select (count(distinct ?entity) as ?count) where {{
        {triples_without_filter}
    }}"""

    entities_with_predicates = execute_sparql(query, JSON)

    triples_with_filter = ''.join(triples_with_filter)
    query = f"""
    PREFIX text: <http://jena.apache.org/text#>    

    select (count(distinct ?entity) as ?count) where {{
        {triples_with_filter}
    }}"""

    entities_with_applied_filters = execute_sparql(query, JSON)

    return JsonResponse({
        "all_entities": all_entities["results"]["bindings"][0]["count"]["value"],
        "entities_with_predicates": entities_with_predicates["results"]["bindings"][0]["count"]["value"],
        "entities_with_applied_filters": entities_with_applied_filters["results"]["bindings"][0]["count"]["value"],
        })


def create_gephi_query(construct_triples, body_triples):
    construct_triples = ''.join(construct_triples)
    body_triples = ''.join(body_triples)

    query = f"""construct {{        
        {construct_triples}
    }}  where {{
        {body_triples}
    }}"""

    result = execute_sparql(query, JSONLD)
    nodes = []
    edges = []
    for s, p, o in result:
        if type(o) != Literal:
            nodes.append({"Id": str(s)})
            nodes.append({"Id": str(o)})
            edges.append({"Source": str(s), "Target": str(o), "Type": "Directed", "pred": str(p)})

    def to_csv_str(csv_list):
        output = io.StringIO()
        fieldnames = set().union(*(row.keys() for row in csv_list)) if csv_list else {"Id"}
        writer = csv.DictWriter(output, fieldnames=sorted(fieldnames))
        writer.writeheader()
        writer.writerows(csv_list)
        return output.getvalue()

    with io.BytesIO() as zip_buffer:
        with zipfile.ZipFile(zip_buffer, 'w') as zip_file:
            zip_file.writestr('nodes.csv', to_csv_str(nodes))
            zip_file.writestr('edges.csv', to_csv_str(edges))

        zip_buffer.seek(0)
        response = HttpResponse(zip_buffer.getvalue(), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="gephi.zip"'
        return response


def execute_query(sparql_tree):
    validate_query_tree(sparql_tree)
    variable_index = count(1)
    if not _is_valid_uri(sparql_tree["type"]):
        raise InvalidURL(sparql_tree["type"])


    if sparql_tree["queryType"] == "select":
        _, body_triples = apply_filter_entries(sparql_tree['children'], "?entity", variable_index)
        body_triples.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
        return JsonResponse(create_select_query(body_triples))

    elif sparql_tree["queryType"] == "construct":
        construct_triples, body_triples = apply_filter_entries(sparql_tree['children'], "?entity", variable_index)
        construct_triples.insert(0 ,f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
        body_triples.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
    
        result = create_construct_query(construct_triples, body_triples)
        response = HttpResponse(result, content_type="application/octet-stream")
        response['Content-Disposition'] = 'attachment; filename="query_result.ttl"'

        return response

    elif sparql_tree["queryType"] == "context":
        # count all entities of a type
        type_triples = [f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> ."]

        # count all entities which use the given predicates
        _, triples_without_filter = apply_filter_entries(sparql_tree['children'], "?entity", variable_index, use_filter=False)
        triples_without_filter.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")


        # count all entities with predicates and filters applied
        _, triples_with_filter = apply_filter_entries(sparql_tree['children'], "?entity", variable_index)
        triples_with_filter.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
        
        return create_context_query(type_triples, triples_without_filter, triples_with_filter)

    elif sparql_tree["queryType"] == "gephi":
        construct_triples, body_triples = apply_filter_entries(sparql_tree['children'], "?entity", variable_index)
        construct_triples.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
        body_triples.insert(0, f"?entity <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <{sparql_tree['type']}> .")
        return create_gephi_query(construct_triples, body_triples)
    raise ValueError("Unsupported query type")

def apply_filter_entries(children, variable, variable_index, use_filter=True):
    construct_triples = []
    body_triples = []
    for child in children:
        if child["type"] == "predicate":
            if not _is_valid_uri(child["predUri"]):
                raise InvalidURI(f"invalid uri {child['predUri']}")

            filter_var = new_var(variable_index)
            triple = f"{variable} <{child['predUri']}> {filter_var} ."
            construct_triples.append(triple)

            if "objectType" not in child:
                body_triples.append(triple + "\n")
            elif child["objectType"] == "number":
                if use_filter:
                    triple_filter = f"{triple} {filter_number_range(filter_var, child)} \n"
                    body_triples.append(triple_filter)
                else:
                    body_triples.append(triple)
            elif child["objectType"] == "bool":
                if use_filter:
                    triple_filter = f"{triple} {filter_bool(filter_var, child)} \n"
                    body_triples.append(triple_filter)
                else:
                    body_triples.append(triple)
            elif child["objectType"] == "string":
                if use_filter:
                    triple_filter = f"{triple} {filter_string(filter_var, child)} \n"
                    body_triples.append(triple_filter)
                else:
                    body_triples.append(triple)
            elif child["objectType"] == "variable":
                if use_filter:
                    triple_filter = f"{triple} {filter_uris(filter_var, child)} \n"
                    body_triples.append(triple_filter)
                else:
                    body_triples.append(triple)
            else:
                raise ValueError("Unsupported object filter type")

            construct_child_triples, child_triples = apply_filter_entries(child['children'], filter_var, variable_index)
            construct_triples.extend(construct_child_triples)
            body_triples.extend(child_triples)

        elif child["type"] == "backlinks":
            if not _is_valid_uri(child["predUri"]):
                raise InvalidURI(f"invalid uri {child['predUri']}")

            filter_var = new_var(variable_index)
            triple = f"{filter_var} <{child['predUri']}> {variable} ."
            construct_triples.append(triple)

            if "objectType" not in child:
                body_triples.append(triple + "\n")
            elif child["objectType"] == "variable":
                if use_filter:
                    triple_filter = f"{triple} {filter_uris(filter_var, child)} \n"
                    body_triples.append(triple_filter)
                else:
                    body_triples.append(triple)
            construct_child_triples, child_triples = apply_filter_entries(child['children'], filter_var, variable_index)
            construct_triples.extend(construct_child_triples)
            body_triples.extend(child_triples)

        elif child["type"] == "OR":
            construct_child_triples, child_triples = apply_filter_entries(child['children'], variable, variable_index)
            union = " UNION ".join(f"{{ {triple} }}\n" for triple in child_triples)
            construct_triples.extend(construct_child_triples)
            body_triples.append(union)
        else:
            raise ValueError("Unsupported filter type")
    return construct_triples, body_triples


def filter_number_range(filter_var, filter_entry):
    if not (type(filter_entry["min"]) == float or type(filter_entry["min"]) == int or filter_entry["min"] is None):
        raise InvalidNumberValue(f"value min: expected float or int value got {filter_entry['min']}")

    if not (type(filter_entry["max"]) == float or type(filter_entry["max"]) == int or filter_entry["max"] is None):
        raise InvalidNumberValue(f"value max: expected float or int value got {filter_entry['max']}")

    if filter_entry["min"] is None and filter_entry["max"] is None:
        return ""
    elif filter_entry["min"] is None:
        return f"filter({filter_var} <= {filter_entry['max']})"
    elif filter_entry["max"] is None:
        return f"filter({filter_var} >= {filter_entry['min']})"
    else:
        return f"filter({filter_var} >= {filter_entry['min']} && {filter_var} <= {filter_entry['max']})"


def filter_bool(filter_var, filter_entry):
    if "value" not in filter_entry:
        return ""

    if type(filter_entry["value"]) != bool:
        raise InvalidBoolValue(f"expected True or False got {filter_entry['value']}")

    return f"filter({filter_var} = {filter_entry['value']})"


def filter_string(filter_var, filter_entry):
    if "value" not in filter_entry:
        return ""

    if not filter_entry["value"]:
        return ""

    value_or = f" || ".join(f"STR({filter_var}) = '{_escape_sparql_string(value)}'" for value in filter_entry["value"])
    return f"filter({value_or})"


def filter_uris(filter_var, filter_entry):
    if "value" not in filter_entry:
        return ""
    
    filter_uris = []
    for uri in filter_entry["value"]:
        if not _is_valid_uri(uri["value"]):
            raise InvalidURI(f"invalid uri {uri['value']}")
        filter_uris.append(f'{filter_var} = <{uri["value"]}>')

    return f"filter({' || '.join(filter_uris)})"
