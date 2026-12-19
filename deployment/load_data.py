"""Replace one Fuseki named graph with Turtle files from ``/imports``."""

import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from rdflib import Graph


DATA_ENDPOINT = os.environ.get("FUSEKI_DATA_ENDPOINT", "http://fuseki:3030/jvmg/data")
GRAPH_URI = os.environ.get("GRAPH_URI", "")
IMPORT_DIRECTORY = Path(os.environ.get("IMPORT_DIRECTORY", "/imports"))
READY_TIMEOUT_SECONDS = 60


def validate_graph_uri(uri: str) -> str:
    parsed = urlsplit(uri)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or any(char.isspace() for char in uri):
        raise ValueError("GRAPH_URI must be an absolute HTTP(S) URI.")
    return uri


def graph_store_url(endpoint: str, graph_uri: str) -> str:
    separator = "&" if "?" in endpoint else "?"
    return f"{endpoint}{separator}{urlencode({'graph': graph_uri})}"


def request(url: str, method: str, data: bytes | None = None) -> None:
    headers = {"Content-Type": "text/turtle"} if data is not None else {}
    with urlopen(Request(url, data=data, headers=headers, method=method), timeout=30) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError(f"Fuseki returned HTTP {response.status} for {method} {url}.")


def wait_for_fuseki(endpoint: str) -> None:
    query_endpoint = endpoint.rsplit("/", 1)[0] + "/sparql?query=ASK%20%7B%7D"
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while True:
        try:
            request(query_endpoint, "GET")
            return
        except (HTTPError, URLError, TimeoutError):
            if time.monotonic() >= deadline:
                raise RuntimeError("Fuseki did not become ready within 60 seconds.") from None
            time.sleep(2)


def turtle_files(directory: Path) -> list[Path]:
    files = sorted(directory.glob("*.ttl"))
    if not files:
        raise ValueError(f"No .ttl files found in {directory}.")
    for file_path in files:
        Graph().parse(file_path, format="turtle")
    return files


def load() -> None:
    graph_uri = validate_graph_uri(GRAPH_URI)
    files = turtle_files(IMPORT_DIRECTORY)
    wait_for_fuseki(DATA_ENDPOINT)
    url = graph_store_url(DATA_ENDPOINT, graph_uri)

    request(url, "DELETE")
    for file_path in files:
        print(f"Loading {file_path.name} into {graph_uri}", flush=True)
        request(url, "POST", file_path.read_bytes())


if __name__ == "__main__":
    try:
        load()
    except (OSError, RuntimeError, ValueError, HTTPError, URLError) as error:
        print(f"Data load failed: {error}", file=sys.stderr)
        raise SystemExit(1)
