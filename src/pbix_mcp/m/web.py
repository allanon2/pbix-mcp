"""Tier 4 of the library: Web.Contents, as Power Query evaluates it (pivot-studio #105, ADR-0013 amendment 4).

A URL reaches the network only through the ``web`` host the caller gives ``evaluate`` (pivot-studio's allowlist and
URL -> local file entries): ``permit(resource)`` at the call, where Power Query checks the source's credential, and
``fetch(request)`` for one HTTP exchange, no redirects followed (redirects, retries and the status errors are done
here, so every hop goes through ``fetch`` and its allowlist). With no host, or for a URL it doesn't allow, it raises
``UnmappedSource``: the refresh lists the table as unmapped and it keeps its saved data.

The binary is lazy, as Power Query's is: the call validates the options, composes the URL and checks the source;
the request runs when the binary is first read (Csv.Document, Excel.Workbook, ...), so ``try Web.Contents(url404)``
holds no error and the 404 is the reader's. A source that needs sign-in (401, 403), and the options that need stored
credentials or send content, raise ``SourceUnsupported``: like Power Query's credential errors, no ``try`` absorbs it.

Rules follow Power Query's behaviour as measured and as its documentation states; what neither settles is refused
with an error naming what isn't known yet. Not ported: the response metadata (``Value.Metadata``: the evaluator has
no metadata yet), the persistent cache, the privileged options of a custom connector, the formula firewall.
"""
from __future__ import annotations

import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol
from urllib.parse import quote, unquote, urlsplit

from .sources import SourceUnsupported, UnmappedSource
from .values import Function, LazyBinary, MError, Record, force, kind_of
from .values import refused  # noqa: E402  (#399: refusals aren't M errors)

DEFAULT_TIMEOUT = 100.0          # seconds, when Timeout is null or absent
USER_AGENT = "Microsoft.Data.Mashup (https://go.microsoft.com/fwlink/?LinkID=304225)"
OPTIONS = ("ApiKeyName", "Content", "ExcludedFromCacheKey", "Headers", "IsRetry", "ManualStatusHandling", "Query",
           "RelativePath", "Timeout")
REDIRECTS = (300, 301, 302, 303, 307)        # 308 is not followed: it is returned, then fails unless handled
TRANSIENT = (408, 429, 503, 504, 509)
MAX_REDIRECTS = 50
MAX_ATTEMPTS, MAX_ATTEMPTS_BUSY, MAX_BACKOFF = 3, 6, 8.0
_DEFAULT_PORTS = {"http": 80, "https": 443}
_ENCODINGS = ("gzip", "deflate", "identity")
_TYPED_HEADERS = ("allow-auto-redirect", "pipelined", "automatic-decompression", "if-modified-since")


@dataclass
class WebRequest:
    method: str
    url: str                                           # absolute, no fragment
    headers: list[tuple[str, str]] = field(default_factory=list)
    timeout: Optional[float] = DEFAULT_TIMEOUT          # seconds; None: no limit


@dataclass
class WebResponse:
    status: int
    reason: str                                        # the server's reason phrase, e.g. "Not Found"
    headers: list[tuple[str, str]]
    body: bytes
    url: str                                           # the URL that answered

    def header(self, name: str) -> Optional[str]:
        return next((v for k, v in self.headers if k.lower() == name.lower()), None)


class WebTransportError(Exception):
    """No response: a name not resolved, a refused connection, TLS, a timeout. ``transient`` (a timeout or a closed
    connection) is retried as Power Query retries it."""

    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.message, self.transient = message, transient


class WebHost(Protocol):
    def permit(self, resource: str) -> None: ...          # raise UnmappedSource(resource) for one not allowed
    def fetch(self, request: WebRequest) -> WebResponse: ...  # one exchange; UnmappedSource for a URL not allowed


def _error(message: str, reason: str = "Expression.Error", detail: Any = None) -> MError:
    return MError(reason, message, detail)


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _text(value: Any) -> str:
    value = force(value)
    if not isinstance(value, str):
        raise _cast(value, "Text")
    return value


# --- URLs ------------------------------------------------------------------------------------------------------------

_PATH_SAFE = "/%:@!$&'()*+,;=-._~"
_QUERY_SAFE = _PATH_SAFE + "?"


def _remove_dot_segments(path: str) -> str:
    """RFC 3986's remove_dot_segments (5.2.4): "." and ".." resolved, clamped at the root; empty segments ("//")
    kept, as .NET's Uri keeps them."""
    out: list[str] = []
    segments = path.split("/")
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg == ".":
            if last:
                out.append("")
        elif seg == "..":
            if len(out) > 1:
                out.pop()
            if last:
                out.append("")
        else:
            out.append(seg)
    result = "/".join(out)
    return result if result.startswith("/") or not path.startswith("/") else "/" + result


@dataclass
class Url:
    scheme: str
    host: str              # host[:port], the default port dropped
    path: str
    query: Optional[str]   # without "?"; None: no query
    fragment: Optional[str]

    def text(self, fragment: bool = True) -> str:
        s = f"{self.scheme}://{self.host}{self.path}"
        if self.query is not None:
            s += "?" + self.query
        if fragment and self.fragment is not None:
            s += "#" + self.fragment
        return s


def parse_url(text: str) -> Url:
    """``url`` as Power Query reads it: no scheme means http; scheme and host lower-cased; the default port dropped;
    ``\\`` read as ``/`` and dot-segments removed in an http(s) path; spaces and non-ASCII percent-encoded as UTF-8."""
    s = text.strip()
    if re.match(r"[A-Za-z]:[\\/]", s) or s.startswith(("\\\\", "//")):     # C:\x, \\server\x: a file (WB58)
        return Url("file", "", s, None, None)
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):(.*)", s, re.S)
    if m is None or (m.group(1).lower() not in ("http", "https") and re.match(r"\d+(/|$|\?|#)", m.group(2))):
        s = "http://" + s                       # no scheme, or host:port (WB14)
    elif not m.group(2).startswith("//"):
        return Url(m.group(1).lower(), "", m.group(2), None, None)     # file:/x, mailto:x: no authority
    try:
        parts = urlsplit(s)
        port = parts.port
    except ValueError:
        raise _error("Invalid URI: The hostname could not be parsed.", "DataFormat.Error", text) from None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme == "file":                     # file:///C:/x has no host; a refresh refuses it anyway (WB58)
        return Url(scheme, host, parts.path, None, None)
    if not host or any(c.isspace() for c in parts.netloc):
        raise _error("Invalid URI: The hostname could not be parsed.", "DataFormat.Error", text)
    if parts.username or parts.password:
        raise refused(_error("Web.Contents: a URL with a user name or password isn't supported yet.", detail=text))
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        host += f":{port}"
    path = parts.path
    if scheme in _DEFAULT_PORTS:
        path = _remove_dot_segments(path.replace("\\", "/")) or "/"
    path = quote(path, safe=_PATH_SAFE)
    query = quote(parts.query, safe=_QUERY_SAFE) if ("?" in s.split("#", 1)[0]) else None
    fragment = quote(parts.fragment, safe=_QUERY_SAFE + "#") if "#" in s else None
    return Url(scheme, host, path, query, fragment)


def resource_path(text: str) -> str:
    """The source a Web.Contents call reads, as Power Query names it for its credential (and so for an allowlist):
    the base URL with no query or fragment, a trailing ``/`` trimmed, ``%xx`` upper-cased (RelativePath and Query
    are not part of it, so one entry covers every relative path under it)."""
    u = parse_url(text)
    path = u.path.rstrip("/")
    out = []
    i = 0
    while i < len(path):
        if path[i] == "%" and i + 2 < len(path) + 1:
            out.append(path[i:i + 3].upper())
            i += 3
        else:
            out.append(path[i])
            i += 1
    return f"{u.scheme}://{u.host}{''.join(out) or '/'}"


def escape(s: str) -> str:
    """UriMethods.EscapeDataString: everything but ``A-Z a-z 0-9 - . _ ~`` percent-encoded from its UTF-8 bytes,
    upper-case hex (a space is %20, never +)."""
    return quote(s.encode("utf-8", "surrogatepass").decode("utf-8", "replace"), safe="-._~")


def _parse_query(query: str) -> list[tuple[Optional[str], list[str]]]:
    """HttpUtility.ParseQueryString: ``+`` is a space, %xx decoded as UTF-8, a name without ``=`` is a value with no
    name; names grouped case-insensitively under their first spelling, at their first position."""
    groups: list[tuple[Optional[str], list[str]]] = []
    for part in query.split("&"):
        if part == "":
            continue
        name, eq, value = part.partition("=")
        key: Optional[str] = unquote(name.replace("+", " ")) if eq else None
        val = unquote((value if eq else name).replace("+", " "))
        _set(groups, key, [val], add=True)
    return groups


def _set(groups: list, key: Optional[str], values: list[str], add: bool) -> None:
    """NameValueCollection's Add (append to the name's values) or Set (replace them); names compare ignoring case."""
    for i, (k, vs) in enumerate(groups):
        if (k is None and key is None) or (k is not None and key is not None and k.upper() == key.upper()):
            groups[i] = (k, vs + values if add else list(values))
            return
    groups.append((key, list(values)))


def _build_query(groups: list) -> str:
    if any(k is None for k, _ in groups):
        raise refused(_error("Web.Contents: Query on a URL with a parameter that has no value (\"?name\") isn't supported "
                     "yet (what Power Query does with it isn't measured)."))
    return "&".join(f"{escape(k)}={escape(v)}" for k, vs in groups for v in vs)


def _query_groups(record: Record) -> list:
    """The Query record as a NameValueCollection: a list adds each item (an empty list adds nothing), any other value
    sets the name; every value must be text (null included)."""
    groups: list = []
    for name in record.fields:
        value = force(record[name])
        if isinstance(value, list):
            for item in value:
                _set(groups, name, [_text(item)], add=True)
        else:
            _set(groups, name, [_text(value)], add=False)
    return groups


def _merge(existing: Optional[str], new: list) -> str:
    """AddQueryRecord: the URL's own query parsed, each new name's values replacing its own (the first set, the rest
    added), new names appended, and the whole query re-encoded."""
    groups = _parse_query(existing or "")
    for name, values in new:
        if values:
            _set(groups, name, values[:1], add=False)
            for v in values[1:]:
                _set(groups, name, [v], add=True)
    return _build_query(groups)


def compose(url: str, relative: Optional[str], query: Any) -> Url:
    """The URL a call requests: ``url`` parsed, RelativePath joined to its path (one ``/`` between them; dot-segments
    resolved at the relative path's root; its query merged, its fragment dropped), then Query merged."""
    base = parse_url(url)
    if relative is not None:
        if "://" in relative.split("?", 1)[0] or relative.startswith("//"):
            raise _error("Invalid URI: A relative URI cannot be created because the 'uriString' parameter "
                         "represents an absolute URI.", "DataFormat.Error", relative)
        rel_path, has_q, rel_query = relative.split("#", 1)[0].partition("?")
        rel_path = rel_path.replace("\\", "/")
        rel = _remove_dot_segments(rel_path if rel_path.startswith("/") else "/" + rel_path)
        rel = quote(rel, safe=_PATH_SAFE)
        if base.path.endswith("/") and rel.startswith("/"):
            rel = rel[1:]
        elif not base.path.endswith("/") and not rel.startswith("/"):
            rel = "/" + rel
        base.path += rel
        if has_q and rel_query:
            rel_query = quote(rel_query, safe=_QUERY_SAFE)
            base.query = rel_query if not base.query else _merge(base.query, _parse_query(rel_query))
    if isinstance(query, Record):
        base.query = _merge(base.query, _query_groups(query)) or None    # UriBuilder: an empty query has no "?"
    return base


# --- Web.Contents ----------------------------------------------------------------------------------------------------

@dataclass
class _Call:
    url_text: str
    url: Url
    resource: str
    headers: Optional[Record]
    timeout: Any
    non_errors: tuple[int, ...]


def _options(options: Any) -> Record:
    options = force(options)
    if options is None:
        return Record.of({})
    if not isinstance(options, Record):
        raise _cast(options, "Record")
    for name in options.fields:
        if name not in OPTIONS:
            raise _error(f"'{name}' isn't a valid Web.Contents option. Valid options are:\n{', '.join(OPTIONS)}")
    return options


def _get(options: Record, name: str) -> Any:
    return force(options[name]) if name in options.fields else None


def _int32(v: Any) -> int:
    v = force(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise _cast(v, "Number")
    if v != v or v in (float("inf"), float("-inf")) or float(v) != int(v) or not -2 ** 31 <= v < 2 ** 31:
        raise _error("The number is out of range of a 32 bit integer value.")
    return int(v)


def _prepare(url: Any, options: Any) -> _Call:
    url = force(url)
    if not isinstance(url, str):
        raise _cast(url, "Text")
    options = _options(options)
    if _get(options, "ApiKeyName") is not None or ("ApiKeyName" in options.fields):
        _text(_get(options, "ApiKeyName"))
        raise SourceUnsupported(url, "Web.Contents' ApiKeyName needs a stored web API key, which a refresh here "
                                     "doesn't keep (ADR-0013: anonymous sources only).")
    non_errors: tuple[int, ...] = ()
    if "ManualStatusHandling" in options.fields:
        statuses = _get(options, "ManualStatusHandling")
        if not isinstance(statuses, list):
            raise _cast(statuses, "List")
        non_errors = tuple(s for s in (_int32(x) for x in statuses) if s not in (401, 403))
    if "IsRetry" in options.fields and not isinstance(_get(options, "IsRetry"), bool):
        raise _cast(_get(options, "IsRetry"), "Logical")
    headers = _get(options, "Headers")
    if headers is not None and not isinstance(headers, Record):
        raise _cast(headers, "Record")
    if "ExcludedFromCacheKey" in options.fields:
        excluded = _get(options, "ExcludedFromCacheKey")
        if not isinstance(excluded, list):
            raise _cast(excluded, "List")
        if headers is not None:
            for name in excluded:
                name = _text(name)
                if name not in headers.fields:
                    raise _error(f"The field '{name}' of the record wasn't found.", detail=headers)
    content = _get(options, "Content")
    if content is not None:
        if kind_of(content) != "binary":
            raise _cast(content, "Binary")
        raise SourceUnsupported(url, "Web.Contents' Content option sends a POST, which a refresh here doesn't "
                                     "send (ADR-0013 amendment 4).")
    relative = _get(options, "RelativePath")
    if relative is not None:
        relative = _text(relative)
    query = _get(options, "Query")
    if query is not None and not isinstance(query, Record):    # measured on Desktop 2.157 (#105w): not ignored
        raise _cast(query, "Record")
    composed = compose(url, relative, query)
    if composed.scheme in ("file", "ftp"):
        raise SourceUnsupported(url, f"Web.Contents of a {composed.scheme} URL: a refresh here reads only http and "
                                     "https URLs (ADR-0013 decision 3).")
    if composed.scheme not in _DEFAULT_PORTS:
        raise _error(f"The scheme '{composed.scheme}' of the input URL isn't supported.  The supported schemes are "
                     "'http', 'https', 'file', and 'ftp'.", detail=url)
    return _Call(url, composed, resource_path(url), headers, _get(options, "Timeout"), non_errors)


def _request_headers(headers: Optional[Record]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if headers is not None:
        for name in headers.fields:
            if name.lower() in _TYPED_HEADERS:
                raise refused(_error(f"Web.Contents: the {name} header isn't supported yet."))
            value = _text(headers[name])
            if name.lower() == "accept-encoding":
                for part in value.split(","):
                    if not any(e in part.strip().lower() for e in _ENCODINGS):
                        raise _error("The header value is not supported. Supported values are: gzip, deflate, "
                                     "identity.", "DataSource.Error",
                                     Record.of({"Header": "Accept-Encoding", "Value": part}))
            out.append((name, value))
    names = {k.lower() for k, _ in out}
    if "accept" not in names:
        out.append(("Accept", "*/*"))
    if "user-agent" not in names:
        out.append(("User-Agent", USER_AGENT))
    if "accept-encoding" not in names:
        out.append(("Accept-Encoding", "gzip, deflate"))
    return out


def _timeout(value: Any) -> Optional[float]:
    if value is None:
        return DEFAULT_TIMEOUT
    if kind_of(value) != "duration":
        raise _cast(value, "Duration")
    ms = round(value.total_seconds() * 1000)
    if ms > 2 ** 31 - 1:
        return None
    if ms < 0:
        raise refused(_error("Web.Contents: a negative Timeout isn't supported yet (what Power Query does with it isn't "
                     "measured)."))
    return ms / 1000


def _failed(call: _Call, response: WebResponse) -> MError:
    url = response.url
    detail = Record.of({"DataSourceKind": "Web", "DataSourcePath": call.resource, "Url": url})
    return _error(f"Web.Contents failed to get contents from '{url[:1000]}' ({response.status}): {response.reason}",
                  "DataSource.Error", detail)


def _fetch(host: WebHost, call: _Call, request: WebRequest, sleep: Callable[[float], None]) -> WebResponse:
    """One request with Power Query's retries: 3 attempts (6 once the server says 429), for a timeout, a closed
    connection or a 408, 429, 503, 504 or 509 not handled manually; the delay 2 s, 4 s, ... up to 8 s, or the
    server's Retry-After."""
    attempt, most = 1, MAX_ATTEMPTS
    while True:
        try:
            response = host.fetch(request)
        except WebTransportError as e:
            if not e.transient or attempt >= most:
                raise _error(e.message, "DataSource.Error", call.url_text) from None
            sleep(min(2.0 ** attempt, MAX_BACKOFF))
            attempt += 1
            continue
        if response.status in TRANSIENT and response.status not in call.non_errors:
            if response.status == 429:
                most = MAX_ATTEMPTS_BUSY
            if attempt < most:
                after = response.header("Retry-After")
                delay = float(after) if after and after.strip().isdigit() and int(after) > 0 else \
                    min(2.0 ** attempt, MAX_BACKOFF)
                sleep(delay)
                attempt += 1
                continue
        return response


def _read(host: WebHost, call: _Call, sleep: Callable[[float], None]) -> bytes:
    request = WebRequest("GET", call.url.text(fragment=False), _request_headers(call.headers), _timeout(call.timeout))
    for _ in range(MAX_REDIRECTS + 1):
        response = _fetch(host, call, request, sleep)
        if response.status in (401, 403):
            raise SourceUnsupported(call.url_text, f"{call.resource} needs sign-in ({response.status} "
                                                   f"{response.reason}): a refresh here reads anonymous sources only "
                                                   "(ADR-0013).")
        if response.status in REDIRECTS and response.status not in call.non_errors:
            location = response.header("Location")
            if not location:
                raise _error("The server responded with a redirection status code but did not provide a 'location' "
                             "header.", "DataSource.Error", call.url_text)
            target = _resolve(response.url, location)
            if target is None:
                raise _error("We cannot handle redirect from HTTP/HTTPS protocols to other dissimilar ones.",
                             "DataSource.Error", call.url_text)
            request = WebRequest("GET", target, request.headers, request.timeout)
            continue
        if 200 <= response.status <= 299 or response.status in call.non_errors:
            return response.body
        raise _failed(call, response)
    raise _error("The maximum number of redirections allowed was reached.", "DataSource.Error", call.url_text)


def _resolve(base: str, location: str) -> Optional[str]:
    from urllib.parse import urljoin
    try:
        target = parse_url(urljoin(base, location.strip()))
    except MError:
        return None
    return target.text(fragment=False) if target.scheme in _DEFAULT_PORTS else None


def web_contents(evaluator: Any) -> Function:
    def call(url: Any, options: Any = None) -> LazyBinary:
        prepared = _prepare(url, options)
        host: Optional[WebHost] = getattr(evaluator, "web", None)
        if host is None:
            raise UnmappedSource(prepared.url_text)
        host.permit(prepared.resource)
        sleep = getattr(host, "sleep", None) or time.sleep
        # Power Query caches a successful response (WB55): the same request again in one evaluation is answered
        # from the first, so two reads of one URL agree. A failure isn't kept.
        memo: dict = evaluator.__dict__.setdefault("_web_memo", {})
        key = (prepared.url.text(fragment=False), repr(prepared.headers), repr(prepared.timeout), prepared.non_errors)

        def load() -> bytes:
            if key not in memo:
                memo[key] = _read(host, prepared, sleep)
            return memo[key]
        return LazyBinary(load)
    return Function("Web.Contents", call, 1, 2)


WEB: dict[str, Any] = {"Web.Contents": web_contents}
