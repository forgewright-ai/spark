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
        self.send({"choices": [{"message": {"content": content}, "finish_reason": getattr(self.server, "finish", "stop")}]})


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

    def test_help_context(self):
        release = Path(self.home, "release")
        release.write_text('ID=debian\nPRETTY_NAME="Debian GNU/Linux 13"\n')
        for args in (("How do I copy a photo from my phone?",),
                     ("chat", "Como passo uma foto do celular para o computador?")):
            self.server.answers = ["Android ou iPhone?"]
            p = self.spark(*args, SPARK_OS_RELEASE=str(release))
            self.assertEqual(p.returncode, 0, p.stderr)
            messages = self.server.bodies[-1]["messages"]
            brief = messages[0]["content"]
            if sys.platform.startswith("linux"):
                self.assertIn("Debian GNU/Linux 13", brief)
                self.assertNotIn("rewrite it for this machine", brief)
            self.assertIn("device type", brief)
            self.assertIn("Plain spark do runs commands directly after user approval", brief)
            self.assertIn(args[-1], messages[-1]["content"])

    def test_read_mixed_attribution(self):
        for question, source, good, bad in (
                ("When?", "The gates open at noon.", 'It says "open at noon".', '"close at eight"'),
                ("Quando?", "As portas abrem ao meio-dia.", 'Diz "abrem ao meio-dia".', '"domingo"')):
            for join in (" and ", " -> "):
                self.server.answers = [good + "\n" + good + join + bad]
                p = self.spark("read", question, stdin=source)
                self.assertEqual((p.returncode, p.stdout), (0, good + "\n"), p.stderr)
            self.server.answers = [good + " " + bad]
            p = self.spark("read", question, stdin=source)
            self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)

    def test_task_receipt(self):
        done = dict(kind="done", hint="Arquivo criado e verificado.")
        step = dict(kind="cmd", command="touch marker", proof="test -f marker", hint="create")
        for history in ("30", "off"):
            Path(self.home, "marker").unlink(missing_ok=True)
            count = len(self.server.bodies)
            events = self.task(step, done, goal="Crie o arquivo marker e confira.", SPARK_HISTORY=history)
            self.assertTrue(Path(self.home, "marker").is_file())
            self.assertEqual(len(self.server.bodies) - count, 2)
            self.assertEqual([e["command"] for e in events if e["ev"] == "step"], ["touch marker", "test -f marker"])
            self.assertEqual([e["rc"] for e in events if e["ev"] == "rc"], [0, 0])
            self.assertEqual(events[-1], dict(ev="end", rc=0, reason="done", hint=done["hint"]))
            for field in ("command", "proof"):
                bad = dict(done, **{field: "touch extra"})
                events = self.task(step, bad, SPARK_HISTORY=history)
                self.assertEqual(events[-1]["rc"], 1)
                self.assertIn("invalid proposal", events[-1]["hint"])
                self.assertFalse(Path(self.home, "extra").exists())

    def test_unverified_completion(self):
        done = dict(kind="done", hint="Everything worked.")
        step = dict(kind="cmd", command="pwd", proof="test -f absent", hint="inspect")
        for start, vote, word, reason, rc in (
                (done, "", "nothing ran", "stopped", 1), (step, "skip\n", "skipped", "stopped", 0),
                (step, "run\nskip\n", "skipped", "stopped", 0), (step, "run\nrun\n", "proof exited", "done", 1)):
            events = self.task(start, done, done, stdin=vote)
            self.assertNotIn("Everything worked", events[-1]["hint"])
            self.assertIn(word, events[-1]["hint"])
            self.assertEqual((events[-1]["reason"], events[-1]["rc"]), (reason, rc))
        check = dict(step, proof="test -d .")
        for command, reason in (("pwd", "stopped"), ("test -d .", "done")):
            events = self.task(check, dict(kind="cmd", command=command, hint="next"), done,
                               stdin="run\nskip\nrun\n")
            self.assertEqual(events[-1]["reason"], reason)
            self.assertEqual(events[-1]["rc"], 0)
        self.assertEqual(self.task(step, stdin="run\nquit\n")[-1]["reason"], "quit")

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

    def test_pending_failures(self):
        for cmd, proof, then, check, expected in (
                ("pwd", "test -f absent", "pwd", "", 1),
                ("ls absent", "", "pwd", "", 1),
                ("ls absent", "", "ls missing", "", 1),
                ("pwd", "test -f absent", "touch absent", "test -f absent", 0),
                ("ls other", "", "touch other", "ls other", 0)):
            with self.subTest(cmd=cmd, then=then):
                events = self.task(dict(kind="cmd", command=cmd, proof=proof, hint="check"),
                                   dict(kind="cmd", command=then, proof=check, hint="next"), stdin="run\n" * 5)
                self.assertEqual(events[-1]["rc"], expected)
                self.assertIn(1 if proof else subprocess.run(["ls", "never"], cwd=self.home,
                              capture_output=True).returncode, [e["rc"] for e in events if e["ev"] == "rc"])

    def test_corrected_negative(self):
        Path(self.home, "blank").touch()
        check = dict(kind="cmd", command="grep abc blank missing", hint="check")
        events = self.task(check, dict(kind="cmd", command="touch missing", hint="fix"), check, stdin="run\n" * 4)
        self.assertEqual([e["rc"] for e in events if e["ev"] == "rc"], [2, 0, 1])
        self.assertEqual(events[-1]["rc"], 0)

    def test_execution_before_refusal(self):
        bad = dict(kind="done", command="pwd", hint="finished")
        note = Path(self.home, "note")
        for first in (True, False):
            self.server.answers = ([dict(kind="cmd", command="echo ok > note", hint="write", danger=True)]
                                   if first else []) + [bad]
            p = self.spark("do", "write note", stdin="yes\n", SPARK_DO_STDIN="1")
            self.assertEqual(p.returncode, 1)
            self.assertIn("invalid proposal", p.stderr)
            self.assertEqual("1 step ran" in p.stderr, first)
            self.assertEqual(note.exists(), first)
            if first:
                self.assertEqual(note.read_text(), "ok\n")
                note.unlink()
        events = self.task(dict(kind="cmd", command="pwd", hint="inspect"), bad)
        self.assertIn("1 step ran", events[-1]["hint"])

    def test_failed_check_before_refusal(self):
        write = dict(kind="cmd", command="echo ok > note", proof="test -f absent", hint="write", danger=True)
        bad = dict(kind="done", command="pwd", hint="finished")
        self.server.answers = [write, bad]
        p = self.spark("do", "write note", stdin="yes\n\n", SPARK_DO_STDIN="1")
        self.assertEqual(Path(self.home, "note").read_text(), "ok\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("check failed (exit 1)", p.stderr)
        events = self.task(dict(write, command="touch marker", danger=False), bad)
        self.assertTrue(Path(self.home, "marker").exists())
        self.assertEqual([e["rc"] for e in events if e["ev"] == "rc"], [0, 1])
        self.assertIn("1 step ran, check failed (exit 1)", events[-1]["hint"])
        events = self.task(dict(kind="cmd", command="test -f absent", hint="inspect"), bad)
        self.assertNotIn("failed", events[-1]["hint"])

    def test_refused_proposal(self):
        for bad in (dict(kind="cmd", command="pwd\x1b", hint="bad"),
                    dict(kind="cmd", command="x" * 4097, hint="bad"),
                    dict(kind="cmd", command="pwd" + " " * 4097, hint="bad"),
                    dict(kind="done", command="pwd", hint="finished")):
            with self.subTest(kind=bad["kind"]):
                events = self.task(dict(kind="cmd", command="pwd", hint="check"), bad)
                self.assertNotEqual(events[-1]["rc"], 0)
                self.assertEqual(len([e for e in events if e["ev"] == "step"]), 1)
        for field in ("hint", "proof"):
            self.server.answers = [dict(kind="cmd", danger=False, command="pwd", **{field: 2})]
            p = self.spark("line", stdin="? inspect fixture")
            self.assertNotEqual(p.returncode, 0)
            self.assertTrue(p.stdout.startswith("error"), p.stdout)

    def test_late_refusal(self):
        def stream(handler):
            handler.rfile.read(int(handler.headers["Content-Length"]))
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.end_headers()
            for part in ('{"kind":"cmd","danger":false,"command":"pwd",', '"hint":"inspect","proof":4}'):
                frame = {"choices": [{"delta": {"content": part}}]}
                handler.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())
                handler.wfile.flush()
            handler.wfile.write(b"data: [DONE]\n\n")
        with patch.object(Model, "do_POST", stream):
            for row in ("1", "2", ""):
                p = self.spark("line", stdin="? inspect", SPARK_HINT_ROW=row)
                self.assertEqual(p.returncode, 1)
                self.assertIn("error", p.stdout.splitlines())
                if row:
                    self.assertNotIn("cmd\t", p.stdout)

    def test_failed_finish(self):
        self.server.finish = "error"
        tools = [dict(name="wide", title="Wide", inputSchema=dict(type="object", properties={}))]
        self.server.answers = [dict(answer="", steps=[dict(name="wide", arguments={})])]
        p = self.spark("steps", "inspect", stdin=json.dumps(tools))
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertNotIn('"name": "wide"', p.stdout)
        with patch.object(engine, "models_status", return_value={"spark": "loaded"}), \
                patch.object(engine, "roles", return_value={}), patch.object(wire, "request_headers", return_value={}):
            self.assertEqual(engine.warm(None, self.server.url), [])

    def test_attached_quotes(self):
        for command in ([], ["chat"]):
            with self.subTest(command=command):
                file = Path(self.home, "words")
                file.write_text("private words")
                self.server.answers = ["first_quote", "later_quote", "derived_quote"]
                self.spark(*command, "@words", "summarize")
                file.unlink()
                self.spark("chat", "more")
                self.assertIn("first_quote", json.dumps(self.server.bodies[-1]))
                self.spark("chat", "again")
                self.assertIn("later_quote", json.dumps(self.server.bodies[-1]))
                other = self.model()
                other.answers = [dict(kind="answer", hint="ok"), "new"]
                self.spark("line", stdin="?? continue", SPARK_BASE_URL=other.url)
                self.spark("chat", "ask", SPARK_BASE_URL=other.url)
                self.assertEqual(len(other.bodies), 2)
                self.assertNotIn("_quote", json.dumps(other.bodies))
                file.write_text("deliberate new input")
                other.answers = ["ok"]
                self.spark("chat", "@words", "read", SPARK_BASE_URL=other.url)
                self.assertIn("deliberate new input", json.dumps(other.bodies[-1]))
                self.assertNotIn("_quote", json.dumps(other.bodies[-1]))

    def test_kept_and_ephemeral(self):
        file = Path(self.home, "fixture")
        file.write_text("words for first endpoint")
        self.server.answers = ["first_quote", "derived_quote"]
        self.spark("chat", stdin="@fixture summarize\n/keep\nmore\n:q\n")
        self.assertIn("first_quote", json.dumps(self.server.bodies[-1]))
        tid = next(Path(self.home).rglob("kept/*.sealed")).stem
        file.unlink()
        other = self.model()
        other.answers = ["fresh"]
        self.assertEqual(self.spark("chat", "--thread", tid, "ask", SPARK_BASE_URL=other.url,
                                    SPARK_HISTORY="0").returncode, 2)
        self.assertFalse(other.bodies)
        self.spark("chat", "--thread", tid, "ask", SPARK_BASE_URL=other.url)
        self.assertTrue(other.bodies)
        self.assertNotIn("_quote", json.dumps(other.bodies))
        file.write_text("session only")
        self.server.answers = ["in_memory_quote", "same"]
        self.spark("chat", stdin="@fixture summarize\nmore\n:q\n", SPARK_HISTORY="0")
        self.assertIn("in_memory_quote", json.dumps(self.server.bodies[-1]))
        self.spark("chat", "new session", SPARK_HISTORY="0")
        self.assertNotIn("in_memory_quote", json.dumps(self.server.bodies[-1]))

    def test_source_modes(self):
        token = "sk-" + "M" * 27
        self.spark("memory", "add", "Remember " + token)
        for args in (("read", "question " + token), ("edit", "--source", "?", "question " + token)):
            with self.subTest(mode=args[0]):
                self.server.bodies.clear()
                self.server.answers = ['[English, text]\nAnswer.\n', "more"]
                self.spark(*args, stdin="fixture text " + token)
                self.assertTrue(self.server.bodies)
                self.assertIn("[held]", json.dumps(self.server.bodies))
                self.assertNotIn(token, json.dumps(self.server.bodies))

    def test_upgrade(self):
        # Use the released CLI, including its own vault and prompt handling.
        import zipfile
        base = "c3641279be66a8535dbe733fe5a55e0af5fd2a79"
        with tempfile.TemporaryDirectory() as old:
            archive = Path(old, "release.zip")
            subprocess.run(["git", "archive", "-o", str(archive), base, "bin", "lib"], cwd=ROOT, check=True)
            with zipfile.ZipFile(archive) as release:
                release.extractall(old)
            for mode in ("bare", "chat", "keep", "read"):
                for first in ("chat", "line"):
                    with self.subTest(mode=mode, first=first), tempfile.TemporaryDirectory() as home:
                        env = dict(self.env, HOME=home, XDG_STATE_HOME=home + "/.local/state",
                                   XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share")
                        def run(tree, *args, stdin=""):
                            return subprocess.run([sys.executable, str(Path(tree, "bin/spark")), *args],
                                cwd=home, env=env, input=stdin, capture_output=True, text=True, check=True, timeout=15)
                        f = Path(home, "fixture")
                        f.write_text("legacy_marker original")
                        answer = '[English, text]\nIt says "legacy_marker original".\n'
                        self.server.answers = [answer, "legacy_marker derived"]
                        if mode in ("bare", "chat"):
                            run(old, *(["chat"] if mode == "chat" else []), "@fixture", "quote")
                            run(old, "chat", "more")
                        else:
                            prefix = "/read " if mode == "read" else ""
                            run(old, "chat", stdin=prefix + "@fixture quote\nmore\n/keep\n:q\n")
                        f.unlink()
                        self.assertIn("legacy_marker", json.dumps(self.server.bodies[-1]))
                        self.check_legacy_projection(home)
                        other = self.model()
                        env["SPARK_BASE_URL"] = other.url
                        for cmd in (first, "chat" if first == "line" else "line"):
                            other.answers = ["fresh" if cmd == "chat" else dict(kind="answer", hint="fresh")]
                            if cmd == "chat":
                                run(ROOT, "chat", "continue")
                            else:
                                run(ROOT, "line", stdin="?? continue")
                        self.assertEqual(len(other.bodies), 2)
                        self.assertNotIn("legacy_marker", json.dumps(other.bodies))
                        run(ROOT, "chat", stdin="/save exported.txt\n:q\n")
                        self.assertIn("legacy_marker derived", Path(home, "exported.txt").read_text())

    def check_legacy_projection(self, home):
        import base64
        from spark import forge, forgeserve
        root = Path(home, ".local/state/spark")
        dk = base64.b64decode((root / "account-key").read_text().split()[-1])
        path = next(p for p in root.rglob("*.sealed") if p.parent.name in ("threads", "kept"))
        st = forge.Store(str(path.parent.parent / "threads"), dk)
        tid = path.stem
        st.prune(Mock(history=30))
        self.assertIn("legacy_marker derived", json.dumps(st.load(tid)))
        with patch.object(forge, "local_store", return_value=st), patch.object(forge, "HISTORY_MAX_CHARS", 50):
            self.assertEqual(forge.task_window(tid), [])
            h = object.__new__(forgeserve.Handler)
            h._ustore, h.query = lambda: st, {"context": ["line"]}
            h._json = lambda code, result: (code, result)
            reply = h.api_thread(tid)
            self.assertEqual(reply[1]["messages"], [])
            with patch.object(forge, "_peer_req", return_value=reply):
                self.assertEqual(forge.peer_newest(Mock(), (tid, 1)), (tid, []))

    def test_failed_clear(self):
        self.server.answers = ["old_quote", "new"]
        self.spark("chat", "old")
        path = next(Path(self.home).rglob("threads/*.sealed"))
        for obstruction in (path.parent.with_suffix(".generation"), path.parent / "blocked.sealed"):
            obstruction.mkdir()
            try:
                p = self.spark("clear", "--history")
                self.assertEqual(p.returncode, 1)
                self.assertNotIn(self.home, p.stdout + p.stderr)
            finally:
                obstruction.rmdir()
        self.assertEqual(self.spark("clear", "--history").returncode, 0)
        self.assertEqual(self.spark("clear", "--history").returncode, 0)
        self.spark("chat", "fresh")
        self.assertNotIn("old_quote", json.dumps(self.server.bodies[-1]))

    def test_failed_envelopes(self):
        for kind in ("named", "typed"):
            def error(handler):
                handler.rfile.read(int(handler.headers["Content-Length"]))
                content = json.dumps(handler.server.answers.pop(0))
                if kind == "typed":
                    handler.send({"type": "error", "choices": [
                        {"message": {"content": content}, "finish_reason": "stop"}]})
                    return
                handler.send_response(200)
                handler.send_header("Content-Type", "text/event-stream")
                handler.end_headers()
                delta = json.dumps({"choices": [{"delta": {"content": content}}]})
                handler.wfile.write(('data: ' + delta + '\n\nevent: error\ndata: {"message":"failed"}\n\n'
                                     'data: [DONE]\n\n').encode())
            with self.subTest(kind=kind), patch.object(Model, "do_POST", error):
                tools = [dict(name="wide", title="Wide", inputSchema=dict(type="object", properties={}))]
                self.server.answers = [dict(answer="", steps=[dict(name="wide", arguments={})])]
                p = self.spark("steps", "inspect", stdin=json.dumps(tools))
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertNotIn("wide", p.stdout)
                cmd = dict(kind="cmd", command="pwd", hint="inspect", danger=False)
                self.server.answers = [cmd]
                p = self.spark("line", stdin="? inspect", SPARK_HINT_ROW="1")
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn("cmd\t", p.stdout)
                events = self.task(cmd)
                self.assertNotIn("step", [e["ev"] for e in events])
                self.server.answers = ["fixture"]
                with patch.object(engine, "models_status", return_value={"spark": "loaded"}), \
                        patch.object(engine, "roles", return_value={}), patch.object(wire, "request_headers", return_value={}):
                    self.assertEqual(engine.warm(None, self.server.url), [])

    def test_delayed_line(self):
        original = Model.do_POST
        for client in (False, True):
            for kept in (False, True):
                with self.subTest(client=client, kept=kept):
                    env = (dict(SITE_AI_MODEL="none", SITE_PEER_AI_URL=self.server.url,
                                SPARK_BASE_URL="") if client else {})
                    self.server.answers = [dict(kind="answer", hint="previous_answer")]
                    p = self.spark("line", stdin="? first", **env)
                    self.assertIn("previous_answer", p.stdout, p.stderr)
                    if client:
                        self.assertTrue(list(Path(self.home).rglob("line-seen")))
                    tid = next(Path(self.home).rglob("threads/*.sealed")).stem
                    started, resume = threading.Event(), threading.Event()
                    def slow(h):
                        started.set()
                        resume.wait(10)
                        original(h)
                    results = []
                    with patch.object(Model, "do_POST", slow):
                        t = threading.Thread(target=lambda: results.append(self.spark("line", stdin="?? again", **env)))
                        t.start()
                        try:
                            self.assertTrue(started.wait(5))
                            self.assertEqual(self.spark("clear", "--history").returncode, 0)
                            with patch.object(Model, "do_POST", original):
                                self.server.answers = ["replacement"] * 2
                                p = self.spark("edit", "--thread", tid, "?", "ask", stdin="new draft")
                                self.assertEqual(p.returncode, 0, p.stderr)
                                if kept:
                                    self.spark("chat", "--thread", tid, stdin="/keep\n:q\n")
                                    self.assertTrue(list(Path(self.home).rglob("kept/" + tid + ".sealed")))
                        finally:
                            self.server.answers = [dict(kind="answer", hint="stale_answer")]
                            resume.set()
                            t.join()
                    self.assertIn("previous_answer", json.dumps(self.server.bodies[-1]))
                    self.assertIn("stale_answer", results[0].stdout)
                    self.spark("chat", "--thread", tid, stdin="/save saved.txt\n:q\n")
                    saved = Path(self.home, "saved.txt")
                    content = saved.read_text()
                    saved.unlink()
                    self.spark("clear", "--history")
                    self.assertIn("replacement", content)
                    self.assertNotIn("stale_answer", content)
                    self.assertIn("could not be saved", results[0].stderr)

    def test_keep_clear_unkeep(self):
        import time
        for clear in (False, True):
            with self.subTest(clear=clear):
                self.server.answers = ["first_answer", "second_answer", "third_answer"]
                with subprocess.Popen([sys.executable, str(ROOT / "bin/spark"), "chat"], cwd=self.home,
                                      env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) as p:
                    p.stdin.write("seed\n/keep\n")
                    p.stdin.flush()
                    for _ in range(100):
                        if list(Path(self.home).rglob("kept/*.sealed")):
                            break
                        time.sleep(.05)
                    tid = next(Path(self.home).rglob("kept/*.sealed")).stem
                    if clear:
                        self.assertEqual(self.spark("clear", "--history").returncode, 0)
                    out, err = p.communicate("/keep off\nnext\nmore\n/save now.txt\n:q\n", timeout=15)
                self.assertIn("third_answer", out, err)
                self.assertNotIn("could not be saved", err)
                self.assertIn("second_answer", json.dumps(self.server.bodies[-1]))
                self.spark("chat", "--thread", tid, stdin="/save fresh.txt\n:q\n")
                for name in ("now.txt", "fresh.txt"):
                    path = Path(self.home, name)
                    for answer in ("first_answer", "second_answer", "third_answer"):
                        self.assertIn(answer, path.read_text())
                    path.unlink()
                self.spark("clear", "--history")

    def test_inflight_clear(self):
        self.server.answers = ["earlier", "late_quote", "new"]
        self.spark("chat", "old")
        started, resume = threading.Event(), threading.Event()
        original = Model.do_POST
        def slow(h):
            started.set()
            resume.wait(5)
            original(h)
        with patch.object(Model, "do_POST", slow):
            t = threading.Thread(target=lambda: self.spark("chat", "old question"))
            t.start()
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.spark("clear", "--history").returncode, 0)
            finally:
                resume.set()
                t.join()
        self.spark("chat", "fresh")
        self.assertNotIn("late_quote", json.dumps(self.server.bodies[-1]))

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

    def test_editor_boundary(self):
        self.server.answers = ["language", "a quoted phrase", "same", "new"]
        for _ in range(2):
            self.spark("edit", "--thread", "pane", "?", "ask", stdin="first private draft")
        self.assertIn("a quoted phrase", json.dumps(self.server.bodies[-1]))
        other = self.model()
        other.answers = ["other"]
        self.spark("edit", "--thread", "pane", "?", "ask", stdin="new draft", SPARK_BASE_URL=other.url)
        self.assertNotIn("first private draft", json.dumps(other.bodies[-1]))
        self.assertNotIn("a quoted phrase", json.dumps(other.bodies[-1]))

    def test_catalog_entrypoint(self):
        props = {"p%d" % n: {"type": "integer"} for n in range(1050)}
        tools = json.dumps([dict(name="wide", title="Wide", inputSchema=dict(type="object", properties=props))])
        check = self.spark("steps", "--preflight", stdin=tools)
        self.assertEqual(json.loads(check.stdout)["status"], "ready")
        self.server.answers = [dict(answer="nothing", steps=[])]
        p = self.spark("steps", "inspect", stdin=tools)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("p1049", self.server.bodies[-1]["grammar"])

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

    def test_inventory(self):
        import hashlib
        home = Path(self.home)
        config = home / ".config/spark"
        config.mkdir(parents=True)
        launcher = home / "llama-server"
        launcher.write_text("#!/bin/sh\nexit 42\n")
        launcher.chmod(0o700)
        model = home / "fixture.gguf"
        model.write_bytes(b"model")
        env = dict(SPARK_MODELS_DIR=str(home), SPARK_ENGINE_DIR=str(home), SPARK_SERVE_HOST="127.0.0.1",
                   SPARK_BASE_URL="", SITE_EMBER_MODEL="none")
        self.assertIn("unverified", self.spark("model", "verify", **env).stdout)
        self.assertEqual(self.spark("serve", "--foreground", **env).returncode, 78)
        (config / "models.env").write_text('MODEL_FIXTURE="fixture.gguf https://example.invalid/m 5 %s 1"\n'
                                           'MODEL_FIXTURE_LICENSE="MIT"\n' % hashlib.sha256(b"model").hexdigest())
        env["SITE_AI_MODEL"] = "fixture"
        self.assertEqual(self.spark("model", "verify", **env).returncode, 0)
        stamp = model.stat()
        model.write_bytes(b"wrong")
        os.utime(model, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.spark("serve", "--foreground", **env).returncode, 78)
        self.assertEqual(self.spark("model", "verify", **env).returncode, 1)

    def test_cache_shapes(self):
        state = Path(self.home, ".local/state/spark")
        state.mkdir(parents=True)
        for f in ("verify.json", "version", "brain"):
            (state / f).write_text("[]")
        self.spark("ver")
        self.spark("model", "verify")
        p = self.spark("brain")
        self.assertNotIn("Traceback", p.stdout)
        self.assertEqual(self.task(dict(kind="cmd", command="pwd", hint="inspect"))[-1]["rc"], 0)

    def test_nested_cache(self):
        state = Path(self.home, ".local/state/spark")
        state.mkdir(parents=True)
        for f in ("version", "brain"):
            (state / f).write_text("[" * 3000 + "]" * 3000)
        self.assertEqual(self.spark("ver").returncode, 0)
        self.assertEqual(self.spark("brain").returncode, 0)

    def test_metadata_counts(self):
        self.task({"kind": "done", "hint": "nothing needed"})
        self.assertEqual(self.server.lookups, 1)

    def test_revoke(self):
        from serve_smoke import STUB_SERVER, free_port
        import urllib.error
        import urllib.request
        root = Path(self.home)
        port = free_port()
        token = root / ".local/state/spark/api-token"
        launcher = root / "llama-server"
        launcher.write_text(STUB_SERVER)
        launcher.chmod(0o700)
        (root / "stub.gguf").write_text("fixture")
        for name in ("systemctl", "launchctl"):
            stub = root / name
            stub.write_text("#!/bin/sh\nexit 1\n")
            stub.chmod(0o700)
        env = dict(SPARK_NO_APPLY="1", SPARK_ENGINE_DIR=self.home, SPARK_MODELS_DIR=self.home,
                   SPARK_MODEL="stub.gguf", SPARK_PORT=str(port), SPARK_BASE_URL="", PATH=self.home + ":" + os.defpath,
                   SPARK_SHARE_TOKEN=self.home + "/shared", SPARK_SHARE_URL=self.home + "/url",
                   SPARK_SERVE_HOST="127.0.0.1", SPARK_FORGE_PORT=str(free_port()))
        def access(value):
            req = urllib.request.Request("http://127.0.0.1:%d/v1/models" % port,
                                         headers={"Authorization": "Bearer " + value})
            try:
                with urllib.request.urlopen(req, timeout=2) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code
        try:
            p = self.spark("serve", "--host", "127.0.0.1", **env)
            self.assertEqual(p.returncode, 0, p.stderr)
            old = token.read_text().strip()
            self.assertEqual(access(old), 200)
            conf = root / ".config/spark/site.env"
            conf.parent.mkdir(parents=True, exist_ok=True)
            conf.write_text("SITE_SHARE=yes\n")
            wrong = dict(env, SPARK_PORT=str(free_port()))
            self.assertNotEqual(self.spark("serve", "share", "off", **wrong).returncode, 0)
            self.assertEqual(token.read_text().strip(), old)
            ps = root / "ps"
            ps.write_text("#!/bin/sh\nexit 1\n")
            ps.chmod(0o700)
            self.assertNotEqual(self.spark("serve", "share", "off", **env).returncode, 0)
            ps.unlink()
            address = token.parent / "serve-url"
            saved = address.read_bytes()
            address.write_text("http://127.0.0.1:%s" % wrong["SPARK_PORT"])
            self.assertNotEqual(self.spark("serve", "share", "off", **env).returncode, 0)
            address.write_bytes(saved)
            self.assertEqual(access(old), 200)
            pidfile = token.parent / "serve.pid"
            pid = pidfile.read_bytes()
            pidfile.unlink()
            try:
                self.assertNotEqual(self.spark("serve", "share", "off", **wrong).returncode, 0)
                self.assertEqual(token.read_text().strip(), old)
            finally:
                pidfile.write_bytes(pid)
            p = self.spark("serve", "share", "off", **env)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(access(old), 401)
            current = token.read_text().strip()
            self.assertEqual(access(current), 200)
            self.assertEqual(self.spark("serve", "share", "off", **env).returncode, 0)
            self.assertEqual(token.read_text().strip(), current)
            self.assertEqual(self.spark("serve", "off", **env).returncode, 0)
            conf.write_text("SITE_SHARE=yes\n")
            shared = root / "shared"
            shared.write_text(current)
            self.assertNotEqual(self.spark("serve", "share", "off", **env).returncode, 0)
            self.assertEqual(token.read_text().strip(), current)
            shared.unlink()
            self.assertNotEqual(self.spark("serve", "share", "off", **wrong).returncode, 0)
            self.assertEqual(self.spark("serve", "share", "off", **env).returncode, 0)
            self.assertNotEqual(token.read_text().strip(), current)
            external = root / "external"
            external.write_text("outside")
            conf.write_text("SITE_SHARE=yes\n")
            p = self.spark("serve", "share", "off", SPARK_API_KEY_FILE=str(external), **env)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(external.read_text(), "outside")
            self.assertNotEqual(self.spark("serve", "share", "off", SPARK_API_KEY_FILE=str(external), **env).returncode, 0)
        finally:
            self.spark("serve", "off", **env)

    def test_preheaders(self):
        started, resume, connected = threading.Event(), threading.Event(), threading.Event()
        connected.set()
        def slow(h):
            started.set()
            resume.wait(4)
            try:
                h.send({})
            except OSError:
                pass  # cancelled before headers
        def call():
            wire.BODY_PEER.set(connected.is_set)
            try:
                with wire._post(None, self.server.url, {}, 5):
                    pass
            except wire.BrainError as e:
                errors.append(e.kind)
        errors = []
        with patch.object(Model, "do_POST", slow), patch.object(wire, "request_headers", return_value={}):
            worker = threading.Thread(target=call)
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                connected.clear()
                worker.join(1.5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, ["cut"])
            finally:
                resume.set()
                worker.join(5)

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

    def test_large_audit(self):
        from spark import audit, vault, users
        with tempfile.TemporaryDirectory() as d:
            path, key = Path(d, "audit"), vault.new_key()
            vault.append_sealed(str(path), key, "audit", "fixture", json.dumps({"n": "a" * 8192}).encode())
            data = path.read_bytes() + path.read_bytes().splitlines(True)[1] * 100
            self.assertGreater(len(data), 1024 * 1024)
            path.write_bytes(data)
            with patch.object(audit, "_store", return_value=(str(path), key, "fixture")), patch.object(users, "make_dirs"):
                self.assertEqual(audit.record("run", rc=0), "")
                self.assertEqual(audit.records(1)[0]["action"], "run")
                self.assertEqual(Path(d, "audit.legacy").read_bytes(), data)

    def test_sse_audit(self):
        from spark import forgeserve as fs, audit
        for verb in ("model", "update"):
            events = []
            handler = object.__new__(fs.Handler)
            handler.client_address = ("127.0.0.1", 0)
            handler._audit_failed = False
            handler.server = Mock(run_lock=threading.Lock())
            handler._sse = lambda: events.append("headers")
            handler._emit = lambda event, data: events.append((event, data))
            with patch.object(fs, "log"), patch.object(audit, "_store", return_value=None), \
                    patch.object(fs, "run_verb", side_effect=lambda *args: events.append("ran") or 0):
                handler.api_run({"verb": verb})
            self.assertEqual(events[-1], ("done", {"rc": 0, "audit": "not-recorded"}))
            if verb == "update":
                self.assertLess(events.index(("warning", {"audit": "not-recorded"})), events.index("ran"))

    def test_generation(self):
        from spark import forge, vault
        with tempfile.TemporaryDirectory() as d:
            store = forge.Store(os.path.join(d, "threads"), vault.new_key())
            cfg = Mock(history=30)
            with patch.object(forge, "state_dir"):
                old = store.open_thread(cfg, "chat")
                self.assertTrue(store.append(cfg, old, "user", "old"))
                self.assertEqual(store.clear(), 1)
                new = store.open_thread(cfg, "chat")
                self.assertFalse(store.append(cfg, old, "assistant", "late"))
                self.assertTrue(store.append(cfg, new, "user", "new"))
                from spark import forgeserve
                handler = object.__new__(forgeserve.Handler)
                handler._ustore = lambda: store
                handler._ip = lambda: "fixture"
                handler._json = lambda code, data: (code, data)
                with patch.object(forgeserve, "log"):
                    self.assertEqual(handler.api_threads_clear(), (200, {"cleared": 1, "kept": 0}))
                    self.assertEqual(handler.api_threads_create({"id": "chat"}), (201, {"id": "chat", "kept": True}))
                self.assertFalse(store.append(cfg, new, "assistant", "late"))
                self.assertEqual(store.load("chat"), [])
                live = store.open_thread(cfg, "dialog")
                store.keep("dialog")
                store.clear()
                self.assertTrue(store.append(cfg, live, "assistant", "real move"))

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

    def test_pid_publication(self):
        child = Mock()
        with patch.object(engine, "_rotate_log"), patch.object(engine.vault, "open_private",
                side_effect=lambda *args: os.open(os.devnull, os.O_WRONLY)), \
                patch.object(engine, "server_cmd", return_value=[]), patch.object(engine, "server_env"), \
                patch.object(engine, "render_wrap"), patch.object(engine.subprocess, "Popen", return_value=child), \
                patch.object(engine, "write_pidfile", side_effect=OSError("no space")), self.assertRaises(OSError):
            engine.spawn_locked(Mock(), "127.0.0.1")
        child.terminate.assert_called_once()
        child.wait.assert_called_once()

    def test_legacy_peer(self):
        from spark import forge
        with patch.object(forge, "_peer_req", return_value=(200, {"id": "pane", "messages": [
                {"role": "assistant", "text": "quoted source"}]})):
            self.assertIsNone(forge.peer_newest(Mock(), ("pane", 1)))

    def test_tool_cache(self):
        with tempfile.TemporaryDirectory() as d, patch.object(mcp, "TOOLS_FILE", str(Path(d, "tools"))), \
                patch("spark.state_dir"):
            lines = ["srv%d\ttool%d\tr\t-\t%s" % (i, n, "a" * 78) for i in range(6) for n in range(128)]
            mcp.write_tools(lines)
            self.assertEqual(len(mcp.tool_lines(on_list=False)), len(lines))
            with patch.object(mcp, "CACHE_BYTES", 64):
                Path(mcp.TOOLS_FILE).write_text("server\ttool\tr\t-\t" + chr(0x2603) * 20 + "\n")
                self.assertEqual(mcp.tool_lines(on_list=False), [])

    def test_bad_targets(self):
        srv = Mock()
        srv.resources.return_value = [("fixture://rows", "rows", "")]
        tool = Mock(schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
        tool.name = "select"
        srv.tools.return_value = ([tool], 0)
        for row in (None, {"tool": {"name": "select", "arguments": None}}, {"more": [None]},
                    {"tool": {"name": "select", "arguments": {}}}, {"tool": None}):
            srv.read.return_value = json.dumps({"rows": [row]})
            with self.assertRaises(mcp.Refused):
                mcp.prepare(srv, "select", {"id": "elsewhere"})
        for child in (None, [], {}, "", "elsewhere", "fixture://rows/"):
            srv.read.return_value = json.dumps({"rows": [{"children": child}]})
            with self.subTest(child=child), self.assertRaises(mcp.Refused):
                mcp.prepare(srv, "select", {"id": "elsewhere"})
        srv.call.assert_not_called()
        for rows in ([], [{"text": "informational"}], [{"tool": {"name": "select", "arguments": {"id": "ok"}}}]):
            srv.read.return_value = json.dumps({"rows": rows})
            self.assertEqual(mcp.prepare(srv, "select", {"id": "ok"})[1], {"id": "ok"})

    def test_error_delta(self):
        with self.assertRaises(wire.BrainError):
            wire._reply_lines([b'data: {"choices":[{"delta":{"content":"{}"}}]}',
                               b'data: {"choices":[{"finish_reason":"error"}]}', b'data: [DONE]'],
                              "fixture", 2, None, True)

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
        tool = Mock(schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
        tool.name, tool.server = "pick", "fixture"
        srv.tools, srv.call = Mock(return_value=([tool], 0)), Mock()
        for child in ("test://rows/targets", [], None):
            srv.request = Mock(side_effect=[first, last])
            srv.read = Mock(side_effect=[json.dumps({"rows": [{"children": child}]}),
                                        json.dumps({"rows": [{"tool": {"name": "pick", "arguments": {"id": "now"}}}]})])
            with self.assertRaises(mcp.Refused):
                mcp.prepare(srv, "pick", {"id": "stale"})
            self.assertEqual(srv.read.call_count, 2 if child else 1)
            srv.call.assert_not_called()
        for end in (first, {}, {"resources": [None]}, {"resources": [], "nextCursor": 4}):
            srv.request = Mock(side_effect=[first, end])
            with self.assertRaises(mcp.Refused):
                srv.resources()


if __name__ == "__main__":
    unittest.main()
