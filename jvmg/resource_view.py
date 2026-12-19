"""Immutable RDF presentation models used by the resource detail page."""

from dataclasses import dataclass, field
from typing import Iterable

import rdflib
from django.conf import settings
from rdflib import BNode, ConjunctiveGraph, Literal, URIRef
from rdflib.term import Node

from .utils import rewrite_url


@dataclass(frozen=True)
class ResourceInfo:
    """A displayable RDF term, optionally linked when it is an IRI."""

    uri: URIRef | None
    labels: tuple[Literal, ...]


class LabelResolver:
    """Resolve RDF term labels once per result graph and display context."""

    def __init__(self, result: ConjunctiveGraph, ontology_labels: rdflib.Graph | None = None):
        self.result = result
        self.ontology_labels = ontology_labels
        self.resource_label_uris = tuple(URIRef(uri) for uri in settings.LABEL_URIS)
        self.graph_label_uris = tuple(URIRef(uri) for uri in settings.GRAPH_LABEL_URIS)
        self._cache: dict[tuple[Node, bool], ResourceInfo] = {}

    def resource(self, term: Node | rdflib.Graph, *, is_graph: bool = False) -> ResourceInfo:
        if isinstance(term, Literal):
            return ResourceInfo(uri=None, labels=(term,))

        label_subject = term.identifier if isinstance(term, rdflib.Graph) else term
        if not isinstance(label_subject, Node):
            raise TypeError(f"Unsupported RDF display term: {term!r}")

        cache_key = (label_subject, is_graph)
        if cache_key not in self._cache:
            label_uris = self.graph_label_uris if is_graph else self.resource_label_uris
            labels = self._labels(label_subject, label_uris)
            uri = rewrite_url(label_subject) if isinstance(label_subject, URIRef) else None
            self._cache[cache_key] = ResourceInfo(
                uri=uri,
                labels=labels or (Literal(label_subject),),
            )
        return self._cache[cache_key]

    def _labels(self, subject: Node, predicates: Iterable[URIRef]) -> tuple[Literal, ...]:
        labels = self._labels_in_graph(self.result, subject, predicates)
        if not labels and self.ontology_labels is not None:
            labels = self._labels_in_graph(self.ontology_labels, subject, predicates)
        return tuple(sorted(labels))

    @staticmethod
    def _labels_in_graph(
        graph: rdflib.Graph,
        subject: Node,
        predicates: Iterable[URIRef],
    ) -> set[Literal]:
        return {
            label
            for predicate in predicates
            for label in graph.objects(subject=subject, predicate=predicate)
            if isinstance(label, Literal) and len(label)
        }


def _label_sort_key(info: ResourceInfo) -> tuple[str, ...]:
    return tuple(str(label).casefold() for label in info.labels)


@dataclass(frozen=True)
class BlankNodeRow:
    predicate: ResourceInfo
    objects: tuple[ResourceInfo, ...]


@dataclass(frozen=True)
class BlankNode:
    uri: BNode
    graph: rdflib.Graph
    resolver: LabelResolver
    info: ResourceInfo = field(init=False)
    rows: tuple[BlankNodeRow, ...] = field(init=False)

    def __post_init__(self):
        rows = []
        for predicate in set(self.graph.predicates(subject=self.uri)):
            objects = tuple(sorted(
                (self.resolver.resource(object_) for object_ in self.graph.objects(subject=self.uri, predicate=predicate)),
                key=_label_sort_key,
            ))
            rows.append(BlankNodeRow(self.resolver.resource(predicate), objects))

        object.__setattr__(self, "info", self.resolver.resource(self.uri))
        object.__setattr__(self, "rows", tuple(sorted(rows, key=lambda row: _label_sort_key(row.predicate))))


@dataclass(frozen=True)
class Predicate:
    graph: rdflib.Graph
    resolver: LabelResolver
    uri: URIRef
    resource_uri: URIRef
    is_back_link: bool = False
    objects: tuple[ResourceInfo, ...] = field(init=False)
    blank_nodes: tuple[BlankNode, ...] = field(init=False)
    info: ResourceInfo = field(init=False)

    def __post_init__(self):
        terms = (
            self.graph.subjects(predicate=self.uri, object=self.resource_uri)
            if self.is_back_link
            else self.graph.objects(predicate=self.uri, subject=self.resource_uri)
        )
        unique_terms = set(terms)
        objects = tuple(sorted(
            (self.resolver.resource(term) for term in unique_terms if not isinstance(term, BNode)),
            key=_label_sort_key,
        ))
        blank_nodes = tuple(sorted(
            (BlankNode(term, self.graph, self.resolver) for term in unique_terms if isinstance(term, BNode)),
            key=lambda node: _label_sort_key(node.info),
        ))

        object.__setattr__(self, "info", self.resolver.resource(self.uri))
        object.__setattr__(self, "objects", objects)
        object.__setattr__(self, "blank_nodes", blank_nodes)

    @property
    def num_objects(self) -> int:
        return len(self.objects)

    @property
    def num_blank_nodes(self) -> int:
        return len(self.blank_nodes)


@dataclass(frozen=True)
class NamedGraph:
    graph: rdflib.Graph
    resolver: LabelResolver
    resource_uri: URIRef
    predicates: tuple[Predicate, ...] = field(init=False)
    info: ResourceInfo = field(init=False)

    def __post_init__(self):
        predicates = [
            Predicate(self.graph, self.resolver, predicate, self.resource_uri)
            for predicate in set(self.graph.predicates(subject=self.resource_uri))
        ]
        predicates.extend(
            Predicate(self.graph, self.resolver, predicate, self.resource_uri, is_back_link=True)
            for predicate in set(self.graph.predicates(object=self.resource_uri))
        )
        object.__setattr__(self, "info", self.resolver.resource(self.graph, is_graph=True))
        object.__setattr__(self, "predicates", tuple(sorted(predicates, key=lambda predicate: _label_sort_key(predicate.info))))
