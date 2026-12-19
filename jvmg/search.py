from SPARQLWrapper import TURTLE
from rdflib import URIRef
from .utils import _escape_sparql_string, rewrite_url, safe_search_highlight
from .sparql_client import execute_sparql, parse_turtle_result
import unicodedata

RDFS_LABEL = URIRef("http://www.w3.org/2000/01/rdf-schema#label")
RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
GRAPH_LABEL = URIRef("http://mediagraph.link/jvmg/ont/shortLabel")
JVMG_FACET_TYPE = URIRef("http://mediagraph.link/query#facet_type")
JVMG_FACET_GRAPH = URIRef("http://mediagraph.link/query#facet_graph")
JVMG_TYPE_COUNT = URIRef("http://mediagraph.link/query#count_type")
JVMG_HAS_TYPE = URIRef("http://mediagraph.link/query#has_type")
JVMG_HIGHLIGHT = URIRef("http://mediagraph.link/query#highlight")
JVMG_SCORE = URIRef("http://mediagraph.link/query#score")

class SearchResult:
    def __init__(self, uri: str, labels: list[str], types: list[dict], graphs: list[dict]) -> None:
        self.uri = uri
        self.labels = [safe_search_highlight(label) for label in labels]
        self.types = types
        self.graphs = graphs

    def __repr__(self) -> str:
        return f"uri: {self.uri}, labels: {self.labels}, types:{self.types}, graphs: {self.graphs}"

    def to_dict(self):
        return {"uri": "; ".join(self.uri), "labels": "; ".join(self.labels), "types": "; ".join(self.types), "graphs": "; ".join(self.graphs)}


class FacetGroup:
    def __init__(self, uri: URIRef, labels: list[str], count: int = 0) -> None:
        self.uri = str(uri)
        self.label = ", ".join(labels)
        self.count = count
        self.checked = False
        self.entries: dict[str, 'FacetEntry'] = {}

    def add_entry(self, child: 'FacetEntry'):
        self.entries[child.uri] = child
        self.entries = {uri: facet for uri, facet in sorted(self.entries.items(), key=lambda item: item[1].label)}

    def set_checked(self, checked: dict[str, list[str]]):
        for entry in checked:
            if entry == self.uri:
                for facet_entry in self.entries:
                    if facet_entry in checked[entry]:
                        self.entries[facet_entry].checked = True

    def __repr__(self) -> str:
        if self.entries:
            return f"({self.uri}, {self.label}, {self.count} [{self.checked}]) [{self.entries.values()}]"
        else:
            return f"({self.uri}, {self.label}, {self.count} [{self.checked}])"

class FacetEntry:
    def __init__(self, uri: URIRef, labels: list[str], count: int) -> None:
        self.uri = str(uri)
        self.label = ", ".join(labels)
        self.count: int = count
        self.checked = False

    def __repr__(self) -> str:
        return f"({self.uri}, {self.label}, {self.count} [{self.checked}])"


class Fuseki:
    def __init__(self, endpoint) -> None:
        self.endpoint = endpoint

    def facets(self, search_pattern: str,
               filter_: dict[str, list[str]]=None,
               ) -> list[FacetGroup]:

        search_pattern = search_pattern.replace("'", '"')
        search_pattern = _group_non_latin_chars(search_pattern)
        search_pattern = _escape_sparql_string(search_pattern)        

        query = f"""
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX text: <http://jena.apache.org/text#>
        PREFIX jvmg: <http://mediagraph.link/query#>

        construct {{
          ?graph jvmg:has_type ?type .
          ?type jvmg:count_type ?count .
          ?type rdfs:label ?type_label .
          ?graph rdfs:label ?graph_label
        }} where {{
          {{
              select (count(distinct ?s) as ?count) ?type ?graph WHERE {{
                graph ?graph {{
                  ?s text:query ('{search_pattern}' "highlight:s:<mark> | e:</mark>") .
                  ?s <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> ?type
                }}
                {_sparql_create_filter_string(filter_)}
              }} group by ?type ?graph
          }}
          OPTIONAL{{ ?type rdfs:label ?type_label }}
          OPTIONAL{{ ?graph <http://mediagraph.link/jvmg/ont/shortLabel> ?graph_label }}
        }}
        """

        res = execute_sparql(query, TURTLE, self.endpoint)

        g = parse_turtle_result(res)

        facet_data = []
        for graph in set(g.subjects(predicate=JVMG_HAS_TYPE)):
            graph_labels = [str(item) for item in g.objects(subject=graph, predicate=RDFS_LABEL)]
            graph_labels.sort()
            if not graph_labels:
                graph_labels = [str(graph)]

            graph_count = 0
            parent = FacetGroup(graph, graph_labels)
            facet_data.append(parent)

            for rdf_type in set(g.objects(subject=graph, predicate=JVMG_HAS_TYPE)):
                type_count = sum([int(item) for item in g.objects(subject=rdf_type, predicate=JVMG_TYPE_COUNT)])
                rdf_type_labels = [str(item) for item in g.objects(subject=rdf_type, predicate=RDFS_LABEL)]
                rdf_type_labels.sort()
                if not rdf_type_labels:
                    rdf_type_labels = [str(rdf_type)]
                parent.add_entry(FacetEntry(rdf_type, rdf_type_labels, type_count))
                graph_count += type_count
            parent.count = graph_count
        facet_data.sort(key=lambda facet_group: facet_group.label)
        return facet_data

    def search(self,
               search_pattern: str,
               filter_: dict[str, list[str]]=None,
               page: int=0,
               no_marks = False
               ) -> list[SearchResult]:

        search_pattern = search_pattern.replace("'", '"')
        search_pattern = _group_non_latin_chars(search_pattern)
        search_pattern = _escape_sparql_string(search_pattern)

        if no_marks:
            highlight = ""
        else:
            highlight = '"highlight:s:<mark>|e:</mark>"'
        
        search_query = f"""
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX text: <http://jena.apache.org/text#>
        PREFIX jvmg: <http://mediagraph.link/query#>

        construct {{
          ?subject jvmg:facet_type ?type_label .
          ?subject jvmg:facet_graph ?graph_label .
          ?subject jvmg:highlight ?lit .
          ?subject jvmg:score ?sc
        }} WHERE {{
          {{
            select distinct ?subject ?lit ?sc WHERE {{
               graph ?graph {{
                 (?subject ?sc ?lit) text:query ('{search_pattern}' {highlight}) .
                 ?subject <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> ?type
              }}
              {_sparql_create_filter_string(filter_)}
            }}
          }}
          graph ?graph {{
            ?subject rdfs:label ?label .
            ?subject ?type_uri ?type . filter(?type_uri in (<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>, <http://mediagraph.link/aclick/ont/Type>))
          }}
          OPTIONAL{{?type rdfs:label ?type_label}}
          OPTIONAL{{?graph <http://mediagraph.link/jvmg/ont/shortLabel> ?graph_label}}
        }}"""

        res = execute_sparql(search_query, TURTLE, self.endpoint)
        g = parse_turtle_result(res)
        hits: list[SearchResult] = []
        subject_scores = list(sorted(set(g.subject_objects(predicate=JVMG_SCORE)), key=lambda item: item[1], reverse=True))

        for subject, _ in subject_scores:
            labels = [str(item) for item in g.objects(subject=subject, predicate=JVMG_HIGHLIGHT)]
            type_facets = [str(item) for item in g.objects(subject=subject, predicate=JVMG_FACET_TYPE)]
            graph_facets = [str(item) for item in g.objects(subject=subject, predicate=JVMG_FACET_GRAPH)]
            uri = rewrite_url(subject)
            hits.append(SearchResult([str(uri)] if uri else [], labels, type_facets, graph_facets))
        return hits


def _sparql_create_filter_string(filter: dict[str, list[str]]) -> str:
    if not filter:
        return ""
    filter_list = []
    for graph in filter:
        type_filter  = ', '.join(f"<{item}>" for item in filter[graph])
        graph_filter = f"(?graph in (<{graph}>) && (?type in ({type_filter})))"
        filter_list.append(graph_filter)

    filter_string = f"filter({' || '.join(filter_list)})"
    return filter_string

def _group_non_latin_chars(s):
    quoted_s = ""
    buffer = ""
    for char in s:
        try:
            if "LATIN" in unicodedata.name(char) or char.isspace() or not char.isalpha():
                if len(buffer) > 1:
                    quoted_s += f'"{buffer}"'
                else:
                    quoted_s += f'{buffer}'
                buffer = ""            
                quoted_s += char
            else:
                buffer += char
        except ValueError:
            pass

    if len(buffer) > 1:
        quoted_s += f'"{buffer}"'
    elif len(buffer) == 1:
        quoted_s += f'{buffer}'
    return quoted_s
