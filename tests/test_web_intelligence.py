import socket, ipaddress
from unittest.mock import MagicMock, patch

from tools.web_intelligence import WebIntelligence


def test_blocks_localhost():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("http://localhost/test")
    assert result["safe"] is False


def test_blocks_private_ip():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("http://192.168.1.1")
    assert result["safe"] is False


def test_blocks_non_http_scheme():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("file:///etc/passwd")
    assert result["safe"] is False


def test_blocks_url_credentials():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("https://user:pass@example.com")
    assert result["safe"] is False


def test_blocks_non_global_dns_address():
    tool = WebIntelligence()
    fake_result = [(None, None, None, None, ("10.0.0.5", 0))]
    with patch("socket.getaddrinfo", return_value=fake_result):
        result = tool.inspect_url_safety("https://internal.example")
    assert result["safe"] is False


def test_accepts_public_ip():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("https://8.8.8.8")
    assert result["safe"] is True


def test_extracts_html_text_and_removes_scripts():
    html = """
    <html>
      <head><title>Test Page</title><script>alert('x')</script></head>
      <body><nav>Navigation</nav><main><p>Hello Arani</p></main></body>
    </html>
    """
    result = WebIntelligence.extract_web_content(html)
    assert result["success"] is True
    assert result["title"] == "Test Page"
    assert "Hello Arani" in result["content"]
    assert "alert" not in result["content"]
    assert "Navigation" not in result["content"]


def test_content_truncation():
    html = "<p>" + ("A" * 25000) + "</p>"
    result = WebIntelligence.extract_web_content(html)
    assert result["truncated"] is True
    assert len(result["content"]) == WebIntelligence.MAX_CONTENT_CHARS


def test_rejects_invalid_search_result_url():
    assert WebIntelligence._validate_search_result_url("javascript:alert(1)") is False
    assert WebIntelligence._validate_search_result_url("file:///etc/passwd") is False
    assert WebIntelligence._validate_search_result_url("https://example.com") is True


def test_empty_search_query():
    tool = WebIntelligence()
    result = tool.web_search("")
    assert result["success"] is False


def test_research_does_not_synthesize():
    tool = WebIntelligence()
    with patch.object(tool, "web_search", return_value={
        "success": True,
        "results": [],
    }):
        result = tool.research_topic("test topic")
    assert result["success"] is True
    assert result["synthesis_performed"] is False
    assert result["content_is_untrusted"] is True


def test_blocks_invalid_url_port():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("https://example.com:99999")
    assert result["safe"] is False
    assert "port" in result["reason"].lower()


def test_blocks_dns_with_mixed_public_and_private_addresses():
    tool = WebIntelligence()
    fake_result = [
        (None, None, None, None, ("8.8.8.8", 0)),
        (None, None, None, None, ("192.168.1.12", 0)),
    ]
    with patch("socket.getaddrinfo", return_value=fake_result):
        result = tool.inspect_url_safety("https://mixed.example")
    assert result["safe"] is False
    assert "Non-public" in result["reason"]


def test_blocks_ipv6_link_local_address():
    tool = WebIntelligence()
    result = tool.inspect_url_safety("http://[fe80::1]/")
    assert result["safe"] is False



def test_blocks_dns_resolution_failure():
    tool = WebIntelligence()
    with patch("socket.getaddrinfo", side_effect=socket.gaierror("no DNS")):
        result = tool.inspect_url_safety("https://unresolved.example")
    assert result["safe"] is False
    assert "resolution failed" in result["reason"].lower()

class FakeHTTPResponse:
    def __init__(self, status, headers=None, body=b""):
        self.status = status
        self.headers = headers or {"Content-Type": "text/html"}
        self.body = body

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, size):
        chunk, self.body = self.body[:size], self.body[size:]
        return chunk

    def close(self):
        pass


def test_pinned_connection_dials_validated_numeric_address_and_keeps_host():
    from tools.web_intelligence import _PinnedHTTPConnection

    connection = _PinnedHTTPConnection("example.com", 8080, "8.8.8.8", timeout=2)
    with patch("tools.web_intelligence.socket.create_connection") as create:
        fake_socket = create.return_value
        fake_socket.getpeername.return_value = ("8.8.8.8", 8080)
        connection.connect()
    create.assert_called_once_with(("8.8.8.8", 8080), 2)
    assert connection.host == "example.com"


def test_pinned_request_does_not_resolve_hostname_again_after_dns_change():
    import io

    tool = WebIntelligence()
    sent = []

    class FakeSocket:
        def getpeername(self):
            return ("8.8.8.8", 80)

        def sendall(self, data):
            sent.append(data)

        def makefile(self, mode, buffering=None):
            return io.BytesIO(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
                b"Content-Length: 2\r\nConnection: close\r\n\r\nOK"
            )

        def close(self):
            pass

    fake_socket = FakeSocket()
    with patch("tools.web_intelligence.socket.create_connection", return_value=fake_socket) as connect, \
         patch("tools.web_intelligence.socket.getaddrinfo", side_effect=socket.gaierror("rebinding to private IP")) as resolve:
        connection, response = tool._pinned_request(
            "http://example.com/path", ["8.8.8.8"]
        )
        assert response.status == 200
        response.close()
        connection.close()

    connect.assert_called_once_with(("8.8.8.8", 80), tool.TIMEOUT)
    resolve.assert_not_called()
    request = b"".join(sent)
    assert b"GET /path HTTP/1.1" in request
    assert b"Host: example.com" in request


def test_pinned_connection_rejects_peer_before_request():
    from tools.web_intelligence import _PinnedHTTPConnection

    connection = _PinnedHTTPConnection("example.com", 80, "8.8.8.8", timeout=2)
    with patch("tools.web_intelligence.socket.create_connection") as create:
        create.return_value.getpeername.return_value = ("192.168.1.5", 80)
        try:
            connection.request("GET", "/")
        except OSError as exc:
            assert "peer" in str(exc).lower()
        else:
            raise AssertionError("Private connected peer was accepted")
    create.return_value.sendall.assert_not_called()


def test_fetch_rejects_unsafe_redirect():
    tool = WebIntelligence()
    response = FakeHTTPResponse(302, {"Location": "http://127.0.0.1/admin"})
    safety = [
        {"safe": True, "addresses": ["8.8.8.8"]},
        {"safe": True, "addresses": ["8.8.8.8"]},
        {"safe": False, "reason": "Private IP blocked"},
    ]
    with patch.object(tool, "inspect_url_safety", side_effect=safety), \
         patch.object(tool, "_pinned_request", return_value=(MagicMock(), response)) as request:
        result = tool.fetch_webpage("https://example.com")
    assert not result["success"]
    assert "Redirect blocked" in result["error"]
    request.assert_called_once()


def test_fetch_enforces_redirect_limit():
    tool = WebIntelligence()
    response = FakeHTTPResponse(302, {"Location": "https://example.com/next"})
    with patch.object(tool, "inspect_url_safety", return_value={
        "safe": True, "addresses": ["8.8.8.8"]
    }), patch.object(tool, "_pinned_request", return_value=(MagicMock(), response)) as request:
        result = tool.fetch_webpage("https://example.com")
    assert not result["success"]
    assert "Maximum redirect count exceeded" in result["error"]
    assert request.call_count == tool.MAX_REDIRECTS + 1
