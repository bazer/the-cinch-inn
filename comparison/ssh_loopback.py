"""Exercise both clients on loopback in a disposable, offline SSH container."""

import json
import os
from pathlib import Path
import pwd
from socketserver import BaseRequestHandler, TCPServer
import subprocess
import sys
import tempfile
import threading

from compare import CINCH, REFERENCE, environment, require, seed


class Request(BaseRequestHandler):
    def handle(self):
        self.server.requests += 1
        subprocess.run([self.server.daemon, "-i", "-e", "-f", self.server.config],
                       stdin=self.request, stdout=self.request, stderr=subprocess.PIPE, timeout=12)


def configure(home, user, root, port):
    ssh = home / ".ssh"
    ssh.mkdir(mode=0o700, exist_ok=True)
    for filename in ("authorized_keys", "config", "known_hosts"):
        require(not (ssh / filename).exists(), "expected a clean home for loopback tests")
    for name in ("server", "client"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", home / name], check=True)
    (ssh / "authorized_keys").write_text("restrict " + (home / "client.pub").read_text())
    (ssh / "config").write_text(f"""Host 127.0.0.1
    HostName 127.0.0.1
    Port {port}
    StrictHostKeyChecking yes
    BatchMode yes
    PasswordAuthentication no
    IdentityFile none
""")
    config = home / "sshd_config"
    config.write_text(f"""HostKey {home}/server
PasswordAuthentication no
PermitRootLogin no
AllowUsers {user}
PubkeyAuthentication yes
KbdInteractiveAuthentication no
DisableForwarding yes
UsePAM no
PrintMotd no
ForceCommand /usr/bin/git-upload-pack {root}/server.git
""")
    subprocess.run(["ssh-add", "-q", home / "client"], check=True)
    return config


def check(cli, pool, address, server, home):
    root = pool.parent

    def call(*args, code=0, agent=True, protocols="file:ssh"):
        env = environment(root) | {"GIT_ALLOW_PROTOCOL": protocols}
        if cli == CINCH:
            env["GIT_SSH_COMMAND"] = "/bin/false"
        if agent:
            env["SSH_AUTH_SOCK"] = os.environ["SSH_AUTH_SOCK"]
        result = subprocess.run([cli, "--pool", pool, *args, "--json"], env=env, cwd=root,
                                capture_output=True, text=True, timeout=15)
        require(result.returncode == code, f"{cli.name} {args[0]} expected {code}, got {result.returncode}")
        require(not (result.stdout if code else result.stderr), "wrong output stream")
        for value in ("127.0.0.1", "SECRET", str(home / "client")):
            require(value not in result.stdout + result.stderr, "unexpected SSH information in output")
        return json.loads(result.stdout or result.stderr)

    create = ["pool", "create", address, "--repo", "app", "--sync", "both"]
    before = server.requests
    require(call(*create, code=4, protocols="file")["error"]["code"] == "clone_failed",
            "caller restriction ignored")
    if address.startswith("ssh://"):
        private = address.replace("://", "://user:SECRET@")
        require(call("pool", "create", private, "--repo", "app", code=2)["error"]["code"] == "usage",
                "private source accepted")
    if cli == CINCH and address.startswith("ssh://"):
        encoded = address.replace("://", "://cinchtest%40")
        require(call("pool", "create", encoded, "--repo", "app", code=4)["error"]["code"] == "clone_failed",
                "encoded username accepted")
    if cli == CINCH and not address.startswith("ssh://"):
        for bad in (address.replace(":", "::"), address + ":", address + "\u202e",
                    address.replace("@", "@@"), address.replace("@", "@-")):
            require(call("pool", "create", bad, "--repo", "app", code=4)["error"]["code"] == "clone_failed",
                    "ambiguous source allowed")
    require(server.requests == before, "unexpected access for a refused address")
    hosts = home / ".ssh/known_hosts"
    hosts.unlink(missing_ok=True)
    config = home / ".ssh/config"
    strict = config.read_text()
    if cli == CINCH:
        config.write_text(strict.replace("StrictHostKeyChecking yes", "StrictHostKeyChecking accept-new"))
    try:
        require(call(*create, code=4)["error"]["code"] == "clone_failed", "unknown host allowed")
        require(not hosts.exists(), "automatically trusted an unknown host")
    finally:
        config.write_text(strict)
    require(not (pool / "repo-0").exists(), "room published with unknown host")
    port = server.server_address[1]
    hosts.write_text(f"[127.0.0.1]:{port} " + (home / "client.pub").read_text())
    require(call(*create, code=4)["error"]["code"] == "clone_failed", "changed host allowed")
    require(not (pool / "repo-0").exists(), "room published with changed host key")
    hosts.write_text(f"[127.0.0.1]:{port} " + (home / "server.pub").read_text())
    require(call(*create, code=4, agent=False)["error"]["code"] == "clone_failed", "missing agent allowed")
    require(not (pool / "repo-0").exists(), "room published without authentication")
    call(*create)
    call("pool", "expand", "to", "2")
    before = server.requests
    call("status")
    call("doctor", "--sandbox", "--session", "a")
    require(server.requests == before, "unexpected connection on a local query")
    call("doctor", "--sandbox", "--session", "a", "--probe-remote")
    require(server.requests > before, "missing explicit probe")
    if cli == CINCH:
        subprocess.run(["git", "-C", pool / "repo-0", "config", "core.sshCommand", "/bin/false"],
                       env=environment(root), check=True)
    blocked = call("book", "Task", "--session", "a", agent=False, code=4)["error"]["details"]
    require(blocked["reason"] == "fetch_failed", "wrong reason for blocked fetch")
    result = call("retry", "--session", "a")
    require(result["reservation_id"] == blocked["reservation"]["reservation_id"], "reservation changed")
    require(result["state"] == "claimed", "claim failed after restoring SSH")
    blocked = call("leave", "--session", "a", agent=False, code=4)["error"]
    require(blocked["code"] == "release_blocked", "return failed to retain the lease")
    require(call("retry", "--session", "a")["status"] == "free", "return failed after restoring SSH")


def main():
    cli = {CINCH.name: CINCH, REFERENCE.name: REFERENCE}[os.environ["TEST_SSH_CLIENT"]]
    account = pwd.getpwuid(os.getuid())
    home = Path(account.pw_dir)
    require(account.pw_name == "cinchtest" and home == Path("/tmp/cinch-ssh-home.test")
            and home == Path(sys.argv[1]) and home == Path.cwd(), "expected disposable SSH test container")
    with tempfile.TemporaryDirectory(dir="/tmp") as directory, TCPServer(("127.0.0.1", 0), Request) as server:
        root = Path(directory)
        seed(root)
        port = server.server_address[1]
        server.config = configure(home, account.pw_name, root, port)
        server.requests = 0
        server.daemon = Path(sys.argv[2])
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            addresses = [f"ssh://127.0.0.1:{port}{root}/server.git",
                         f"{account.pw_name}@127.0.0.1:{root}/server.git"]
            for i, address in enumerate(addresses):
                check(cli, root / f"pool-{cli.name}-{i}", address, server, home)
                print(f"PASS {cli.name} {'ssh' if i == 0 else 'scp'}", flush=True)
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
