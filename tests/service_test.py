#!/usr/bin/env python3
"""Installed service, upgrade and ownership regressions in disposable homes."""
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# All spark paths are captured at import. Keep them inside this fixture.
HOME = tempfile.TemporaryDirectory(prefix="spark-platform-")
ROOT = os.path.realpath(HOME.name)
os.environ.update(HOME=ROOT, XDG_CONFIG_HOME=ROOT + "/config",
                  XDG_STATE_HOME=ROOT + "/state", XDG_DATA_HOME=ROOT + "/data")
sys.path.insert(0, os.path.join(REPO, "lib"))


class ServiceSafety(unittest.TestCase):
    def setUp(self):
        import pathlib
        self.home = h = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        self.units = h / ".config/systemd/user"
        for d in (self.units, h / ".config/spark", h / ".local/bin", h / "bin"):
            d.mkdir(parents=True)
        self.env = dict(HOME=str(h), PATH=str(h / "bin") + ":" + os.environ["PATH"],
                        XDG_CONFIG_HOME=str(h / ".config"), XDG_STATE_HOME=str(h / ".local/state"),
                        XDG_DATA_HOME=str(h / ".local/share"), SPARK_NO_APPLY="1", SPARK_NO_REFRESH="1",
                        SPARK_OS="Linux", SPARK_ETC_RUNIT=str(h / "no-runit"), TERM="dumb")
        self.stub("systemctl", 'echo "$*" >> "$HOME/log"; case "$*" in *is-enabled*) echo enabled;; esac')
        self.stub("sudo", "exit 1")
        # Exercise the real index build on a disposable inventory. Never
        # invoke the runner's programs to learn their help during setup.
        inventory = h / "inventory"
        inventory.mkdir()
        fixture = inventory / "sample"
        fixture.write_text("#!/bin/sh\necho sample\n")
        fixture.chmod(0o700)
        for key in ("PATH", "MANPATH", "APPS", "SERVICES"):
            self.env["SPARK_KNOWLEDGE_" + key] = str(inventory)

    def stub(self, name, body):
        f = self.home / "bin" / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o700)

    def call(self, *args, **env):
        p = subprocess.run(args, cwd=REPO, text=True, capture_output=True, input="",
                           env=dict(self.env, **env), timeout=45)
        self.assertNotIn("Traceback", p.stderr)
        return p

    def test_foreign_units(self):
        for name in ("spark-serve.service", "spark-forge.service", "spark-check.service", "spark-check.timer"):
            (self.units / name).write_text("mine")
        for args in (("client", "http://127.0.0.1:39112"), ("update", "--converge"),
                     ("uninstall", "--yes", "--keep-packages")):
            self.call(sys.executable, "bin/spark", *args, SPARK_NO_APPLY="" if args[0] == "uninstall" else "1")
            self.assertEqual([p.read_text() for p in self.units.iterdir()], ["mine"] * 4)
            if (self.home / "log").exists():
                self.assertNotRegex((self.home / "log").read_text(), r"disable|restart|reset-failed| stop ")

    def test_client_never_restarts(self):
        self.call(sys.executable, "bin/spark", "update", "--converge",
                  SITE_AI_MODEL="none", SITE_PEER_AI_URL="http://127.0.0.1:39112")
        if (self.home / "log").exists():
            self.assertNotIn("restart", (self.home / "log").read_text())

    def test_backup_and_drift(self):
        from spark import lifecycle
        dest = self.home / ".local/bin/explain"
        dest.write_text("my tool")
        with patch.object(lifecycle, "BIN_DIR", str(dest.parent)), patch.object(
                lifecycle, "STATE_DIR", str(self.home)):
            lifecycle.tool("explain", "install")
            self.assertTrue(dest.is_symlink())
            lifecycle.tool("explain", "remove")
            self.assertEqual(dest.read_text(), "my tool")
            lifecycle.tool("explain", "install")
            backup = dest.with_name("explain.before-spark")
            backup.write_text("changed")
            with self.assertRaises(ValueError):
                lifecycle.tool("explain", "remove")
            self.assertTrue(dest.is_symlink())
            self.assertEqual(backup.read_text(), "changed")

    def test_unrelated_symlink(self):
        path = self.units / "spark-serve.service"
        path.symlink_to(self.home / "elsewhere")
        result = self.call(sys.executable, "bin/spark", "client", "http://127.0.0.1:39112")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(path.is_symlink())


    def test_no_serve_is_saved(self):
        p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve", "--model", "none")
        self.assertEqual(p.returncode, 0, p.stdout)
        f = self.home / ".config/spark/spark.env"
        self.assertTrue(f.is_file())
        self.assertIn("SPARK_SERVICE=none", f.read_text())
        self.assertIn("SPARK_FORGE=off", f.read_text())

    def test_loopback(self):
        from spark import config
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(config.load().serve_host, "127.0.0.1")


    def activation(self, state="down", host=""):
        return self.call(sys.executable, "-c", """
import os, sys
sys.path.insert(0, "lib")
from spark import engine, lifecycle
engine.unit_state = lambda *_: (os.environ["STATE"], 0)
host = os.environ["LIVE_HOST"]
engine.live_args = lambda *_: ["engine", "--host", host] if host else None
lifecycle.main(["activation", "apply"])
""", STATE=state, LIVE_HOST=host)

    def test_prior_inactive_needs_a_choice(self):
        path = self.home / ".config/spark/spark.env"
        path.write_text("SPARK_SERVICE=auto\nSPARK_SERVE_HOST=\n")
        self.assertEqual(self.activation().stdout.strip(), "held")
        self.assertIn("SPARK_SERVICE=none", path.read_text())
        self.assertIn("SPARK_FORGE=off", path.read_text())
        self.assertEqual(self.activation().stdout.strip(), "configured")
        self.assertIn("SPARK_SERVICE=none", path.read_text())

    def test_live_address_needs_authority(self):
        path = self.home / ".config/spark/spark.env"
        path.write_text("SPARK_SERVICE=auto\n")
        p = self.activation("run", "192.0.2.3")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("SPARK_SERVE_HOST", p.stderr)
        self.assertEqual(path.read_text(), "SPARK_SERVICE=auto\n")
        path.write_text("SPARK_SERVE_HOST=192.0.2.3\n")
        self.assertEqual(self.activation("run", "192.0.2.3").stdout.strip(), "configured")
        self.assertEqual(path.read_text(), "SPARK_SERVE_HOST=192.0.2.3\n")

    def test_server_launch_requires_model_and_permission(self):
        for key in (dict(SITE_AI_MODEL="none"), dict(SPARK_SERVICE="none")):
            p = self.call(sys.executable, "bin/spark", "serve", "--foreground", **key)
            self.assertEqual(p.returncode, 78)
            self.assertIn("automatic serving is off", p.stderr + p.stdout)

    def test_awaken_only_after_recovery(self):
        from spark import look, setup, update
        offered = self.home / "offered"
        with patch.dict(os.environ, {"SPARK_NO_APPLY": "1"}), patch.object(update, "_notice") as notice, \
                patch.object(update, "_restart_units", side_effect=[1, 0]), \
                patch.object(sys.stdout, "isatty", return_value=True), patch.object(look, "awake", return_value=False), \
                patch.object(setup, "OFFERED", str(offered)):
            self.assertEqual(update._finish(False), 1)
            notice.assert_called_once()
            self.assertFalse(offered.exists())
            self.assertEqual(update._finish(False), 0)
            self.assertTrue(offered.exists())

    def test_failed_restart_is_not_success(self):
        from spark import engine, update
        cfg = SimpleNamespace(client=False, base_url="", service="auto", model_choice="auto", forge="off",
                              port=41723, local_token_file=str(self.home / "key"))
        with patch.object(engine, "service_state", return_value="loaded"), \
                patch.object(engine, "kickstart", return_value=True) as start, \
                patch.object(engine, "init_shape", return_value="systemd"), \
                patch.object(engine, "unit_state", return_value=("down", 0)), \
                patch.dict(os.environ, {"SPARK_NO_APPLY": ""}):
            self.assertEqual(update._restart_units(cfg), 1)
            self.assertEqual(update._restart_units(cfg, restart=False), 1)
            start.assert_called_once()
            start.return_value = False
            self.assertEqual(update._restart_units(cfg), 1)


    def test_retry_binding_independent_of_page(self):
        from spark import config, engine, update, wire
        cfg = config.load()
        old = "192.0.2.7"
        for page in ("absent", "disabled", "loaded"):
            with patch.object(engine, "service_state", side_effect=lambda c, u: "loaded" if u == "serve" else page), \
                    patch.object(engine, "unit_state", return_value=("run", 22)), \
                    patch.object(engine, "live_args", return_value=["llama-server", "--host", old]), \
                    patch.object(wire, "serve_url", return_value="http://%s:%d" % (old, cfg.port)), \
                    patch.object(engine, "kickstart", return_value=False) as start, \
                    patch.object(update, "_ready", return_value=True), \
                    patch.dict(os.environ, {"SPARK_NO_APPLY": ""}):
                self.assertEqual(update._restart_units(cfg, restart=False), 1)
                start.assert_called_once_with(cfg, "serve", restart=True, only_running=True)

    def test_stale_page_uses_the_same_manager_state_as_restart(self):
        from spark import check, engine, lifecycle, update
        for policy in ("linked", "linked-runtime", "enabled-runtime", "disabled"):
            states = {"spark-forge.service": (policy, "active")}
            with self.subTest(policy=policy), patch.dict(os.environ, {"SPARK_NO_APPLY": ""}), \
                    patch.object(update, "_converge", return_value=0), patch.object(update, "_page_is_stale", return_value=True), \
                    patch.object(update, "_notice"), patch.object(update, "_door"), patch.object(update, "_voice_pins"), \
                    patch.object(check, "refresh"), patch.object(lifecycle, "check_units", return_value=states), \
                    patch.object(engine, "init_shape", return_value="systemd"), \
                    patch.object(engine, "unit_name", side_effect=lambda u: "spark-" + u + ".service"), \
                    patch.object(engine, "unit_state", side_effect=lambda c, u: ("run", 12) if u == "forge" else ("down", 0)), \
                    patch.object(engine, "service_state", return_value="absent"), patch.object(engine, "own_pids", return_value=[]), \
                    patch.object(engine, "kickstart", return_value=True) as start, patch.object(update, "_ready", return_value=True), \
                    patch.object(update, "say") as output:
                self.assertEqual(update._finish(False), 0)
                self.assertEqual(start.call_count, 1)
                self.assertEqual(start.call_args.args[1], "forge")
                output.assert_called_once_with("* the page restarted")

    def test_page_restart_preserves_startup_policy(self):
        from spark import check, engine, lifecycle
        ctx = SimpleNamespace(cfg=None)
        with patch.object(check, "init_shape", return_value="systemd"), \
                patch.object(engine, "forge_service_state", return_value="absent"), \
                patch.object(lifecycle, "owned", return_value=True) as owned, \
                patch.object(lifecycle, "conflict", return_value=False) as conflict, \
                patch.object(engine, "unit_state", return_value=("run", 12)) as state, \
                patch.object(engine, "restart_line", return_value="restart once") as remedy:
            self.assertEqual(check._page_restart(ctx), "restart once")
            manual = "restart the page with its original command"
            state.return_value = ("down", 0)
            self.assertEqual(check._page_restart(ctx), manual)
            state.return_value = ("run", 12)
            conflict.return_value = True
            self.assertEqual(check._page_restart(ctx), manual)
            conflict.return_value = False
            owned.return_value = False
            self.assertEqual(check._page_restart(ctx), manual)
            remedy.assert_called_once_with("forge")

    def test_preview_address_and_defer(self):
        (self.home / ".local/bin/spark").symlink_to(REPO + "/bin/spark")
        p = self.call(sys.executable, "-c", """
import os, sys
sys.path.insert(0, "lib")
from spark import engine, update
engine.unit_state = lambda *_: ("run", 22)
engine.live_args = lambda *_: ["engine", "--host", "192.0.2.7"]
sys.exit(update.cmd_update(["--converge"]))
""", SPARK_NO_APPLY="", SITE_AI_MODEL="none")
        self.assertEqual(p.returncode, 1)
        self.assertIn("setup pending", p.stdout)
        self.assertIn("SPARK_SERVE_HOST", p.stdout)
        self.assertFalse((self.home / ".config/spark/spark.env").exists())

    def test_choice_does_not_replace_concurrent_edit(self):
        import fcntl
        path = self.home / ".config/spark/spark.env"
        original = "SPARK_SERVE_HOST=\n"
        for moved in (False, True):
            for change, code, diagnostic in (("# changed", 1, "settings changed"),
                                              ("invalid", 2, "not KEY=value"),
                                              ("", 1, "another writer is saving it")):
                with self.subTest(change=change, moved=moved), open(str(path) + ".lock", "a") as lock:
                    path.write_text(original)
                    if not change:
                        fcntl.flock(lock, fcntl.LOCK_EX)
                    p = self.call(sys.executable, "-c", """
import os, sys
from unittest.mock import patch
sys.path.insert(0, "lib")
from spark import engine, update, SPARK_ENV
engine.unit_state = lambda *_: ("run", 22)
engine.live_args = lambda *_: ["engine", "--host", "192.0.2.7"]
def answer(prompt):
    if os.environ["CHANGE"]:
        with open(SPARK_ENV, "w") as f:
            f.write(os.environ["CHANGE"])
    return "local"
with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True):
    with patch("builtins.input", side_effect=answer), patch.object(update, "_git", return_value=(0, "")):
        sys.exit(update.cmd_update(["--converge"] if os.environ["MOVED"] else []))
""", SPARK_NO_APPLY="", CHANGE=change, MOVED="1" if moved else "")
                    self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                    self.assertEqual(path.read_text(), change or original)
                    self.assertIn(diagnostic, p.stdout + p.stderr)
                    self.assertEqual(p.stdout.count("setup pending"), int(moved))
                    self.assertEqual("services may still be running" in p.stdout, moved)

    def test_guided_choice(self):
        for answer, live, saved in (("local", True, "127.0.0.1"), ("keep", True, "192.0.2.7"),
                                    ("keep", False, ""), ("", True, ""), ("yes", True, "")):
            with self.subTest(answer=answer, live=live):
                path = self.home / ".config/spark/spark.env"
                path.write_text("# preserve\nSPARK_FORGE=off\nSPARK_SERVE_HOST=\n")
                p = self.call(sys.executable, "-c", """
import os, sys
from unittest.mock import patch
sys.path.insert(0, "lib")
from spark import engine, update
engine.unit_state = lambda *_: ("run", 22)
engine.live_args = lambda *_: ["engine", "--host", "192.0.2.7"]
engine.bound_host = lambda *_: os.environ["VERIFIED"]
with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True):
    with patch("builtins.input", side_effect=AssertionError("dry run prompted")):
        try:
            update._preflight(True)
        except ValueError:
            pass
        else:
            sys.exit(2)
    with patch("builtins.input", side_effect=lambda prompt: print(prompt) or os.environ["ANSWER"]):
        try:
            update._preflight(False)
        except ValueError:
            sys.exit(1)
""", SPARK_NO_APPLY="", ANSWER=answer, VERIFIED="192.0.2.7" if live else "")
                self.assertEqual(p.returncode, int(not saved), p.stderr)
                self.assertEqual("keep 192.0.2.7" in p.stdout, live)
                self.assertEqual(path.read_text(), "# preserve\nSPARK_FORGE=off\nSPARK_SERVE_HOST=" + saved + "\n")

    def test_real_listener_and_foreign_pid(self):
        import socket
        from spark import engine
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            host, port = server.getsockname()
            if not engine.listening(os.getpid(), host, port):
                info = engine.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-Fpn"])
                self.fail("listener pid %d port %d, IS_MAC=%s, lsof %r" % (os.getpid(), port, engine.IS_MAC, info))
            self.assertFalse(engine.listening(os.getppid(), host, port))
            self.assertFalse(engine.listening(os.getpid(), "192.0.2.7", port))
        self.assertFalse(engine.listening(os.getpid(), host, port))

    def test_listener_fields(self):
        from spark import engine
        for output, ok in (("p23\nf7\nn127.0.0.1:8080", True),
                           ("p24\nf7\nn127.0.0.1:8080", False),
                           ("p23\nf7\nn127.0.0.1:8080\np24\nf8\nn192.0.2.7:8080", False)):
            with patch.object(engine, "IS_MAC", True), patch.object(engine, "run", return_value=(0, output)):
                self.assertEqual(engine.listening(23, "127.0.0.1", 8080), ok)

    def test_readiness_needs_exact_address_and_owner(self):
        from spark import config, engine, site, update, wire
        cfg = config.load()
        with patch.object(engine, "unit_state", return_value=("run", 123)), \
                patch.object(engine, "bound_host", return_value="127.0.0.1") as actual, \
                patch.object(wire, "serve_url", return_value=cfg.loopback_url()) as published, \
                patch.object(wire, "health", return_value="ok"), \
                patch.object(wire, "_read_file", return_value="fixture"), \
                patch.object(site, "_key_status", return_value=401) as status:
            with self.assertRaisesRegex(ValueError, "rejected the local API key"):
                update._ready(cfg, "serve")
            status.return_value = 200
            with self.assertRaisesRegex(ValueError, "without an API key"):
                update._ready(cfg, "serve")
            status.side_effect = lambda host, port, key: 401 if key is None else 200
            self.assertTrue(update._ready(cfg, "serve"))
            status.reset_mock()
            for url, host in ((cfg.loopback_url(), "192.0.2.7"), ("http://192.0.2.7:8080", "127.0.0.1")):
                published.return_value, actual.return_value = url, host
                with patch("time.monotonic", side_effect=[0, 1, 181]), patch("time.sleep"):
                    self.assertFalse(update._ready(cfg, "serve"))
            status.assert_not_called()

    def test_readiness_rejects_anonymous_models(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from spark import config, engine, update, wire
        requests = []

        class Listener(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                key = self.headers.get("Authorization")
                requests.append((self.path, key))
                denied = self.server.secure and (not key or self.server.secure == "deny")
                self.send_response(401 if self.path == "/v1/models" and denied else 200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

        with HTTPServer(("127.0.0.1", 0), Listener) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                cfg = config.load()
                with patch.dict(os.environ, {"SPARK_PORT": str(server.server_port), "no_proxy": "127.0.0.1"}), \
                        patch.object(engine, "unit_state", return_value=("run", 123)), \
                        patch.object(engine, "bound_host", return_value="127.0.0.1"), \
                        patch.object(wire, "serve_url", return_value=cfg.loopback_url()), \
                        patch.object(wire, "_read_file", return_value="fixture"):
                    for secure in (False, True):
                        requests.clear()
                        server.secure = secure
                        if secure:
                            self.assertTrue(update._ready(cfg, "serve"))
                        else:
                            with self.assertRaisesRegex(ValueError, "without an API key"):
                                update._ready(cfg, "serve")
                        self.assertEqual([k for path, k in requests if path == "/v1/models"],
                                         [None, "Bearer fixture"] if secure else [None])
                    for mode, reason in ((False, "without an API key"), ("deny", "rejected the local API key")):
                        server.secure = mode
                        requests.clear()
                        with self.subTest(mode=mode), patch.dict(os.environ, {"SPARK_NO_APPLY": "", "SPARK_FORGE": "off"}), \
                                patch.object(engine, "service_state", return_value="loaded"), \
                                patch.object(engine, "init_shape", return_value="systemd"), patch.object(update, "say") as output:
                            self.assertEqual(update._restart_units(cfg, restart=False), 1)
                            self.assertEqual(output.call_count, 1)
                            message = output.call_args.args[0]
                            self.assertIn(reason, message)
                            self.assertNotIn("spark check serve", message)
                            self.assertNotIn("fixture", message)
                            self.assertEqual(requests[0], ("/health", None))
                            self.assertEqual([k for path, k in requests if path == "/v1/models"],
                                             [None, "Bearer fixture"] if mode else [None])
            finally:
                server.shutdown()
                thread.join()

    def test_restart_lost_manager_and_recovery(self):
        from spark import config, engine, lifecycle, update, wire
        cfg = config.load()
        with patch.dict(os.environ, {"SPARK_NO_APPLY": ""}), \
                patch.object(engine, "service_state", return_value="absent") as manager, \
                patch.object(engine, "unit_state", return_value=("", 0)), \
                patch.object(lifecycle, "owned", return_value=False), \
                patch.object(engine, "own_pids", return_value=[]), \
                patch.object(wire, "serve_url", return_value=""), \
                patch.object(engine, "kickstart") as start:
            self.assertEqual(update._restart_units(cfg, expected={"serve"}), 1)
            start.assert_not_called()
            manager.side_effect = lambda c, u: "loaded" if u == "serve" else "disabled"
            with patch.object(update, "_ready", side_effect=[False, True]):
                self.assertEqual(update._restart_units(cfg), 1)
                self.assertEqual(update._restart_units(cfg), 0)
            self.assertEqual(start.call_count, 2)

    def test_absent_sudo(self):
        from spark import setup
        with patch("subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaises(setup.Abort):
                setup._sudo(["would  packages     install: libgomp1 (sudo)"], True)

    @unittest.skipIf(sys.platform == "darwin", "apt fixture on Linux")
    def test_translated_apt(self):
        (self.home / "os").write_text("ID=debian\n")
        self.stub("dpkg-query", 'case "$*" in *libgomp1*) exit 1;; esac; echo "install ok installed"')
        self.stub("apt-cache", 'if [ "$LC_ALL" = C ]; then echo "  Candidate: 1"; else echo "  Candidato: 1"; fi')
        p = self.call("sh", "bootstrap.sh", "--dry-run", SPARK_OS_RELEASE=str(self.home / "os"),
                      SITE_AI_MODEL="none", SPARK_SYSFS_DRM=str(self.home / "none"))
        self.assertIn("install: libgomp1", p.stdout)
        self.assertNotIn("6 packages installed", p.stdout)


        self.stub("apt-cache", 'echo "  Candidate: (none)"')
        p = self.call("sh", "bootstrap.sh", SPARK_OS_RELEASE=str(self.home / "os"),
                      SITE_AI_MODEL="none", SPARK_SYSFS_DRM=str(self.home / "none"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no apt candidate: libgomp1", p.stdout)
        self.assertNotIn("6 packages installed", p.stdout)


    @unittest.skipIf(sys.platform == "darwin", "systemd apply on Linux")
    def installed_model(self):
        import hashlib
        h = self.home
        (h / "os").write_text("ID=debian\n")
        self.stub("dpkg-query", 'echo "install ok installed"')
        self.stub("llama-server", "exit 77")
        self.env.update(SPARK_NO_APPLY="", SPARK_OS_RELEASE=str(h / "os"), SPARK_ENGINE_DIR=str(h / "bin"),
                        SPARK_MODELS_DIR=str(h / "models"), SITE_EMBER_MODEL="none", SHELL="/bin/bash",
                        SPARK_MEM_TOTAL_GB="2", SPARK_SYSFS_DRM=str(h / "none"))
        (h / "models").mkdir()
        (h / "models/fixture.gguf").write_bytes(b"model")
        (h / ".config/spark/models.env").write_text(
            'MODEL_FIXTURE="fixture.gguf https://example.invalid/m 5 %s 1"\nMODEL_FIXTURE_LICENSE="MIT"\n'
            % hashlib.sha256(b"model").hexdigest())

    def test_on_demand_failure_is_visible(self):
        from spark import check, config, lifecycle
        cfg = config.load()
        for server, page in (("failed", "activating"), ("deactivating", "failed")):
            with patch.object(check, "IS_MAC", False), patch.object(check, "init_shape", return_value="systemd"), \
                    patch.object(check, "_systemd_user", side_effect=[("enabled", "active"),
                                 ("linked", server), ("linked-runtime", page)]), \
                    patch.object(lifecycle, "owned", return_value=True), \
                    patch.object(lifecycle, "conflict", return_value=False):
                row = check.row_services(SimpleNamespace(cfg=cfg))
                self.assertEqual(row.status, check.WARN)
                self.assertIn("serve " + server, row.value)
                self.assertIn("forge " + page, row.value)

    def test_update_preserves_startup(self):
        from spark.lifecycle import POLICY
        self.installed_model()
        h = self.home
        self.stub("uname", 'echo Linux')
        (h / ".config/spark/site.env").write_text("SITE_AI_MODEL=fixture\n")
        (h / ".config/spark/spark.env").write_text("SPARK_SERVICE=auto\nSPARK_FORGE=on\n")
        state = h / ".local/state/spark"
        state.mkdir(parents=True, exist_ok=True)
        (state / "service-policy").write_bytes(POLICY)
        self.stub("systemctl", """
echo "$*" >> "$HOME/log"
case "$3" in
    spark-serve.service) en=$SERVER; ac=$SSTATE ;;
    spark-forge.service) en=$PAGE; ac=$PSTATE ;;
    *) en=enabled; ac=active ;;
esac
case "$2" in
    is-enabled) echo "$en"; case "$en" in enabled*) exit 0;; *) exit 1;; esac ;;
    is-active) echo "$ac"; [ "$ac" = active ] || exit 3 ;;
    show) echo ActiveState=inactive ;;
    enable|start|restart|try-restart|disable) exit 1 ;;
esac
""")
        for server, sa, page, pa, code in (
                ("linked", "failed", "disabled", "inactive", 1),
                ("linked-runtime", "inactive", "disabled", "activating", 1),
                ("enabled-runtime", "inactive", "enabled", "inactive", 0),
                ("disabled", "inactive", "enabled-runtime", "inactive", 0)):
            with self.subTest(server=server, page=page):
                (h / "log").write_text("")
                p = self.call(sys.executable, "bin/spark", "update", "--converge",
                              SERVER=server, PAGE=page, SSTATE=sa, PSTATE=pa)
                self.assertNotRegex((h / "log").read_text(), r" (enable|start|restart|try-restart|disable) ")
                self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                if code:
                    self.assertIn("setup pending", p.stdout)
                    if sa == "failed":
                        self.assertIn("systemctl --user start spark-serve.service", p.stdout)

        # Even without a migration receipt, an existing boot schedule
        # must not be silently removed or converted to permanent startup.
        (state / "service-policy").unlink()
        p = self.call(sys.executable, "bin/spark", "update", "--converge",
                      SERVER="enabled-runtime", PAGE="linked", SSTATE="inactive", PSTATE="inactive")
        self.assertEqual(p.returncode, 1)
        self.assertFalse((state / "service-policy").exists())
        self.assertIn("SPARK_SERVICE=auto", (h / ".config/spark/spark.env").read_text())

    def test_installed_no_serve_and_timer_recovery(self):
        h = self.home
        self.installed_model()
        self.stub("systemctl", """
echo "$*" >> "$HOME/log"
case "$2" in
    is-enabled|is-active)
        op=$2
        test "$3" != --quiet || shift
        case "$3" in
            spark-check.timer)
                if [ "$op" = is-active ] && [ ! -f "$HOME/running" ]; then echo inactive; exit 3; fi
                if [ "$op" = is-active ]; then echo active; else echo enabled; fi ;;
            *) if [ "$op" = is-active ]; then echo inactive; exit 3; fi
               echo disabled; exit 1 ;;
        esac ;;
    start) test "$3" = spark-check.timer && touch "$HOME/running" ;;
esac
""")
        p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve", "--model", "fixture")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((h / "running").exists())
        self.assertTrue((h / ".local/bin/spark").is_symlink())
        p = self.call(str(h / ".local/bin/spark"), "update", "--converge")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        (h / ".config/spark/site.env").write_text("SITE_AI_MODEL=none\n")
        p = self.call("sh", "bootstrap.sh", SPARK_SERVICE="auto", SPARK_FORGE="on")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotRegex((h / "log").read_text(), r" (enable|start|restart) .*spark-(serve|forge)")
        self.assertIn("start spark-check.timer", (h / "log").read_text())
        (h / "running").unlink()
        self.stub("systemctl", 'case "$2" in is-enabled) echo enabled;; is-active) echo inactive; exit 3;; esac')
        p = self.call("sh", "bootstrap.sh")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("spark-check.timer failed", p.stderr)

    def test_linked_server_without_user_bus(self):
        from spark import lifecycle
        self.stub("systemctl", "exit 1")

        def apply(booted):
            return self.call(sys.executable, "-c", """
import os, sys
sys.path.insert(0, "lib")
from spark import lifecycle
isdir = os.path.isdir
os.path.isdir = lambda path: os.environ["BOOTED"] == "yes" if path == "/run/systemd/system" else isdir(path)
lifecycle.main(["activation", "apply", os.path.join(os.environ["HOME"], "manager")])
""", BOOTED=booted, SPARK_SERVICE="none", SPARK_FORGE="off")

        self.assertEqual(apply("no").returncode, 0)
        self.assertEqual(apply("yes").returncode, 0)
        for name in lifecycle.UNITS[:2]:
            link = self.units / name
            link.symlink_to(lifecycle.unit_source(name))
            with self.subTest(name=name):
                self.assertEqual(apply("no").returncode, 0)
                p = apply("yes")
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn("user manager unavailable", p.stderr)
                self.assertTrue(link.is_symlink())
            link.unlink()

    def test_install_loses_user_manager_after_preflight(self):
        from spark import lifecycle
        # Both shell entry points use uname, Python uses SPARK_OS.
        self.stub("uname", 'case "$1" in -s) echo Linux;; -m) echo x86_64;; *) echo fixture;; esac')
        for name in lifecycle.UNITS[:2]:
            (self.units / name).symlink_to(lifecycle.unit_source(name))
        self.stub("systemctl", """
if [ "$2" = show-environment ] && [ -L "$HOME/.local/bin/spark" ]; then
    touch "$HOME/late"
    exit 1
fi
case "$2" in is-enabled) echo enabled;; is-active) echo active;; esac
""")
        self.stub("dpkg-query", 'echo "install ok installed"')
        (self.home / "os").write_text("ID=debian\n")
        p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve", "--model", "none",
                      SPARK_OS_RELEASE=str(self.home / "os"), SPARK_NO_APPLY="", SHELL="/bin/bash", SITE_EMBER_MODEL="none")
        self.assertTrue((self.home / "late").exists(), p.stdout + p.stderr)
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("user manager", p.stdout + p.stderr)
        settings = (self.home / ".config/spark/spark.env").read_text()
        self.assertIn("SPARK_SERVICE=none", settings)
        self.assertIn("SPARK_FORGE=off", settings)

    def test_managed_link_foreign_manager_and_bus_loss(self):
        from spark import lifecycle
        name = "spark-serve.service"
        (self.units / name).symlink_to(lifecycle.unit_source(name))
        self.stub("systemctl", 'echo "$*" >> "$HOME/log"; echo FragmentPath=/elsewhere')
        p = self.activation()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unrecognized", p.stderr)
        wants = self.units / "default.target.wants"
        wants.mkdir()
        (wants / name).symlink_to(self.units / name)
        self.stub("systemctl", "exit 1")
        p = self.activation()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("user manager", p.stderr)
        self.assertTrue((self.units / name).is_symlink())


    def test_legacy_migration_ignores_temporary_overrides(self):
        path = self.home / ".config/spark/spark.env"
        for overrides in ({"SPARK_SERVICE": "none"}, {"SPARK_FORGE": "off"},
                          {"SPARK_SERVICE": "none", "SPARK_FORGE": "off"}):
            with self.subTest(overrides=overrides):
                path.write_text("SPARK_SERVICE=auto\nSPARK_FORGE=auto\nSPARK_SERVE_HOST=192.0.2.7\n")
                marker = self.home / ".local/state/spark/service-policy"
                marker.unlink(missing_ok=True)
                with patch.dict(self.env, overrides):
                    self.assertEqual(self.activation().returncode, 0)
                self.assertEqual(self.activation().returncode, 0)
                self.assertIn("SPARK_SERVICE=none", path.read_text())
                self.assertIn("SPARK_FORGE=off", path.read_text())
                self.assertIn("SPARK_SERVE_HOST=192.0.2.7", path.read_text())

    def test_admin_links_preserved(self):
        from spark import lifecycle
        name = "spark-serve.service"
        path = self.units / name
        path.symlink_to(lifecycle.unit_source(name))
        for rel in ("admin.service", "other.target.wants/" + name, name + ".d/override.conf"):
            with self.subTest(rel=rel):
                admin = self.units / rel
                admin.parent.mkdir(exist_ok=True)
                admin.symlink_to(path)
                self.assertNotEqual(self.activation().returncode, 0)
                self.assertTrue(admin.is_symlink())
                admin.unlink()

    def test_runtime_unit_must_resolve_to_installed_source(self):
        from spark import lifecycle
        name = "spark-serve.service"
        path = self.units / name
        path.symlink_to(lifecycle.unit_source(name))
        runtime = self.home / "runtime"
        unit = runtime / "systemd/user" / name
        unit.parent.mkdir(parents=True)
        self.env["XDG_RUNTIME_DIR"] = str(runtime)
        unit.symlink_to(self.home / "other.service")
        self.assertNotEqual(self.activation().returncode, 0)
        unit.unlink()
        unit.symlink_to(lifecycle.unit_source(name))
        self.stub("systemctl", 'case "$2" in is-enabled) echo enabled-runtime;; is-active) echo inactive; exit 3;; esac')
        p = self.activation()
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_runtime_and_global_enablement(self):
        from spark import lifecycle, engine
        name = "spark-serve.service"
        path = self.units / name
        path.symlink_to(lifecycle.unit_source(name))
        with patch.object(lifecycle, "USER", self.units), patch.object(engine, "sysctl") as ctl:
            def result(args, timeout=5):
                if args[0] == "is-enabled":
                    return (0, "enabled-runtime", "") if not stopped else (0, "enabled", "")
                if args[0] == "is-active":
                    return (3, "inactive", "") if stopped else (0, "active", "")
                if args[0] == "disable":
                    stopped.append(args)
                return 0, "", ""

            stopped = []
            ctl.side_effect = result
            with self.assertRaises(ValueError):
                lifecycle.detach(name)
            self.assertEqual(stopped, [["disable", "--runtime", "--now", name]])
            self.assertTrue(path.is_symlink())

    def test_unknown_unit_state_does_not_unlink(self):
        from spark import lifecycle
        path = self.units / "spark-serve.service"
        path.symlink_to(lifecycle.unit_source(path.name))
        for error in ("is-enabled", "is-active"):
            self.stub("systemctl", 'case "$2" in ' + error + ') exit 1;; is-enabled) echo enabled;; is-active) echo active;; esac')
            for args in (("client", "http://127.0.0.1:31982"), ("uninstall", "--yes", "--keep-packages")):
                with self.subTest(error=error, args=args):
                    p = self.call(sys.executable, "bin/spark", *args,
                                  SPARK_NO_APPLY="" if args[0] == "uninstall" else "1")
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn("cannot confirm", p.stderr + p.stdout)
                    self.assertTrue(path.is_symlink())
                    self.assertFalse((self.home / ".config/spark/site.env").exists())

    def test_managed_page_obeys_saved_off(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        (self.home / ".config/spark/spark.env").write_text(
            "SPARK_SERVICE=none\nSPARK_FORGE=off\nSPARK_FORGE_PORT=%d\n" % port)
        self.env["SPARK_BASE_URL"] = "http://127.0.0.1:31982"
        with subprocess.Popen([sys.executable, "bin/spark", "forge", "--foreground"], cwd=REPO,
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            try:
                self.assertEqual(p.wait(timeout=8), 78)
            finally:
                if p.poll() is None:
                    p.terminate()
                p.communicate(timeout=5)
        self.assertFalse((self.home / ".local/state/spark/forge-url").exists())

    @unittest.skipIf(sys.platform == "darwin", "Linux service templates")
    def test_runit_preserves_drift_and_extra_files(self):
        runit = self.home / "runit"
        runit.mkdir()
        self.env.update(SPARK_ETC_RUNIT=str(runit), SPARK_ETC_SV=str(self.home / "nosv"),
                        SPARK_VAR_SERVICE=str(self.home / "noservice"), SPARK_NO_APPLY="")
        self.stub("sv", "exit 1")
        self.assertEqual(self.call("sh", "install.sh").returncode, 0)
        self.assertEqual(self.call("sh", "install.sh").returncode, 0)
        script = self.home / ".config/spark/sv/spark-serve/run"
        original = script.read_bytes()
        changed = original + b"# local change\n"
        script.write_bytes(changed)
        with self.subTest("reinstall"):
            self.assertNotEqual(self.call("sh", "install.sh").returncode, 0)
            self.assertEqual(script.read_bytes(), changed)
        script.write_bytes(changed)
        with self.subTest("uninstall"):
            p = self.call(sys.executable, "bin/spark", "uninstall", "--yes", "--keep-packages")
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(script.read_bytes(), changed)

    @unittest.skipIf(sys.platform == "darwin", "Linux service templates")
    def test_runit_local_files_survive_removal(self):
        runit = self.home / "runit"
        runit.mkdir()
        self.env.update(SPARK_ETC_RUNIT=str(runit), SPARK_ETC_SV=str(self.home / "nosv"),
                        SPARK_VAR_SERVICE=str(self.home / "noservice"), SPARK_NO_APPLY="")
        self.stub("sv", "exit 1")
        self.assertEqual(self.call("sh", "install.sh").returncode, 0)
        root = self.home / ".config/spark/sv/spark-serve"
        supervise = root / "supervise"
        supervise.mkdir()
        p = self.call(sys.executable, "bin/spark", "uninstall", "--yes", "--keep-packages")
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertTrue((root / "run").exists())
        supervise.rmdir()
        (root / "local.conf").write_text("mine")
        (root / "log/local.conf").write_text("log")
        p = self.call(sys.executable, "bin/spark", "uninstall", "--yes", "--keep-packages")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual((root / "local.conf").read_text(), "mine")
        self.assertEqual((root / "log/local.conf").read_text(), "log")
        self.assertFalse((root / "run").exists())
        self.assertEqual(self.call("sh", "install.sh").returncode, 0)
        self.assertEqual((root / "local.conf").read_text(), "mine")
        self.assertEqual((root / "log/local.conf").read_text(), "log")

    @unittest.skipIf(sys.platform == "darwin", "Linux service templates")
    def test_runit_root_drift(self):
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
        runit = self.home / "runit"
        runit.mkdir()
        root = self.home / "etc/sv" / ("runsvdir-" + user)
        root.mkdir(parents=True)
        run = root / "run"
        run.write_text("#!/bin/sh\n# rendered by spark bootstrap.sh\n# local\n")
        self.env.update(SPARK_ETC_RUNIT=str(runit), SPARK_ETC_SV=str(root.parent),
                        SPARK_VAR_SERVICE=str(self.home / "noservice"), USER=user, SPARK_NO_APPLY="")
        self.assertNotEqual(self.call("sh", "install.sh").returncode, 0)
        self.assertNotEqual(self.call(sys.executable, "bin/spark", "uninstall", "--yes",
                                      "--keep-packages").returncode, 0)
        self.assertTrue(run.read_text().endswith("# local\n"))

    def test_manager_terminal_state_after_timer_unlink(self):
        from spark import lifecycle, engine
        name = "spark-check.timer"
        with patch.object(lifecycle, "USER", self.units), patch.object(engine, "sysctl") as ctl:
            # Debian 13 reports failed/4 while the stopped timer fragment
            # is absent. A bus error or an active unit is never equivalent.
            for rc, word in ((4, "inactive"), (4, "failed"), (1, ""), (1, "failed"), (0, "active")):
                with self.subTest(rc=rc, word=word):
                    ctl.side_effect = [(4, "not-found", ""), (rc, word, "")]
                    if rc == 4:
                        lifecycle.verify_stopped(name)
                    else:
                        with self.assertRaises(ValueError):
                            lifecycle.verify_stopped(name)

    def test_disable_alias_basename_collision(self):
        from spark import lifecycle
        name = "spark-serve.service"
        other = self.home / name
        other.write_text("unrelated")
        (self.units / name).symlink_to(lifecycle.unit_source(name))
        runtime = self.home / "runtime"
        self.env["XDG_RUNTIME_DIR"] = str(runtime)
        self.stub("systemctl", 'case "$2" in is-enabled) echo enabled;; is-active) echo active;; esac')
        for root in (self.units, runtime / "systemd/user"):
            with self.subTest(root=root):
                root.mkdir(parents=True, exist_ok=True)
                alias = root / "accounting.service"
                alias.symlink_to(other)
                self.assertNotEqual(self.activation().returncode, 0)
                self.assertTrue(alias.is_symlink())
                alias.unlink()

    def test_runtime_enablement_missing_bus(self):
        from spark import lifecycle
        runtime = self.home / "runtime"
        self.env["XDG_RUNTIME_DIR"] = str(runtime)
        wants = runtime / "systemd/user/default.target.wants"
        wants.mkdir(parents=True)
        self.stub("systemctl", "exit 1")
        for name in lifecycle.UNITS[:2]:
            for root in (self.units, wants, wants.parent):
                (root / name).symlink_to(lifecycle.unit_source(name))
        p = self.activation()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("manager", p.stderr)

    def displace(self):
        from spark import lifecycle
        dest = self.home / ".local/bin/spark"
        dest.write_text("original")
        state = self.home / ".local/state/spark"
        state.mkdir(parents=True)
        with patch.object(lifecycle, "BIN_DIR", str(dest.parent)), patch.object(lifecycle, "STATE_DIR", str(state)):
            lifecycle.tool("spark", "install")
        self.env["SPARK_NO_APPLY"] = ""
        return str(dest), "uninstall", "--yes", "--keep-packages"

    def test_explicit_runit_tree_on_darwin_runner(self):
        root = self.home / "runit"
        root.mkdir()
        self.stub("uname", "echo Darwin")
        self.stub("launchctl", 'echo "$*" >>"$HOME/launch-log"; exit 0')
        p = self.call("sh", "install.sh", SPARK_ETC_RUNIT=str(root), HOMEBREW_PREFIX="/usr/local")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.home / "launch-log").exists())
        for unit in ("spark-check", "spark-serve", "spark-forge"):
            d = self.home / ".config/spark/sv" / unit
            self.assertTrue((d / "run").is_file() and (d / "down").is_file())

    def test_cached_fragment_requires_independent_link(self):
        from spark import engine, lifecycle
        name = "spark-check.timer"
        service = "spark-check.service"
        wants = self.units / "timers.target.wants"
        wants.mkdir()
        timer = wants / name

        def result(args, timeout=5):
            if args[0] == "show":
                return 0, "FragmentPath=" + str(self.units / args[-1]), ""
            if args[0] == "is-enabled":
                return 4, "not-found", ""
            if args[0] == "is-active":
                return (0, "active", "") if args[1] == name or running else (3, "inactive", "")
            return 0, "", ""

        running = False
        with patch.object(lifecycle, "USER", self.units), patch.object(engine, "sysctl", result):
            self.assertTrue(lifecycle.conflict(name))
            timer.symlink_to(lifecycle.unit_source(name))
            self.assertFalse(lifecycle.conflict(name))
            self.assertFalse(lifecycle.conflict(service))
            running = True
            self.assertTrue(lifecycle.conflict(service))
            timer.unlink()
            timer.symlink_to(self.home / name)
            self.assertTrue(lifecycle.conflict(name))

    def test_timer_without_primary(self):
        from spark import lifecycle
        uninstall = self.displace()
        wants = self.units / "timers.target.wants"
        wants.mkdir()
        timer = wants / "spark-check.timer"
        timer.symlink_to(lifecycle.unit_source(timer.name))
        self.stub("systemctl", 'test "$BUS" != missing || exit 1; case "$2" in is-enabled) echo enabled;; is-active) echo active;; esac')
        for bus in ("missing", "unresponsive"):
            p = self.call(*uninstall, BUS=bus)
            self.assertNotEqual(p.returncode, 0, p.stdout)
            self.assertTrue(timer.is_symlink() and os.path.islink(uninstall[0]))

    def test_launch_agent_stop_requires_ownership_and_unload(self):
        from spark import engine, lifecycle
        agent = self.home / "Library/LaunchAgents/spark.serve.plist"
        agent.parent.mkdir(parents=True)
        template = lifecycle.Path(REPO, "templates/.config/spark/launchd", agent.name)
        actual = template.read_text().replace("@HOME@", str(self.home)).replace("@BREW_PREFIX@", "/usr/local")
        calls = []

        def launch(cmd, **kwargs):
            if cmd[1] == "print":
                if mode == "recovered" and "bootout" in calls:
                    return 113, ""
                return 0, "path = " + str(agent)
            calls.append(cmd[1])
            return int(cmd[1] == mode), ""

        with patch.object(lifecycle, "HOME", str(self.home)), patch.object(lifecycle, "DAEMONS", self.home), \
                patch.object(lifecycle, "run", launch), patch.dict(os.environ, HOMEBREW_PREFIX="/usr/local"), \
                patch.object(engine, "IS_MAC", True), patch.object(engine, "run", launch):
            for mode in ("drift", "disable", "bootout", "stuck"):
                with self.subTest(mode=mode):
                    calls.clear()
                    agent.write_text(actual + ("<!-- local -->" if mode == "drift" else ""))
                    with self.assertRaises(ValueError):
                        engine.service_stop(True)
                    self.assertTrue(agent.exists())
                    if mode == "drift":
                        self.assertFalse(calls)
            mode = "recovered"
            calls.clear()
            engine.service_stop(True)
            self.assertEqual(calls, ["disable", "bootout"])
            self.assertTrue(agent.exists())

    def test_launch_daemon_removal(self):
        import plistlib
        import pwd
        from spark import lifecycle
        name = "spark.check"
        daemon = self.home / (name + ".plist")
        template = lifecycle.Path(REPO, "templates/.config/spark/launchd", daemon.name)
        info = plistlib.loads(template.read_bytes().replace(b"@HOME@", os.fsencode(self.home)).replace(
            b"@BREW_PREFIX@", b"/usr/local"))
        info["UserName"] = pwd.getpwuid(os.getuid()).pw_name
        loaded = True
        calls = []

        def launch(cmd, **kwargs):
            nonlocal loaded
            calls.append(cmd)
            if cmd[1] == "print":
                if loaded and cmd[2] == "system/" + name:
                    return 0, "path = " + str(daemon)
                return 113, ""
            if "bootout" in cmd:
                if mode == "failed":
                    return 1, ""
                loaded = mode != "ok"
            elif "rm" in cmd:
                daemon.unlink()
            return 0, ""

        with patch.object(lifecycle, "HOME", str(self.home)), patch.object(lifecycle, "DAEMONS", self.home), \
                patch.object(lifecycle, "run", launch), patch.dict(os.environ, HOMEBREW_PREFIX="/usr/local"):
            daemon.write_bytes(plistlib.dumps(dict(info, StartInterval=60)))
            with self.assertRaises(ValueError):
                lifecycle.detach_jobs(name)
            self.assertFalse(calls)
            daemon.write_bytes(plistlib.dumps(info))
            for mode in ("failed", "stuck"):
                with self.assertRaises(ValueError):
                    lifecycle.detach_jobs(name)
                self.assertTrue(loaded and daemon.is_file())
            mode = "ok"
            self.assertTrue(lifecycle.detach_jobs(name))
            self.assertFalse(loaded or daemon.exists())

    def launch_setup(self, system=False):
        import http.client
        import plistlib
        import pwd
        import shutil
        from pathlib import Path
        h = self.home
        self.env.pop("SPARK_ETC_RUNIT")
        self.env.update(SPARK_OS="Darwin", HOMEBREW_PREFIX="/usr/local", SHELL="/bin/bash", SPARK_NO_APPLY="")
        self.stub("uname", 'case "$1" in -s) echo Darwin;; -m) echo arm64;; *) echo fixture;; esac')
        repo = h / ".spark"
        shutil.copytree(REPO, repo, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        # Redirect only the absolute system directory in this disposable
        # copy. No production override for a privileged installation path.
        for file in (repo / "bootstrap.sh", repo / "lib/spark/lifecycle.py"):
            file.write_text(file.read_text().replace("/Library/LaunchDaemons", str(h / "daemons")))
        self.stub("sudo", """
case "$1 $2" in
    "launchctl bootout") exec "$@" ;;
    "rm -f") test "$3" = "$HOME/daemons/spark.serve.plist" && exec "$@" ;;
esac
exit 1
""")
        cmd = h / ".local/bin/spark"
        cmd.symlink_to(repo / "bin/spark")
        agents = h / "Library/LaunchAgents"
        agents.mkdir(parents=True)
        (h / "daemons").mkdir()

        def render(label, directory):
            src = repo / "templates/.config/spark/launchd" / (label + ".plist")
            data = src.read_text().replace("@HOME@", str(h)).replace("@BREW_PREFIX@", "/usr/local").encode()
            if directory != agents:
                info = plistlib.loads(data)
                info["UserName"] = pwd.getpwuid(os.getuid()).pw_name
                data = plistlib.dumps(info)
            path = directory / src.name
            path.write_bytes(data)
            return path

        if not system:
            render("spark.check", agents)
        path = render("spark.serve", h / "daemons" if system else agents)
        domain = "system" if system else "gui/%d" % os.getuid()
        self.stub("launchctl", """
echo "$*" >> "$HOME/calls"
if [ "$LOSS" = sustained ] && [ -f "$HOME/lost" ]; then exit 1; fi
case "$1 $2" in
    "print gui/"*/spark.check)
        test -f "$HOME/Library/LaunchAgents/spark.check.plist" || exit 113
        echo "path = $HOME/Library/LaunchAgents/spark.check.plist" ;;
    "print $DOMAIN/spark.serve")
        test ! -f "$HOME/stopped" || exit 113
        echo "path = $PLIST" ;;
    "print gui/"*/*) exit 113 ;;
    "print gui/"*)
        case "$LOSS" in absent|denied) exit 125;; esac
        if [ "$LOSS" != healthy ] && [ -f "$HOME/planned" ] && [ ! -f "$HOME/lost" ]; then
            touch "$HOME/lost"; exit 1
        fi
        touch "$HOME/planned" ;;
    "bootout $DOMAIN/spark.serve")
        test "$LOSS" != denied || exit 1
        kill "$ENGINE_PID" && touch "$HOME/stopped" ;;
    *) exit 113 ;;
esac
""")
        listener = """
from http.server import BaseHTTPRequestHandler, HTTPServer
class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.headers.get("Authorization") == "Bearer fixture" else 401)
        self.end_headers()
    def log_message(self, *args):
        pass
server = HTTPServer(("127.0.0.1", 0), Stub)
print(server.server_port, flush=True)
server.serve_forever()
"""
        with subprocess.Popen([sys.executable, "-c", listener], stdout=subprocess.PIPE, text=True) as engine:
            try:
                port = int(engine.stdout.readline())
                self.env.update(ENGINE_PID=str(engine.pid), DOMAIN=domain, PLIST=str(path), SPARK_PORT=str(port))
                setup = (str(cmd), "setup", "--yes", "--no-serve", "--no-demo", "--model", "none")

                def answers():
                    self.assertIsNone(engine.poll())
                    for token, code in (("", 401), ("Bearer fixture", 200)):
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                        conn.request("GET", "/v1/models", headers={"Authorization": token})
                        self.assertEqual(conn.getresponse().status, code)
                        conn.close()

                answers()
                if system:
                    p = self.call(*setup, LOSS="denied")
                    answers()
                    self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                    self.assertIn("services may still be running", p.stdout + p.stderr)
                    self.assertTrue(path.is_file())
                else:
                    for loss in ("once", "sustained"):
                        p = self.call(*setup, LOSS=loss)
                        answers()
                        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                        self.assertIn("user manager unavailable", p.stdout + p.stderr)
                        self.assertIn("services may still be running", p.stdout + p.stderr)
                        self.assertTrue(path.is_file())
                        settings = (h / ".config/spark/spark.env").read_text()
                        self.assertIn("SPARK_SERVICE=none", settings)
                        self.assertIn("SPARK_FORGE=off", settings)
                        for name in ("lost", "planned"):
                            (h / name).unlink()
                p = self.call(*setup, LOSS="absent" if system else "healthy")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("bootout " + domain + "/spark.serve", (h / "calls").read_text())
                self.assertFalse(path.exists())
                engine.wait(timeout=3)
                if system:
                    # A fresh managerless session still has nothing to stop.
                    p = self.call(*setup, LOSS="absent")
                    self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            finally:
                if engine.poll() is None:
                    engine.terminate()

    def test_setup_loses_launchd_gui(self):
        self.launch_setup()

    def test_setup_stops_system_daemon_without_gui(self):
        self.launch_setup(system=True)

    def test_launchd_detach(self):
        from pathlib import Path
        uninstall = self.displace()
        self.env.pop("SPARK_ETC_RUNIT")
        self.env.update(SPARK_OS="Darwin", HOMEBREW_PREFIX="/usr/local", SHELL="/bin/bash")
        self.stub("uname", 'case "$1" in -s) echo Darwin;; -m) echo arm64;; *) echo fixture;; esac')
        plist = self.home / "Library/LaunchAgents/spark.check.plist"
        plist.parent.mkdir(parents=True)
        template = Path(REPO, "templates/.config/spark/launchd", plist.name)
        rendered = template.read_text().replace("@HOME@", str(self.home)).replace("@BREW_PREFIX@", "/usr/local")
        self.stub("launchctl", """
echo "$*" >> "$HOME/log"
case "$1 $2" in
    "print gui/"*/spark.check)
        test "$MODE" != unknown || exit 1
        if test ! -f "$HOME/stopped"; then echo "path = $HOME/Library/LaunchAgents/spark.check.plist"; exit 0; fi ;;
    "bootout gui/"*/spark.check)
        case "$MODE" in fail) exit 1;; stuck) exit 0;; *) touch "$HOME/stopped"; exit 0;; esac ;;
esac
echo 'Could not find service' >&2
exit 113
""")
        for mode in ("drift", "unknown", "fail", "stuck"):
            with self.subTest(mode=mode):
                content = rendered.replace(">300<", ">60<") if mode == "drift" else rendered
                plist.write_text(content)
                for cmd in ((uninstall[0], "client", "http://127.0.0.1:31982"), uninstall):
                    p = self.call(*cmd, MODE=mode)
                    self.assertNotEqual(p.returncode, 0, p.stdout)
                    expected = {"drift": "unrecognized launchd file", "unknown": "cannot confirm launchd state"}
                    self.assertIn(expected.get(mode, "cannot confirm unload"), p.stderr + p.stdout)
                    self.assertTrue(os.path.islink(uninstall[0]))
                    self.assertEqual(plist.read_text(), content)
                    self.assertFalse((self.home / "stopped").exists())
        plist.write_text(rendered)
        p = self.call(*uninstall, MODE="recovered")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((self.home / "stopped").exists())
        self.assertFalse(plist.exists())
        self.assertEqual(Path(uninstall[0]).read_text(), "original")

    def test_client_interruption_keeps_tool_until_timer_removed(self):
        from spark import lifecycle
        h = self.home
        uninstall = self.displace()
        dest = h / ".local/bin/spark"
        state = h / ".local/state/spark"
        timer = self.units / "spark-check.timer"
        check = self.units / "spark-check.service"
        for link in (timer, check):
            link.symlink_to(lifecycle.unit_source(link.name))
        wants = self.units / "timers.target.wants"
        wants.mkdir()
        wanted = wants / timer.name
        wanted.symlink_to(timer)
        self.stub("systemctl", """
echo "$*" >> "$HOME/log"
test "$BUS" != missing || exit 1
case "$2" in
    is-enabled)
        if [ "$3" = spark-check.timer ] && [ ! -f "$HOME/stopped" ]; then echo enabled; else echo linked; exit 1; fi ;;
    is-active)
        if [ "$3" = spark-check.timer ] && [ ! -f "$HOME/stopped" ]; then echo active; else echo inactive; exit 3; fi ;;
    disable)
        cd "$HOME/.config/systemd/user" || exit 1
        unlink spark-check.timer
        test "$BUS" != failure || exit 1
        unlink timers.target.wants/spark-check.timer
        touch "$HOME/stopped" ;;
esac
""")
        client = (str(dest), "client", "http://127.0.0.1:31982")
        self.assertNotEqual(self.call(*client, BUS="missing").returncode, 0)
        site = h / ".config/spark/site.env"
        with self.subTest("preflight"):
            self.assertFalse(site.exists())
        # Recover even if an earlier client command had already saved the peer.
        site.write_text("SITE_AI_MODEL=none\nSITE_PEER_AI_URL=http://127.0.0.1:31982\n")
        for mode in ("missing", "failure", "missing"):
            p = self.call(*uninstall, BUS=mode, SPARK_NO_APPLY="")
            self.assertNotEqual(p.returncode, 0, p.stdout)
            self.assertTrue(timer.is_symlink() and wanted.is_symlink() and dest.is_symlink())
            self.assertFalse((h / "stopped").exists())
            self.assertTrue((state / "spark.backup.json").exists())
        p = self.call(*uninstall, BUS="restored", SPARK_NO_APPLY="")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((h / "stopped").exists())
        self.assertFalse(any(link.is_symlink() for link in (timer, check, wanted)))
        self.assertEqual(dest.read_text(), "original")
        self.assertIn("--user daemon-reload", (h / "log").read_text())

    @unittest.skipIf(sys.platform == "darwin", "apt setup fixture on Linux")
    def test_quiet_setup_package_failure(self):
        h = self.home
        (h / "os").write_text("ID=debian\n")
        self.env.update(SPARK_NO_APPLY="", SPARK_OS_RELEASE=str(h / "os"), SITE_AI_BUILD="cpu",
                        SPARK_SYSFS_DRM=str(h / "none"), SITE_AI_MODEL="none", SHELL="/bin/bash")
        self.stub("dpkg-query", 'case "$*" in *libgomp1*) exit 1;; esac; echo "install ok installed"')
        self.stub("systemctl", "exit 1")
        self.stub("apt-cache", 'echo "  Candidate: $CANDIDATE"')
        self.stub("sudo", 'echo private-fixture >&2; exit 1')
        self.stub("apt-get", 'echo private-fixture >&2; exit 1')
        for candidate, reason in (("(none)", "no apt candidate"), ("1", "apt install failed")):
            with self.subTest(candidate=candidate):
                p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve",
                              "--model", "none", CANDIDATE=candidate)
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn("private-fixture", p.stdout + p.stderr)
                self.assertIn(reason, p.stdout + p.stderr)
                self.assertIn("libgomp1", p.stdout + p.stderr)

    def test_missing_backup_receipt(self):
        backup = self.home / ".local/bin/explain.before-spark"
        backup.write_text("mine")
        (backup.parent / "explain").symlink_to(os.path.join(REPO, "bin", "explain"))
        p = self.call(sys.executable, "bin/spark", "uninstall", "--yes", "--keep-packages", SPARK_NO_APPLY="")
        self.assertIn("explain.before-spark", p.stdout + p.stderr)
        self.assertEqual(backup.read_text(), "mine")
        self.assertNotIn("restored", p.stdout)


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        HOME.cleanup()
