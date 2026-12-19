# JVMG frontend

This is the frontend for our Japanese Visual Media Graph (JVMG)
research project. There we use the Resource Description
Framework (RDF) to create a knowledge graph about Japanese media
like visual novels. This frontend is intended to make that
database easily accessible in the browser.

It is written in Django and the primary job is simple: When the
user looks at an URI it displays all triples which directly link
to this URI as well as their labels. There is an additional
search function to look for tripples with matching text in their
labels (powered by Fuseki's Jena Text/Lucene index).

The JVMG database integrates many databases from different
communities, each one organized in its own graph. Because of that
the frontend allows you to filter the displayed tripples by graph
in case you're only interested in one data source.


## Runtime dependencies

- Django
- Apache Fuseki with the Jena Text/Lucene module
- Node.js assets: Cytoscape and Choices.js (installed from `package-lock.json`)

This repository deliberately does not install or upgrade dependencies. Use the
versions in `requirements.txt` and `package-lock.json` to create a reproducible
environment.

## Create a development environment

The environment name is your choice; `jvmg_frontend` is only a local example
and is not required by the project. The commands below use Conda, but an
equivalent Python virtual environment and a separately installed Node.js work
as well.

Create and activate an environment with Python, Node.js, and the browser-test
runner:

```sh
conda create -n jvmg-dev -c conda-forge python=3.10 nodejs npm playwright
conda activate jvmg-dev
```

Install the pinned Python and JavaScript dependencies, then install Chromium
for the optional browser tests:

```sh
python -m pip install -r requirements.txt
npm ci
playwright install chromium
```

Create `secret_key.txt` in the repository root before starting Django. It must
contain a non-empty Django secret key and is deliberately ignored by Git. For a
local development key, generate one with:

```sh
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Copy the output into `secret_key.txt`, then configure `SPARQL_ENDPOINT` and the
other required settings as described below.

## Development and tests

Run Django commands from the repository root with the environment activated:

```sh
python manage.py check
python manage.py test
```

Browser tests use the Conda-installed Node.js Playwright CLI. Run them after
the setup above:

```sh
npm run test:e2e
```

## Docker deployment

The portable deployment consists of a Django/Gunicorn container, a private
Fuseki container with persistent TDB2/Lucene storage, and a one-shot loader for
named RDF graphs. See [`docs/deployment/docker.md`](docs/deployment/docker.md)
for setup, running the services, and importing data.

The browser tests mock application API responses unless a test explicitly says
it requires a live RDF store.

The automated tests do not require a running SPARQL endpoint.
They cover deterministic utilities and search presentation data. Tests that
exercise a live RDF store must be explicitly configured and documented
separately; they must not use a production endpoint.

## Configuration

All configuration is stored in `jvmg_frontend/settings.py`. The local secret
key is read from `secret_key.txt`, which is intentionally ignored by Git and
must be present before Django starts.

Fuseki's data-service descriptor is maintained in
[`config/fuseki/jvmg.ttl`](config/fuseki/jvmg.ttl). See
[`docs/deployment/fuseki.md`](docs/deployment/fuseki.md) for installation,
index, and network-boundary notes.

### `SPARQL_ENDPOINT` and `QUERY`

This tells the frontend where to get and how to query the RDF
data. `SPARQL_ENDPOINT` is the URL of the databases SPARQL
endpoint, e.g. to something like Fuseki.

You also have to provide a query, which gathers all the data for a given URI.
The query must contain `$resource`, which will be replaced with the URI you
requested. Below is an example of a SPARQL endpoint and a simple SPARQL query.

```python
SPARQL_ENDPOINT = "http://localhost:3030/jvmg"

QUERY = """
PREFIX label: <http://www.w3.org/2000/01/rdf-schema#label>

CONSTRUCT {
  GRAPH ?graph {
    ?subject ?predicate   ?object .
    ?object    label:   ?objectLabel    .
    ?subject   label:   ?subjectLabel   .
    ?predicate label:   ?predicateLabel .
    }
} WHERE {
    ?subject ?predicate ?object . FILTER ( ?subject = <$resource> )
    OPTIONAL { ?object    label:  ?objectLabel    }
    OPTIONAL { ?subject   label:  ?subjectLabel   }
    OPTIONAL { ?predicate label:  ?predicateLabel }
}"""
```

### `DATASET_BASE` and `WEB_BASE`

```python
DATASET_BASE = "http://mediagraph.link/"
WEB_BASE = "http://127.0.0.1:8000/"
```

`WEB_BASE` can also be set as an environment variable. In Docker Compose it
defaults to `http://127.0.0.1:8000/`; set it to the public frontend URL when
deploying behind a reverse proxy or using a different host port.

The frontend displays URIs as clickable links. This is nice to
browse or just click your way through the database. But in our
case the URIs in the database (`http://mediagraph.link/`) didn't
match the URL the frontend was actually running
on (`http://127.0.0.1:8000/`). To make it work the frontend
rewrites the URLs in HTML links from `DATASET_BASE` to
`WEB_BASE`. Meaning when the user clicks on a link starting with
`http://mediagraph.link/` the frontend changes that and the
browser actually ends up at our frontend again (instead of going
to `http://mediagraph.link/`).

To be more exact:

- `WEB_BASE`: The domain or IP and port your frontend is running on.
- `DATASET_BASE`: The start of URIs in your database that should be redirected to the frontend.

We needed those config options to make our reverse-proxy configuration work.

### `LABEL_URIS` and `GRAPH_LABEL_URIS`

``` python
LABEL_URIS = ["http://www.w3.org/2000/01/rdf-schema#label"]
GRAPH_LABEL_URIS = ["http://mediagraph.link/jvmg/ont/shortLabel"]
```

For each HTML resource page, the frontend first looks for matching labels in
the resource query result. If none are present, it falls back to a process-local
cache containing only label triples from `ONTOLOGY_GRAPH_URIS`. The cache is
loaded lazily on the first HTML resource request, so starting Django does not
depend on Fuseki being ready. RDF/XML, Turtle, and JSON-LD responses do not load
or use the cache.

`LABEL_URIS` is a list of URIs that are used to identify labels for a given URI.
`GRAPH_LABEL_URIS` is the same but used to find the names of graphs. This is a special configuration option because we needed different label URIs for them.

`ONTOLOGY_LABEL_CACHE_TTL` controls how often each Gunicorn worker refreshes
its cache (3600 seconds by default). If Fuseki is temporarily unavailable, the
worker keeps its last successful cache and waits
`ONTOLOGY_LABEL_RETRY_INTERVAL` seconds (60 by default) before retrying. Workers
do not share memory, so each worker performs its own small label query.

### `NSFW_GRAPHS`

We also included the possibility to hide data from certain graphs
by default. `NSFW_GRAPHS` is a list of graph-URIs which should be
hidden unless the user decides otherwise. Be aware that this
happens via JavaScript. The browser gets the data anyway, it is
just not shown automatically.

``` python
NSFW_GRAPHS = ["http://mediagraph.link/graph/vndb_nsfw"]
```
### Runtime limits

```python
SPARQL_TIMEOUT = 15
SEARCH_MAX_LENGTH = 500
RANDOM_SAMPLE_DEFAULT_SIZE = 20
RANDOM_SAMPLE_MAX_SIZE = 1000
BUILDER_MAX_REQUEST_BYTES = 1_000_000
BUILDER_MAX_JSON_DEPTH = 32
```

`SPARQL_TIMEOUT` is the maximum time, in seconds, for any request through the
shared SPARQL client to wait for the endpoint. `RANDOM_SAMPLE_MAX_SIZE` bounds
requests to the random-sample endpoint; requests outside
`1..RANDOM_SAMPLE_MAX_SIZE` are rejected. Builder JSON requests are limited by
byte size and nesting depth; requests exceeding either limit are rejected with
HTTP 400. `SEARCH_MAX_LENGTH` bounds non-empty, printable text-search terms
for both the browser search and CSV export; invalid terms receive HTTP 400.

## Application routes

The frontend uses the following browser-facing routes:

- `/<resource path>`: browse an RDF resource. Content negotiation supports
  RDF/XML, Turtle, JSON-LD, and HTML.
- `/jvmg/<resource path>`: browse the configured JVMG cluster view.
- `/applications/search`: full-text search with graph/type facets.
- `/applications/search_csv`: CSV export for a search result. It accepts a
  JSON POST body generated by the search page.
- `/overview`: display configured source/type overview data.
- `/applications/crosstab?uri=<URI>`: compare attributes of entities related to
  a resource. The navigation link appears only on pages with a resource URI;
  pages such as Overview and Search do not show it. Missing or invalid URIs
  receive HTTP 404.
- `/applications/random_sample?type=<URI>&size=<n>`: sample entities of a
  type. Add `csv=1` to download CSV.
- `/applications/sparql_builder` and `/applications/sparql_builder_graph`:
  interactive query builders and their JSON POST endpoints. Their request
  bodies must follow the typed filter structure produced by the UI; malformed
  builder payloads receive HTTP 400.
  Entity-table ZIP downloads use safe, de-duplicated filenames derived from
  RDF type names.

The builder pages also use supporting JSON endpoints under `/applications/`
for types, predicates, entity choices, literal values, and numeric ranges.
These are internal UI contracts rather than stable public APIs.

## Operations and security

- Run the application behind a production Django configuration: set `DEBUG`
  to `False`, configure `ALLOWED_HOSTS`, keep `secret_key.txt` private, and
  use HTTPS at the reverse proxy.
- The application needs a reachable SPARQL endpoint. Resource and builder
  requests return HTTP 502 when the shared SPARQL client cannot execute a
  request or when the endpoint returns unreadable RDF or CSV.
- RDF labels and endpoint results are treated as untrusted display data.
  Search highlighting permits only the `<mark>` tags generated by search;
  other markup is escaped. Browser-side code must continue to use safe DOM
  APIs for endpoint-provided values.
- Do not point development or tests at a production triplestore. The current
  unit tests mock external calls and do not require a running RDF store.

### Production configuration

Production uses `jvmg_frontend.settings_production`; it does not assume Nginx
or any particular TLS termination setup. The deploying administrator must set:

```sh
DJANGO_SETTINGS_MODULE=jvmg_frontend.settings_production
DJANGO_ALLOWED_HOSTS=example.org,www.example.org
```

After HTTPS is correctly configured, set `DJANGO_USE_HTTPS=1`. If—and only
if—a trusted proxy overwrites `X-Forwarded-Proto`, also set
`DJANGO_TRUST_X_FORWARDED_PROTO=1`. `DJANGO_HSTS_SECONDS` defaults to `3600`
when HTTPS mode is enabled; increase it only after verifying all public hosts
are HTTPS-only.
