"""Lazy, process-local cache for labels stored in ontology graphs."""

import logging
import threading
from time import monotonic
from typing import Callable

from django.conf import settings
from rdflib import Graph, URIRef
from SPARQLWrapper import TURTLE

from .sparql_client import SparqlExecutionError, execute_sparql, parse_turtle_result
from .utils import _is_valid_uri


logger = logging.getLogger("default")


def _iri_values(uris) -> str:
    """Return validated IRIs for a SPARQL VALUES clause."""
    values = []
    for uri in uris:
        if not _is_valid_uri(uri):
            raise ValueError(f"Invalid ontology-label URI setting: {uri!r}")
        values.append(URIRef(uri).n3())
    return " ".join(values)


def ontology_label_query() -> str:
    """Build the small query used to preload ontology label triples."""
    graph_values = _iri_values(settings.ONTOLOGY_GRAPH_URIS)
    predicate_values = _iri_values(
        dict.fromkeys((*settings.LABEL_URIS, *settings.GRAPH_LABEL_URIS))
    )
    return f"""
CONSTRUCT {{
  ?subject ?label_predicate ?label .
}}
WHERE {{
  VALUES ?ontology_graph {{ {graph_values} }}
  VALUES ?label_predicate {{ {predicate_values} }}
  GRAPH ?ontology_graph {{
    ?subject ?label_predicate ?label .
    FILTER(isLiteral(?label))
  }}
}}
"""


def _load_ontology_labels() -> Graph:
    result = execute_sparql(ontology_label_query(), TURTLE)
    return parse_turtle_result(result)


class OntologyLabelStore:
    """Cache ontology labels without performing network I/O during startup."""

    def __init__(
        self,
        loader: Callable[[], Graph] = _load_ontology_labels,
        clock: Callable[[], float] = monotonic,
    ):
        self._loader = loader
        self._clock = clock
        self._graph = Graph()
        self._refresh_at = 0.0
        self._lock = threading.Lock()

    def get(self) -> Graph:
        now = self._clock()
        if now < self._refresh_at:
            return self._graph

        with self._lock:
            now = self._clock()
            if now < self._refresh_at:
                return self._graph
            try:
                graph = self._loader()
            except SparqlExecutionError:
                self._refresh_at = now + max(
                    0, settings.ONTOLOGY_LABEL_RETRY_INTERVAL
                )
                logger.warning(
                    "Could not refresh ontology label cache; using cached labels",
                    exc_info=True,
                )
                return self._graph

            self._graph = graph
            self._refresh_at = now + max(0, settings.ONTOLOGY_LABEL_CACHE_TTL)
            return self._graph


_store = OntologyLabelStore()


def get_ontology_label_graph() -> Graph:
    """Return cached ontology labels, refreshing them when their TTL expires."""
    return _store.get()
