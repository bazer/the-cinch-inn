"""Exercise an actual Git transport on private loopback servers."""

from functools import partial
from http.client import parse_headers
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from socketserver import BaseRequestHandler, TCPServer
import ssl
import subprocess
import tempfile
import threading
import unittest

from compare import CINCH, REFERENCE, environment, invoke, seed


class GitFiles(SimpleHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            # Git drops the socket when it rejects the test certificate.
            if not isinstance(self.connection, ssl.SSLSocket):
                raise

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        if "X-Checkout" in self.headers:
            self.server.checkout_header = True
        if self.server.challenge:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="SECRET"')
            self.end_headers()
        elif self.server.redirect and not self.path.startswith("/redirected/"):
            self.send_response(302)
            self.send_header("Location", "/redirected" + self.path)
            self.end_headers()
        elif self.server.offline:
            self.send_error(503, "SECRET")
        else:
            super().do_GET()


class SmartGit(GitFiles):
    """Serve the read-only discovery and upload-pack endpoints of one bare repository."""

    def handle_git(self):
        path, _, query = self.path.partition("?")
        if (self.command, path) not in {("GET", "/server.git/info/refs"), ("POST", "/server.git/git-upload-pack")}:
            self.send_error(404)
            return
        self.server.requests.append(path)
        root = self.server.root
        size = int(self.headers.get("Content-Length", 0))
        env = environment(root) | {
            "GIT_PROJECT_ROOT": str(root), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path,
            "REQUEST_METHOD": self.command, "QUERY_STRING": query, "CONTENT_LENGTH": str(size),
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        response = subprocess.run(["git", "http-backend"], input=self.rfile.read(size), env=env,
                                  cwd=root, capture_output=True, timeout=15, check=True)
        data = BytesIO(response.stdout)
        headers = parse_headers(data)
        self.send_response(int(headers.get("Status", "200").split()[0]))
        for key, value in headers.items():
            if key.lower() != "status":
                self.send_header(key, value)
        body = data.read()
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = handle_git
    do_POST = handle_git


class GitService(BaseRequestHandler):
    def handle(self):
        self.server.requests.append(self.client_address)
        if self.server.offline:
            return
        root = self.server.root
        subprocess.run(["git", "daemon", "--inetd", "--export-all", "--strict-paths",
                        "--base-path=" + str(root), str(root / "server.git")],
                       stdin=self.request, stdout=self.request, stderr=subprocess.PIPE,
                       cwd=root, env=environment(root), timeout=15)


class TransportCase(unittest.TestCase):
    client = CINCH
    protocol = "http"
    handler = GitFiles

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="cinch-http-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        seed(self.root)
        self.pool = self.root / "pool"
        self.room = self.pool / "repo-0"
        self.bare = self.root / "server.git"
        self.git(self.bare, "update-server-info")
        address = ("127.0.0.1", 0)
        if self.protocol == "git":
            self.server = TCPServer(address, GitService)
        else:
            self.server = ThreadingHTTPServer(address, partial(self.handler, directory=self.bare))
        self.server.root = self.root
        self.addCleanup(self.server.server_close)
        self.server.requests = []
        self.server.checkout_header = False
        self.server.offline = False
        self.server.redirect = False
        self.server.challenge = False
        self.cert = self.root / "cert.pem"
        if self.protocol == "https":
            key = self.root / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                            "-keyout", key, "-out", self.cert], env=environment(self.root), cwd=self.root,
                           capture_output=True, check=True, timeout=15)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self.cert, key)
            self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        path = "server.git" if self.protocol == "git" else ""
        self.url = f"{self.protocol}://127.0.0.1:{self.server.server_address[1]}/{path}"

    def git(self, repo, *args):
        result = invoke(self.root, "git", "-C", repo, *args)
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()

    def command(self, *args, status=0, protocols=None, trust=True):
        words = [self.client, "--pool", self.pool, *args, "--json"]
        if args[0] not in ("pool", "status"):
            words.extend(["--session", "worker"])
        env = environment(self.root) | {"GIT_ALLOW_PROTOCOL": protocols or "file:" + self.protocol}
        if self.protocol == "https" and trust:
            env["GIT_SSL_CAINFO"] = str(self.cert)
        p = subprocess.run(words, cwd=self.root, env=env, capture_output=True, timeout=20, text=True)
        self.assertEqual(p.returncode, status, args[0])
        diagnostic = status and args[0] != "doctor"
        self.assertEqual(p.stdout if diagnostic else p.stderr, "")
        for value in ["SECRET", "127.0.0.1", self.url]:
            self.assertNotIn(value, p.stdout + p.stderr)
        return json.loads(p.stdout or p.stderr)


class TransportTest(TransportCase):
    def test_book_expand_fetch_and_recover(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.command("pool", "expand", "to", "2")
        self.assertEqual(self.git(self.room, "remote", "get-url", "origin"), self.url)
        self.assertTrue(self.server.requests)
        self.server.requests.clear()
        self.command("status")
        self.command("doctor", "--sandbox")
        self.assertFalse(self.server.requests)
        self.command("doctor", "--sandbox", "--probe-remote")
        self.assertTrue(self.server.requests)
        self.server.offline = True
        blocked = self.command("book", "Task", status=4)["error"]["details"]
        self.assertEqual(blocked["reason"], "fetch_failed")
        self.server.offline = False
        seed_repo = self.root / "seed"
        self.git(seed_repo, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "-qm", "Second", "--allow-empty")
        self.git(seed_repo, "push", "-q", self.bare, "main")
        self.git(self.bare, "update-server-info")
        result = self.command("retry")
        self.assertEqual(result["reservation_id"], blocked["reservation"]["reservation_id"])
        self.assertEqual(self.git(self.room, "rev-parse", "HEAD"), self.git(seed_repo, "rev-parse", "HEAD"))
        self.server.requests.clear()
        self.command("room")
        self.command("leave")
        self.assertFalse(self.server.requests)

    def test_policy_change_only_connects_at_booking(self):
        self.command("pool", "create", self.url, "--repo", "app", "--sync", "none")
        self.server.requests.clear()
        self.command("pool", "set-sync", "on-book", "--dry-run")
        self.command("pool", "set-sync", "on-book")
        self.assertFalse(self.server.requests)
        self.command("book", "Task")
        self.assertTrue(self.server.requests)
        self.server.requests.clear()
        self.command("leave")
        self.assertFalse(self.server.requests)

    def test_return_fetch_follows_policy_and_keeps_a_blocked_lease(self):
        self.command("pool", "create", self.url, "--repo", "app", "--sync", "both")
        self.command("book", "Task")
        self.server.requests.clear()
        self.server.offline = True
        blocked = self.command("leave", status=4)["error"]
        self.assertEqual(blocked["code"], "release_blocked")
        self.assertEqual(blocked["details"]["reason"], "fetch_failed")
        self.assertTrue(self.server.requests)
        self.server.requests.clear()
        self.server.offline = False
        self.assertEqual(self.command("retry")["status"], "free")
        self.assertTrue(self.server.requests)

    def test_local_policy_and_mismatched_address_do_not_contact_server(self):
        self.command("pool", "create", self.url, "--repo", "app", "--sync", "none")
        self.server.requests.clear()
        self.command("book", "Task")
        self.command("room")
        changed = self.url + "different.git"
        self.git(self.room, "remote", "set-url", "origin", changed)
        self.assertEqual(self.command("room", status=4)["error"]["code"], "remote_changed")
        result = self.command("pool", "expand", "to", "2", "--source", changed, status=2)
        self.assertEqual(result["error"]["code"], "remote_mismatch")
        self.assertFalse((self.pool / "repo-1").exists())
        self.git(self.room, "remote", "set-url", "origin", self.url)
        self.assertEqual(self.command("leave")["status"], "free")
        self.assertFalse(self.server.requests)

    def test_url_refusals_do_not_contact_the_server(self):
        for address in [self.url.replace("://", "://user:SECRET@"), self.url + "?token=SECRET",
                        self.url + "#SECRET"]:
            problem = self.command("pool", "create", address, "--repo", "app", status=2)["error"]
            self.assertEqual(problem["code"], "usage")
        blocked = self.command("pool", "create", self.url, "--repo", "app", protocols="file",
                               status=4)["error"]
        self.assertEqual(blocked["code"], "clone_failed")
        self.assertFalse(self.server.requests)


class PreviewTransportTest(TransportCase):
    def test_invalid_escapes_and_controls_are_refused_before_transport(self):
        for suffix in ["%zz", "%00", "%0A", "%C2%85", "%E2%80%AE", "\u202e"]:
            with self.subTest(suffix=ascii(suffix)):
                result = self.command("pool", "create", self.url + "SECRET" + suffix,
                                      "--repo", "app", status=4)
                self.assertEqual(result["error"]["code"], "clone_failed")
                self.assertFalse(self.server.requests)
                self.assertFalse(self.pool.exists())

    def test_redirect_is_not_a_registered_source(self):
        self.server.redirect = True
        self.command("pool", "create", self.url, "--repo", "app", status=4)
        self.assertTrue(self.server.requests)
        self.assertFalse(any(path.startswith("/redirected/") for path in self.server.requests))
        self.assertFalse(self.pool.exists())

    def test_checkout_cannot_enable_redirects_for_the_source(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.git(self.room, "config", f"http.{self.url}.followRedirects", "true")
        self.server.requests.clear()
        self.server.redirect = True
        self.command("book", "Task", status=4)
        self.assertTrue(self.server.requests)
        self.assertFalse(any(path.startswith("/redirected/") for path in self.server.requests))

    def test_probe_uses_the_effective_address_once(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.git(self.room, "remote", "set-url", "origin", "alias:app")
        self.git(self.room, "config", f"url.{self.url}.insteadOf", "alias:app")
        self.git(self.room, "config", f"url.{self.url}elsewhere/.insteadOf", self.url)
        self.assertEqual(self.git(self.room, "remote", "get-url", "origin"), self.url)
        self.server.requests.clear()
        self.command("doctor", "--sandbox", "--probe-remote")
        self.assertTrue(self.server.requests)
        self.assertFalse(any(path.startswith("/elsewhere/") for path in self.server.requests))

    def test_checkout_headers_are_not_forwarded(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.git(self.room, "config", f"http.{self.url}.extraHeader", "X-Checkout: SECRET")
        self.server.requests.clear()
        self.command("doctor", "--sandbox", "--probe-remote")
        self.command("book", "Task")
        self.assertTrue(self.server.requests)
        self.assertFalse(self.server.checkout_header)

    def test_private_replacement_never_starts_a_transport(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.git(self.room, "remote", "set-url", "origin", self.url.replace("://", "://user:SECRET@"))
        self.server.requests.clear()
        self.command("doctor", "--sandbox", "--probe-remote", status=4)
        self.command("pool", "expand", "to", "2", status=2)
        self.command("book", "Task", status=4)
        self.assertFalse(self.server.requests)
        self.git(self.room, "remote", "set-url", "origin", self.url)
        self.assertEqual(self.command("retry")["state"], "claimed")
        self.assertTrue(self.server.requests)

    def test_no_interactive_credentials_from_a_checkout(self):
        self.command("pool", "create", self.url, "--repo", "app")
        called = self.root / "called"
        self.git(self.room, "config", "credential.helper", f"!touch {called} #")
        self.git(self.room, "config", f"credential.{self.url}.helper", f"!touch {called} #")
        self.server.challenge = True
        self.command("doctor", "--sandbox", "--probe-remote", status=4)
        self.assertFalse(called.exists())
        self.command("book", "Task", status=4)
        self.assertFalse(called.exists())
        self.server.challenge = False
        self.command("retry")


class ReferenceTransportTest(TransportTest):
    client = REFERENCE


class NativeTransportTest(TransportTest):
    protocol = "git"


class ReferenceNativeTransportTest(NativeTransportTest):
    client = REFERENCE


class TlsTransportTest(TransportTest):
    protocol = "https"

    def test_require_a_trusted_certificate(self):
        result = self.command("pool", "create", self.url, "--repo", "app", trust=False, status=4)
        self.assertEqual(result["error"]["code"], "clone_failed")
        self.assertFalse(self.server.requests)


class SmartHttpsTest(TransportCase):
    protocol = "https"
    handler = SmartGit

    def test_smart_clone_expand_and_book(self):
        self.url += "server.git"
        self.command("pool", "create", self.url)
        self.assertEqual(self.command("pool")["repositories"][0]["name"], "server")
        self.assertIn("/server.git/git-upload-pack", self.server.requests)
        self.server.requests.clear()
        self.command("pool", "expand", "to", "2", "--source", self.url)
        self.assertIn("/server.git/git-upload-pack", self.server.requests)
        self.server.requests.clear()
        self.command("book", "Task")
        self.assertIn("/server.git/info/refs", self.server.requests)
        self.assertEqual(self.command("leave")["status"], "free")


class ReferenceSmartHttpsTest(SmartHttpsTest):
    client = REFERENCE


class PreviewTlsTest(TransportCase):
    protocol = "https"

    def test_checkout_cannot_disable_certificate_verification(self):
        self.command("pool", "create", self.url, "--repo", "app")
        self.git(self.room, "config", f"http.{self.url}.sslVerify", "false")
        self.server.requests.clear()
        self.command("book", "Task", status=4, trust=False)
        self.assertFalse(self.server.requests)
        self.command("retry")
        self.assertTrue(self.server.requests)


class ReferenceTlsTransportTest(TlsTransportTest):
    client = REFERENCE


if __name__ == "__main__":
    unittest.main()
