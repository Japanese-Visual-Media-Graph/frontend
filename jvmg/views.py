from http.client import InvalidURL
from io import StringIO
from urllib.error import URLError
from urllib.parse import quote
from django.core.cache import cache
from django.shortcuts import render
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from SPARQLWrapper import SPARQLWrapper, XML, JSONLD, TURTLE, JSON, CSV
from rdflib import URIRef, BNode, RDFS
from django.conf import settings
from time import perf_counter
import logging
import hashlib
import csv
from jvmg.search import Fuseki
import json
from .utils import _is_valid_uri, rewrite_url
from .resource_view import LabelResolver, NamedGraph
from .ontology_labels import get_ontology_label_graph
from .sparql_client import SparqlExecutionError, execute_sparql, parse_csv_result
from jvmg.sparql_builder import execute_query
from jvmg.sparql_builder_graph import execute_query_graph


logger = logging.getLogger("default")
slow_logger = logging.getLogger("slow")

SEARCH_CSV_FIELDNAMES = ("uri", "labels", "types", "graphs")


def _bad_request():
    return HttpResponseBadRequest("Invalid request.")


def _sparql_unavailable(error):
    logger.error("SPARQL endpoint failed", exc_info=error)
    return HttpResponse("RDF data service unavailable.", status=502)


def _execute_csv(query):
    return parse_csv_result(execute_sparql(query, CSV))


def _cache_key(namespace, *values):
    payload = "\0".join(str(value) for value in values).encode("utf-8")
    return f"jvmg:{namespace}:{hashlib.sha256(payload).hexdigest()}"


def _reject_nonstandard_json_constant(_):
    raise ValueError("JSON constants must be standard JSON values")


def _is_valid_search_pattern(value):
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value.isprintable()
        and len(value) <= settings.SEARCH_MAX_LENGTH
    )


def _json_request_object(request):
    """Decode a JSON request body and accept only object-shaped payloads."""
    if len(request.body) > settings.BUILDER_MAX_REQUEST_BYTES:
        return None
    try:
        payload = json.loads(
            request.body.decode("utf-8"),
            parse_constant=_reject_nonstandard_json_constant,
        )
    except (RecursionError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or _json_depth(payload) > settings.BUILDER_MAX_JSON_DEPTH:
        return None
    return payload


def _json_depth(value):
    if isinstance(value, dict):
        return 1 + max((_json_depth(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_json_depth(item) for item in value), default=0)
    return 0


def main(request, path, query=None):
    """
    main entry point for URI lookups. reads the accept_headers/formats to returns the rdf data as requested.
    this includes:
    - "application/rdf+xml" returns the rdf-data in xml
    - "text/turtle" returns the rdf-data in ttl
    - "application/json" returns the rdf-data in json
    - otherwise a html site is created
    """
    # get accept headers
    logger.info(f"path: {path}")

    accept_header = request.headers.get("Accept", "text/html")
    accepted_formats = []
    for index, accepted_value in enumerate(accept_header.split(",")):
        parts = [part.strip() for part in accepted_value.split(";")]
        quality = 1.0
        for parameter in parts[1:]:
            if parameter.startswith("q="):
                try:
                    quality = float(parameter[2:])
                except ValueError:
                    quality = 0.0
        if quality > 0:
            accepted_formats.append((parts[0], quality, index))
    accepted_formats.sort(key=lambda item: (-item[1], item[2]))
    if not query:
        query = settings.QUERY

    response_formats = {
        "application/rdf+xml": (XML, "application/rdf+xml"),
        "text/turtle": (TURTLE, "text/turtle"),
        "application/json": (JSONLD, "application/json"),
    }
    for accepted_format, _, _ in accepted_formats:
        if accepted_format in response_formats:
            data_format, content_type = response_formats[accepted_format]
            return get_data(path, data_format, content_type, query)

    context = get_data(path, JSONLD, "text/html", query)
    if isinstance(context, HttpResponse):
        return context
    return render(request, "jvmg/main.html", context)


def get_data(path, data_format, content_type, query):
    """
    Uses the sparql_query and sparql_endpoint to get the rdf_data (defined in setting.py).
    Dependent on the data_format and content_type (xml, ttl and jsonld) we return
    the sparql_result directly or create the following data structure which is used to create HTML.
    """

    resource_uri = URIRef(settings.DATASET_BASE + quote(path))

    if not _is_valid_uri(resource_uri):
        logger.warning(f"No data for {resource_uri}")
        raise Http404

    # we don't use format() to avoid escaping all the curly braces in sparql queries
    query = query.replace("$resource", resource_uri)

    start = perf_counter()
    try:
        sparql_result = execute_sparql(query, data_format)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)

    if len(sparql_result) == 0:
        logger.warning(f"No data for {resource_uri}")
        raise Http404

    query_time = perf_counter() - start
    if query_time > settings.SLOW_LOG_THRESHOLD:
        slow_logger.info(f"uri: {resource_uri} time: {query_time}")

    # if content_type is not json, send
    if content_type == "application/rdf+xml" or content_type == "text/turtle" or content_type == "application/json":
        return HttpResponse(sparql_result, content_type=content_type)

    resolver = LabelResolver(
        sparql_result,
        ontology_labels=get_ontology_label_graph(),
    )
    graphs = [
        NamedGraph(graph=graph, resolver=resolver, resource_uri=resource_uri)
        for graph in sparql_result.contexts()
        if not isinstance(graph.identifier, BNode)
        and str(graph.identifier) not in settings.ONTOLOGY_GRAPH_URIS
    ]
    graphs.sort(key=lambda graph: graph.info.labels)

    context = {}
    context["resource_label"] = resolver.resource(resource_uri)
    context["resource_uri"] = resource_uri
    context["URI_data"] = graphs
    context["nsfw_graphs"] = settings.NSFW_GRAPHS

    return context


def get_cluster(request, path):
    """returns a matched rdf cluster"""
    return main(request, f"jvmg/{path}", query=settings.QUERY_CLUSTER)


def get_label_for(uri, res):
    LABEL = URIRef("http://www.w3.org/2000/01/rdf-schema#label")
    label = "".join([str(label) for label in res.objects(subject=uri, predicate=LABEL)])
    if len(label) == 0:
        return str(uri)
    else:
        return label

def search(request):
    context = {}
    if "search" in request.GET:

        search_pattern = request.GET["search"]
        if not _is_valid_search_pattern(search_pattern):
            return _bad_request()
        checked_facets = {}
        for key in request.GET:
            if key != "search":
                if not _is_valid_uri(key):
                    logger.debug(f"Graph uri invalid: {key}")
                    continue
                key.replace(">", "%3E").replace("<", "%3C")
                checked_facets[key] = []

                for type_uri in request.GET[key].split(","):
                    if not _is_valid_uri(type_uri):
                        logger.debug(f"Type uri invalid: {type_uri}")
                        continue
                    type_uri = type_uri.replace(">", "%3E").replace("<", "%3C")
                    checked_facets[key].append(type_uri)

        es = Fuseki(settings.SPARQL_ENDPOINT)
        try:
            facets = es.facets(search_pattern)
            search_res = es.search(search_pattern, checked_facets)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)

        for facet in facets:
            facet.set_checked(checked_facets)

        context = {
            "search": request.GET["search"],
            "total": len(search_res),
            "facets": facets,
            "hits": search_res
        }
    return render(request, "jvmg/search.html", context)


@csrf_exempt
def search_csv(request):

    if request.method == "POST":
        search_data = _json_request_object(request)
        if search_data is None:
            return _bad_request()

        search_pattern = search_data.pop("search", None)
        if not _is_valid_search_pattern(search_pattern):
            return _bad_request()

        for key in search_data:
            if not _is_valid_uri(key):
                return _bad_request()
            if not isinstance(search_data[key], list):
                return _bad_request()
            for facet in search_data[key]:
                if not _is_valid_uri(facet):
                    return _bad_request()

        es = Fuseki(settings.SPARQL_ENDPOINT)
        try:
            search_res = es.search(search_pattern, search_data, no_marks=True)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="search.csv"'
        writer = csv.DictWriter(response, fieldnames=SEARCH_CSV_FIELDNAMES)
        writer.writeheader()
        for row in search_res:
            writer.writerow(row.to_dict())
        return response

    raise Http404


def uri_crosstab(request):
    """Render a two-property frequency matrix for entities linked to a URI."""
    resource_uri = request.GET.get("uri")
    if not _is_valid_uri(resource_uri):
        raise Http404
    resource = URIRef(resource_uri)
    direction = request.GET.get("direction", "incoming")
    patterns = {
        "incoming": f"?entity ?link <{resource}> .",
        "outgoing": f"<{resource}> ?link ?entity . FILTER(isIRI(?entity))",
    }
    if direction not in patterns:
        raise Http404
    relation_pattern = patterns[direction]
    properties_query = f"""PREFIX label: <http://www.w3.org/2000/01/rdf-schema#label>
    SELECT ?property (SAMPLE(?p_label) AS ?label) (COUNT(DISTINCT ?entity) AS ?count)
    WHERE {{
      {relation_pattern}
      ?entity ?property ?value . FILTER(isIRI(?property))
      OPTIONAL {{?property label: ?p_label.}} .
    }} GROUP BY ?property
    ORDER BY DESC(?count)
    """
    try:
        property_result = execute_sparql(properties_query, JSON)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    properties = [
        {"uri": item["property"]["value"], "label": item.get("label", item["property"])["value"]}
        for item in property_result["results"]["bindings"]
    ]
    row_uri = request.GET.get("row_property") or (properties[0]["uri"] if properties else None)
    column_uri = request.GET.get("column_property") or (properties[1]["uri"] if len(properties) > 1 else row_uri)
    valid_properties = {item["uri"] for item in properties}
    if row_uri not in valid_properties or column_uri not in valid_properties:
        raise Http404
    matrix_query = f"""PREFIX label: <http://www.w3.org/2000/01/rdf-schema#label>
    SELECT ?row ?column (SAMPLE(?row_label) AS ?row_name) (SAMPLE(?column_label) AS ?column_name)
           (COUNT(DISTINCT ?entity) AS ?count) WHERE {{
      {relation_pattern}
      ?entity <{row_uri}> ?row ; <{column_uri}> ?column .
      OPTIONAL {{ ?row label: ?row_label }} OPTIONAL {{ ?column label: ?column_label }}
    }} GROUP BY ?row ?column ORDER BY DESC(?count)"""
    try:
        matrix_result = execute_sparql(matrix_query, JSON)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    cells = matrix_result["results"]["bindings"]
    columns = []
    column_labels = {}
    rows = {}
    for cell in cells:
        column = cell["column"]["value"]
        if column not in columns:
            columns.append(column)
            column_labels[column] = cell.get("column_name", cell["column"])["value"]
        row = cell["row"]["value"]
        rows.setdefault(row, {"label": cell.get("row_name", cell["row"])["value"], "cells": {}, "total": 0})
        value = int(cell["count"]["value"])
        rows[row]["cells"][column] = value
        rows[row]["total"] += value
    row_data = []
    for row in rows.values():
        row["cell_values"] = [row["cells"].get(column, 0) for column in columns]
        row_data.append(row)
    context = {"resource_label": resource_uri, "resource_uri": resource_uri,
               "direction": direction, "properties": properties, "row_uri": row_uri,
               "column_uri": column_uri,
               "columns": [{"uri": column, "label": column_labels[column]} for column in columns],
               "rows": row_data}
    return render(request, "jvmg/crosstab.html", context)


def overview(request):
    try:
        data = _execute_csv(settings.QUERY_OVERVIEW)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    group_by_graph = {}
    for item in data:
        if not item["source_label"]:
            item["source_label"] = "<no source found>"
        if item["source"] not in group_by_graph:
            group_by_graph[item["source"]] = []
        group_by_graph[item["source"]].append(item)
        item["order"] = int(item["order"])
        item["count"] = int(item["count"])

    for item in group_by_graph.values():
        item.sort(key=lambda i: i["order"])

    return render(request, "jvmg/overview.html", context={"sources": group_by_graph.values()})


@csrf_exempt
def sparql_builder(request):
    if request.method == "POST":
        sparql_tree = _json_request_object(request)
        if sparql_tree is None:
            return _bad_request()
        try:
            return execute_query(sparql_tree)
        except (KeyError, TypeError, ValueError, InvalidURL):
            return _bad_request()
        except SparqlExecutionError as e:
            logger.error("SPARQL builder endpoint failed", exc_info=e)
            return HttpResponse("RDF data service unavailable.", status=502)

    return render(request, "jvmg/sparql_builder.html", context={})


@csrf_exempt
def sparql_builder_graph(request):
    if request.method == "POST":
        query_graph = _json_request_object(request)
        if query_graph is None:
            return _bad_request()
        try:
            return execute_query_graph(query_graph)
        except (KeyError, TypeError, ValueError):
            return _bad_request()
        except SparqlExecutionError as e:
            logger.error("Graph builder endpoint failed", exc_info=e)
            return HttpResponse("RDF data service unavailable.", status=502)

    return render(request, "jvmg/sparql_builder_graph.html", context={})


def types(request):
    query = """
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    PREFIX jvmg: <http://mediagraph.link/jvmg/ont/>
    select * {
      ?type jvmg:searchable true .
      ?type rdfs:label ?label . filter(lang(?label) = "en")
      ?type <http://mediagraph.link/jvmg/ont/sourceGraph> ?graph .
      ?graph <http://mediagraph.link/jvmg/ont/shortLabel> ?graphLabel
    } order by ?graphLabel ?label
    """

    try:
        csv_rows = _execute_csv(query)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    return JsonResponse({"types": csv_rows})


def predicates_for_type(request):
    uri = request.GET.get("uri")
    if not _is_valid_uri(uri):
        logger.debug(f"invalid uri: {uri}")
        raise Http404

    query = f"""
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    select * where {{
      ?pred rdfs:domain ?domain . filter(?domain = <{uri}>)
      ?pred rdfs:range ?range .
  	  ?pred rdfs:label ?label . filter(lang(?label) = "en" || STR(?label) = "label")
      optional {{ ?domain rdfs:label ?domain_label . filter(lang(?domain_label) = "en") }}
      optional {{ ?range rdfs:label ?range_label . filter(lang(?range_label) = "en") }}
    }}
    """

    try:
        csv_rows = _execute_csv(query)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    return JsonResponse({"predicates": csv_rows})


def backlinks_for_type(request):
    uri = request.GET.get("uri")
    if not _is_valid_uri(uri):
        logger.debug(f"invalid uri: {uri}")
        raise Http404

    query = f"""
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    select * where {{
      ?pred rdfs:range ?range . filter(?range = <{uri}>)
      ?pred rdfs:domain ?domain .
      ?pred rdfs:label ?label . filter(lang(?label) = "en")
      optional {{ ?domain rdfs:label ?domain_label . filter(lang(?domain_label) = "en") }}
      optional {{ ?range rdfs:label ?range_label . filter(lang(?range_label) = "en") }}
    }}
    """

    try:
        csv_rows = _execute_csv(query)
    except SparqlExecutionError as e:
        return _sparql_unavailable(e)
    return JsonResponse({"predicates": csv_rows})


def entities_for_predicate(request):
    pred = request.GET.get("pred")
    range_ = request.GET.get("range")
    domain = request.GET.get("domain")

    if not _is_valid_uri(pred):
        logger.debug(f"invalid predicate uri: {pred}")
        raise Http404

    if not _is_valid_uri(range_):
        logger.debug(f"invalid range uri: {range_}")
        raise Http404

    if not _is_valid_uri(domain):
        logger.debug(f"invalid domain uri: {domain}")
        raise Http404

    cache_key = _cache_key("predicate", pred, range_, domain)
    csv_rows = cache.get(cache_key)
    if csv_rows is not None:
        return JsonResponse({"entities": csv_rows})
    else:
        query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

        select distinct ?obj ?label where {{
            ?subject <{pred}> ?obj .
            ?obj rdf:type <{range_}> .
            ?subject rdf:type <{domain}> .
            ?obj rdfs:label ?label . filter(lang(?label) = "en")
        }} order by ?label
        """

        try:
            csv_rows = _execute_csv(query)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)

        cache.set(cache_key, csv_rows, timeout=3600)
        return JsonResponse({"entities": csv_rows})


def entities_for_backlink(request):
    pred = request.GET.get("pred")
    range_ = request.GET.get("range")
    domain = request.GET.get("domain")

    if not _is_valid_uri(pred):
        logger.debug(f"invalid predicate uri: {pred}")
        raise Http404

    if not _is_valid_uri(range_):
        logger.debug(f"invalid range uri: {range_}")
        raise Http404

    if not _is_valid_uri(domain):
        logger.debug(f"invalid domain uri: {domain}")
        raise Http404

    cache_key = _cache_key("backlink", pred, range_, domain)
    csv_rows = cache.get(cache_key)
    if csv_rows is not None:
        return JsonResponse({"entities": csv_rows})
    else:
        query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

        select distinct ?subject ?label where {{
            ?subject <{pred}> ?obj .
            ?obj rdf:type <{range_}> .
            ?subject rdf:type <{domain}> .
            ?subject rdfs:label ?label . filter(lang(?label) = "en")
        }} order by ?label
        """

        try:
            csv_rows = _execute_csv(query)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)

        cache.set(cache_key, csv_rows, timeout=3600)
        return JsonResponse({"entities": csv_rows})


def literals_for_predicate(request):
    pred = request.GET.get("pred")
    domain = request.GET.get("domain")

    if not _is_valid_uri(pred):
        logger.debug(f"invalid predicate uri: {pred}")
        raise Http404

    if not _is_valid_uri(domain):
        logger.debug(f"invalid domain uri: {domain}")
        raise Http404

    cache_key = _cache_key("literals", pred, domain)
    csv_rows = cache.get(cache_key)
    if csv_rows is not None:
        return JsonResponse({"entities": csv_rows})
    else:
        query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

        select distinct ?obj where {{
            ?subject <{pred}> ?obj .
            ?subject rdf:type <{domain}> .
        }} order by ?obj
        """

        try:
            csv_rows = _execute_csv(query)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)
        cache.set(cache_key, csv_rows, timeout=3600)
        return JsonResponse({"entities": csv_rows})


def min_max_for_predicate(request):
    pred = request.GET.get("pred")
    domain = request.GET.get("domain")

    if not _is_valid_uri(pred):
        logger.debug(f"invalid predicate uri: {pred}")
        raise Http404

    if not _is_valid_uri(domain):
        logger.debug(f"invalid domain uri: {domain}")
        raise Http404

    cache_key = _cache_key("min-max", pred, domain)
    csv_row = cache.get(cache_key)
    if csv_row is not None:
        return JsonResponse({"value": csv_row})
    else:
        query = f"""
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>

        SELECT (MIN(?value) AS ?min) (MAX(?value) AS ?max)
        WHERE {{
            ?subject rdf:type <{domain}> .
            ?subject <{pred}> ?value .
        }}
        """

        try:
            rows = _execute_csv(query)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)
        csv_row = rows[0] if rows else {"min": "", "max": ""}

        cache.set(cache_key, csv_row, timeout=3600)
        return JsonResponse({"value": csv_row})


def random_sample(request):
    type_url = request.GET.get("type")
    size = request.GET.get("size")
    as_csv = request.GET.get("csv")

    if type_url:
        if not _is_valid_uri(type_url):
            logger.debug(f"Type uri is invalid: {type_url}")
            raise Http404

        try:
            size = int(size)
        except (ValueError, TypeError):
            logger.debug(f"Could not parse int: {size}")
            size = settings.RANDOM_SAMPLE_DEFAULT_SIZE

        if size < 1 or size > settings.RANDOM_SAMPLE_MAX_SIZE:
            return _bad_request()

        query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        construct {{
        ?entity rdfs:label ?label
        }} where {{
        {{
        select ?entity where {{
            ?entity rdf:type <{type_url}>
        }} order by RAND()
            limit {size}}}

        ?entity rdfs:label ?label
        }}
        """

        try:
            result = execute_sparql(query, XML)
        except SparqlExecutionError as e:
            return _sparql_unavailable(e)

        subject_labels = {}
        for subject, object in result.subject_objects(RDFS.label):
            if subject not in subject_labels:
                subject_labels[subject] = []

            subject_labels[subject].append(object)

        csv_rows = [
            {
                "entity": subject,
                "link": rewrite_url(subject),
                "label": ", ".join(labels),
            }
            for subject, labels in subject_labels.items()
        ]


        if as_csv:
            string_output = StringIO()
            writer = csv.DictWriter(
                string_output,
                fieldnames=("entity", "label"),
                extrasaction="ignore",
            )
            writer.writeheader()
            for row in csv_rows:
                writer.writerow(row)
            response = HttpResponse(content=string_output.getvalue().encode("utf-8"), content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="result.csv"'
            return response

        context = {"csv_rows": csv_rows, "type": type_url}
        return render(request, "jvmg/random_sample.html", context=context)
    raise Http404
