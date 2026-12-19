import html
import re
from urllib.parse import urlsplit

from rdflib import URIRef
from django.conf import settings
from django.utils.safestring import mark_safe

_INVALID_URI_CHARS = '<>" {}|\\^`'
_SEARCH_HIGHLIGHT_TAG = re.compile(r"(</?mark>)")


def _is_valid_uri(uri: str) -> bool:
    """Return whether *uri* is safe to interpolate as a SPARQL IRI value.

    This is intentionally lexical validation: JVMG supports non-HTTP URI
    schemes, so requiring a particular scheme would break valid RDF data.
    """
    if not isinstance(uri, (str, URIRef)) or not uri:
        return False
    return not any(char.isspace() or char in _INVALID_URI_CHARS for char in str(uri))


def _escape_sparql_string(sparql_string: str) -> str:
    replacements = { "'": "\\'", '"': '\\"', '\\': '\\\\' }
    return "".join(replacements.get(char, char) for char in sparql_string)


def safe_search_highlight(value: str) -> str:
    """Escape search text while preserving only the trusted ``<mark>`` tags."""
    safe_parts = []
    for part in _SEARCH_HIGHLIGHT_TAG.split(str(value)):
        if part in ("<mark>", "</mark>"):
            safe_parts.append(part)
        else:
            safe_parts.append(html.escape(part))
    return mark_safe("".join(safe_parts))


def rewrite_url(url: URIRef) -> URIRef | None:
    """Rewrite navigable RDF HTTP(S) URLs and suppress unsafe link schemes."""
    original_url = str(url)
    dataset_base = str(settings.DATASET_BASE)
    if original_url.startswith(dataset_base):
        rewritten_url = str(settings.WEB_BASE) + original_url[len(dataset_base):]
    else:
        rewritten_url = original_url
    if urlsplit(rewritten_url).scheme.lower() not in {"http", "https"}:
        return None
    return URIRef(rewritten_url)
