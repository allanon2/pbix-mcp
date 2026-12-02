"""Tier 4 of pbix_mcp.m: Web.Contents, as Power Query evaluates it (pivot-studio #105, its audit-m-web.md rules WB*).
The network is a fake host: every request is recorded, every response scripted."""
import pytest

from pbix_mcp.m import MError, SourceUnsupported, UnmappedSource, evaluate
from pbix_mcp.m.values import LazyBinary, Record
from pbix_mcp.m.web import WebResponse, WebTransportError, compose, escape, resource_path

COVID = "https://raw.githubusercontent.com/CSSEGISandData/COVID-19/master/csse_covid_19_data/csse_covid_19_daily_reports"


class Host:
    """Allows the resources in ``allow``; answers each URL from ``pages`` (a list is answered in turn)."""

    def __init__(self, pages=None, allow=None):
        self.pages, self.allow = dict(pages or {}), allow
        self.requests, self.permits, self.sleeps = [], [], []

    def permit(self, resource):
        self.permits.append(resource)
        if self.allow is not None and resource not in self.allow:
            raise UnmappedSource(resource)

    def fetch(self, request):
        self.requests.append(request)
        page = self.pages.get(request.url)
        if page is None:
            return WebResponse(404, "Not Found", [], b"", request.url)
        if isinstance(page, list):
            page = page.pop(0) if len(page) > 1 else page[0]
        if isinstance(page, Exception):
            raise page
        if isinstance(page, WebResponse):
            return page
        return WebResponse(200, "OK", [], page, request.url)

    def sleep(self, seconds):
        self.sleeps.append(seconds)


def ev(m, host=None):
    return evaluate(m, web=host)


def url(base, relative=None, query=None):
    return compose(base, relative, query).text()


class TestUrls:
    def test_relative_path_joins_with_one_slash(self):    # WB20 (UriHelper.Combine)
        assert url(COVID, "01-01-2021.csv") == COVID + "/01-01-2021.csv"
        assert url("https://h/dir/", "x") == "https://h/dir/x"
        assert url("https://h/dir/", "/x") == "https://h/dir/x"
        assert url("https://h", "x") == "https://h/x"

    def test_relative_path_resolves_its_dot_segments_at_its_root(self):   # WB19
        assert url("https://h/a/b", "../x") == "https://h/a/b/x"
        assert url("https://h/a", "c/../d") == "https://h/a/d"

    def test_relative_query_and_fragment(self):           # WB22
        assert url("https://h/a", "x?q=1#frag") == "https://h/a/x?q=1"
        assert url("https://h/a?b=1", "x?q=2") == "https://h/a/x?b=1&q=2"

    def test_query_is_utf8_escaped_upper_case(self):      # WB24, WB27
        q = Record.of({"x": ["1", "2"], "y": "é&+ "})
        assert url("https://h/a", None, q) == "https://h/a?x=1&x=2&y=%C3%A9%26%2B%20"

    def test_query_replaces_names_ignoring_case_and_reencodes(self):    # WB25, WB26
        assert url("https://h/a?A=1&b=x+y", None, Record.of({"a": "2"})) == "https://h/a?A=2&b=x%20y"
        assert url("https://h/a?b=x+y", None, Record.of({})) == "https://h/a?b=x%20y"
        assert url("https://h/a?b=1", None, Record.of({"b": []})) == "https://h/a?b=1"   # an empty list adds nothing
        assert url("https://h/a?b=1", None, Record.of({"b": ["2", "3"]})) == "https://h/a?b=2&b=3"

    def test_query_not_a_record_is_an_error(self):        # Desktop 2.157 on the NUC, 2026-12-02 (not WB23's "ignored")
        with pytest.raises(MError, match='We cannot convert the value "z=1" to type Record.'):
            ev('Web.Contents("https://h/a", [Query = "z=1"])', Host())

    def test_no_scheme_is_http_and_host_lower(self):      # WB14, WB16
        assert url("Example.ORG:80/a") == "http://example.org/a"
        assert url("https://H:443/a b") == "https://h/a%20b"

    def test_review_2026_12_02(self):                     # the outside review's confirmed findings
        assert url("https://h/a//b.csv") == "https://h/a//b.csv"                       # empty segments kept
        assert url("https://h/a/./b/../c") == "https://h/a/c"
        assert url("https://h/a", None, Record.of({})) == "https://h/a"                # no stray "?"
        assert url("https://h/a", "x\\y?d=a\\b") == "https://h/a/x/y?d=a%5Cb"      # \ only in the path
        assert url("httpbin.org:8080/x") == "http://httpbin.org:8080/x"               # host:port, no scheme

    @pytest.mark.parametrize("m", ['Web.Contents("C:\\data\\x.csv")', 'Web.Contents("\\\\server\\share\\x")',
                                   'Web.Contents("file:/C:/x.csv")'])
    def test_windows_paths_are_files_and_refused(self, m):
        with pytest.raises(SourceUnsupported):
            ev(f"try {m}", Host())

    def test_mailto_is_an_unsupported_scheme(self):
        with pytest.raises(MError, match="The scheme 'mailto'"):
            ev('Web.Contents("mailto:x@example.org")', Host())

    def test_escape(self):                                # WB27: EscapeDataString
        assert escape("a-._~Z9 /?é") == "a-._~Z9%20%2F%3F%C3%A9"
        assert escape("𐐨") == "%F0%90%90%A8"

    def test_resource_path(self):                         # WB66: TryNormalizeWebUri
        assert resource_path(COVID + "/?x=1#f") == COVID
        assert resource_path("https://h:443/a%2fb/") == "https://h/a%2Fb"
        assert resource_path("https://h") == "https://h/"


class TestOptions:
    def test_unknown_option(self):                        # WB3
        with pytest.raises(MError) as e:
            ev('Web.Contents("https://h/a", [query = []])', Host())
        assert e.value.reason == "Expression.Error"
        assert e.value.message == ("'query' isn't a valid Web.Contents option. Valid options are:\nApiKeyName, Content, "
                                   "ExcludedFromCacheKey, Headers, IsRetry, ManualStatusHandling, Query, RelativePath, "
                                   "Timeout")
        with pytest.raises(MError, match="'ManualCredentials' isn't a valid"):
            ev('Web.Contents("https://h/a", [ManualCredentials = true])', Host())          # WB62

    def test_options_must_be_a_record(self):              # WB2
        with pytest.raises(MError, match='We cannot convert the value "x" to type Record.'):
            ev('Web.Contents("https://h/a", "x")', Host())

    def test_query_values_must_be_text(self):             # WB24
        with pytest.raises(MError, match="We cannot convert the value 1 to type Text."):
            ev('Web.Contents("https://h/a", [Query = [n = 1]])', Host())
        with pytest.raises(MError, match="We cannot convert the value null to type Text."):
            ev('Web.Contents("https://h/a", [Query = [n = null]])', Host())

    def test_relative_path_must_be_text_and_relative(self):    # WB18
        with pytest.raises(MError, match="We cannot convert the value 1 to type Text."):
            ev('Web.Contents("https://h/a", [RelativePath = 1])', Host())
        with pytest.raises(MError) as e:
            ev('Web.Contents("https://h/a", [RelativePath = "http://other/x"])', Host())
        assert e.value.reason == "DataFormat.Error" and e.value.detail == "http://other/x"

    def test_manual_status_handling_out_of_range(self):   # WB9
        with pytest.raises(MError, match="out of range of a 32 bit integer"):
            ev('Web.Contents("https://h/a", [ManualStatusHandling = {2.5}])', Host())

    def test_scheme(self):                                # WB57
        with pytest.raises(MError) as e:
            ev('Web.Contents("ftps://x/y")', Host())
        assert e.value.message == ("The scheme 'ftps' of the input URL isn't supported.  The supported schemes are "
                                   "'http', 'https', 'file', and 'ftp'.")

    @pytest.mark.parametrize("m", ['Web.Contents("file:///C:/x.csv")', 'Web.Contents("ftp://h/x")',
                                   'Web.Contents("https://h/a", [Content = Text.ToBinary("x")])',
                                   'Web.Contents("https://h/a", [ApiKeyName = "key"])'])
    def test_refused_not_an_m_error(self, m):             # ADR-0013 amendment 4: no try absorbs it (WB39)
        with pytest.raises(SourceUnsupported):
            ev(f"try {m}", Host())


class TestFetch:
    def test_covid_path(self):                            # WB71
        host = Host({COVID + "/01-01-2021.csv": b"a,b\n1,2\n"}, allow={COVID})
        t = ev(f'Csv.Document(Web.Contents("{COVID}", [RelativePath = "01-01-2021.csv"]), [Delimiter = ",", '
               'Encoding = 65001, QuoteStyle = QuoteStyle.None])', host)
        assert t.rows == [["a", "b"], ["1", "2"]]
        assert host.permits == [COVID]
        (r,) = host.requests
        assert r.method == "GET" and r.timeout == 100.0
        assert ("User-Agent", "Microsoft.Data.Mashup (https://go.microsoft.com/fwlink/?LinkID=304225)") in r.headers
        assert ("Accept", "*/*") in r.headers                                              # WB32

    def test_lazy_the_reader_has_the_error(self):         # WB49, WB36
        host = Host()
        assert ev('(try Web.Contents("https://h/missing"))[HasError]', host) is False
        assert host.requests == []
        e = ev('(try Csv.Document(Web.Contents("https://h/missing")))[Error]', host)
        assert e["Reason"] == "DataSource.Error"
        assert e["Message"] == "Web.Contents failed to get contents from 'https://h/missing' (404): Not Found"
        d = e["Detail"]
        assert (d["DataSourceKind"], d["DataSourcePath"], d["Url"]) == ("Web", "https://h/missing", "https://h/missing")

    def test_unmapped_without_host_or_off_the_list(self):     # ADR-0013: the table keeps its data
        with pytest.raises(UnmappedSource):
            ev('try Web.Contents("https://h/a")')
        with pytest.raises(UnmappedSource):
            ev('try Web.Contents("https://h/a")', Host(allow={"https://other"}))

    def test_sign_in_is_unsupported_not_an_m_error(self):     # WB38, WB39, even when handled manually (WB9)
        host = Host({"https://h/a": WebResponse(401, "Unauthorized", [], b"", "https://h/a")})
        with pytest.raises(SourceUnsupported):
            ev('try Binary.Decompress(Web.Contents("https://h/a", [ManualStatusHandling = {401}]), 1)', host)

    def test_manual_status_handling_returns_the_body(self):   # WB48
        host = Host({"https://h/a": WebResponse(404, "Not Found", [], b"[1]", "https://h/a")})
        assert ev('Json.Document(Web.Contents("https://h/a", [ManualStatusHandling = {404}]))', host) == [1]

    def test_redirects_followed_but_not_308(self):        # WB41
        host = Host({"https://h/a": WebResponse(302, "Found", [("Location", "/b")], b"", "https://h/a"),
                     "https://h/b": b"[2]"})
        assert ev('Json.Document(Web.Contents("https://h/a"))', host) == [2]
        assert [r.url for r in host.requests] == ["https://h/a", "https://h/b"]
        host = Host({"https://h/a": WebResponse(308, "Permanent Redirect", [("Location", "/b")], b"", "https://h/a"),
                     "https://h/b": b"[2]"})
        with pytest.raises(MError, match=r"\(308\): Permanent Redirect"):
            ev('Json.Document(Web.Contents("https://h/a"))', host)

    def test_retries(self):                               # WB45
        busy = WebResponse(503, "Service Unavailable", [], b"", "https://h/a")
        host = Host({"https://h/a": [busy, busy, b"[3]"]})
        assert ev('Json.Document(Web.Contents("https://h/a"))', host) == [3]
        assert host.sleeps == [2.0, 4.0]
        host = Host({"https://h/a": [busy]})
        with pytest.raises(MError, match=r"\(503\)"):
            ev('Json.Document(Web.Contents("https://h/a"))', host)
        assert len(host.requests) == 3
        many = WebResponse(429, "Too Many Requests", [("Retry-After", "5")], b"", "https://h/a")
        host = Host({"https://h/a": [many]})
        with pytest.raises(MError, match=r"\(429\)"):
            ev('Json.Document(Web.Contents("https://h/a"))', host)
        assert len(host.requests) == 6 and host.sleeps == [5.0] * 5
        host = Host({"https://h/a": [busy]})
        assert ev('Json.Document(Web.Contents("https://h/a", [ManualStatusHandling = {503}]))', Host(
            {"https://h/a": WebResponse(503, "x", [], b"[4]", "https://h/a")})) == [4]

    def test_transport_error(self):                       # WB46: Detail is the url as given
        host = Host({"https://h/a": [WebTransportError("The operation has timed out", transient=True)]})
        e = ev('(try Json.Document(Web.Contents("https://h/a")))[Error]', host)
        assert (e["Reason"], e["Message"], e["Detail"]) == ("DataSource.Error", "The operation has timed out",
                                                            "https://h/a")
        assert len(host.requests) == 3

    def test_a_redirect_to_another_scheme_is_refused(self):     # WB42
        host = Host({"https://h/a": WebResponse(302, "Found", [("Location", "file:/etc/passwd")], b"", "https://h/a")})
        with pytest.raises(MError, match="We cannot handle redirect from HTTP/HTTPS protocols to other dissimilar ones."):
            ev('Json.Document(Web.Contents("https://h/a"))', host)
        assert len(host.requests) == 1

    def test_two_calls_one_request(self):                  # WB55: the first success answers the same request again
        host = Host({"https://h/a": [b"[1]", b"[2]"]})
        assert ev('{Json.Document(Web.Contents("https://h/a")), Json.Document(Web.Contents("https://h/a"))}', host) \
            == [[1], [1]]
        assert len(host.requests) == 1

    def test_a_read_that_succeeds_is_kept(self):
        host = Host({"https://h/a": b"[5]"})
        v = ev('let b = Web.Contents("https://h/a") in {Json.Document(b), Json.Document(b), b = b}', host)
        assert v == [[5], [5], True] and len(host.requests) == 1

    def test_lazy_binary_compares_as_bytes(self):
        a = LazyBinary(lambda: b"x")
        assert a == b"x" and b"x" == a and hash(a) == hash(b"x") and a < b"y" and len(a) == 1
