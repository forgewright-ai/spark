"""Disposable command, wire and provider contracts. No native model."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from fixtures import init_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
from spark import engine, mcp, wire


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/v1/models":
            self.server.lookups += 1
            self.send({"data": self.server.models})
        elif self.path == "/health":
            self.send({"status": "ok"})
        else:
            self.send({}, 404)

    def do_POST(self):
        self.server.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        reply = self.server.answers.pop(0) if self.server.answers else dict(kind="done", hint="finished")
        content = reply if isinstance(reply, str) else json.dumps(reply)
        self.send({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})


class Commands(unittest.TestCase):
    def model(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        server.bodies, server.answers, server.models, server.lookups = [], [], [{"id": "spark"}], 0
        thread = threading.Thread(target=server.serve_forever, args=(0.03,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        server.url = "http://127.0.0.1:%d" % server.server_port
        return server

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.server = self.model()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("SPARK_", "SITE_", "XDG_"))}
        self.env.update(init_env(tmp.name), HOME=tmp.name, XDG_CONFIG_HOME=tmp.name + "/.config",
                        XDG_STATE_HOME=tmp.name + "/.local/state", XDG_DATA_HOME=tmp.name + "/.local/share",
                        SPARK_BASE_URL=self.server.url, SPARK_NO_REFRESH="1", SPARK_TIMEOUT="5")

    def spark(self, *args, stdin="", **env):
        p = subprocess.run([sys.executable, str(ROOT / "bin/spark"), *args], cwd=self.home,
                           input=stdin, capture_output=True, text=True, env=dict(self.env, **env), timeout=20)
        self.assertNotIn("Traceback", p.stderr)
        return p

    def task(self, *answers, stdin="run\nrun\n", goal="check fixture", **env):
        self.server.answers = list(answers)
        p = self.spark("do", "--porcelain", goal, stdin=stdin, **env)
        events = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual([e["rc"] for e in events if e["ev"] == "end"], [p.returncode], p.stderr)
        return events

    def test_outcomes(self):
        missing = subprocess.run(["ls", "absent"], cwd=self.home, capture_output=True).returncode
        self.assertNotEqual(missing, 0)
        for cmd, proof, raw, status in (("ls absent", "", missing, 1), ("grep x absent", "", 2, 1),
                                        ("test -f absent", "", 1, 0), ("grep x /dev/null", "", 1, 0),
                                        ("pwd", "test -f absent", 1, 1), ("pwd", "ls absent", missing, 1)):
            with self.subTest(cmd=cmd, proof=proof):
                events = self.task(dict(kind="cmd", command=cmd, proof=proof, hint="inspect", danger=False))
                self.assertEqual([e["rc"] for e in events if e["ev"] == "rc"][-1], raw)
                self.assertEqual(events[-1]["rc"], status)
                if proof:
                    self.assertIn("proof", events[-1]["hint"])

    def test_invalid(self):
        for bad in ({}, [], {"kind": "other"}, {"kind": "cmd", "command": " "},
                    {"kind": "cmd", "command": 4}, {"kind": "cmd", "command": "pwd", "danger": "no"}):
            with self.subTest(bad=bad):
                events = self.task(bad)
                self.assertEqual(events[-1]["reason"], "error")
                self.assertNotIn("step", [e["ev"] for e in events])
                self.server.answers = [bad]
                p = self.spark("line", stdin="? inspect fixture")
                self.assertNotEqual(p.returncode, 0)
                self.assertTrue(p.stdout.startswith("error"), p.stdout)

    def test_source_boundary(self):
        path = Path(self.home, "fixture")
        path.write_text("The gate opens at nine. Hidden fixture words.")
        self.server.answers = ['[English, text]\nIt opens "at nine".\n', 'still open']
        self.spark("chat", stdin="/new\n/read @fixture when\nmore\n:q\n")
        path.unlink()
        self.assertIn("Hidden fixture words", json.dumps(self.server.bodies[-1]))
        other = self.model()
        other.answers = [{"kind": "answer", "hint": "ok"}]
        self.spark("line", stdin="?? more", SPARK_BASE_URL=other.url)
        self.assertNotIn("Hidden fixture words", json.dumps(other.bodies[-1]))
        self.spark("chat", "more", SPARK_BASE_URL=other.url)
        self.assertNotIn("Hidden fixture words", json.dumps(other.bodies[-1]))

    def test_feedback(self):
        secret = "sk-" + "Z" * 27
        events = self.task(dict(kind="cmd", command="pwd", hint="say", danger=False),
                           stdin="edit echo " + secret + "\n", goal="check " + secret)
        self.assertIn("[held]", str(events))
        self.assertNotIn(secret, json.dumps(self.server.bodies))
        self.server.answers = [{"kind": "answer", "hint": "ok"}]
        self.spark("line", stdin="?? " + secret)
        self.assertNotIn(secret, json.dumps(self.server.bodies[-1]))

    def test_fit(self):
        Path(self.home, "data").write_text("a" * 1900 + "MIDDLE" + "z" * 1900)
        self.task(dict(kind="cmd", command="cat data", hint="inspect"), SPARK_CTX="3370")
        self.assertGreaterEqual(len(self.server.bodies), 2)
        sent = self.server.bodies[1]["messages"]
        self.assertIn("zzzz", sent[-1]["content"])
        self.assertNotIn("MIDDLE", sent[-1]["content"])
        self.spark("chat", stdin="/save saved.txt\n:q\n")
        self.assertIn("MIDDLE", Path(self.home, "saved.txt").read_text())

    def test_expired(self):
        self.server.answers = ["aged answer", "fresh"]
        self.spark("chat", "aged-question")
        for path in Path(self.home).rglob("*.sealed"):
            if path.parent.name == "threads":
                os.utime(path, (10000, 10000))
        self.spark("chat", "fresh")
        self.assertNotIn("aged-question", json.dumps(self.server.bodies[-1]))

    def test_large_history(self):
        from spark import forge, vault
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "threads")
            path.mkdir()
            st = forge.Store(str(path), vault.new_key())
            tid = "fixture"
            for i in range(140):
                for role in ("user", "assistant"):
                    vault.append_sealed(st._path(tid), st.dk, "thread", tid,
                                        json.dumps(dict(role=role, text=str(i) + "a" * 300)).encode())
            with patch.object(st, "load", side_effect=AssertionError("whole file")):
                self.assertTrue(st.list_threads()[0]["title"].startswith("0a"))
                tail = st.window(tid, goal=True)
                self.assertLess(len(tail), 140)
                self.assertTrue(tail[0]["text"].startswith("0a"))
                self.assertTrue(tail[-1]["text"].startswith("139a"))

    def test_recall_clear(self):
        from spark import forge, vault
        root = Path(self.home)
        st = forge.Store(str(root / "threads"), vault.new_key(), "fixture")
        with patch.object(forge, "local_store", return_value=st), patch.object(st, "_dir"), \
                patch("spark.forge.state_dir", return_value=self.home), patch("spark.CHAT_HISTORY_FILE", str(root / "legacy")):
            vault.write_sealed(str(root / "chat-history"), st.dk, "chathist", st.name, b"old\n")
            before = forge.recall_epoch()
            forge.clear()
            forge._write_chat_history(Mock(get_current_history_length=lambda: 1, get_history_item=lambda i: "old"), before)
            self.assertFalse((root / "chat-history").exists())

    def test_metadata(self):
        self.server.models = [None]
        self.spark("brain")

    def test_warm(self):
        self.server.answers = ["ok"]
        with patch.object(engine, "models_status", return_value={"spark": "loaded"}), \
                patch.object(engine, "roles", return_value={}), patch.object(wire, "request_headers", return_value={}):
            self.assertEqual(engine.warm(None, self.server.url), ["spark"])
            with patch.object(Model, "do_POST", lambda h: h.send({})):
                self.assertEqual(engine.warm(None, self.server.url), [])


class Responses(unittest.TestCase):
    def test_wide_catalog(self):
        props = [("p%d" % i, {"type": "integer"}, False) for i in range(1050)]
        self.assertIn("p1049", wire.tools_gbnf([("wide", props)], 1))

    def test_audit(self):
        import io
        from spark import audit, vault
        with patch.object(audit, "_store", return_value=None), patch("sys.stderr", new_callable=io.StringIO) as err:
            mcp.record("test", "inspect", {}, {"name": "hidden"}, False)
            self.assertIn("audit", err.getvalue())
            self.assertNotIn("hidden", err.getvalue())
        with tempfile.TemporaryDirectory() as d:
            path, key = str(Path(d, "audit")), vault.new_key()
            vault.append_sealed(path, key, "audit", "test", b'{"action":"example"}')
            with patch.object(audit, "_store", return_value=(path, key, "test")), \
                    patch.object(vault, "read_sealed", side_effect=AssertionError("unbounded")):
                self.assertEqual(audit.records(1)[0]["action"], "example")
                with open(path, "ab") as f:
                    f.write(b"broken\n")
                with self.assertRaises(audit.Refused):
                    audit.records(1)

    def test_mcp_deadlines(self):
        import time
        for method in ("initialize", "tools/call"):
            srv = object.__new__(mcp.Server)
            srv.name, srv.gone, srv.next_id = "test", "", 0
            srv.send, srv.take = Mock(), Mock(return_value=None)
            with self.assertRaises(mcp.Refused):
                srv.request(method, {}, 0.002)
            self.assertEqual(srv.send.call_count, 1 if method == "initialize" else 2)
        srv.take = Mock(return_value=({"id": "ask", "method": "elicitation/create"}, 50))
        srv._elicit = lambda p: time.sleep(0.02) or {"action": "accept"}
        srv.send.reset_mock()
        with self.assertRaises(mcp.Refused):
            srv.request("tools/call", {}, 0.01)
        self.assertEqual(srv.send.call_count, 2)
        self.assertNotIn("accept", str(srv.send.call_args_list))

    def test_tool_cache(self):
        with tempfile.TemporaryDirectory() as d, patch.object(mcp, "TOOLS_FILE", str(Path(d, "tools"))), \
                patch("spark.state_dir"):
            lines = ["srv%d\ttool%d\tr\t-\t%s" % (i, n, "a" * 78) for i in range(6) for n in range(128)]
            mcp.write_tools(lines)
            self.assertEqual(len(mcp.tool_lines(on_list=False)), len(lines))

    def test_terminal_error(self):
        partial = []
        with self.assertRaises(wire.BrainError):
            wire._reply_lines([b'data: {"choices":[{"delta":{"content":"{}"}}]}',
                               b'data: {"error":{"message":"failed"}}', b'data: [DONE]'],
                              "fixture", 2, partial.append, True)
        self.assertEqual(partial, ["{}"])

    def test_pages(self):
        srv = object.__new__(mcp.Server)
        srv.name, srv.caps = "fixture", {"resources": {}}
        first = {"resources": [], "nextCursor": "opaque"}
        last = {"resources": [{"uri": "test://rows", "name": "rows"}]}
        srv.request = Mock(side_effect=[first, last])
        self.assertEqual(srv.resources()[0][0], "test://rows")
        self.assertEqual(srv.request.call_args.args[1], {"cursor": "opaque"})
        for end in (first, {}, {"resources": [None]}, {"resources": [], "nextCursor": 4}):
            srv.request = Mock(side_effect=[first, end])
            with self.assertRaises(mcp.Refused):
                srv.resources()


if __name__ == "__main__":
    unittest.main()
