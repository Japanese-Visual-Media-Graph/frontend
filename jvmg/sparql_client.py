"""Shared, timeout-bound access to the configured SPARQL endpoint."""

import csv
from io import StringIO

from django.conf import settings
from rdflib import Graph
from rdflib.plugins.parsers.notation3 import BadSyntax
from SPARQLWrapper import SPARQLWrapper


class SparqlExecutionError(Exception):
    """The configured SPARQL endpoint did not return a usable result."""


def execute_sparql(query: str, return_format, endpoint=None):
    sparql = SPARQLWrapper(endpoint or settings.SPARQL_ENDPOINT)
    sparql.setQuery(query)
    sparql.setReturnFormat(return_format)
    sparql.setTimeout(settings.SPARQL_TIMEOUT)
    try:
        return sparql.queryAndConvert()
    except Exception as exc:
        raise SparqlExecutionError("SPARQL query failed") from exc


def parse_turtle_result(result):
    """Parse Turtle returned by the endpoint as a usable RDF graph."""
    graph = Graph()
    try:
        return graph.parse(data=result.decode("utf-8"), format="turtle")
    except (BadSyntax, UnicodeDecodeError) as exc:
        raise SparqlExecutionError("SPARQL endpoint returned invalid Turtle") from exc


def parse_csv_result(result):
    """Parse UTF-8 CSV returned by the endpoint."""
    try:
        return list(csv.DictReader(StringIO(result.decode("utf-8"))))
    except UnicodeDecodeError as exc:
        raise SparqlExecutionError("SPARQL endpoint returned invalid CSV") from exc
