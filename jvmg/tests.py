from django.test import RequestFactory, SimpleTestCase, override_settings
from django.template.loader import render_to_string
from rdflib import BNode, ConjunctiveGraph, Graph, Literal, URIRef
from rdflib.namespace import RDFS
from django.core.cache import cache
from unittest.mock import Mock, patch
from urllib.error import URLError
from importlib import import_module
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import zipfile
from io import BytesIO

from .search import FacetEntry, FacetGroup, SearchResult, _group_non_latin_chars
from .sparql_client import SparqlExecutionError
from .utils import _escape_sparql_string, _is_valid_uri, rewrite_url, safe_search_highlight


class DataLoaderTests(SimpleTestCase):
    def test_loader_rejects_invalid_turtle_before_contacting_fuseki(self):
        from deployment import load_data

        with TemporaryDirectory() as directory:
            Path(directory, "invalid.ttl").write_text("not valid turtle", encoding="utf-8")
            with (
                patch.object(load_data, "GRAPH_URI", "https://example.test/graph"),
                patch.object(load_data, "IMPORT_DIRECTORY", Path(directory)),
                patch.object(load_data, "wait_for_fuseki") as wait_for_fuseki,
                patch.object(load_data, "request") as request,
            ):
                with self.assertRaises(SyntaxError):
                    load_data.load()

                wait_for_fuseki.assert_not_called()
                request.assert_not_called()

    def test_named_graph_loader_requires_an_absolute_http_uri(self):
        from deployment.load_data import validate_graph_uri

        self.assertEqual(
            validate_graph_uri("https://example.test/graph/source"),
            "https://example.test/graph/source",
        )
        with self.assertRaises(ValueError):
            validate_graph_uri("relative-graph")

    def test_named_graph_loader_encodes_the_graph_parameter(self):
        from deployment.load_data import graph_store_url

        self.assertEqual(
            graph_store_url("http://fuseki:3030/jvmg/data", "https://example.test/graph/a b"),
            "http://fuseki:3030/jvmg/data?graph=https%3A%2F%2Fexample.test%2Fgraph%2Fa+b",
        )


class FusekiConfigurationTests(SimpleTestCase):
    def test_versioned_fuseki_descriptor_is_valid_turtle(self):
        descriptor = Path(__file__).resolve().parent.parent / "config" / "fuseki" / "jvmg.ttl"

        self.assertTrue(descriptor.is_file())
        Graph().parse(descriptor, format="turtle")

    def test_container_fuseki_descriptor_is_valid_turtle(self):
        descriptor = Path(__file__).resolve().parent.parent / "config" / "fuseki" / "jvmg.container.ttl"

        self.assertTrue(descriptor.is_file())
        Graph().parse(descriptor, format="turtle")

    def test_schema_org_ontologies_provide_http_and_https_legal_name_labels(self):
        ontology_directory = Path(__file__).resolve().parent.parent / "data" / "jvmg_dataset" / "external_onts"

        for filename, legal_name in (
            ("schemaorg-all-http.ttl", "http://schema.org/legalName"),
            ("schemaorg-all-https.ttl", "https://schema.org/legalName"),
        ):
            with self.subTest(filename=filename):
                ontology = ontology_directory / filename
                self.assertTrue(ontology.is_file())
                graph = Graph().parse(ontology, format="turtle")
                self.assertIn(Literal("legalName"), graph.objects(URIRef(legal_name), RDFS.label))


class OntologyLabelStoreTests(SimpleTestCase):
    @override_settings(
        ONTOLOGY_GRAPH_URIS=[
            "http://mediagraph.link/graph/jvmg",
            "http://mediagraph.link/graph/externalonts",
        ],
        LABEL_URIS=[str(RDFS.label)],
        GRAPH_LABEL_URIS=["http://mediagraph.link/jvmg/ont/shortLabel"],
    )
    def test_query_only_loads_configured_label_triples(self):
        from .ontology_labels import ontology_label_query

        query = ontology_label_query()

        self.assertIn("<http://mediagraph.link/graph/jvmg>", query)
        self.assertIn("<http://mediagraph.link/graph/externalonts>", query)
        self.assertIn(f"<{RDFS.label}>", query)
        self.assertIn("<http://mediagraph.link/jvmg/ont/shortLabel>", query)
        self.assertIn("FILTER(isLiteral(?label))", query)
        self.assertNotIn("?subject ?predicate ?object", query)

    @override_settings(ONTOLOGY_LABEL_CACHE_TTL=10, ONTOLOGY_LABEL_RETRY_INTERVAL=3)
    def test_store_caches_and_refreshes_labels_after_the_ttl(self):
        from .ontology_labels import OntologyLabelStore

        now = [0.0]
        first = Graph()
        second = Graph()
        loader = Mock(side_effect=[first, second])
        store = OntologyLabelStore(loader=loader, clock=lambda: now[0])

        self.assertIs(store.get(), first)
        now[0] = 9.0
        self.assertIs(store.get(), first)
        now[0] = 10.0
        self.assertIs(store.get(), second)
        self.assertEqual(loader.call_count, 2)

    @override_settings(ONTOLOGY_LABEL_CACHE_TTL=10, ONTOLOGY_LABEL_RETRY_INTERVAL=3)
    def test_store_keeps_stale_labels_when_a_refresh_fails(self):
        from .ontology_labels import OntologyLabelStore

        now = [0.0]
        cached = Graph()
        cached.add((URIRef("https://example.test/p"), RDFS.label, Literal("Label")))
        loader = Mock(side_effect=[cached, SparqlExecutionError("offline")])
        store = OntologyLabelStore(loader=loader, clock=lambda: now[0])

        self.assertIs(store.get(), cached)
        now[0] = 10.0
        self.assertIs(store.get(), cached)
        now[0] = 12.0
        self.assertIs(store.get(), cached)
        self.assertEqual(loader.call_count, 2)

    @override_settings(ONTOLOGY_LABEL_CACHE_TTL=10, ONTOLOGY_LABEL_RETRY_INTERVAL=3)
    def test_store_returns_an_empty_graph_and_throttles_initial_failures(self):
        from .ontology_labels import OntologyLabelStore

        now = [0.0]
        loader = Mock(side_effect=SparqlExecutionError("offline"))
        store = OntologyLabelStore(loader=loader, clock=lambda: now[0])

        self.assertEqual(len(store.get()), 0)
        now[0] = 2.0
        self.assertEqual(len(store.get()), 0)
        self.assertEqual(loader.call_count, 1)


class UriUtilityTests(SimpleTestCase):
    def test_uri_validation_rejects_missing_and_sparql_delimiters(self):
        self.assertFalse(_is_valid_uri(None))
        self.assertFalse(_is_valid_uri(42))
        self.assertFalse(_is_valid_uri(""))
        self.assertFalse(_is_valid_uri("https://example.test/a> ?s ?p ?o"))
        self.assertFalse(_is_valid_uri("https://example.test/a b"))
        self.assertFalse(_is_valid_uri("https://example.test/a\nb"))

    def test_uri_validation_accepts_a_normal_http_uri(self):
        self.assertTrue(_is_valid_uri("https://example.test/resource#item"))

    def test_rewrite_url_maps_dataset_links_to_the_web_base(self):
        dataset_uri = URIRef("http://mediagraph.link/jvmg/entity/1")

        self.assertEqual(
            rewrite_url(dataset_uri),
            URIRef("http://127.0.0.1:8000/jvmg/entity/1"),
        )

    def test_rewrite_url_does_not_change_non_dataset_urls_with_a_matching_query(self):
        external_uri = URIRef("https://example.test/?source=http://mediagraph.link/jvmg")

        self.assertEqual(rewrite_url(external_uri), external_uri)

    def test_rewrite_url_does_not_return_an_unsafe_link_scheme(self):
        self.assertIsNone(rewrite_url(URIRef("javascript:alert(1)")))

    def test_sparql_string_escaping_escapes_quotes_and_backslashes(self):
        self.assertEqual(
            _escape_sparql_string("a'\"\\b"),
            "a\\'\\\"\\\\b",
        )

    def test_search_highlight_escapes_rdf_html_but_preserves_mark_tags(self):
        self.assertEqual(
            safe_search_highlight('<img src=x onerror=alert(1)><mark>match</mark>'),
            '&lt;img src=x onerror=alert(1)&gt;<mark>match</mark>',
        )

    def test_cache_keys_do_not_conflate_concatenated_values(self):
        from .views import _cache_key
        self.assertNotEqual(_cache_key("test", "ab", "c"), _cache_key("test", "a", "bc"))

    @patch("jvmg.views.get_data")
    def test_lookup_selects_a_supported_accept_type_after_an_unknown_one(self, get_data):
        from .views import main
        request = RequestFactory().get("/resource", HTTP_ACCEPT="application/xml, text/turtle")
        response = object()
        get_data.return_value = response

        self.assertIs(main(request, "resource"), response)
        self.assertEqual(get_data.call_args.args[1:3], ("turtle", "text/turtle"))

    @patch("jvmg.views.get_data")
    def test_lookup_honors_accept_quality_values(self, get_data):
        from .views import main
        request = RequestFactory().get(
            "/resource",
            HTTP_ACCEPT="application/rdf+xml;q=0.1, text/turtle;q=0.9",
        )
        response = object()
        get_data.return_value = response

        self.assertIs(main(request, "resource"), response)
        self.assertEqual(get_data.call_args.args[1:3], ("turtle", "text/turtle"))


class SearchPresentationTests(SimpleTestCase):
    def test_facet_entries_are_sorted_by_label(self):
        group = FacetGroup(URIRef("https://example.test/graph"), ["Graph"])
        group.add_entry(FacetEntry(URIRef("https://example.test/type/z"), ["Zulu"], 1))
        group.add_entry(FacetEntry(URIRef("https://example.test/type/a"), ["Alpha"], 2))

        self.assertEqual([entry.label for entry in group.entries.values()], ["Alpha", "Zulu"])

    def test_search_result_csv_shape(self):
        result = SearchResult(
            uri=["https://example.test/entity"],
            labels=["Entity"],
            types=["Type"],
            graphs=["Graph"],
        )

        self.assertEqual(
            result.to_dict(),
            {
                "uri": "https://example.test/entity",
                "labels": "Entity",
                "types": "Type",
                "graphs": "Graph",
            },
        )

    def test_search_template_escapes_rdf_html_and_keeps_search_marking(self):
        result = SearchResult(
            uri=["https://example.test/entity"],
            labels=['<img src=x onerror=alert(1)><mark>match</mark>'],
            types=[],
            graphs=[],
        )

        rendered = render_to_string(
            "jvmg/search.html",
            {"search": "match", "total": 1, "facets": [], "hits": [result]},
        )

        self.assertIn("&lt;img src=x onerror=alert(1)&gt;<mark>match</mark>", rendered)
        self.assertNotIn("<img src=x onerror=alert(1)>", rendered)

    def test_non_latin_terms_are_grouped_for_fuseki_text_search(self):
        self.assertEqual(_group_non_latin_chars("abc 日本語 z"), 'abc "日本語" z')


class RequestValidationTests(SimpleTestCase):
    def test_labelled_blank_nodes_render_their_label_and_nested_values(self):
        from .resource_view import BlankNode, LabelResolver

        result = ConjunctiveGraph()
        blank_node = BNode()
        predicate = URIRef("https://example.test/predicate")
        object_node = BNode()
        result.add((blank_node, RDFS.label, Literal("Blank node label")))
        result.add((blank_node, predicate, object_node))
        result.add((predicate, RDFS.label, Literal("Predicate label")))
        result.add((object_node, RDFS.label, Literal("Object node label")))
        result.add((URIRef("https://example.test/unrelated"), RDFS.label, Literal("Unrelated label")))

        rendered = render_to_string(
            "jvmg/blank_node.html",
            {"blank_node": BlankNode(blank_node, result.default_context, LabelResolver(result))},
        )

        self.assertIn("Blank node label", rendered)
        self.assertIn("Predicate label", rendered)
        self.assertIn("Object node label", rendered)
        self.assertNotIn("Unrelated label", rendered)

    def test_resource_query_preserves_nested_blank_nodes_and_backlinks(self):
        from jvmg_frontend.settings import QUERY

        nested_triple = "?o ?p_blank ?o_blank . FILTER(isBlank(?o))"

        self.assertIn(nested_triple, QUERY)
        self.assertIn("FILTER(?o = <$resource>)", QUERY)
        self.assertNotIn("?ontology_graph", QUERY)

    def test_label_resolver_uses_ontology_labels_as_a_fallback(self):
        from .resource_view import LabelResolver

        predicate = URIRef("https://schema.org/legalName")
        result = ConjunctiveGraph()
        ontology_labels = Graph()
        ontology_labels.add((predicate, RDFS.label, Literal("legalName")))

        resolver = LabelResolver(result, ontology_labels=ontology_labels)

        self.assertEqual(resolver.resource(predicate).labels, (Literal("legalName"),))

    def test_label_resolver_prefers_labels_from_the_resource_result(self):
        from .resource_view import LabelResolver

        predicate = URIRef("https://example.test/predicate")
        result = ConjunctiveGraph()
        result.add((predicate, RDFS.label, Literal("Resource label")))
        ontology_labels = Graph()
        ontology_labels.add((predicate, RDFS.label, Literal("Ontology label")))

        resolver = LabelResolver(result, ontology_labels=ontology_labels)

        self.assertEqual(resolver.resource(predicate).labels, (Literal("Resource label"),))

    def test_blank_node_rows_do_not_mix_named_graphs(self):
        from .resource_view import BlankNode, LabelResolver

        result = ConjunctiveGraph()
        blank_node = BNode("shared-node")
        predicate = URIRef("https://example.test/predicate")
        first_graph = result.get_context(URIRef("https://example.test/graph/one"))
        second_graph = result.get_context(URIRef("https://example.test/graph/two"))
        first_graph.add((blank_node, predicate, Literal("Visible value")))
        second_graph.add((blank_node, predicate, Literal("Leaked value")))

        view = BlankNode(blank_node, first_graph, LabelResolver(result))

        self.assertEqual(view.rows[0].objects[0].labels, (Literal("Visible value"),))

    @patch("jvmg.views.execute_sparql")
    def test_resource_lookup_renders_a_graph_from_rdf_results(self, execute_sparql):
        result = ConjunctiveGraph()
        resource = URIRef("http://mediagraph.link/entity/1")
        result.get_context(URIRef("https://example.test/graph")).add(
            (resource, RDFS.label, Literal("Example entity"))
        )
        execute_sparql.return_value = result

        with patch("jvmg.views.get_ontology_label_graph", return_value=Graph()):
            response = self.client.get("/entity/1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Example entity")

    @patch("jvmg.views.execute_sparql")
    def test_resource_lookup_does_not_render_loaded_ontology_graphs(self, execute_sparql):
        result = ConjunctiveGraph()
        resource = URIRef("http://mediagraph.link/entity/1")
        result.get_context(URIRef("https://example.test/graph")).add(
            (resource, RDFS.label, Literal("Example entity"))
        )
        result.get_context(URIRef("http://mediagraph.link/graph/jvmg")).add(
            (URIRef("https://example.test/ontology"), RDFS.label, Literal("Ontology only"))
        )
        execute_sparql.return_value = result

        with patch("jvmg.views.get_ontology_label_graph", return_value=Graph()):
            response = self.client.get("/entity/1")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Ontology only")

    @patch("jvmg.views.execute_sparql")
    def test_resource_lookup_uses_cached_ontology_predicate_labels(self, execute_sparql):
        result = ConjunctiveGraph()
        resource = URIRef("http://mediagraph.link/entity/1")
        predicate = URIRef("https://schema.org/legalName")
        result.get_context(URIRef("https://example.test/graph")).add(
            (resource, predicate, Literal("Example Ltd."))
        )
        execute_sparql.return_value = result
        ontology_labels = Graph()
        ontology_labels.add((predicate, RDFS.label, Literal("legalName")))

        with patch("jvmg.views.get_ontology_label_graph", return_value=ontology_labels):
            response = self.client.get("/entity/1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "legalName")

    @patch("jvmg.views.get_ontology_label_graph")
    @patch("jvmg.views.execute_sparql", return_value=b"non-empty turtle")
    def test_rdf_responses_do_not_load_the_ontology_label_cache(
        self, _execute_sparql, get_ontology_label_graph
    ):
        response = self.client.get("/entity/1", HTTP_ACCEPT="text/turtle")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"non-empty turtle")
        get_ontology_label_graph.assert_not_called()

    @patch("jvmg.views.execute_sparql", return_value=b"source,source_label,order,count\nhttps://example.test/source,,1,2\n")
    def test_overview_groups_backend_csv_data(self, _execute_sparql):
        response = self.client.get("/overview")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "&lt;no source found&gt;")
        self.assertNotContains(response, "/applications/crosstab")

    @patch("jvmg.views.execute_sparql", return_value=b"value,label\nhttps://example.test/value,Example\n")
    def test_supporting_json_endpoints_return_backend_csv_data(self, execute_sparql):
        cache.clear()
        uri = "https://example.test/value"
        endpoints = [
            (f"/applications/predicates_for_type?uri={uri}", "predicates"),
            (f"/applications/backlinks_for_type?uri={uri}", "predicates"),
            (f"/applications/entities_for_predicate?pred={uri}&range={uri}&domain={uri}", "entities"),
            (f"/applications/entities_for_backlink?pred={uri}&range={uri}&domain={uri}", "entities"),
            (f"/applications/literals_for_predicate?pred={uri}&domain={uri}", "entities"),
        ]

        for url, response_key in endpoints:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()[response_key][0]["label"], "Example")

        min_max = self.client.get(f"/applications/min_max_for_predicate?pred={uri}&domain={uri}")
        self.assertEqual(min_max.status_code, 200)
        self.assertEqual(min_max.json()["value"]["label"], "Example")
        self.assertEqual(execute_sparql.call_count, len(endpoints) + 1)

    @patch("jvmg.views.execute_sparql", return_value=b"obj,label\nhttps://example.test/object,Example\n")
    def test_supporting_entity_endpoint_uses_cached_csv_data(self, execute_sparql):
        cache.clear()
        url = "/applications/entities_for_predicate?pred=https://example.test/p&range=https://example.test/r&domain=https://example.test/d"

        self.client.get(url)
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(execute_sparql.call_count, 1)

    @patch("jvmg.views.execute_sparql")
    def test_random_sample_returns_html_and_csv(self, execute_sparql):
        result = Graph()
        result.add((URIRef("https://example.test/entity"), RDFS.label, Literal("Example entity")))
        execute_sparql.return_value = result
        url = "/applications/random_sample?type=https://example.test/Type&size=1"

        html_response = self.client.get(url)
        csv_response = self.client.get(f"{url}&csv=1")

        self.assertEqual(html_response.status_code, 200)
        self.assertContains(html_response, "Example entity")
        self.assertEqual(csv_response.status_code, 200)
        self.assertEqual(csv_response.content.decode(), "entity,label\r\nhttps://example.test/entity,Example entity\r\n")

    @patch("jvmg.views.Fuseki")
    def test_search_and_csv_export_return_results(self, fuseki_class):
        result = SearchResult(
            uri=["https://example.test/entity"],
            labels=["Example entity"],
            types=["Example type"],
            graphs=["Example graph"],
        )
        fuseki_class.return_value.facets.return_value = []
        fuseki_class.return_value.search.return_value = [result]

        search_response = self.client.get("/applications/search?search=example")
        csv_response = self.client.post(
            "/applications/search_csv",
            data='{"search": "example"}',
            content_type="application/json",
        )

        self.assertEqual(search_response.status_code, 200)
        self.assertContains(search_response, "Example entity")
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("https://example.test/entity", csv_response.content.decode())

    @override_settings(SEARCH_MAX_LENGTH=3)
    @patch("jvmg.views.Fuseki")
    def test_search_rejects_empty_or_oversized_terms_before_querying(self, fuseki_class):
        self.assertEqual(self.client.get("/applications/search?search=").status_code, 400)
        self.assertEqual(self.client.get("/applications/search?search=long").status_code, 400)
        fuseki_class.assert_not_called()

    @patch("jvmg.views.Fuseki")
    def test_search_rejects_non_printable_terms_before_querying(self, fuseki_class):
        response = self.client.get("/applications/search", {"search": "line\nbreak"})

        self.assertEqual(response.status_code, 400)
        fuseki_class.assert_not_called()

    @override_settings(SEARCH_MAX_LENGTH=3)
    @patch("jvmg.views.Fuseki")
    def test_search_csv_rejects_an_oversized_term_before_querying(self, fuseki_class):
        response = self.client.post(
            "/applications/search_csv",
            data='{"search": "long"}',
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        fuseki_class.assert_not_called()

    def test_crosstab_requires_a_valid_uri(self):
        self.assertEqual(self.client.get("/applications/crosstab").status_code, 404)
        self.assertEqual(
            self.client.get("/applications/crosstab?uri=https://example.test/a%20b").status_code,
            404,
        )

    def test_navigation_hides_crosstab_without_a_resource(self):
        for context in ({}, {"resource_uri": ""}, {"resource_uri": None}):
            with self.subTest(context=context):
                rendered = render_to_string("jvmg/nav.html", context)

                self.assertNotIn("/applications/crosstab", rendered)
                self.assertIn("/overview", rendered)

    def test_navigation_encodes_the_complete_resource_uri_for_crosstab(self):
        from urllib.parse import parse_qs, urlsplit
        from html.parser import HTMLParser

        class Links(HTMLParser):
            def __init__(self):
                super().__init__()
                self.hrefs = []

            def handle_starttag(self, tag, attrs):
                if tag == "a":
                    self.hrefs.extend(value for name, value in attrs if name == "href")

        uri = "https://example.test/resource?first=1&second=2#section"
        rendered = render_to_string("jvmg/nav.html", {"resource_uri": uri})
        links = Links()
        links.feed(rendered)
        crosstab_links = [href for href in links.hrefs if href.startswith("/applications/crosstab?")]

        self.assertEqual(len(crosstab_links), 1)
        target = urlsplit(crosstab_links[0])
        self.assertEqual(parse_qs(target.query), {"uri": [uri]})
        self.assertEqual(target.fragment, "")

    @patch("jvmg.views.execute_sparql")
    def test_crosstab_uses_resource_values_when_optional_labels_are_missing(self, execute_sparql):
        execute_sparql.side_effect = [{"results": {"bindings": [{
            "property": {"value": "https://example.test/property"},
            "count": {"value": "2"},
        }]}}, {"results": {"bindings": [{
            "row": {"value": "https://example.test/value"},
            "column": {"value": "https://example.test/value"},
            "count": {"value": "2"},
        }]}}]

        response = self.client.get("/applications/crosstab?uri=https://example.test/resource")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "https://example.test/property")
        self.assertContains(response, "https://example.test/value")
        self.assertEqual(response.context["resource_uri"], "https://example.test/resource")
        self.assertContains(response, '/applications/crosstab?uri=https%3A%2F%2Fexample.test%2Fresource')

    @patch("jvmg.views.execute_sparql")
    def test_crosstab_uses_the_column_label_when_available(self, execute_sparql):
        execute_sparql.side_effect = [{"results": {"bindings": [{
            "property": {"value": "https://example.test/property"}, "count": {"value": "1"},
        }]}}, {"results": {"bindings": [{
            "row": {"value": "https://example.test/row"},
            "column": {"value": "https://example.test/column"},
            "column_name": {"value": "Readable column"},
            "count": {"value": "1"},
        }]}}]

        response = self.client.get("/applications/crosstab?uri=https://example.test/resource")

        self.assertContains(response, "Readable column")

    @patch("jvmg.views.execute_sparql")
    def test_crosstab_counts_distinct_entities(self, execute_sparql):
        execute_sparql.side_effect = [{"results": {"bindings": [
            {"property": {"value": "https://example.test/row"}, "count": {"value": "2"}},
            {"property": {"value": "https://example.test/column"}, "count": {"value": "2"}},
        ]}}, {"results": {"bindings": []}}]

        self.client.get("/applications/crosstab?uri=https://example.test/resource")

        self.assertIn("COUNT(DISTINCT ?entity)", execute_sparql.call_args_list[1].args[0])

    @patch("jvmg.views.execute_sparql")
    def test_crosstab_supports_outgoing_related_entities(self, execute_sparql):
        execute_sparql.side_effect = [{"results": {"bindings": [{
            "property": {"value": "https://example.test/property"}, "count": {"value": "1"},
        }]}}, {"results": {"bindings": []}}]

        response = self.client.get("/applications/crosstab?uri=https://example.test/resource&direction=outgoing")

        self.assertEqual(response.status_code, 200)
        self.assertIn("<https://example.test/resource> ?link ?entity", execute_sparql.call_args_list[0].args[0])

    def test_crosstab_direction_control_resets_property_selectors(self):
        template = render_to_string("jvmg/crosstab.html", {"direction": "incoming", "properties": []})

        self.assertIn("elements.row_property.value=''; this.form.elements.column_property.value=''", template)
        self.assertIn("jvmg/scripts.js", template)

    @patch("jvmg.views.execute_sparql", side_effect=SparqlExecutionError())
    def test_overview_returns_502_when_sparql_is_unavailable(self, _execute_sparql):
        self.assertEqual(self.client.get("/overview").status_code, 502)

    @patch("jvmg.views.execute_sparql", side_effect=SparqlExecutionError())
    def test_types_returns_502_when_sparql_is_unavailable(self, _execute_sparql):
        self.assertEqual(self.client.get("/applications/types").status_code, 502)

    @patch("jvmg.views.execute_sparql", return_value=b"type,label\nhttps://example.test/Type,Example\n")
    def test_types_returns_sparql_csv_as_json(self, _execute_sparql):
        response = self.client.get("/applications/types")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["types"][0]["label"], "Example")

    @patch("jvmg.views.execute_sparql", return_value=b"\xff")
    def test_types_returns_502_when_sparql_returns_invalid_csv(self, _execute_sparql):
        self.assertEqual(self.client.get("/applications/types").status_code, 502)

    @patch("jvmg.views.Fuseki")
    def test_search_returns_502_when_fuseki_is_unavailable(self, fuseki_class):
        fuseki_class.return_value.facets.side_effect = SparqlExecutionError()
        self.assertEqual(self.client.get("/applications/search?search=test").status_code, 502)

    @patch("jvmg.search.execute_sparql", return_value=b"not valid turtle")
    def test_search_returns_502_when_fuseki_returns_invalid_turtle(self, _execute_sparql):
        self.assertEqual(self.client.get("/applications/search?search=test").status_code, 502)

    def test_search_csv_rejects_malformed_payloads(self):
        response = self.client.post(
            "/applications/search_csv",
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/applications/sparql_builder",
            data='{"type": "https://example.test/Type", "queryType": "unknown", "children": []}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/applications/sparql_builder_graph",
            data='{"queryType": "unknown", "nodes": {}, "main": "node"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/applications/sparql_builder",
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            "/applications/search_csv",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    @patch("jvmg.views.Fuseki")
    def test_search_csv_returns_a_header_for_empty_results(self, fuseki_class):
        fuseki_class.return_value.search.return_value = []

        response = self.client.post(
            "/applications/search_csv",
            data='{"search": "missing"}',
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertEqual(response.content.decode(), "uri,labels,types,graphs\r\n")

    def test_random_sample_rejects_unsafe_sizes_before_querying(self):
        response = self.client.get(
            "/applications/random_sample?type=https://example.test/Type&size=0"
        )
        self.assertEqual(response.status_code, 400)

    @override_settings(BUILDER_MAX_REQUEST_BYTES=10)
    def test_builder_rejects_an_oversized_json_body(self):
        response = self.client.post(
            "/applications/sparql_builder",
            data='{"type": "https://example.test/Type"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    @override_settings(BUILDER_MAX_JSON_DEPTH=2)
    def test_builder_rejects_an_overly_nested_json_body(self):
        response = self.client.post(
            "/applications/sparql_builder",
            data='{"one": {"two": {"three": 1}}}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_builder_rejects_json_beyond_the_parser_recursion_limit(self):
        response = self.client.post(
            "/applications/sparql_builder",
            data='{"a":' * 1_100 + "0" + "}" * 1_100,
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_builder_rejects_non_standard_json_numbers(self):
        response = self.client.post(
            "/applications/sparql_builder",
            data='{"type": "https://example.test/Type", "queryType": "select", "children": [{"type": "predicate", "predUri": "https://example.test/p", "objectType": "number", "min": NaN, "children": []}]}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    @patch("jvmg.sparql_client.SPARQLWrapper")
    def test_main_lookup_times_out_and_returns_502_when_store_is_unavailable(self, sparql_class):
        sparql_class.return_value.queryAndConvert.side_effect = URLError("offline")

        response = self.client.get("/jvmg/entity/1")

        self.assertEqual(response.status_code, 502)
        from django.conf import settings

        sparql_class.return_value.setTimeout.assert_called_once_with(settings.SPARQL_TIMEOUT)


class SparqlArchitectureTests(SimpleTestCase):
    def test_builder_modules_import_without_a_views_cycle(self):
        import_module("jvmg.sparql_builder")
        import_module("jvmg.sparql_builder_graph")

    @patch("jvmg.sparql_client.SPARQLWrapper")
    def test_shared_sparql_client_configures_timeout(self, sparql_class):
        from .sparql_client import execute_sparql

        execute_sparql("SELECT * WHERE {}", "JSON")

        from django.conf import settings

        sparql_class.return_value.setTimeout.assert_called_once_with(settings.SPARQL_TIMEOUT)

    def test_shared_sparql_client_rejects_invalid_turtle(self):
        from .sparql_client import parse_turtle_result

        with self.assertRaises(SparqlExecutionError):
            parse_turtle_result(b"not valid turtle")

    def test_shared_sparql_client_rejects_invalid_csv(self):
        from .sparql_client import parse_csv_result

        with self.assertRaises(SparqlExecutionError):
            parse_csv_result(b"\xff")

    def test_builder_variables_are_request_local(self):
        from .sparql_builder import apply_filter_entries

        children = [{"type": "predicate", "predUri": "https://example.test/p", "children": []}]
        _, first_query = apply_filter_entries(children, "?entity", count(1))
        _, second_query = apply_filter_entries(children, "?entity", count(1))

        self.assertIn("?var_1", first_query[0])
        self.assertIn("?var_1", second_query[0])

    def test_builder_schema_accepts_a_valid_minimal_tree(self):
        from .sparql_builder import validate_query_tree
        validate_query_tree({"type": "https://example.test/Type", "queryType": "select", "children": []})

    def test_builder_schema_rejects_an_invalid_filter(self):
        from .sparql_builder import validate_query_tree
        with self.assertRaises(ValueError):
            validate_query_tree({"type": "https://example.test/Type", "queryType": "select", "children": [{}]})

    def test_builder_schema_rejects_a_scalar_string_filter(self):
        from .sparql_builder import validate_query_tree

        with self.assertRaises(ValueError):
            validate_query_tree({
                "type": "https://example.test/Type",
                "queryType": "select",
                "children": [{
                    "type": "predicate",
                    "predUri": "https://example.test/p",
                    "objectType": "string",
                    "value": "not-an-array",
                    "children": [],
                }],
            })

    def test_classic_builder_serializes_supported_filter_types(self):
        from .sparql_builder import filter_bool, filter_number_range, filter_string, filter_uris

        self.assertEqual(filter_number_range("?value", {"min": 1, "max": 2}), "filter(?value >= 1 && ?value <= 2)")
        self.assertEqual(filter_bool("?value", {"value": True}), "filter(?value = True)")
        self.assertEqual(filter_string("?value", {"value": ["one", "two"]}), "filter(STR(?value) = 'one' || STR(?value) = 'two')")
        self.assertEqual(
            filter_uris("?value", {"value": [{"value": "https://example.test/entity"}]}),
            "filter(?value = <https://example.test/entity>)",
        )

    def test_graph_builder_schema_rejects_an_unknown_main_node(self):
        from .sparql_builder_graph import validate_query_graph
        with self.assertRaises(ValueError):
            validate_query_graph({"queryType": "select", "nodes": {}, "main": "missing"})

    def test_graph_builder_schema_accepts_the_minimal_browser_payload(self):
        from .sparql_builder_graph import validate_query_graph

        validate_query_graph({
            "queryType": "selectqueryonly",
            "main": "node",
            "nodes": {
                "node": {
                    "type": "https://example.test/Type",
                    "predicates": [],
                    "filter": [],
                }
            },
        })

    def test_graph_builder_schema_rejects_a_malformed_full_text_filter(self):
        from .sparql_builder_graph import validate_query_graph

        with self.assertRaises(ValueError):
            validate_query_graph({
                "queryType": "select",
                "main": "node",
                "nodes": {
                    "node": {
                        "type": "https://example.test/Type",
                        "predicates": [],
                        "filter": [{
                            "filterType": "predicate",
                            "predicate": {"pred": "https://example.test/p"},
                            "objectType": "freeText",
                            "filterValues": ["must be a string"],
                        }],
                    }
                },
            })

    def test_graph_builder_query_only_generation_uses_the_validated_graph(self):
        from .sparql_builder_graph import execute_query_graph

        response = execute_query_graph({
            "queryType": "selectqueryonly",
            "main": "node",
            "nodes": {
                "node": {
                    "type": "https://example.test/Type",
                    "predicates": [],
                    "filter": [],
                }
            },
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("https://example.test/Type", json.loads(response.content)["query"])

    def test_entity_archive_filenames_are_safe_and_unique(self):
        from .sparql_builder_graph import _archive_filename

        used_names = set()
        self.assertEqual(_archive_filename("..\\unsafe name", used_names), "unsafe_name.csv")
        self.assertEqual(_archive_filename("unsafe name", used_names), "unsafe_name-2.csv")

    @patch("jvmg.sparql_builder.execute_sparql", return_value=[])
    def test_gephi_export_handles_an_empty_query_result(self, _execute_sparql):
        from .sparql_builder import create_gephi_query

        response = create_gephi_query(["?entity ?predicate ?object ."], ["?entity ?predicate ?object ."])

        with zipfile.ZipFile(BytesIO(response.content)) as archive:
            self.assertEqual(set(archive.namelist()), {"nodes.csv", "edges.csv"})
