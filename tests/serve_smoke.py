#!/usr/bin/env python3
# spark tests/serve_smoke.py -- `spark serve on|off` (the engine and the
# page together) against a stub llama-server binary, hermetic: no model,
# no network beyond loopback, no real service manager (stub
# launchctl/systemctl say "absent" -- the launchctl stub exits 1 for both
# gui/ and system/, so no daemon either), and never bootstrap
# (SPARK_NO_APPLY: `serve on|off` writes its two keys and nothing else).

from fixtures import init_env

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import unittest
from types import SimpleNamespace
from unittest.mock import patch

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPARK = os.path.join(REPO, "bin", "spark")
sys.path.insert(0, os.path.join(REPO, "lib"))
from spark import engine


class ShutdownTests(unittest.TestCase):
    """Process ownership and shutdown, with no service manager or model."""

    def test_live_args_belong_to_this_engine(self):
        cfg = SimpleNamespace(port=41723, client=False, local_token_file="/fixture/key")
        lines = {
            410: "/other/llama-server --port 41724 --api-key-file /fixture/key --cache-ram 2048",
            411: "/other/llama-server --port 41723 --api-key-file /other/key --cache-ram 2048",
            412: "/fixture/llama-server --port 41723 --api-key-file /fixture/key --cache-ram 0",
        }
        with patch.object(engine, "engine_bin", return_value="/fixture/llama-server"), \
                patch.object(engine, "TOKEN_FILE", "/fixture/key"), \
                patch.object(engine, "pidfile_pid", return_value=0), \
                patch.object(engine, "run", return_value=(0, "\n".join("%d %s" % item for item in lines.items()))), \
                patch.object(engine.subprocess, "run", return_value=SimpleNamespace(stdout="\n".join(lines.values()))), \
                patch.object(engine, "pid_cmdline", side_effect=lambda pid: lines.get(pid, "")):
            self.assertEqual(engine.live_args(cfg), lines[412].split())
            del lines[412]
            self.assertIsNone(engine.live_args(cfg))

    def child(self, code):
        p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)

        def cleanup():
            if p.poll() is None:
                p.kill()
            p.wait(timeout=5)
            p.stdin.close()
            p.stdout.close()

        self.addCleanup(cleanup)
        return p

    def live_child(self):
        p = self.child("import sys; print('ready', flush=True); sys.stdin.read()")
        self.assertEqual(p.stdout.readline().strip(), "ready")
        return p

    def wait_zombie(self, pid):
        # Observe exit without reaping. A fixed sleep can race the
        # child's exit on a busy CI runner, on Linux or macOS.
        end = time.monotonic() + 5
        while time.monotonic() < end:
            out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                 capture_output=True, text=True, timeout=1)
            if out.stdout.strip().startswith("Z"):
                return
            time.sleep(0.01)
        self.fail("fixture did not become a zombie")

    def test_live_and_zero_timeout(self):
        p = self.live_child()
        for timeout in (0, -1, 0.02):
            start = time.monotonic()
            self.assertEqual(engine.wait_gone([p.pid], timeout), [p.pid])
            self.assertLess(time.monotonic() - start, 0.2)
        self.assertIsNone(p.poll())
        self.assertEqual(engine.wait_gone([], 0), [])

    def test_owned_zombie_is_reaped(self):
        p = self.child("pass")
        self.wait_zombie(p.pid)
        os.kill(p.pid, 0)    # succeeds for a zombie; cannot prove liveness
        self.assertEqual(engine.wait_gone([p.pid], 0.02), [])
        with self.assertRaises(ChildProcessError):
            os.waitpid(p.pid, os.WNOHANG)

    def test_exited_and_missing(self):
        p = self.child("pass")
        p.wait(timeout=5)
        self.assertEqual(engine.wait_gone([p.pid], 0.02), [])

    def test_live_child_exits_during_wait(self):
        p = self.live_child()
        p.stdin.close()
        self.assertEqual(engine.wait_gone([p.pid], 1), [])
        with self.assertRaises(ChildProcessError):
            os.waitpid(p.pid, os.WNOHANG)

    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "waitid"),
                         "a held non-child zombie fixture needs Linux waitid")
    def test_nonchild_zombie(self):
        # Its parent owns/reaps it. WNOWAIT guarantees a zombie before
        # publishing the PID, and stdin holds it there.
        parent = self.child(
            "import os, sys\n"
            "pid = os.fork()\n"
            "if pid == 0: os._exit(0)\n"
            "os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)\n"
            "print(pid, flush=True)\n"
            "sys.stdin.readline()\n"
            "os.waitpid(pid, 0)\n"
            "print('reaped', flush=True)\n")
        pid = int(parent.stdout.readline())
        try:
            with patch.object(engine.os, "kill", wraps=os.kill) as kill:
                self.assertEqual(engine.wait_gone([pid], 0.02), [])
                self.assertTrue(all(call.args[1] == 0 for call in kill.call_args_list))
            os.kill(pid, 0)    # wait_gone did not reap another's child
        finally:
            parent.stdin.write("\n")
            parent.stdin.flush()
            self.assertEqual(parent.stdout.readline().strip(), "reaped")
            parent.wait(timeout=5)

    def test_uninspectable_remains_pending(self):
        p = self.live_child()
        for mac in (False, True):
            for denied in (False, True):
                with self.subTest(mac=mac, denied=denied), patch.object(engine, "IS_MAC", mac), \
                        patch("builtins.open", side_effect=PermissionError), \
                        patch.object(engine, "run", return_value=(-1, "")), \
                        patch.object(engine.os, "waitpid", side_effect=ChildProcessError), \
                        patch.object(engine.os, "kill", side_effect=PermissionError if denied else None):
                    self.assertEqual(engine.wait_gone([p.pid], 0.02), [p.pid])
        self.assertIsNone(p.poll())

    def test_unrelated_child_is_not_reaped(self):
        exited = self.child("pass")
        self.wait_zombie(exited.pid)
        live = self.live_child()
        self.assertEqual(engine.wait_gone([live.pid], 0.02), [live.pid])
        self.assertEqual(os.waitpid(exited.pid, os.WNOHANG)[0], exited.pid)

    def test_failed_child_wait_stays_pending(self):
        p = self.live_child()
        with patch.object(engine.os, "waitpid", side_effect=OSError), \
                patch.object(engine.os, "kill", side_effect=AssertionError("unknown child state")):
            self.assertEqual(engine.wait_gone([p.pid], 0.02), [p.pid])
        self.assertIsNone(p.poll())

    def test_pid_identity_still_required(self):
        p = self.live_child()
        with tempfile.TemporaryDirectory(prefix="spark-pid-") as tmp:
            path = os.path.join(tmp, "serve.pid")
            with open(path, "w") as f:
                f.write(str(p.pid))
            with patch.object(engine.os, "kill", wraps=os.kill) as kill:
                self.assertEqual(engine.pid_of(path, engine.SERVER_MARKS), 0)
                with patch.object(engine, "pid_cmdline", return_value=""):
                    self.assertEqual(engine.pid_of(path, engine.SERVER_MARKS), 0)
                self.assertTrue(all(call.args[1] == 0 for call in kill.call_args_list))
        self.assertIsNone(p.poll())

    def test_monotonic_deadline_and_sleep_budget(self):
        p = self.live_child()
        now = [10.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        with patch.object(engine.time, "time", side_effect=AssertionError("wall clock")), \
                patch.object(engine.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(engine.time, "sleep", side_effect=sleep), \
                patch.object(engine, "IS_MAC", False):
            self.assertEqual(engine.wait_gone([p.pid], 0.35), [p.pid])
        self.assertEqual(len(sleeps), 2)
        self.assertAlmostEqual(sum(sleeps), 0.35)
        self.assertLessEqual(max(sleeps), 0.3)

    def test_gone_pid_is_not_checked_again(self):
        # A recycled number must not re-enter the result after absence
        # was observed and become eligible for escalation.
        live = self.live_child()
        exited = self.child("pass")
        exited.wait(timeout=5)
        real_kill = os.kill
        seen = []

        def kill(pid, sig):
            if pid == exited.pid:
                seen.append(pid)
                if len(seen) == 1:
                    raise ProcessLookupError
                return None
            return real_kill(pid, sig)

        with patch.object(engine.os, "kill", side_effect=kill):
            self.assertEqual(engine.wait_gone([exited.pid, live.pid], 0.02), [live.pid])
        self.assertEqual(seen, [exited.pid])

    def test_macos_without_proc(self):
        p = self.live_child()
        for stat, pending in (("Z", False), ("Z+", False), ("S", True), ("", True)):
            with self.subTest(stat=stat), patch.object(engine, "IS_MAC", True), \
                    patch.object(engine.os, "waitpid", side_effect=ChildProcessError), \
                    patch("builtins.open", side_effect=AssertionError("no proc on macOS")), \
                    patch.object(engine, "run", return_value=(0, stat)) as run:
                self.assertEqual(engine.wait_gone([p.pid], 0.02), [p.pid] if pending else [])
                self.assertTrue(run.called)
                for call in run.call_args_list:
                    self.assertEqual(call.args[0], ["ps", "-o", "stat=", "-p", str(p.pid)])
                    self.assertGreater(call.kwargs["timeout"], 0)
                    self.assertLessEqual(call.kwargs["timeout"], 0.02)

    def test_macos_probes_share_one_deadline(self):
        pids = [self.live_child().pid, self.live_child().pid]
        now = [10.0]

        def run(cmd, timeout):
            now[0] += timeout
            return -1, ""

        with patch.object(engine, "IS_MAC", True), \
                patch.object(engine.os, "waitpid", side_effect=ChildProcessError), \
                patch.object(engine.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(engine.time, "sleep", side_effect=AssertionError("past deadline")), \
                patch.object(engine, "run", side_effect=run) as probe:
            self.assertEqual(engine.wait_gone(pids, 0.02), pids)
            self.assertEqual(probe.call_count, 1)

    def test_nonpositive_pid_never_probes_a_group(self):
        with patch.object(engine.os, "waitpid", side_effect=AssertionError("process group")), \
                patch.object(engine.os, "kill", side_effect=AssertionError("process group")):
            self.assertEqual(engine.wait_gone([0, -1], 0), [0, -1])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux proc state reader")
    def test_linux_stat_comm_can_contain_parentheses(self):
        p = self.live_child()
        from unittest.mock import mock_open
        with patch.object(engine, "IS_MAC", False), \
                patch.object(engine.os, "waitpid", side_effect=ChildProcessError), \
                patch("builtins.open", mock_open(read_data="%d (a ) Z (b) S 1 2\n" % p.pid)):
            self.assertEqual(engine.wait_gone([p.pid], 0.02), [p.pid])

STUB_SERVER = '''#!%s
# a stand-in llama-server: records its argv, honours --api-key-file, answers
# /health (503 for STUB_LOAD_S seconds, then 200), /v1/models (both the
# single form and the router form, whose presets.ini it reads back) and
# /v1/chat/completions (for `spark serve`'s warm-up: each model asked is
# appended to $HOME/warmed, since serve on warms in silence).
import json, os, sys, time, signal
from http.server import BaseHTTPRequestHandler, HTTPServer
args = sys.argv[1:]
def opt(name, default=""):
    return args[args.index(name) + 1] if name in args else default
with open(os.path.join(os.environ["HOME"], "spawned.json"), "w") as f:
    json.dump(args, f)
token = open(opt("--api-key-file")).read().strip() if opt("--api-key-file") else ""
presets = {}
if "--models-dir" in args:
    cur = None
    for line in open(opt("--models-preset")):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1]; presets[cur] = {}
        elif "=" in line and cur:
            k, v = line.split("=", 1); presets[cur][k.strip()] = v.strip()
def entries():
    if presets:
        return [{"id": n, "aliases": [], "status": {"value": "loaded", "args": ["--model", d.get("model", "")]}}
                for n, d in presets.items()]
    names = opt("--alias").split(",") if opt("--alias") else [opt("-m")]
    return [{"id": names[-1], "aliases": list(reversed(names))}]
if "--die-now" in args:
    sys.exit("fixture stopped")
ready_at = time.time() + float(opt("--fixture-wait", "0"))
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def _authed(self):
        return not token or self.headers.get("Authorization") == "Bearer " + token
    def do_GET(self):
        if self.path == "/health":
            return self._send(200 if time.time() >= ready_at else 503, {"status": "ok"})
        if self.path == "/v1/models":
            if not self._authed():
                return self._send(401, {})
            return self._send(200, {"data": entries()})
        self._send(404, {})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
        if not self._authed():
            return self._send(401, {})
        if self.path == "/v1/chat/completions":
            model = json.loads(body or b"{}").get("model", "")
            with open(os.path.join(os.environ["HOME"], "warmed"), "a") as f:
                f.write(model + "\\n")
            return self._send(200, {"model": model, "choices": [{"message": {"role": "assistant", "content": "ok"}}]})
        self._send(404, {})
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
HTTPServer((opt("--host", "127.0.0.1"), int(opt("--port", "8080"))), H).serve_forever()
''' % sys.executable


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def get(url, timeout=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def main():
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(ShutdownTests))
    fails = len(result.failures) + len(result.errors)

    def ok(cond, what, extra=""):
        nonlocal fails
        print("  %s %s%s" % ("ok  " if cond else "FAIL", what, ("   " + str(extra)[:300]) if extra and not cond else ""))
        fails += not cond

    with tempfile.TemporaryDirectory(prefix="spark-serve-") as tmp:
        # Use an isolated catalog with real pins for our inert fixtures.
        import hashlib
        from pathlib import Path
        tree = Path(tmp, "tree")
        for component in ("bin", "lib", "templates"):
            shutil.copytree(Path(REPO, component), tree / component)
        catalog = Path(REPO, "models.env").read_text()
        (tree / "models.env").write_text(re.sub(r" [0-9a-f]{64} ", " " + hashlib.sha256(b"").hexdigest() + " ", catalog))
        SPARK = str(tree / "bin/spark")
        home = os.path.join(tmp, "home")
        eng = os.path.join(tmp, "engine")
        models = os.path.join(tmp, "models")
        bins = os.path.join(tmp, "bin")
        for d in (home, eng, models, bins, os.path.join(home, ".config", "spark")):
            os.makedirs(d)
        with open(os.path.join(eng, "llama-server"), "w") as f:
            f.write(STUB_SERVER)
        os.chmod(os.path.join(eng, "llama-server"), 0o755)
        for name in ("launchctl", "systemctl"):
            with open(os.path.join(bins, name), "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(bins, name), 0o755)
        with open(os.path.join(models, "stub.gguf"), "w") as f:
            f.write("gguf" * 64)
        port = free_port()
        fport = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SPARK_", "XDG_", "SITE_"))}
        env.update({"HOME": home, "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
                    "XDG_DATA_HOME": home + "/.local/share", "PATH": bins + ":" + env.get("PATH", ""),
                    "SPARK_ENGINE_DIR": eng, "SPARK_MODELS_DIR": models, "SPARK_MODEL": "stub.gguf", "SPARK_PORT": str(port),
                    "SPARK_MEM_NEEDED_GB": "0.05",  # the Python stub, not a real model's RAM
                    "SPARK_SERVE_HOST": "127.0.0.1", "SPARK_NO_REFRESH": "1", "SPARK_TIMEOUT": "5",
                    "SPARK_NO_APPLY": "1", "SPARK_FORGE_HOST": "127.0.0.1", "SPARK_FORGE_PORT": str(fport),
                    "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "xterm-256color"})
        env.update(init_env(tmp))
        state = home + "/.local/state/spark"
        url = "http://127.0.0.1:%d" % port
        furl = "http://127.0.0.1:%d" % fport
        spark_env = home + "/.config/spark/spark.env"

        def kept():
            try:
                text = open(spark_env).read()
            except OSError:
                return ""
            return " ".join(l for l in text.split() if l.startswith(("SPARK_SERVICE=", "SPARK_FORGE=")))

        def spark(*args, extra=None, timeout=60):
            e = dict(env)
            e.update(extra or {})
            p = subprocess.run([sys.executable, SPARK] + list(args), capture_output=True, text=True, env=e, timeout=timeout)
            return p.returncode, p.stdout, p.stderr

        print("serve_smoke: port %d, HOME %s" % (port, home))

        # a process whose argv is not UTF-8 (a Latin-1 file name) runs for
        # the whole suite: spark serve reads `ps`, and that byte used to end
        # it in a UnicodeDecodeError (the gate's "pidfile race": smoke.py's
        # `spark read --name t\xe9tulo.txt` ran beside this suite). It
        # leaves when this suite's process does.
        latin = subprocess.Popen([sys.executable, "-c", "import os, sys, time\nwhile os.getppid() == int(sys.argv[1]): time.sleep(0.5)",
                                  str(os.getpid()), "t\udce9tulo.txt"])

        # a fresh machine: nothing runs, no unit -- bare serve says what is
        # true, never "on ... kept up" read from the defaults
        rc, out, _ = spark("serve")
        ok(rc == 0 and out.startswith("spark serve -- not set: spark serve on runs the engine and the page")
           and "kept up" not in out, "bare spark serve on a fresh machine: not set, how to start", out)

        # serve: token, serve-url, pidfile, argv
        rc, out, err = spark("serve", "on")
        ok(rc == 0 and "ready (pid" in out, "spark serve starts and waits for /health", out + err)
        ok("Traceback" not in out + err, "a Latin-1 argv in ps: spark serve reads it, no traceback", err[-300:])
        ok(get(url + "/health") == 200, "the stub answers /health")
        tok = state + "/api-token"
        ok(os.path.isfile(tok) and oct(os.stat(tok).st_mode & 0o777) == "0o600", "token file 0600")
        ok(open(state + "/serve-url").read().strip() == url, "serve-url written")
        pid = int(open(state + "/serve.pid").read())
        os.kill(pid, 0)
        ok(True, "pidfile names a live pid %d" % pid)
        argv = json.load(open(home + "/spawned.json"))
        ok("--api-key-file" in argv and tok in argv and "--api-key" not in argv, "server got --api-key-file, never the value", argv)
        ok("--no-webui" in argv and "--no-slots" in argv and "--host" in argv and "0.0.0.0" not in argv, "no webui, no slots, one address", argv)
        cram = argv[argv.index("--cache-ram") + 1] if "--cache-ram" in argv else None
        ok(cram in ("0", "2048") and ("--swa-full" in argv) == (cram != "0"),
           "a prompt cache in RAM by the machine's memory: --cache-ram 0, or 2048 with --swa-full", argv)
        ok(get(furl + "/api/health") == 200 and os.path.isfile(state + "/forge.pid"),
           "serve on starts the page too, beside the engine", out + err)
        ok(kept() == "SPARK_SERVICE=auto SPARK_FORGE=on", "serve on keeps both: SPARK_SERVICE=auto and SPARK_FORGE=on", kept())
        # serve on is brief: one line each for the engine and the page,
        # and no join steps after it (spark serve --login says them)
        lines = [l for l in out.splitlines() if l.strip() and not l.startswith("ok     spark.env")]
        ok(len(lines) == 2 and re.match(r"^spark serve -- ready \(pid \d+\) at %s$" % re.escape(url), lines[0])
           and re.match(r"^spark serve -- the page ready \(pid \d+\) at %s/login$" % re.escape(furl), lines[1])
           and "spark client" not in out and "spark user add" not in out and "warm   " not in out,
           "serve on answers with one line each, the engine and the page, and no join steps", out + err)
        # the client resolves through the page (forge-url first, then serve-url)
        rc, out, _ = spark("brain", "--porcelain")
        ok(rc == 0 and out.strip() == furl + "\tstub\tforge", "brain resolves via the page, which fronts serve-url", out)
        rc, out, _ = spark("serve")
        ok(rc == 0 and out.startswith("spark serve -- on: the engine and the page, kept up")
           and ("answers  " + furl) in out and "this machine" in out and ("engine   serving at " + url) in out
           and ("page     " + furl + "/login") in out and "boot " in out and "share " in out,
           "bare spark serve: one view -- what answers, the engine, the page, boot, share", out)
        ok(kept() == "SPARK_SERVICE=auto SPARK_FORGE=on", "bare spark serve never mutates", kept())
        # again: already serving
        rc, out, _ = spark("serve", "on")
        ok(rc == 0 and "already serving" in out, "second serve: already serving", out)
        # stop
        rc, out, err = spark("serve", "off")
        ok(rc == 0 and "stopped pid" in out and "the page stopped" in out, "serve off: the page and the engine stopped", out + err)
        time.sleep(0.5)
        ok(get(url + "/health") == 0 and get(furl + "/api/health") == 0, "server and page gone")
        ok(not os.path.exists(state + "/serve-url") and not os.path.exists(state + "/serve.pid")
           and not os.path.exists(state + "/forge-url") and not os.path.exists(state + "/forge.pid"),
           "serve-url, forge-url and both pidfiles removed")
        ok(kept() == "SPARK_SERVICE=none SPARK_FORGE=off", "serve off keeps both down: SPARK_SERVICE=none and SPARK_FORGE=off", kept())
        rc, out, _ = spark("serve", "off")
        ok(rc == 0 and "not running" in out, "stop again: not running, exit 0", out)

        # an old site.env holding SITE_QUIET_START (gone in v1.69) still
        # loads, ignored: the same brief start
        with open(home + "/.config/spark/site.env", "a") as f:
            f.write("SITE_QUIET_START=no\nSITE_QUIET_AUDIO=yes\n")
        rc, out, err = spark("serve", "on")
        lines = [l for l in out.splitlines() if l.strip() and not l.startswith("ok     spark.env")]
        ok(rc == 0 and len(lines) == 2 and re.match(r"^spark serve -- ready \(pid \d+\) at %s$" % re.escape(url), lines[0])
           and re.match(r"^spark serve -- the page ready \(pid \d+\) at %s/login$" % re.escape(furl), lines[1]),
           "an old SITE_QUIET_* key in site.env loads, ignored: serve on is still one line each", out + err)
        rc, out, err = spark("serve", "off")
        ok(rc == 0 and "stopped pid" in out, "stop it again", out + err)
        time.sleep(0.5)

        # Pin the demand, not the host's free memory. The tiny stub still
        # starts, and the pressure warning must remain visible.
        rc, out, err = spark("serve", "on", extra={"SPARK_MEM_NEEDED_GB": "1000000"})
        ok(rc == 0 and "! stub needs ~1000000.0 GB," in out and "ready (pid" in out,
           "a demand beyond available memory warns and still starts", out + err)
        spark("serve", "off")

        # a foreign server on the port
        foreign = subprocess.Popen([sys.executable, os.path.join(eng, "llama-server"), "--host", "127.0.0.1", "--port", str(port), "-m", "foreign"],
                                   env=dict(env, HOME=tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.0)
        rc, out, err = spark("serve", "on")
        ok(rc == 0 and "already serving" in out, "a healthy foreign server on the port: used, not fought", out + err)
        rc, out, err = spark("serve", "--foreground")
        ok(rc == 78 and "this unit stands down" in out,
           "--foreground with a server already on the port: exit 78, the unit stands down (no restart every second)", out + err)
        os.remove(state + "/serve-url")
        rc, out, err = spark("serve", "off")
        ok(rc == 1 and "not started by spark" in err, "stop leaves a foreign server alone", err)
        ok(foreign.poll() is None, "foreign server still alive")
        rc, out, err = spark("serve", "off", "--force")
        ok(rc == 0 and "killed" in out, "stop --force kills it", out + err)
        foreign.wait(timeout=5)
        ok(foreign.returncode is not None, "foreign server gone")

        # flags and refusals
        rc, out, err = spark("serve", "off", "--noreload")
        ok(rc == 0 and "not running" in out, "--noreload, an older spelling: off keeps it down anyway", out + err)
        rc, out, err = spark("serve", "on", extra={"SPARK_BASE_URL": "http://192.0.2.9:8080"})
        ok(rc == 78 and "client of" in err, "SPARK_BASE_URL set: serve refuses with 78", err)
        rc, out, err = spark("serve", "--host", "0.0.0.0")
        ok(rc == 78 and "0.0.0.0" in err, "0.0.0.0 refused", err)
        rc, out, err = spark("serve", "--host", "0")
        ok(rc == 78 and "0 is 0.0.0.0, every interface" in err, "0 (the short spelling of 0.0.0.0) refused", err)
        before = kept()
        rc, out, err = spark("serve", "on", extra={"SPARK_MODELS_DIR": tmp + "/nope", "SPARK_MODEL": ""})
        ok(rc == 78 and "spark update" in err, "no model: exit 78 naming spark update", err)
        ok(kept() == before, "no model: serve on keeps nothing (spark.env untouched)", kept())
        rc, out, err = spark("serve", "on", extra={"SPARK_ENGINE_DIR": tmp + "/nope"})
        ok(rc == 78 and "spark update" in err, "no engine: exit 78 naming spark update", err)
        def local_join_hint(text):
            return ("local only" in text and "spark serve https" in text
                    and not any(x in text for x in ("http://", "SITE_PEER_AI_URL=", "spark client ",
                                                     "spark user add", "spark user login", "scp")))

        rc, out, _ = spark("serve", "--print-client")
        ok(rc == 0 and local_join_hint(out),
           "--print-client: local only; configure HTTPS instead of publishing plaintext join steps", out)
        rc, out, _ = spark("serve", "--login")
        link, _, rest = out.partition("\n")
        ok(rc == 0 and link == furl + "/login" and local_join_hint(rest),
           "serve --login: local login URL, then HTTPS guidance and no plaintext join steps", out)
        rc, out, _ = spark("serve", "--login", extra={"SITE_AI_MODEL": "none", "SITE_PEER_AI_URL": "http://192.0.2.10:8081"})
        ok(rc == 0 and "a client of 192.0.2.10:8081" in out and "spark serve --login there" in out
           and "spark client " not in out.replace("spark client off", ""),
           "serve --login on a client: names the other machine, no join steps for itself", out)
        rc, out, _ = spark("serve", "bogus")
        ok(rc == 2 and out.startswith("spark serve -- "), "serve with an unknown word: the usage, exit 2", out)

        del env["SPARK_MODEL"]
        # three models (real rows from models.env, zero bytes): the router
        # form takes the smallest for the line and the first in the list
        # that fits beside it for the chat (18 GB: a 10.8 GB budget, so
        # qwen3-4b beside the 2B); ember none serves gemma4-e4b alone
        small, big, alone = ("Qwen_Qwen3.5-2B-Q4_K_M.gguf", "Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
                             "google_gemma-4-E4B-it-Q4_K_M.gguf")
        for f in (small, big, alone):
            open(os.path.join(models, f), "w").close()
        router = state + "/router"
        # SITE_AI_BUILD=vulkan: the speed cap then admits gemma4-e4b on a
        # Linux runner too (cpu would cap at 3 GB files; macOS ignores the key)
        renv = {"SITE_AI_MODEL": "auto", "SITE_EMBER_MODEL": "auto", "SPARK_MEM_TOTAL_GB": "18", "SITE_AI_BUILD": "vulkan"}
        warmed = home + "/warmed"
        if os.path.exists(warmed):
            os.remove(warmed)
        rc, out, err = spark("serve", "on", extra=renv)
        ok(rc == 0 and "ready (pid" in out, "serve with an ember: router starts", out + err)
        ok(os.path.exists(warmed) and open(warmed).read() == "spark\nember\n" and "warm   " not in out,
           "both roles warmed, in silence", out)
        argv = json.load(open(home + "/spawned.json"))
        ok("--models-dir" in argv and "--models-preset" in argv and "--models-max" in argv, "router argv", argv)
        ok("-m" not in argv and "-c" not in argv and "-ngl" not in argv, "per-model args left to presets.ini", argv)
        ok(os.path.islink(router + "/spark.gguf") and os.readlink(router + "/spark.gguf") == os.path.join(models, small),
           "spark.gguf links the small model")
        ok(os.path.islink(router + "/ember.gguf") and os.readlink(router + "/ember.gguf") == os.path.join(models, big),
           "ember.gguf links the big one")
        ini = open(router + "/presets.ini").read()
        ok("[spark]" in ini and "[ember]" in ini and ini.index("[spark]") < ini.index("[ember]"), "presets.ini has both sections", ini)
        spark_sec, ember_sec = ini.split("[ember]")
        ok("reasoning = off" in spark_sec and "ctx-size = 4096" in spark_sec, "spark preset: reasoning off, ctx 4096", ini)
        ok("reasoning-budget = 0" in spark_sec, "spark preset: a thinking budget of 0", ini)
        ok("reasoning" not in ember_sec and "ctx-size = 8192" in ember_sec, "ember preset: no reasoning line, SPARK_CTX", ini)
        ok("cache-ram = 0" in spark_sec and "cache-ram = 0" in ember_sec, "both presets: no prompt cache in RAM", ini)
        argv = json.load(open(home + "/spawned.json"))
        ok(argv[argv.index("--cache-ram") + 1] == "0" and "--swa-full" not in argv,
           "the router keeps no prompt in RAM: the memory is the second model's", argv)
        rc, out, _ = spark("brain", "--porcelain", "--fresh", extra=renv)
        ok(rc == 0 and out.strip() == furl + "\tQwen_Qwen3.5-2B-Q4_K_M\tforge", "brain names the spark role's file stem", out)
        rc, out, err = spark("serve", "off", extra=renv)
        ok(rc == 0 and "stopped pid" in out, "stop the router", out + err)

        # SITE_EMBER_MODEL=none: the single form, aliased spark + stem (vulkan
        # pinned as above, so the case reads the same on a Linux runner)
        nenv = {"SITE_AI_MODEL": "auto", "SITE_EMBER_MODEL": "none", "SPARK_MEM_TOTAL_GB": "18", "SITE_AI_BUILD": "vulkan"}
        if os.path.exists(warmed):
            os.remove(warmed)
        rc, out, err = spark("serve", "on", extra=nenv)
        ok(rc == 0 and os.path.exists(warmed) and open(warmed).read() == "spark\n",
           "ember none: serves, warms spark alone", out + err)
        argv = json.load(open(home + "/spawned.json"))
        ok("-m" in argv and argv[argv.index("-m") + 1] == os.path.join(models, alone) and "--models-dir" not in argv,
           "single form serves the first in the list that fits", argv)
        ok("--alias" in argv and argv[argv.index("--alias") + 1] == "spark,google_gemma-4-E4B-it-Q4_K_M", "aliased spark + file stem", argv)
        ok(not os.path.lexists(router + "/ember.gguf"), "stale ember link removed")
        ok(argv[argv.index("--cache-ram") + 1] == "0" and "--swa-full" not in argv,
           "one model under 24 GB: no prompt cache in RAM (--cache-ram 0, no --swa-full)", argv)
        spark("serve", "off", extra=nenv)
        bigenv = dict(nenv, SPARK_MEM_TOTAL_GB="32")
        rc, out, err = spark("serve", "on", extra=bigenv)
        argv = json.load(open(home + "/spawned.json"))
        ok(rc == 0 and argv[argv.index("--cache-ram") + 1] == "2048" and "--swa-full" in argv,
           "one model on 32 GB: a 2 GiB prompt cache in RAM and the whole sliding window (#166)", argv)
        spark("serve", "off", extra=bigenv)
        rc, out, err = spark("serve", "on", extra=nenv)
        rc, out, _ = spark("brain", "--porcelain", "--fresh", extra=nenv)
        ok(rc == 0 and out.strip() == furl + "\tgoogle_gemma-4-E4B-it-Q4_K_M\tforge", "brain still names the file stem", out)
        spark("serve", "off", extra=nenv)
        rc, out, err = spark("serve", "on", extra={"SITE_EMBER_MODEL": "nosuch"})
        ok(rc == 78 and "nosuch" in err, "SITE_EMBER_MODEL=nosuch: exit 78 naming the row", err)

        # --foreground (the unit's path) warms after /health through a
        # detached helper, so the first question after boot does not wait;
        # the unit's pid is still the server's. stdout goes to a file: the
        # helper inherits it and outlives the exec.
        def foreground_warms(name, extra, want, what):
            path = os.path.join(tmp, name + ".out")
            with open(path, "w") as log:
                p = subprocess.Popen([sys.executable, SPARK, "serve", "--foreground"], env=dict(env, SPARK_SERVICE="auto", **extra),
                                     stdout=log, stderr=subprocess.STDOUT)
            deadline = time.time() + 15
            seen = ""
            while time.time() < deadline and want not in seen:
                time.sleep(0.3)
                seen = open(path).read()
            ok(want in seen, what, seen)
            ok(get(url + "/health") == 200 and int(open(state + "/serve.pid").read()) == p.pid,
               "the unit's pid is still the server's")
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
            time.sleep(0.5)

        foreground_warms("fg-router", dict(renv, STUB_LOAD_S="2"), "warm   spark, ember\n",
                         "--foreground with an ember: both roles warmed after /health")
        foreground_warms("fg-single", dict(nenv, STUB_LOAD_S="2"), "warm   spark\n",
                         "--foreground, ember none: spark warmed after /health")
        for f in (small, big, alone):
            os.remove(os.path.join(models, f))
        env["SPARK_MODEL"] = "stub.gguf"

        if os.path.isfile(state + "/serve.pid"):
            os.unlink(state + "/serve.pid")
        os.mkdir(state + "/serve.pid")
        rc, out, err = spark("serve", "--foreground", timeout=10, extra={"SPARK_SERVICE": "auto"})
        ok(rc != 0 and "Traceback" not in err and not os.path.exists(state + "/serve-url"),
           "foreground publication fails cleanly", out + err)
        os.rmdir(state + "/serve.pid")
        # A real 503, even with the server's environment allowlist.
        first = subprocess.Popen([sys.executable, SPARK, "serve", "on"],
                                 env=dict(env, SPARK_EXTRA_ARGS="--fixture-wait 4"),
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and get(url + "/health") != 503:
            time.sleep(0.1)
        owner = int(open(state + "/serve.pid").read())
        fr, fo, fe = spark("serve", "--foreground", timeout=10)
        ok(fr == 2 and "lock" in fo + fe, "unit cannot take over a pending manual start", fo + fe)
        rc, out, err = spark("serve", "on")
        log = first.communicate(timeout=30)[0]
        ok(first.returncode == 0 and "ready" in log and rc == 2 and "lock" in out
           and int(open(state + "/serve.pid").read()) == owner, "overlap keeps the loading pid", log + out + err)
        rc, out, err = spark("serve", "off")
        ok(rc == 0 and get(url + "/health") != 200, "normal off after overlap", out + err)
        if get(url + "/health") == 200:
            os.kill(owner, signal.SIGTERM)
        rc, out, err = spark("serve", "on", extra={"SPARK_EXTRA_ARGS": "--die-now"}, timeout=12)
        ok(rc == 1 and "fixture stopped" in out + err and not os.path.exists(state + "/serve.pid")
           and not os.path.exists(state + "/serve-url") and get(furl + "/api/health") != 200,
           "early child exit is reaped before the loading deadline", out + err)

        # foreground: the process IS the server; SIGTERM ends it
        p = subprocess.Popen([sys.executable, SPARK, "serve", "--foreground"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 15
        while time.time() < deadline and get(url + "/health") != 200:
            time.sleep(0.3)
        ok(get(url + "/health") == 200, "--foreground serves")
        ok(int(open(state + "/serve.pid").read()) == p.pid, "pidfile is the foreground pid (exec)")
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(timeout=5)
            ok(True, "SIGTERM ends the foreground server (exit %d)" % p.returncode)
        except subprocess.TimeoutExpired:
            p.kill()
            ok(False, "foreground server ignored SIGTERM")
        rc, out, err = spark("serve", "--foreground", extra={"SPARK_MODELS_DIR": tmp + "/nope"})
        ok(rc == 78, "--foreground misconfigured: exit 78 (SuccessExitStatus, no restart loop)", err)
        # v1.64, services that hold -- runit played by an sv stub (SPARK_OS=
        # Linux, SPARK_ETC_RUNIT a dir): `sv up` starts what runsv would,
        # `spark serve --foreground`, and remembers its pid; status answers
        # run/down from it and fail: without supervise/, as runsv would
        svbins = os.path.join(tmp, "svbin")
        os.makedirs(svbins)
        os.makedirs(os.path.join(tmp, "runit"))
        with open(os.path.join(svbins, "sv"), "w") as f:
            f.write('#!/bin/sh\necho "sv $*" >> "$SV_LOG"\n[ "$1" != -w ] || shift 2\nd=$2; pf="$d/stub.pid"\n'
                    # A container's init may leave the orphan unreaped.
                    # The fake manager must report that zombie as down.
                    'alive() { [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null || return 1;\n'
                    '    case "$(ps -o stat= -p "$(cat "$pf")" 2>/dev/null)" in ""|*Z*) return 1;; esac; }\n'
                    'fg() { "$SPARK_PY" "$SPARK_BIN" serve --foreground >> "$d/fg.log" 2>&1 & echo $! > "$pf"; }\n'
                    'case $1 in\n'
                    '    status) [ -d "$d/supervise" ] || { echo "fail: $d: runsv not running"; exit 1; }\n'
                    '            if alive; then echo "run: $d: (pid $(cat "$pf")) 1s"; else echo "down: $d: 1s, normally up"; fi ;;\n'
                    '    up) alive || fg ;;\n'
                    '    down) if alive; then kill "$(cat "$pf")"; fi ;;\n'
                    '    restart) if alive; then kill "$(cat "$pf")"; sleep 1; fi; fg ;;\n'
                    'esac\nexit 0\n')
        os.chmod(os.path.join(svbins, "sv"), 0o755)
        svlog = os.path.join(tmp, "sv.log")
        svd = home + "/.config/spark/sv/spark-serve"
        unit = {"SPARK_OS": "Linux", "SPARK_ETC_RUNIT": os.path.join(tmp, "runit"), "SV_LOG": svlog,
                "PATH": svbins + ":" + env["PATH"], "SPARK_PY": sys.executable, "SPARK_BIN": SPARK}

        def unit_pid():
            try:
                return int(open(svd + "/stub.pid").read())
            except (OSError, ValueError):
                return 0

        def wait_down(pid, secs=10):
            # Observe the outcome independently of engine.wait_gone.
            end = time.monotonic() + secs
            while time.monotonic() < end:
                try:
                    os.kill(pid, 0)
                except OSError:
                    return True
                p = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                   capture_output=True, text=True, timeout=1)
                if p.stdout.strip().startswith("Z"):
                    return True
                time.sleep(0.2)
            return False

        # 1. a disabled unit (its down file): `serve on` starts it through
        #    the manager (the down file goes, sv up) and waits on /health;
        #    the server is the unit's, never a Popen beside it
        os.makedirs(svd + "/supervise")
        import pwd
        template = Path(REPO, "templates/.config/spark/sv/spark-serve/run").read_text()
        Path(svd, "run").write_text(template.replace("@HOME@", home).replace("@USER@", pwd.getpwuid(os.getuid()).pw_name))
        os.chmod(svd + "/run", 0o755)
        open(svd + "/down", "w").close()
        rc, out, err = spark("serve", "on", extra=unit)
        sv_calls = open(svlog).read() if os.path.exists(svlog) else ""
        ok(rc == 0 and "ready" in out and ("sv up " + svd) in sv_calls and not os.path.exists(svd + "/down"),
           "a disabled unit: serve on takes the down file away, sv up, waits for ready", out + err + sv_calls)
        ok(get(url + "/health") == 200 and unit_pid() and int(open(state + "/serve.pid").read()) == unit_pid(),
           "the server that answers is the unit's own pid (no Popen beside the unit)", "%s %s" % (unit_pid(), open(state + "/serve.pid").read()))
        up = unit_pid()
        rc, out, err = spark("serve", "off", extra=unit)
        ok(rc == 0 and wait_down(up) and get(url + "/health") == 0 and os.path.exists(svd + "/down")
           and ("sv down " + svd) in open(svlog).read(),
           "the unit's server running: serve off stops it and keeps it down (its down file, sv down)", out + err)

        # 1b. the unit disabled on purpose (serve off above): only `serve
        #    on` starts it. `serve --host ADDR` and setup's start (a bare
        #    cmd_serve) go by hand -- the down file stays, no sv up
        open(svlog, "w").close()
        rc, out, err = spark("serve", "--host", "127.0.0.1", extra=unit)
        hand = int(open(state + "/serve.pid").read()) if os.path.exists(state + "/serve.pid") else 0
        ok(rc == 0 and "ready (pid" in out and os.path.exists(svd + "/down") and "sv up" not in open(svlog).read()
           and hand and hand != unit_pid(),
           "a disabled unit: serve --host ADDR binds ADDR by hand, never re-enables the unit", out + err + open(svlog).read())
        rc, out, err = spark("serve", "off", extra=unit)
        ok(rc == 0 and wait_down(hand), "and serve off stops that hand server", out + err)
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom spark import serve\n"
                            "sys.exit(serve.cmd_serve([]))" % os.path.join(REPO, "lib")],
                           capture_output=True, text=True, env=dict(env, **unit), timeout=120)
        hand = int(open(state + "/serve.pid").read()) if os.path.exists(state + "/serve.pid") else 0
        ok(p.returncode == 0 and os.path.exists(svd + "/down") and "sv up" not in open(svlog).read() and hand and hand != unit_pid(),
           "a disabled unit: setup's start (cmd_serve, not serve on) goes by hand, the unit stays down", p.stdout + p.stderr)
        rc, out, err = spark("serve", "off", extra=unit)
        ok(rc == 0 and wait_down(hand), "and serve off stops it again", out + err)

        # 2. the unit down (it stood down) and spark's own server by hand
        #    on the port: serve off stops that one -- the services row's
        #    remedy is this verb, and it used to refuse
        rc, out, err = spark("serve", "on")
        hand = int(open(state + "/serve.pid").read())
        ok(rc == 0 and get(url + "/health") == 200, "a server by hand (no unit in sight)", out + err)
        t0 = time.monotonic()
        rc, out, err = spark("serve", "off", extra=unit)
        took = time.monotonic() - t0
        ok(rc == 0 and ("stopped pid %d" % hand) in out and wait_down(hand), "the unit down: serve off TERMs spark's own hand server", out + err)
        ok(took < 10, "and waits for no unit to stop it first (it once waited the unit's 20 s)", "%.1f s" % took)

        # 3. the unit's --foreground finds spark's own hand server on the
        #    port: it takes over (TERM, then exec), never a 78 that leaves
        #    the unit down for good; a foreign one still gets the 78 (above)
        rc, out, err = spark("serve", "on")
        hand = int(open(state + "/serve.pid").read())
        path = os.path.join(tmp, "takeover.out")
        with open(path, "w") as log:
            fgp = subprocess.Popen([sys.executable, SPARK, "serve", "--foreground"], env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 20
        while time.time() < deadline and not (get(url + "/health") == 200 and os.path.exists(state + "/serve.pid")
                                              and open(state + "/serve.pid").read().strip() == str(fgp.pid)):
            time.sleep(0.3)
        seen = open(path).read()
        ok(wait_down(hand, 1) and fgp.poll() is None and open(state + "/serve.pid").read().strip() == str(fgp.pid)
           and "the unit takes over" in seen,
           "--foreground over spark's own hand server: it takes over (the hand server TERMed, the unit's pid serves)", seen)
        fgp.send_signal(signal.SIGTERM)
        try:
            fgp.wait(timeout=5)
        except subprocess.TimeoutExpired:
            fgp.kill()
        time.sleep(0.5)

        # 4. `spark model NAME`'s restart with a hand server beside a unit
        #    that stood down: the leftover is TERMed after the unit stops,
        #    the unit comes back, and "ready" is the unit's server -- never
        #    the old one still answering (the unit enabled again: serve
        #    off above kept it down)
        os.remove(svd + "/down")
        rc, out, err = spark("serve", "on")
        hand = int(open(state + "/serve.pid").read())
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom spark import config, model\n"
                            "model._restart_server(config.load())" % os.path.join(REPO, "lib")],
                           capture_output=True, text=True, env=dict(env, **unit), timeout=120)
        ok(p.returncode == 0 and "server       ready" in p.stdout and wait_down(hand, 1) and unit_pid()
           and int(open(state + "/serve.pid").read()) == unit_pid(),
           "a model restart: the hand server beside the unit is TERMed, ready is the unit's own server",
           p.stdout + p.stderr + " hand %d unit %d" % (hand, unit_pid()))
        # v1.71: `spark update`'s restart waits for a big model to stop --
        # runit's sv gives up after 7 s unless told longer (sv -w)
        open(svlog, "w").close()
        p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom spark import config, engine\n"
                            "print(engine.kickstart(config.load(), 'serve', restart=True))" % os.path.join(REPO, "lib")],
                           capture_output=True, text=True, env=dict(env, **unit), timeout=120)
        ok(p.stdout.strip() == "True" and ("sv -w 60 restart " + svd) in open(svlog).read(),
           "a unit restart on runit: sv -w 60 restart (a 17 GB model unloads past sv's own 7 s)",
           p.stdout + p.stderr + open(svlog).read())
        up = unit_pid()
        spark("serve", "off", "--force", extra=unit)
        ok(wait_down(up) and get(furl + "/api/health") == 0, "the unit's server and the page stopped again")
        shutil.rmtree(home + "/.config/spark/sv")
        latin.kill()
        latin.wait()

    print("serve_smoke: %s" % ("all ok" if not fails else "%d FAILED" % fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
