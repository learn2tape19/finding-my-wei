"""
Authenticated requests must never follow a redirect (issue #15).

Real HTTP and HTTPS servers on 127.0.0.1 and synthetic credentials only.
"""

import base64
import json
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from control_plane.adapters import wordpress_v1
from control_plane.adapters.wordpress_v1 import WordPressClient, WordPressHTTPError

USER, PASSWORD = "synthetic-user", "synthetic-app-password"
BASIC = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
FILES = {"file": {"filename": "x.png", "data": b"synthetic", "mime_type": "image/png"}}
CALLS = {
    "get": lambda client: client._make_request("GET", "/users/me"),
    "post_json": lambda client: client._make_request("POST", "/posts", data={"title": "t"}),
    "post_multipart": lambda client: client._make_request("POST", "/media", files=FILES),
}


class Server:
    """Records every request; answers with `status` and an optional Location."""

    def __init__(self, tls=None):
        self.seen, self.status, self.location = [], 200, None
        self.agents = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_any(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                owner.agents.append(self.headers.get("User-Agent"))
                owner.seen.append((self.command, self.headers.get("Authorization")))
                body = json.dumps({"id": 1}).encode()
                self.send_response(owner.status)
                if owner.location:
                    self.send_header("Location", owner.location)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = handle_any

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        scheme = "http"
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*tls)
            self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
            scheme = "https"
        self.url = f"{scheme}://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def servers():
    made = []

    def make(tls=None):
        made.append(Server(tls))
        return made[-1]

    yield make
    for server in made:
        server.close()


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("no_proxy", "*")


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("openssl command not available")
    folder = tmp_path_factory.mktemp("tls")
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
         "-keyout", str(key), "-out", str(cert)],
        check=True, capture_output=True,
    )
    return str(cert), str(key)


@pytest.fixture
def trusted(certificate, monkeypatch):
    """Trust the test certificate. Openers load trust when built, so rebuild them."""
    monkeypatch.setenv("SSL_CERT_FILE", certificate[0])
    monkeypatch.setattr(urllib.request, "_opener", None)
    handler = getattr(wordpress_v1, "_RefuseRedirects", None)
    if handler:
        monkeypatch.setattr(wordpress_v1, "_OPENER", urllib.request.build_opener(handler))
    return certificate


def client_for(server):
    # The constructor requires HTTPS; tests then point the client at a local server.
    client = WordPressClient("https://wordpress.invalid", USER, PASSWORD)
    client.rest_base = server.url
    return client


def assert_refused(call, client, status):
    with pytest.raises(WordPressHTTPError) as caught:
        CALLS[call](client)
    assert caught.value.status == status
    text = str(caught.value)
    assert PASSWORD not in text and BASIC not in text and "leak-marker" not in text


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("destination", ["cross_origin", "same_origin"])
def test_redirect_is_refused(servers, destination, call, status):
    origin, other = servers(), servers()
    target = other if destination == "cross_origin" else origin
    origin.status, origin.location = status, f"{target.url}/moved?t=leak-marker"

    assert_refused(call, client_for(origin), status)

    assert other.seen == []
    assert len(origin.seen) == 1  # the original request only
    assert origin.seen[0][1] == BASIC


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("call", CALLS)
def test_https_to_http_downgrade_is_refused(servers, trusted, call, status):
    secure, plain = servers(tls=trusted), servers()
    secure.status, secure.location = status, f"{plain.url}/?t=leak-marker"

    assert_refused(call, client_for(secure), status)

    assert plain.seen == []
    assert secure.seen[0][1] == BASIC


@pytest.mark.parametrize("call", CALLS)
def test_normal_https_request_still_authenticates(servers, trusted, call):
    secure = servers(tls=trusted)

    status, body = CALLS[call](client_for(secure))

    assert (status, body) == (200, {"id": 1})
    assert secure.seen[0][1] == BASIC


def test_control_stdlib_default_does_forward_the_header(servers):
    """Proves the servers above would detect a leak."""
    origin, other = servers(), servers()
    origin.status, origin.location = 302, other.url
    urllib.request.urlopen(urllib.request.Request(origin.url, headers={"Authorization": BASIC}))
    assert other.seen == [("GET", BASIC)]


@pytest.mark.parametrize("call", CALLS)
def test_untrusted_certificate_is_still_rejected(servers, certificate, call):
    """The private opener must keep certificate verification."""
    secure = servers(tls=certificate)
    with pytest.raises(WordPressHTTPError):
        CALLS[call](client_for(secure))
    assert secure.seen == []


@pytest.mark.parametrize("call", CALLS)
def test_requests_identify_the_institution(servers, call):
    server = servers()

    CALLS[call](client_for(server))

    assert server.agents == [wordpress_v1.USER_AGENT]
    assert wordpress_v1.USER_AGENT.startswith("FindingMyWei-")
    for browser in ("mozilla", "chrome", "safari", "webkit", "gecko"):
        assert browser not in wordpress_v1.USER_AGENT.lower()
