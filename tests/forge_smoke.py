#!/usr/bin/env python3
# spark tests/forge_smoke.py -- `spark forge` against smoke.py's stub
# llama-server, hermetic: loopback only, a throwaway HOME, stub service
# managers. The forge's upstream resolves through a serve-url file that
# names the stub, so no engine and no model are needed.

import hashlib
import http.client
import io
import json
import os
import re
import shutil
import signal
import ssl
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SPARK = os.path.join(REPO, "bin", "spark")
sys.path.insert(0, HERE)
import smoke  # noqa: E402  -- the stub llama-server
import forge_probe  # noqa: E402  -- contract 9's gates, asked from the wire

SEEN = {}                 # what the stub saw last: headers and body
# the foreground forge runs with do.STEP_TIMEOUT set to this (the module
# constant, patched in the forge's own process before bin/spark runs), so
# a hanging /api/do/run step is cut in seconds, not do's 120
STEP_TIMEOUT = 2
# and forge.KEEP_MAX to this, so a user's kept threads reach the cap in
# a handful of requests, not two thousand
KEEP_MAX = 6
FORGE_WRAP = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); from spark import do, forge; "
              "do.STEP_TIMEOUT = %d; forge.KEEP_MAX = %d; sys.argv = sys.argv[2:]; "
              "runpy.run_path(sys.argv[0], run_name='__main__')" % (STEP_TIMEOUT, KEEP_MAX))


class Peek(smoke.Stub):
    """smoke's stub, remembering the request it answered."""

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        SEEN["auth"] = self.headers.get("Authorization", "")
        SEEN["body"] = json.loads(raw or b"{}")
        msgs = SEEN["body"].get("messages") or [{}]
        if SEEN["body"].get("stream") and "dripfeed" in (msgs[-1].get("content") or ""):
            return self.drip()
        if SEEN["body"].get("stream") and "timeoutfeed" in (msgs[-1].get("content") or ""):
            return self.quiet(empty="emptytimeoutfeed" in msgs[-1]["content"])
        if SEEN["body"].get("stream") and "cutfeed" in (msgs[-1].get("content") or ""):
            return self.cut()
        self.rfile = io.BytesIO(raw)
        smoke.Stub.do_POST(self)

    def drip(self):
        """One letter at a time, slowly, so a client can hang up
        mid-answer; the pipe breaking when it does is the point."""
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for _ in range(40):
                self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": "a"}}]}) + "\n\n").encode())
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def quiet(self, empty=False):
        """The Forge's 5 s read timeout expires after headers or content."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if not empty:
            self.wfile.write(b'data: {"choices":[{"delta":{"content":"half an "}}]}\n\n')
        self.wfile.flush()
        time.sleep(6)
        self.close_connection = True

    def cut(self):
        """Half a reply, then the wire dies: the upstream promises more
        bytes than it sends, so the read ends in a BrainError of kind
        cut with the partial already streamed."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", "40000")
        self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"half an "}}]}\n\n')
        self.wfile.flush()
        self.close_connection = True


RESERVED = set()     # ports a free_pair promised to a root listener: free_port never hands one out


def free_port():
    # a reserved port that comes back is held bound until another is found:
    # macOS hands the port just released out again to the very next bind, so
    # closing it and asking again spun forever on the runner (the 40-minute
    # cap of 2026-10-30)
    held = []
    try:
        while True:
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
            if p not in RESERVED:
                s.close()
                return p
            held.append(s)
    finally:
        for s in held:
            s.close()


def req(url, method, path, body=None, headers=None, timeout=10, observation=None):
    """(status, headers, bytes) over one HTTP/1.0-friendly connection; a
    Host header given here replaces the automatic one. The chat timing
    fixture passes a dict to capture client-observed SSE arrivals."""
    u = urllib.parse.urlsplit(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    try:
        started = time.monotonic() if observation is not None else None
        c.request(method, path, data, h)
        r = c.getresponse()
        if observation is not None:
            mime = r.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if r.status == 200 and mime == "text/event-stream":
                raw, timing = observe_chat(r, started)
                observation.update(timing)
                return r.status, dict(r.getheaders()), raw
            observation.update(outcome="not_sse", first_content_delta_ms=None, done_event_ms=None)
        return r.status, dict(r.getheaders()), r.read()
    finally:
        c.close()


def forge_log(state, want, secs=5):
    """forge.log's text once `want` holds of it, else as it is after
    `secs`: the page writes its lines from a thread of its own, a moment
    after the request that made them."""
    end = time.time() + secs
    while True:
        try:
            with open(os.path.join(state, "forge.log"), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            text = ""
        if want(text) or time.time() >= end:
            return text
        time.sleep(0.1)


def sse(raw):
    """[(event, data)] of an SSE body; data parsed as JSON when it is."""
    out = []
    for block in raw.decode("utf-8", errors="replace").split("\n\n"):
        ev, data = "message", []
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            d = "\n".join(data)
            try:
                d = json.loads(d)
            except ValueError:
                pass
            out.append((ev, d))
    return out


def observe_chat(response, started, clock=time.monotonic):
    """Time completed native chat SSE frames as read by the HTTP client.

    This is caller round-trip, not server token generation or browser paint.
    No answer text enters the timing record. EOF never dispatches a partial
    frame. The retained fixture body is bounded and used by the existing
    content assertions, not by the timing report.
    """
    body = bytearray()
    start, limit = 0, 1024 * 1024
    first = done = None
    terminal = None
    while True:
        line = response.readline(limit - len(body) + 1)
        if not line:
            break
        body.extend(line)
        if len(body) > limit:
            raise ValueError("chat observation exceeds the fixture byte limit")
        if line not in (b"\n", b"\r\n"):
            continue
        arrived = round(1000 * (clock() - started), 3)
        frame = bytes(body[start:]).replace(b"\r\n", b"\n")
        start = len(body)
        for event, data in sse(frame):
            if terminal is not None or not isinstance(data, dict):
                continue
            if event == "delta" and first is None:
                content = data.get("t")
                if isinstance(content, str) and content.strip():
                    first = arrived
            elif event == "done":
                terminal, done = "done", arrived
            elif event == "error":
                terminal = "error"
    outcome = terminal or "incomplete"
    if terminal == "done":
        outcome = "complete" if first is not None else "no_content"
    return bytes(body), {"outcome": outcome, "first_content_delta_ms": first, "done_event_ms": done}


def chat_observation_cases(ok):
    """A fake clock distinguishes open, empty, partial and complete frames."""
    def capture(parts):
        now = 10
        lines = iter(parts)

        class Response:
            def readline(self, _size):
                nonlocal now
                offset, line = next(lines, (0, b""))
                now += offset
                return line

        return observe_chat(Response(), now, clock=lambda: now)

    first_controls = [(0, b": connected\n"), (0, b"\n"), (0, b"event: queued\n"),
                      (0.1, b"data: {}\n"), (0, b"\n"), (0, b"event: delta\n"),
                      (0.1, b'data: {"t": "   "}\n'), (0, b"\n")]
    answer = [(0.1, b"event: delta\n"), (0, b'data: {"t": "fixture answer"}\n'), (0.1, b"\n")]
    terminal = [(0.2, b"event: done\n"), (0, b"data: {}\n"), (0.1, b"\n")]
    raw, timing = capture(first_controls + answer + terminal)
    ok(b"fixture answer" in raw and timing == {"outcome": "complete", "first_content_delta_ms": 400.0,
                                               "done_event_ms": 700.0},
       "chat timing: ignores control/whitespace and waits for a delivered content frame", timing)
    ok(capture(first_controls + terminal)[1] ==
       {"outcome": "no_content", "first_content_delta_ms": None, "done_event_ms": 500.0},
       "chat timing: a done without content does not invent a first delta")
    ok(capture(first_controls + answer[:-1])[1] ==
       {"outcome": "incomplete", "first_content_delta_ms": None, "done_event_ms": None},
       "chat timing: EOF after a partial frame is not a delivered delta")
    ok(capture(answer + [(0, b"event: error\n"), (0, b"data: {}\n"), (0, b"\n")] + terminal)[1] ==
       {"outcome": "error", "first_content_delta_ms": 200.0, "done_event_ms": None},
       "chat timing: an error after content is not a successful completion")
    try:
        observe_chat(io.BytesIO(b"x" * (1024 * 1024 + 1)), 0)
    except ValueError:
        ok(True, "chat timing: the retained fixture body has a byte limit")
    else:
        ok(False, "chat timing: the retained fixture body has a byte limit")


def engine_health(ok):
    """llama-server leaves /health open but guards even unknown routes."""
    from unittest.mock import patch
    from spark import config, forgeserve

    refused = []

    class Engine(smoke.Stub):
        def do_GET(self):
            if self.path != "/health" and not self._auth():
                refused.append(self.path)
                return self._send(401, {})
            super().do_GET()

    port = free_port()
    url = "http://127.0.0.1:%d" % port
    with tempfile.TemporaryDirectory() as home, HTTPServer(("127.0.0.1", 0), Engine) as engine:
        env = {"HOME": home, "NO_PROXY": "127.0.0.1", "SPARK_BASE_URL": "http://127.0.0.1:%d" % engine.server_port,
               "SPARK_API_KEY": smoke.TOKEN}
        with patch.dict(os.environ, env, clear=True), \
                forgeserve.ForgeServer(("127.0.0.1", port), config.load(), url) as page:
            threading.Thread(target=page.serve_forever, daemon=True).start()
            try:
                threading.Thread(target=engine.serve_forever, daemon=True).start()
                try:
                    st, _, raw = req(url, "GET", "/api/health")
                    h = json.loads(raw)
                    ok(st == 200 and h["upstream"] == "ok" and h["model"] == "stub-7b-q4"
                       and not refused, "health finds the keyed engine without a refusal")
                finally:
                    engine.shutdown()
                    engine.server_close()
                page.upstream.t = 0  # expire the cached answer
                st, _, raw = req(url, "GET", "/api/health")
                ok(st == 200 and json.loads(raw)["upstream"] == "down",
                   "health reports the stopped engine down")
            finally:
                page.shutdown()


def transport_boundary(ok):
    """The real dispatcher with a synthetic socket peer: transport precedes auth."""
    from types import SimpleNamespace
    from unittest.mock import Mock, patch
    from spark import forgeserve as fs
    cfg = SimpleNamespace(forge_scheme="http", forge_port=8081, forge_host="", forge_name="fixture.example", own=lambda key: "")
    with patch.object(fs, "wait_lan_ip", return_value="192.0.2.7") as lan, patch.object(fs, "forge_url", return_value=""):
        ok(fs._host_port(cfg, [], True)[0] == "127.0.0.1" and fs.link_url(cfg) == "http://127.0.0.1:8081" and not lan.called,
           "local HTTP never asks for a LAN address or uses a certificate's name")
        cfg.forge_scheme = "https"
        ok(fs._host_port(cfg, [], True)[0] == "192.0.2.7" and fs.link_url(cfg) == "https://fixture.example:8081",
           "configured HTTPS preserves LAN selection and the certificate name")
    for ip in ("192.0.2.7", "2001:db8::9"):
        for method, path in fs.ROUTES:
            if path == "/api/health":
                continue
            h = object.__new__(fs.Handler)
            h.server, h.client_address = Mock(scheme="http"), (ip, 1)
            h._host_ok, h._auth, h._body, h._error = Mock(return_value=True), Mock(), Mock(), Mock()
            h._route(method, path.replace("*", "fixture"))
            ok(h._error.call_args is not None and h._error.call_args[0][:2] == (403, "boundary")
               and not h._auth.called and not h._body.called,
               "%s %s: off-host http refused before auth or body" % (method, path))
    # The named user's UI never requests machine statistics; keep the
    # endpoint check on the wire below as an independent server-side proof.
    js = open(os.path.join(REPO, "lib/spark/forge/spark.js")).read()
    ok(js.count('api.get("/api/stats') == 1 and 'monitor.loadSends' not in js,
       "only the admin activity view requests machine statistics")


def crashed_logins(ok):
    """A login whose lookup fails counts toward the lockout, the page's and a bearer's alike."""
    from unittest.mock import Mock, patch
    from spark import forgeserve as fs
    for what, go in (("login", lambda h: h.api_login()), ("bearer", lambda h: h._auth())):
        srv = object.__new__(fs.ForgeServer)
        srv._fails, srv._fails_lock = {}, threading.Lock()
        h = object.__new__(fs.Handler)
        h.server, h.client_address = srv, ("192.0.2.7", 1)
        h.headers, h._body, h._error = {"Authorization": "Bearer nope"}, Mock(return_value={"token": "nope"}), Mock()
        crashes = 0
        with patch.object(srv, "admin_token", return_value="right"), \
                patch.object(srv, "user_by_bearer", side_effect=OSError("fixture")), patch.object(fs, "log"):
            for _ in range(fs.FAILS_PER_MIN):
                try:
                    go(h)
                except OSError:
                    crashes += 1
            go_on = h._error.called
            try:
                go(h)
            except OSError:
                pass
        ok(crashes == fs.FAILS_PER_MIN and not go_on and h._error.call_args is not None
           and h._error.call_args[0][:2] == (429, "locked"), "a %s whose lookup fails is counted" % what,
           (crashes, h._error.call_args))


def generation_admission(ok):
    """Synthetic slow engines on all three routes; real peer sockets."""
    from contextlib import ExitStack
    from types import SimpleNamespace
    from unittest.mock import patch
    from spark import do, forge, forgeserve as fs, session, wire

    def until(check):
        end = time.monotonic() + 3
        while not check() and time.monotonic() < end:
            time.sleep(0.005)
        assert check(), 'fixture did not reach its barrier'

    with ExitStack() as stack:
        stack.enter_context(patch.object(fs, 'GENERATION_TIMEOUT', 3))
        stack.enter_context(patch.object(fs, 'QUEUE_WAIT', 0.02))
        stack.enter_context(patch.object(session, 'prune'))
        stack.enter_context(patch.object(forge, 'prune_stores'))
        mint = stack.enter_context(patch.object(forge, 'new_thread', return_value='fixture'))
        stack.enter_context(patch.object(do, 'conclusion_check', return_value=[]))
        server = SimpleNamespace(
            generations=fs.GenerationQueue(), cfg=SimpleNamespace(timeout=1),
            upstream=SimpleNamespace(require=lambda: 'fixture', brain=lambda: None,
                                     resolve=lambda **kw: ('fixture', '', 'ok')),
            role_models=lambda url: {}, _auth_lock=threading.Lock(), _user_keys={}, sessions={})
        server.tasks, server.tasks_lock = {}, threading.Lock()
        server.page_task = fs.ForgeServer.page_task.__get__(server)
        entered, release = threading.Event(), threading.Event()
        calls, failures, threads = [], [], []

        def engine(name):
            calls.append(name)
            if name == 'slow':
                entered.set()
                assert release.wait(3), 'fixture engine stayed blocked'
            if name == 'fail':
                raise wire.BrainError('timeout', 'fixture timeout')

        def reply(cfg, thread, text, **kw):
            engine(text)
            kw['on_delta']('fixture')
            return 'fixture', '', {}

        def post(cfg, up, body, timeout, stream):
            engine(body['messages'][0]['content'])
            response = io.BytesIO(b'{}')
            response.headers = {}
            return response

        def propose(cfg, thread, text, *args, **kw):
            engine(text)
            return {'danger': False, 'kind': 'done'}, {}, SimpleNamespace(record=lambda **kw: None)

        stack.enter_context(patch.object(forge, 'reply', side_effect=reply))
        stack.enter_context(patch.object(wire, '_post', side_effect=post))
        stack.enter_context(patch.object(do, 'propose', side_effect=propose))

        def request(route, name, owner='admin', stream=False, broken=False, pair=None, steps=False):
            sock, peer = pair or socket.socketpair()
            stack.callback(sock.close)
            stack.callback(peer.close)
            h = object.__new__(fs.Handler)
            h.connection, h.server = sock, server
            h.role, h.user = ('admin', '') if owner == 'admin' else ('user', owner)
            h.events, h.answers, h.started, h._status = [], [], [], 0
            h._sse = lambda: h.started.append('sse')
            h._emit = lambda event, data: h.events.append((event, data))
            if broken:
                h._emit = lambda *args: (_ for _ in ()).throw(BrokenPipeError())
            h._error = lambda code, kind, hint, headers=None: h.answers.append((code, kind, headers))
            h._json = lambda code, data: h.answers.append((code, data))
            h._start = lambda *args: h.started.append(args)
            h.wfile = io.BytesIO()
            h._thread_of = lambda body: (None, True)
            h._ustore = h._mstore = lambda: None
            h._ip = lambda: '192.0.2.1'
            h._v1_role = lambda model: model
            h._do_cwd = lambda cwd: '/tmp'
            body = {'text': name, 'messages': [{'role': 'user', 'content': name}],
                    'identity': False, 'stream': stream}
            if steps:
                body.update(model='spark', spark_steps=True, max_tokens=400)

            def run():
                try:
                    getattr(h, route)(body)
                except BrokenPipeError:
                    if not broken:
                        failures.append('unexpected broken pipe')
                except Exception as e:
                    failures.append(repr(e))
            t = threading.Thread(target=run)
            threads.append(t)
            t.start()
            return h, peer, t

        def queued(n):
            until(lambda: len(server.generations.waiting) == n)

        with patch.object(wire, "check_steps_fit", side_effect=wire.BrainError("bad", "too large")) as fit:
            denied, _, work = request("v1_chat", "steps", steps=True)
            work.join(2)
            ok(denied.answers == [(502, "bad", None)] and not calls and server.generations.active is None,
               "a steps refusal in the Forge releases the slot without requesting a completion")
            fit.assert_called_once()
            checked = fit.call_args.args[2]
            ok(checked["max_tokens"] == 400 and "spark_steps" not in checked,
               "only the Forge reads the steps marker, and checks the forwarded allowance")

        # The Forge must recognize its own verified non-loopback engine.
        address = "http://192.0.2.7:8181"
        server.cfg.port = 8181
        with patch.object(server.upstream, "require", return_value=address) as upstream, \
                patch.object(wire, "serve_url", return_value=address), \
                patch("spark.engine.bound_host", return_value="192.0.2.7"), \
                patch.object(wire, "request_headers", return_value={}), \
                patch.object(wire._DIRECT_MODEL, "open") as count:
            for capacity in (512, 0):
                count.side_effect = [io.BytesIO(json.dumps(d).encode()) for d in (
                    {"default_generation_settings": {"n_ctx": capacity}},
                    {"prompt": "formatted"}, {"tokens": [1] * 113})]
                denied, _, work = request("v1_chat", "large", steps=True)
                work.join(2)
                ok(denied.answers == [(502, "bad", None)] and not calls and server.generations.active is None,
                   "managed Forge upstream: no generation with insufficient or unknown room", failures)
            count.reset_mock()
            upstream.return_value = "http://192.0.2.8:8181"
            remote, _, work = request("v1_chat", "remote", steps=True)
            work.join(2)
            ok(calls == ["remote"] and not count.called and remote.started,
               "the Forge forwards a remote request without extra counting calls", failures)
            calls.clear()

        # One slow generation, then mixed browser/API callers in admission order.
        a, _, ta = request('api_chat', 'slow')
        assert entered.wait(2)
        b, _, tb = request('api_do_propose', 'second')
        queued(1)
        busy, _, tx = request('v1_chat', 'over-user')
        tx.join(2)
        ok(busy.answers == [(429, 'busy', {'Retry-After': '1'})],
           'browser and API share the two-outstanding account limit', busy.answers)
        c, _, tc = request('api_chat', 'third', 'peer-a')
        queued(2)
        d, _, td = request('v1_chat', 'fourth', 'peer-b', stream=True)
        queued(3)
        e, _, te = request('v1_chat', 'fifth', 'peer-c')
        queued(4)
        full, _, tf = request('api_chat', 'over-global', 'peer-d')
        tf.join(2)
        ok(full.answers == [(429, 'busy', {'Retry-After': '1'})] and not full.started,
           'four waiting requests fill the queue; excess chat gets HTTP 429 before SSE')
        release.set()
        for t in (ta, tb, tc, td, te):
            t.join(2)
        ok(calls == ['slow', 'second', 'third', 'fourth', 'fifth'],
           'chat, proposals, JSON and streaming API requests run serially in FIFO order', calls)

        mint.reset_mock()
        stack.enter_context(patch.object(fs, 'GENERATION_TIMEOUT', 0.6))
        # Every waiting route expires, recovers its account slot and never calls the engine.
        for route in ('api_chat', 'v1_chat', 'api_do_propose'):
            entered.clear()
            release.clear()
            _, _, slow = request('api_chat', 'slow', 'holder')
            assert entered.wait(2)
            timed, _, waiter = request(route, 'expired')
            waiter.join(2)
            ok(not waiter.is_alive() and 'expired' not in calls and
               ((timed.events[-1][0] == 'error' and timed.events[-1][1]['kind'] == 'timeout')
                if route == 'api_chat' else timed.answers == [(504, 'timeout', {'Retry-After': '1'})]),
               route + ': queue deadline ends waiting without inference')
            queued(0)
            # A disconnected queued request is removed while the holder is still running.
            gone, peer, waiter = request(route, 'disconnected')
            queued(1)
            peer.close()
            waiter.join(0.4)
            ok(not waiter.is_alive() and gone._status == 499 and 'disconnected' not in calls,
               route + ': disconnect promptly frees the waiting slot')
            ok(not mint.called, route + ': a refused proposal creates no thread')
            release.set()
            slow.join(2)

        # Deterministic handoff boundaries: a free slot cannot revive stale work.
        h = object.__new__(fs.Handler)
        sock, peer = socket.socketpair()
        stack.callback(sock.close)
        h.connection = sock
        peer.close()
        for reason in ('disconnect', 'deadline'):
            q = fs.GenerationQueue()
            ticket = q.reserve(('user', 'peer'))
            try:
                with patch.object(fs.time, 'monotonic', return_value=ticket[2] + 1):
                    q.wait(ticket, h._connected if reason == 'disconnect' else lambda: True)
            except (ConnectionAbortedError, TimeoutError) as exc:
                ok(type(exc) is (ConnectionAbortedError if reason == 'disconnect' else TimeoutError),
                   reason + ': stale request cannot claim an already free model')
            else:
                ok(False, reason + ': stale request started')
            finally:
                q.release(ticket)
            ok(q.active is None and not q.waiting, reason + ': cancelled ticket is released')

        # Engine errors and a failed SSE write both release serialization.
        for route in ('api_chat', 'v1_chat', 'api_do_propose'):
            _, _, t = request(route, 'fail')
            t.join(2)
            _, _, t = request(route, 'recovered')
            t.join(2)
            ok(calls[-2:] == ['fail', 'recovered'], route + ': engine timeout releases the slot')
        _, _, t = request('api_chat', 'write-failed', broken=True)
        t.join(2)
        _, _, t = request('api_do_propose', 'after-write')
        t.join(2)
        ok(calls[-2:] == ['write-failed', 'after-write'] and not server.generations.waiting
           and server.generations.active is None, 'failed output releases the slot')
        # Ordinary finite upstream responses, with deliberately tiny
        # limits. A long pause after headers uses a real HTTP socket.
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import urllib.request
        import select
        paused, finish = threading.Event(), threading.Event()
        complete = {"/" + name + "-" + ending: eol.join((b"data: {}", b"", marker, b"", b""))
                    for name, marker in (("spaced", b"data: [DONE]"), ("compact", b"data:[DONE]"))
                    for ending, eol in (("lf", b"\n"), ("crlf", b"\r\n"))}
        # A different field name or payload must not swallow the following event.
        complete["/marker-like"] = b" data:[DONE]\n\ndata:[DONE] \n\ndata: following\n\ndata:[DONE]\n\n"

        class Replies(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                paused.set()
                finish.wait(4)

            def do_GET(self):
                sse = self.path in ("/pause", "/disconnect", "/frame", "/lines") or self.path in complete
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream" if sse else "application/json")
                self.end_headers()
                if self.path in ("/pause", "/disconnect"):
                    self.wfile.write(b"data: first\n\n")
                    self.wfile.flush()
                    paused.set()
                    if self.path == "/pause":
                        for _ in range(3):
                            if finish.wait(0.04):
                                return
                            self.wfile.write(b": progress\n\n")
                            self.wfile.flush()
                    finish.wait(3)
                    return
                bodies = {"/frame": b"data: first\n\n" + b"data: " + b"x" * 80 + b"\n\n",
                          "/lines": b": ping\n\n" * 10, "/whole": b"x" * 400, "/next": b"{}"}
                self.wfile.write(complete[self.path] if self.path in complete else bodies[self.path])

        with ThreadingHTTPServer(("127.0.0.1", 0), Replies) as source:
            runner = threading.Thread(target=source.serve_forever, daemon=True)
            runner.start()
            def open_sample(cfg, up, body, timeout, stream):
                path = body["messages"][0]["content"]
                url = "http://127.0.0.1:%d/%s" % (source.server_port, path)
                if path == "preheaders":
                    return wire.open_request(urllib.request.Request(url, data=b"{}"), timeout=4)
                return urllib.request.urlopen(url, timeout=4)

            try:
                with patch.object(fs, "GENERATION_TIMEOUT", 3), patch.object(wire, "_post", side_effect=open_sample), \
                     patch.object(wire, "BODY_SECONDS", 0.4), \
                     patch.object(wire, "REPLY_BYTES", 300), patch.object(wire, "FRAME_BYTES", 60), patch.object(wire, "FRAME_LINES", 8):
                    h, _, slow = request("v1_chat", "pause", stream=True)
                    assert paused.wait(2)
                    next_h, _, next_turn = request("v1_chat", "next")
                    queued(1)
                    slow.join(2)
                    next_turn.join(1)
                    output = h.wfile.getvalue()
                    ok(not slow.is_alive() and b"first" in output and b'"timeout"' in output and b"[DONE]" not in output
                       and next_h.wfile.getvalue() == b"{}" and not next_turn.is_alive(),
                       "the active body deadline interrupts a paused real socket; the queued generation completes")
                    for path, expected in complete.items():
                        h, _, work = request("v1_chat", path[1:], stream=True)
                        work.join(2)
                        ok(not work.is_alive() and h._status == 200 and h.wfile.getvalue() == expected,
                           "v1 " + path[1:] + " completion is forwarded unchanged with no false cut")
                    for name in ("frame", "lines", "whole"):
                        h, _, work = request("v1_chat", name, stream=name != "whole")
                        work.join(2)
                        output = h.wfile.getvalue()
                        ok(not work.is_alive() and (h.answers == [(502, "cut", None)] if name == "whole" else
                           b'"cut"' in output and b"[DONE]" not in output),
                           "v1 " + name + " limit: explicit incomplete response, no successful completion")
                    def disconnect(label, pair=None, stage="disconnect"):
                        with patch.object(wire, "BODY_SECONDS", 10):
                            paused.clear()
                            active, reader, a = request("v1_chat", stage, stream=True, pair=pair)
                            assert paused.wait(2)
                            following, _, b = request("v1_chat", "next")
                            queued(1)
                            reader.close()
                            a.join(1.5)
                            b.join(1.5)
                            ok(not a.is_alive() and active._status == 499 and b"[DONE]" not in active.wfile.getvalue()
                               and following.wfile.getvalue() == b"{}" and not b.is_alive(),
                               label + ": a disconnected active reader frees the queued turn during " + stage)

                    disconnect("local socket", stage="preheaders")
                    disconnect("local socket")
                    exe = shutil.which("openssl")
                    if exe:
                        with tempfile.TemporaryDirectory(prefix="spark-peer-") as d:
                            smoke.mint_pair(exe, d, {"leaf": (["fixture.test"], ["127.0.0.1"])}, ["fixture.test"])
                            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                            ctx.load_cert_chain(os.path.join(d, "leaf.crt"), os.path.join(d, "leaf.key"))
                            with socket.socket() as listener:
                                listener.bind(("127.0.0.1", 0))
                                listener.listen(1)
                                tcp = socket.create_connection(listener.getsockname(), timeout=2)
                                accepted, _ = listener.accept()
                            with ctx.wrap_socket(accepted, server_side=True, do_handshake_on_connect=False) as served:
                                handshake = threading.Thread(target=served.do_handshake)
                                handshake.start()
                                trust = ssl.create_default_context(cafile=os.path.join(d, "root.crt"))
                                trust.minimum_version = ssl.TLSVersion.TLSv1_2
                                with trust.wrap_socket(tcp, server_hostname="fixture.test") as client:
                                    handshake.join(2)
                                    client.sendall(b" ")
                                    assert select.select([served], [], [], 1)[0]
                                    ok(fs.Handler._connected(SimpleNamespace(connection=served)) and served.recv(1) == b" ",
                                       "readable TLS peer stays connected; its application byte was not consumed")
                                    disconnect("verified TLS over loopback", (served, client))
            finally:
                finish.set()
                source.shutdown()
                runner.join(2)
        ok(not failures and not any(t.is_alive() for t in threads),
           'generation fixtures leave no request threads or unexpected errors', failures)


def reply_interruptions(ok):
    """Real SSE parsing, sessions and sealed history; no model or clock waits."""
    from contextlib import ExitStack
    from unittest.mock import patch
    from spark import cli, config, forge, session, wire

    class Response:
        def __init__(self, pieces, failure=None):
            self.pieces, self.failure = pieces, failure
            self.rows = iter(self)

        def read1(self, n):
            row = next(self.rows, b"")
            assert len(row) <= n
            return row

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __iter__(self):
            for piece in self.pieces:
                yield ('data: ' + json.dumps({'choices': [{'delta': {'content': piece}}]}) + '\n').encode()
            if self.failure:
                raise self.failure
            yield b'data: [DONE]\n'

    # Apple Python 3.9's socket.timeout is an OSError, not TimeoutError.
    # Keep the two exception shapes independent even on newer Pythons.
    class LegacySocketTimeout(OSError):
        pass

    with patch.object(wire, "socket", wraps=socket) as sock:
        sock.timeout = LegacySocketTimeout
        for err, kind in [(LegacySocketTimeout("quiet"), "timeout"), (TimeoutError("quiet"), "timeout"),
                          (ConnectionResetError("timed out"), "cut")]:
            visible = []
            try:
                wire._read_reply(Response(["first"], err), "fixture", 2, visible.append, False)
            except wire.BrainError as e:
                ok(e.kind == kind and visible == ["first"]
                   and ("quiet for 2s mid-reply" in e.hint) == (kind == "timeout"),
                   "an interrupted reply keeps its partial and classifies " + type(err).__name__)
            else:
                ok(False, "an interrupted reply must not finish")

    # Exercise urllib's real redirect dispatch against an inert HTTPResponse.
    # Its socket is a memory file: no target or redirect network is contacted.
    from unittest.mock import Mock
    import urllib.error
    import urllib.request
    class NoDrain(io.BytesIO):
        def read(self, *args):
            raise AssertionError("discarded redirect body was read")
    def redirect_body():
        sock = Mock()
        sock.makefile.return_value = NoDrain(b"HTTP/1.1 302 Found\r\nContent-Length: 4\r\n\r\nbody")
        r = http.client.HTTPResponse(sock)
        r.begin()
        return r
    handler = wire._OriginRedirect()
    handler.parent = Mock()
    req = urllib.request.Request("http://127.0.0.1:1/a", headers={"Authorization": "Bearer fixture"})
    req.timeout = 1
    target = "http://127.0.0.1:1/b"
    r = redirect_body()
    handler.http_error_302(req, r, 302, "found", {"location": target})
    ok(r.isclosed() and handler.parent.open.call_count == 1 and
       handler.parent.open.call_args[0][0].full_url == target, "an accepted redirect never drains its body")
    req.redirect_dict[target] = handler.max_repeats
    try:
        handler.http_error_302(req, redirect_body(), 302, "found", {"location": target})
    except urllib.error.HTTPError as e:
        e.close()
        ok(e.code == 302 and handler.parent.open.call_count == 1, "the existing redirect loop cap still stops the next hop")
    else:
        ok(False, "an over-limit redirect must not open another URL")

    # A private Forge request may carry conversation data without a login.
    private = urllib.request.Request(req.full_url)
    private._spark_private_forge, private.timeout = True, 1
    r = redirect_body()
    handler.http_error_302(private, r, 302, "found", {"location": target})
    following = handler.parent.open.call_args[0][0]
    ok(r.isclosed() and getattr(following, "_spark_private_forge", False) and not following.has_header("Authorization"),
       "a private redirect without a bearer discards the old body and preserves its origin restriction")

    # One valid delta can be shown; a later budget cut never makes it
    # a complete answer. Non-streamed JSON may exceed the SSE frame cap.
    content = b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
    reply = b'{"choices":[{"message":{"content":"' + b"x" * 120 + b'"}}]}'
    with patch.object(wire, "FRAME_BYTES", 64), patch.object(wire, "REPLY_BYTES", 256):
        seen = []
        try:
            wire._read_reply(io.BytesIO(content + b"data: " + b"x" * 65), "fixture", 2, seen.append, False)
        except wire.BrainError as e:
            ok(e.kind == "cut" and seen == ["first"], "chat exposes its partial and rejects a long unterminated frame")
        else:
            ok(False, "oversized SSE frame must cut the answer")
        text, _, _ = wire._read_reply(io.BytesIO(reply), "fixture", 2, None, False)
        ok(text == "x" * 120, "a complete JSON completion uses the body budget, not the line budget")
        # A diagnostic cap cannot accidentally return a partial JSON error.
        payload = io.BytesIO(b'{"error":{"kind":"unexpected-kind","hint":"untrusted detail"}}')
        error = urllib.error.HTTPError("http://127.0.0.1:1", 400, "error", {}, payload)
        with patch.object(wire, "ERROR_BYTES", 12), patch.object(wire.urllib.request, "urlopen", side_effect=error):
            try:
                wire._send(config.load(), "http://127.0.0.1:1", b"{}", 2)
            except wire.BrainError as e:
                ok(e.kind == "bad" and "untrusted detail" not in e.hint and payload.closed,
                   "a long HTTP diagnostic is discarded and its body closed")
            else:
                ok(False, "a refused request must not succeed")
        for size in (0, 1, 8):
            ok(wire.read_body(io.BytesIO(b"a" * size), size, 1) == b"a" * size, "exact body cap accepted: %d" % size)
        deep = b'{"forge":true,"data":' + b"[" * 70 + b"0" + b"]" * 70 + b"}"
        with patch.object(wire.urllib.request, "urlopen", return_value=io.BytesIO(deep)):
            ok(wire.forge_health("http://127.0.0.1:1") == "down",
               "valid nested metadata fails closed before display normalization recurses")
        with patch.object(wire, "META_BYTES", 8):
            try:
                wire._metadata(io.BytesIO(b'{"small":1}'), 1)
            except wire.BodyLimit:
                ok(True, "metadata stops at its own byte budget")
            else:
                ok(False, "oversize metadata must fail")

    with tempfile.TemporaryDirectory(prefix='spark-reply-') as tmp, ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, {"SPARK_HISTORY": "7"}))
        cfg = config.load()
        stack.enter_context(patch.object(forge, 'state_dir', return_value=tmp))
        stack.enter_context(patch.object(session.Session, '_system', return_value='fixture'))
        stack.enter_context(patch.object(session.Session, 'record'))
        store = forge.Store(os.path.join(tmp, 'threads'), b'x' * 32)
        brain = lambda fresh: ('http://127.0.0.1:1', 'fixture', False)
        for kind, failure in [('timeout', socket.timeout('timed out')),
                              ('cut', ConnectionResetError('reset')),
                              ('interrupt', KeyboardInterrupt())]:
            for pieces in ([], ['half ', 'an answer']):
                for history in (0, 7):
                    os.environ["SPARK_HISTORY"] = str(history)
                    visible, said = [], []
                    with patch.object(wire, '_send', return_value=Response(pieces, failure)) as send:
                        try:
                            forge.reply(cfg, None, 'question', store=store, brain=brain,
                                        on_delta=visible.append, said=said)
                        except (wire.BrainError, KeyboardInterrupt) as exc:
                            tid = getattr(exc, 'thread', None)
                            ok(not isinstance(exc, wire.BrainError) or exc.kind == kind,
                               'stream failure keeps its kind: ' + kind)
                        else:
                            ok(False, 'stream failure must be raised: ' + kind)
                            continue
                    rows = store.load(tid) if tid else []
                    partial = ''.join(pieces)
                    expected = 2 if partial else (1 if kind != 'timeout' else 0)
                    ok(send.call_count == 1 and visible == pieces,
                       'interrupted stream is delivered once, never retried')
                    ok(len(rows) == (expected if history else 0)
                       and (not history or not partial or
                            (rows[-1]['text'] == partial and rows[-1].get('partial') is True)),
                       'partial history exactly once: %s, content=%s, history=%s' % (kind, bool(pieces), history), rows)
                    ok(history or (tid is None), 'history off creates no thread')
                    ok(said == [], 'interruption leaves the existing transient-memory behavior unchanged')
                    if partial and history:
                        with patch.object(wire, '_send', return_value=Response(['continued'])) as send:
                            resumed, answer, _ = forge.reply(cfg, tid, 'go on', store=store, brain=brain)
                        messages = json.loads(send.call_args[0][2])['messages']
                        ok(resumed == tid and answer == 'continued' and len(store.load(tid)) == 4
                           and messages[-3:] == [{'role': 'user', 'content': 'question'},
                                                 {'role': 'assistant', 'content': partial},
                                                 {'role': 'user', 'content': 'go on'}],
                           'follow-up uses the saved partial on the same thread')

        os.environ["SPARK_HISTORY"] = "7"
        for second in (Response(['retried']), wire.BrainError('down', 'still down'),
                       Response(['retry partial'], socket.timeout('timed out'))):
            with patch.object(wire, '_send', side_effect=[wire.BrainError('down', 'down'), second]) as send:
                resolves = []
                def resolve(fresh):
                    resolves.append(fresh)
                    return brain(fresh)
                before = len(store.list_threads(n=100))
                try:
                    tid, answer, _ = forge.reply(cfg, None, 'retry', store=store, brain=resolve)
                except wire.BrainError as exc:
                    if exc.kind == 'timeout':
                        rows = store.load(getattr(exc, 'thread', None))
                        ok(len(rows) == 2 and rows[-1]['text'] == 'retry partial'
                           and rows[-1].get('partial') is True, 'timeout on retry saves its partial once')
                    else:
                        ok(len(store.list_threads(n=100)) == before, 'failed retry persists no turn')
                else:
                    ok(answer == 'retried' and len(store.load(tid)) == 2,
                       'successful retry persists one pair')
                ok(send.call_count == 2 and resolves == [False, True], 'down before content retries once')

        # Kept threads still save turns when ordinary history is disabled.
        tid, _ = store.keep()
        os.environ["SPARK_HISTORY"] = "0"
        for turn in range(2):
            with patch.object(wire, '_send', return_value=Response(['kept'], socket.timeout('timed out'))):
                try:
                    forge.reply(cfg, tid, 'keep going', store=store, brain=brain)
                except wire.BrainError as exc:
                    ok(exc.thread == tid and len(store.load(tid)) == 2 * (turn + 1),
                       'repeated interrupted turns keep the same kept thread without duplicating earlier turns')
        os.environ["SPARK_HISTORY"] = "7"

        # A late down error must not replay words already delivered to the caller.
        def late_down(*args, **kwargs):
            args[3]('once')
            raise wire.BrainError('down', 'late failure')
        with patch.object(wire, 'chat_stream', side_effect=late_down) as stream:
            try:
                forge.reply(cfg, None, 'late', store=store, brain=brain)
            except wire.BrainError as exc:
                tid = getattr(exc, 'thread', None)
            ok(stream.call_count == 1 and tid and store.load(tid)[-1]['text'] == 'once',
               'content prevents a down retry and lands once')

        # The terminal loop must adopt the exception's thread just like the page.
        failure = wire.BrainError('timeout', 'fixture timeout')
        failure.thread = '2026-01-01-000000'
        with patch.object(config, 'load', return_value=cfg), \
                patch.object(forge, 'last_thread', return_value=None), \
                patch.object(forge, '_voice_setup'), patch.object(forge, '_spoken', return_value=None), \
                patch.object(forge, '_face_rest'), patch.object(forge, '_refuse'), \
                patch.object(sys, 'stdin', io.StringIO('question\ngo on\n')), \
                patch.object(sys, 'stdout', io.StringIO()), \
                patch.object(cli, 'stream_turn', side_effect=[failure, failure.thread]) as stream:
            forge.cmd_chat([])
        ok(stream.call_args_list[1].kwargs['thread'] == failure.thread,
           'terminal follow-up adopts the partial thread after a timeout')


def _gone(pid):
    """True when pid no longer runs: missing, or a zombie nobody reaped yet
    (/proc on Linux; macOS has none, and its launchd reaps an orphan)."""
    if os.path.isdir("/proc/self"):
        try:
            with open("/proc/%d/stat" % pid) as f:
                return f.read().rsplit(")", 1)[1].split()[0] == "Z"
        except FileNotFoundError:
            return True
        except OSError:
            pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        pass
    return False


def verb_runner(ok):
    """/api/run's runner on synthetic processes, short caps: the verb's
    lines, its deadline, a hang-up, and a service it hands off."""
    from spark import forgeserve

    def gone_soon(pid, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if _gone(pid):
                return True
            time.sleep(0.05)
        return False

    with tempfile.TemporaryDirectory(prefix="spark-run-") as tmp:
        pidf = os.path.join(tmp, "pid")

        def sh(script):
            return ["sh", "-c", script, "sh", pidf]

        def pid():
            with open(pidf) as f:
                return int(f.read().split()[0])

        lines = []
        rc = forgeserve.run_verb(sh("echo one; printf two"), None, lines.append, cap=5)
        ok(rc == 0 and lines == ["one", "two"], "/api/run's runner: every line, a partial last one too, rc 0",
           (rc, lines))

        lines, t0 = [], time.monotonic()
        rc = forgeserve.run_verb(sh("echo $$ > \"$1\"; echo start; sleep 30"), None, lines.append, cap=1)
        took = time.monotonic() - t0
        ok(rc == 124 and lines == ["start"] and took < 4 and gone_soon(pid()),
           "/api/run's runner: a quiet verb past its cap is rc 124, killed and reaped", (rc, lines, took))

        lines, t0 = [], time.monotonic()
        rc = forgeserve.run_verb(sh("sleep 30 & echo $! > \"$1\"; echo left"), None, lines.append, cap=20)
        took = time.monotonic() - t0
        ok(rc == 0 and lines == ["left"] and took < 4 and gone_soon(pid()),
           "/api/run's runner: a verb that exits leaves no child holding its pipe", (rc, lines, took))

        def hang_up(s):
            raise BrokenPipeError("the page left")
        t0 = time.monotonic()
        try:
            forgeserve.run_verb(sh("sleep 30 & echo $! > \"$1\"; echo x; wait"), None, hang_up, cap=20)
            left = False
        except BrokenPipeError:
            left = True
        took = time.monotonic() - t0
        ok(left and took < 4 and gone_soon(pid()),
           "/api/run's runner: a hang-up kills what the verb started", (left, took))

        handoff = ("import subprocess, sys; p = subprocess.Popen(['sleep', '30'], start_new_session=True, "
                   "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
                   "open(sys.argv[1], 'w').write(str(p.pid))")
        rc = forgeserve.run_verb([sys.executable, "-c", handoff, pidf], None, [].append, cap=5)
        served = pid()
        alive = not _gone(served)
        try:
            os.kill(served, signal.SIGKILL)
        except OSError:
            pass
        ok(rc == 0 and alive, "/api/run's runner: a service started in a session of its own keeps running", rc)

        lines = []
        rc = forgeserve.run_verb(["sh", "-c", "echo next"], None, lines.append, cap=5)
        ok(rc == 0 and lines == ["next"], "/api/run's runner: the next verb runs as usual", (rc, lines))
        rc = forgeserve.run_verb([os.path.join(tmp, "nothing")], None, lines.append, cap=5)
        ok(rc == 127 and lines[-1].startswith("! cannot run"), "/api/run's runner: a verb that cannot start is rc 127",
           (rc, lines))
def free_pair():
    """Two free ports side by side: the page's and the root listener's.
    The second is reserved: on macOS the kernel hands the port just
    released out again to the next bind, so a stub started later sat on
    the root listener's port twice in one night (#144)."""
    while True:
        p = free_port()
        # a listener already on the second port answers a connect, whatever
        # a bind says of it (the runner's stub of an earlier case did once)
        try:
            socket.create_connection(("127.0.0.1", p + 1), timeout=0.2).close()
            continue
        except OSError:
            pass
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p + 1))
            RESERVED.add(p + 1)
            return p
        except OSError:
            continue
        finally:
            s.close()


def thread_client_env(env, home):
    """A second machine: no server config, inherited bearers or shared key."""
    cenv = {k: v for k, v in env.items() if not k.startswith(("SPARK_", "XDG_", "SITE_"))}
    cenv.update({"HOME": home, "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
                 "XDG_DATA_HOME": home + "/.local/share", "SPARK_NO_APPLY": "1", "SPARK_NO_REFRESH": "1",
                 "SPARK_SHARE_TOKEN": home + "/unused-token", "SPARK_SHARE_URL": home + "/unused-url",
                 "SPARK_PORT": str(free_port())})
    cenv.update(smoke.init_env(home))
    return cenv


def remote_thread_cases(ok, hreq, env, url, cafile, name, token):
    """A CA-trusted Forge and a named login bound to its exact TLS origin."""
    auth = {"Authorization": "Bearer " + token}
    post = dict(auth, **{"X-Spark": "1", "Origin": url})

    def newest():
        st, _, raw = hreq("GET", "/api/threads?n=1", headers=auth)
        rows = json.loads(raw).get("threads", []) if st == 200 else []
        return rows[0]["id"] if rows else ""

    def messages(tid):
        st, _, raw = hreq("GET", "/api/threads/" + tid, headers=auth)
        return json.loads(raw).get("messages", []) if st == 200 else []

    with tempfile.TemporaryDirectory(prefix="spark-tls-threads-") as chome:
        cenv = thread_client_env(env, chome)

        def client(*args, words=""):
            return subprocess.run([sys.executable, SPARK, *args], input=words, capture_output=True, text=True,
                                  env=cenv, timeout=30)

        def line(words):
            return client("line", "--cwd", chome, "--shell", "zsh", words=words)

        def local_turn():
            return [r for r in (l.split(None, 3) for l in client("history").stdout.splitlines()
                                if re.match(r"\s+\d{4}-\d\d-\d\d-", l))
                    if len(r) == 4 and "own-line-turn" in r[3]]

        joined = client("client", url, "--ca", cafile)
        ok(joined.returncode == 0, "the thread client trusts the fixture CA", joined.stdout + joined.stderr)
        if joined.returncode != 0:
            return
        login = client("user", "login", name, "--peer", words=token + "\n")
        account = os.path.join(chome, ".local/state/spark/account")
        try:
            with open(account, encoding="utf-8") as f:
                bound = "origin=" + url in f.read().splitlines()
        except FileNotFoundError:
            bound = False
        ok(login.returncode == 0 and bound, "the thread client grants the token only to the TLS origin",
           login.stdout + login.stderr)
        if not bound or login.returncode != 0:
            return
        hreq("POST", "/api/chat", {"text": "count"}, headers=post, timeout=30)
        ntid = newest()
        before = messages(ntid)
        ok(bool(ntid and before), "the TLS page has a named user's thread before the client continues it")
        if not ntid or not before:
            return

        p3 = line("?? count")
        ok(p3.returncode == 0 and p3.stdout.startswith("answer"), "a client's ?? answers through the peer",
           p3.stdout[:80] + p3.stderr[:120])
        ms4 = messages(ntid)
        ok(len(ms4) == len(before) + 2 and ms4[-2]["text"] == "count" and ms4[-2].get("mode") == "line"
           and ms4[-1]["role"] == "assistant", "the client's turn landed on the FORGE thread (user line + answer)",
           (len(before), len(ms4), ms4[-2:]))
        cudir = chome + "/.local/state/spark/users"
        cthreads = [f for _, _, fs in os.walk(cudir) for f in fs if f.endswith(".sealed")]
        ok(not cthreads, "no thread landed in the client's own store", cthreads)

        # A local '?' starts a home thread until the page makes a newer one.
        p4 = line("? own-line-turn here")
        p5 = line("?? and count them")
        ms5, own = messages(ntid), local_turn()
        ok(p4.returncode == 0 and p5.returncode == 0 and len(ms5) == len(ms4) and own and own[0][1] == "2",
           "a client's ?? goes on with its own newest ? turn while the FORGE's newest has not moved",
           (p5.stdout[:80], len(ms4), len(ms5), own[:2]))
        hreq("POST", "/api/chat", {"text": "count"}, headers=post, timeout=30)
        ptid = newest()
        p6 = line("?? after-the-page")
        ms6, own = messages(ptid), local_turn()
        ok(p6.returncode == 0 and ptid != ntid and any(m.get("text") == "after-the-page" for m in ms6)
           and own and own[0][1] == "2", "once the page moved the FORGE's newest thread, a client's ?? goes on with the FORGE's",
           (p6.stdout[:80], ptid, [m.get("text") for m in ms6][-3:], own[:2]))


def tls_cases(ok, spark, env, home, state, exe):
    """v1.91, the page over TLS, by hand in this scratch home: the verb's
    refusals, a pair served (the listener, its headers and gates over
    https, the https row, the login's lines), a pair that does not load,
    own mode with the root's listener, a client in a second home that is
    refused, pins the root, pins the leaf, trusts a CA file and forgets,
    and https off. The pair comes from the openssl binary (smoke.mint_pair)."""
    d = os.path.join(home, "pair")
    smoke.mint_pair(exe, d, {"leaf": (["fixture.local", "fixture"], ["127.0.0.1"])}, ["fixture.local", "fixture"])
    cert, key, root = (os.path.join(d, f) for f in ("leaf.crt", "leaf.key", "root.crt"))
    port = free_pair()
    url = "https://127.0.0.1:%d" % port
    tenv = {"SPARK_FORGE_PORT": str(port), "SPARK_FORGE_CERT": cert, "SPARK_FORGE_KEY": key}
    ctx = ssl.create_default_context(cafile=root)
    sys.path.insert(0, os.path.join(REPO, "lib"))
    from spark import tls, wire

    def hreq(method, path, body=None, headers=None, timeout=10, p=None, cafile=None):
        c = http.client.HTTPSConnection("127.0.0.1", p or port, timeout=timeout,
                                        context=ssl.create_default_context(cafile=cafile) if cafile else ctx)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        try:
            c.request(method, path, data, h)
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def start(extra):
        p = subprocess.Popen([sys.executable, SPARK, "forge", "--foreground"], env=dict(env, **extra),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 20
        st = 0
        while time.time() < deadline and st != 200:
            try:
                st = hreq("GET", "/api/health", p=int(extra["SPARK_FORGE_PORT"]), cafile=extra.get("CAFILE"))[0]
            except (OSError, http.client.HTTPException):
                st = 0
            if st != 200:
                time.sleep(0.3)
        return p, st

    def stop(p):
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()

    def row(extra=None, name="https"):
        rc, out, _ = spark("check", "--porcelain", extra=extra)
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) >= 4 and f[2] == name:
                return f[1], f[3], (f[4] if len(f) > 4 else "")
        return ("missing", out[-300:], "")

    try:
        # the verb: plain first, then its refusals, then the pair
        rc, out, _ = spark("serve", "https")
        ok(rc == 0 and "plain http" in out and "sk serve https own" in out, "spark serve https, plain: says so and names both ways", out)
        rc, out, _ = spark("serve", "https", cert, os.path.join(d, "root.key"))
        ok(rc == 2 and "does not load" in out, "a key that is not the certificate's is refused, nothing written", out)
        rc, out, _ = spark("serve", "https", cert, key, "--name", "other.example")
        ok(rc == 2 and "does not name other.example" in out and "fixture.local" in out, "a name the certificate lacks is refused, its names said", out)
        os.chmod(key, 0o644)
        rc, out, _ = spark("serve", "https", cert, key)
        ok(rc == 2 and "readable by others" in out, "a key others can read is refused", out)
        os.chmod(key, 0o600)
        ok("SPARK_FORGE_CERT" not in open(home + "/.config/spark/spark.env").read(), "no refusal wrote a key")
        # half a pair, before spark.env holds one: refused before anything binds
        rc, out, err = spark("forge", "--foreground", extra={"SPARK_FORGE_PORT": str(port), "SPARK_FORGE_CERT": cert}, timeout=20)
        ok(rc == 2 and "go together" in out + err, "one key without the other: refused, exit 2", out + err)
        rc, out, _ = spark("serve", "https", cert, key)
        ok(rc == 0 and "your pair" in out and "fixture.local, fixture, 127.0.0.1" in out and "sha256:" in out,
           "sk serve https CERT KEY: the pair written, the show with names and fingerprint", out)
        ok("SPARK_FORGE_CERT=%s" % cert in open(home + "/.config/spark/spark.env").read(), "spark.env names the pair")
        rc, out, _ = spark("serve", "https", cert, key, "--name", "fixture.local")
        ok(rc == 0 and "https://fixture.local:%d/login" % port in spark("serve", "https", extra=tenv)[1],
           "--name HOST: the page's link says the name", out)
        rc, out, _ = spark("serve", "https", cert, key)      # the address again for the probes below
        # the page over TLS
        p, st = start(dict(tenv, CAFILE=root))
        try:
            ok(st == 200, "--foreground answers /api/health over TLS")
            if st != 200:
                print(p.communicate()[0][-1500:])
            ok(open(state + "/forge-url").read().strip() == url, "forge-url carries https://")
            try:
                req("http://127.0.0.1:%d" % port, "GET", "/api/health", timeout=5)
                plain = "answered"
            except (OSError, http.client.HTTPException):
                plain = "refused"
            ok(plain == "refused", "a plain-text client gets no page from the TLS port")
            st, hd, _ = hreq("GET", "/")
            ok(st == 200 and "Strict-Transport-Security" not in hd, "the page by address: 200, no HSTS", (st, hd.get("Strict-Transport-Security")))
            st, hd, _ = hreq("GET", "/", headers={"Host": "fixture.local:%d" % port})
            ok(st == 200 and hd.get("Strict-Transport-Security") == "max-age=604800",
               "the page by a name the certificate carries: answered (the name is the page's), HSTS one week", (st, hd.get("Strict-Transport-Security")))
            st, _, _ = hreq("GET", "/api/health", headers={"Host": "evil.example"})
            ok(st == 400, "a Host that is not the page's is 400 over TLS too", st)
            admin = open(state + "/forge-token").read().strip()
            st, _, raw = hreq("POST", "/api/users", {"name": "securepair"},
                              {"X-Spark": "1", "Authorization": "Bearer " + admin})
            d = json.loads(raw)
            ok(st == 200 and d.get("token") and d.get("link") == "" and d.get("qr") == [],
               "a legacy login remains usable without putting a credential in a link")
            st, hd, _ = hreq("POST", "/api/login", {"token": admin}, {"X-Spark": "1", "Origin": url})
            ok(st == 200 and "; Secure" in hd.get("Set-Cookie", ""), "login over TLS with its own origin: 200, a Secure cookie", (st, hd.get("Set-Cookie", "")[-40:]))
            st, _, _ = hreq("POST", "/api/login", {"token": admin}, {"X-Spark": "1", "Origin": "http://127.0.0.1:%d" % port})
            ok(st == 403, "an http Origin on the https page is refused", st)
            st, _, raw = hreq("POST", "/api/users", {"name": "threadpeer"},
                              {"X-Spark": "1", "Authorization": "Bearer " + admin})
            tok = json.loads(raw).get("token") if st == 200 else ""
            ok(bool(tok), "the TLS page mints the thread client's named token", st)
            if tok:
                remote_thread_cases(ok, hreq, env, url, root, "threadpeer", tok)
            os.environ["SPARK_CA_FILE"] = root
            tls.HANDLER.refresh()
            try:
                gates = wire.probe_gates(url)
            finally:
                del os.environ["SPARK_CA_FILE"]
                tls.HANDLER.refresh()
            ok(len(gates) == len(wire.GATES) and all(g[1] for g in gates), "the eight gates hold over TLS", [g for g in gates if not g[1]])
            status, value, remedy = row(tenv)
            ok(status == "ok" and "fixture.local" in value and "days left" in value, "the https row: ok, the names, the days", (status, value, remedy))
            status, value, remedy = row(tenv, "hardening")
            ok(status == "ok" and "8 of 8" in value, "the hardening row probes the page over TLS through the machine's own trust", (status, value, remedy))
            rc, out, _ = spark("serve", "--login", "--show-token", "--no-qr", extra=tenv)
            ok(rc == 0 and out.splitlines()[0] == url + "/login" and "cert   fixture.local" in out and "sha256 sha256:" in out,
               "spark serve --login: the https link, the certificate's names, its fingerprint", out[:300])
            ok("there:  sk client %s" % url in out, "the join steps say the https URL", out[-200:])
        finally:
            stop(p)
        # a pair that does not load: refused before anything binds
        rc, out, err = spark("forge", "--foreground", extra=dict(tenv, SPARK_FORGE_KEY=root), timeout=20)
        ok(rc == 78 and "does not load" in out + err, "--foreground with a pair that does not load: 78, the reason", out + err)
        # own mode: a root of this machine's own and the root's listener
        port2 = free_pair()
        url2 = "https://127.0.0.1:%d" % port2
        oenv = {"SPARK_FORGE_PORT": str(port2)}
        rc, out, _ = spark("serve", "https", "own", extra=oenv)
        own = os.path.join(state, "https")
        ok(rc == 0 and "a root of this machine's own" in out and "the page's certificate" in out and "each device installs the root once" in out,
           "sk serve https own: the root and the certificate minted, the show", out[:400])
        ok(all(os.stat(os.path.join(own, f)).st_mode & 0o777 == 0o600 for f in ("root.key", "leaf.key")), "the minted keys are 0600")
        rc, out, _ = spark("serve", "https", "own", extra=oenv)
        ok(rc == 0 and "a root of" not in out, "own again: nothing minted twice", out[:300])
        rc, out, _ = spark("serve", "https", "own", "--name", "elsewhere.example", extra=oenv)
        ok(rc == 2 and "does not cover elsewhere.example" in out, "a name the root does not cover is refused", out)

        def root_said(since, rport):
            """The forge's own word on the root's listener, from forge.log
            past `since` bytes: "root" when it listens on rport, "warning"
            when the port was taken, "" when neither came in 10 s."""
            end = time.time() + 10
            while time.time() < end:
                try:
                    with open(os.path.join(state, "forge.log"), "rb") as f:
                        f.seek(since if os.fstat(f.fileno()).st_size >= since else 0)   # a rotated log from its start
                        new = f.read().decode("utf-8", "replace")
                except OSError:
                    new = ""
                if " root http://127.0.0.1:%d\n" % rport in new:
                    return "root"
                if " warning: root listener: " in new:
                    return "warning"
                time.sleep(0.2)
            return ""

        # the root's listener is a server of its own on the page's port plus
        # one. free_pair holds that port only inside this suite: a suite
        # beside it can take it before the forge binds it, and then the
        # forge warns and serves without it. So the forge's line is waited
        # for, and on the warning the page starts again on a new pair.
        for _ in range(3):
            try:
                since = os.path.getsize(os.path.join(state, "forge.log"))
            except OSError:
                since = 0
            p, st = start(dict(oenv, CAFILE=os.path.join(own, "root.crt")))
            said = root_said(since, port2 + 1) if st == 200 else ""
            if said != "warning":
                break
            print("  note the root listener's port %d was taken: a new pair" % (port2 + 1))
            stop(p)
            port2 = free_pair()
            url2 = "https://127.0.0.1:%d" % port2
            oenv = {"SPARK_FORGE_PORT": str(port2)}
        try:
            ok(st == 200, "the page answers over TLS with the own pair")
            if st != 200:
                print(p.communicate()[0][-1500:])
            try:
                st, hd, body = req("http://127.0.0.1:%d" % (port2 + 1), "GET", "/ca")
            except OSError:
                st, hd, body = 0, {}, b""
            ok(st == 200 and hd.get("Content-Type") == "application/x-x509-ca-cert" and body == tls.read_pem(os.path.join(own, "root.crt")),
               "GET /ca on the root's listener: the root in DER, the type phones install from",
               (said, st, hd.get("Content-Type"), len(body)))
            st, _, body = req("http://127.0.0.1:%d" % (port2 + 1), "GET", "/")
            ok(st == 200 and b"Android" in body and b"iPhone" in body and b"/ca" in body and url2.encode() in body,
               "GET / there says what to do", body[:160])
            sts = [req("http://127.0.0.1:%d" % (port2 + 1), m, pth)[0] for m, pth in (("GET", "/api/health"), ("HEAD", "/"), ("POST", "/ca"), ("GET", "/login"))]
            ok(sts == [404, 404, 404, 404], "every other route and method there is 404", sts)
            rc, out, _ = spark("serve", "--login", "--show-token", "--no-qr", extra=oenv)
            ok("root   sha256:" in out and "each device installs it once" in out, "spark serve --login in own mode names the root", out[:400])
            rc, out, _ = spark("serve", "https", extra=oenv)
            ok("a root and a certificate of this machine's own" in out and "root     sha256:" in out and "each device installs the root once" in out,
               "spark serve https in own mode: the root, who installs it", out[:400])
            status, value, _ = row(oenv)
            ok(status == "ok" and "the root on each device" in value, "the https row in own mode", (status, value))
            root_fp = tls.read_cert(os.path.join(own, "root.crt"))["sha256"]
            leaf_fp = tls.read_cert(os.path.join(own, "leaf.crt"))["sha256"]
            # a client in a second home
            chome = tempfile.mkdtemp(prefix="spark-tls-client-")
            for sub in (".config/spark", ".local/state/spark", ".local/share/spark"):
                os.makedirs(os.path.join(chome, sub))
            os.chmod(os.path.join(chome, ".local/state/spark"), 0o700)
            cenv = {"HOME": chome, "XDG_CONFIG_HOME": chome + "/.config", "XDG_STATE_HOME": chome + "/.local/state",
                    "XDG_DATA_HOME": chome + "/.local/share", "SPARK_PORT": str(free_port())}
            trust = os.path.join(chome, ".config", "spark", "trust")
            rc, out, _ = spark("client", url2, extra=cenv)
            ok(rc == 2 and "is not trusted here" in out and leaf_fp in out and "--pin FINGERPRINT" in out and "--ca FILE" in out,
               "a client of a page it does not trust is refused with the fingerprint and both remedies", out)
            ok(not os.path.exists(os.path.join(chome, ".config", "spark", "site.env")), "and nothing was set")
            rc, out, _ = spark("client", url2, "--pin", "sha256:" + ":".join(["00"] * 32), extra=cenv)
            ok(rc == 2 and "matches neither" in out and not os.path.exists(trust), "a fingerprint that matches nothing: refused, nothing saved", out)
            rc, out, _ = spark("client", url2, "--pin", root_fp.lower().replace(":", ""), extra=cenv)
            ok(rc == 0 and "the root of 127.0.0.1 is saved" in out and os.path.isfile(os.path.join(trust, "127.0.0.1.pem")),
               "--pin with the root's fingerprint (typed loosely) saves the root", out[:300])
            ok(os.path.isdir(trust) and os.stat(trust).st_mode & 0o777 == 0o700
               and os.path.isfile(os.path.join(trust, "127.0.0.1.pem")) and os.stat(os.path.join(trust, "127.0.0.1.pem")).st_mode & 0o777 == 0o600,
               "the trust dir 0700, the file 0600")
            rc, out, _ = spark("client", extra=cenv)
            ok(rc == 0 and "peer" in out and ("up" in out or "ok" in out), "spark client: the other machine answers over TLS", out)
            status, value, _ = row(cenv)
            ok(status == "ok" and "127.0.0.1:%d trusted" % port2 in value, "the client's https row: trusted", (status, value))
            rc, out, _ = spark("client", "off", extra=cenv)
            ok(rc == 0 and "forgotten" in out and not os.listdir(trust), "spark client off forgets the trust", out)
            rc, out, _ = spark("client", url2, "--pin", leaf_fp, extra=cenv)
            ok(rc == 0 and "is pinned for 127.0.0.1" in out, "--pin with the page's own fingerprint pins the leaf", out[:300])
            ok(row(cenv)[0] == "ok", "the pinned leaf verifies")
            spark("client", "off", extra=cenv)
            rc, out, _ = spark("client", url2, "--ca", os.path.join(own, "root.crt"), extra=cenv)
            ok(rc == 0 and "saved for 127.0.0.1" in out and row(cenv)[0] == "ok", "--ca FILE saves the file as the host's trust", out[:300])
            rc, out, _ = spark("client", "http://127.0.0.1:9", "--pin", leaf_fp, extra=cenv)
            ok(rc == 2 and "plain http" in out, "--pin on a plain http URL is refused", out)
            spark("client", "off", extra=cenv)
        finally:
            stop(p)
        status, value, _ = row(oenv)
        ok(status == "ok", "the https row with the page down: the pair still reads", (status, value))
        rc, out, _ = spark("serve", "https", "off", extra=oenv)
        ok(rc == 0 and "plain http again" in out and "SPARK_FORGE_CERT=\n" in open(home + "/.config/spark/spark.env").read(),
           "sk serve https off: the keys cleared", out)
        rc, out, _ = spark("serve", "https", "off", extra=oenv)
        ok(rc == 0 and "already" in out, "off twice says so", out)
    finally:
        spark("serve", "https", "off")
        spark("forge", "off", "--force")


def thread_view(ok):
    """GET /api/threads/<id> sends a thread's words, never the text of a
    file a chat's /read carried for the model (`source`): the browser
    never needs it, and the store keeps it as it was. A bare handler, a
    fake store, the real route body."""
    from spark import forgeserve as fs
    recs = [{"role": "user", "text": "/read @gate.txt when", "mode": "read", "source": "File gate.txt:\nTickets are"},
            {"role": "assistant", "text": "It opens \"at nine\"", "kind": "read"}]
    store = type("S", (), {"exists": lambda self, tid: True, "load": lambda self, tid: [dict(r) for r in recs]})()
    sent = []
    h = object.__new__(fs.Handler)
    h._ustore = lambda: store
    h._json = lambda code, obj, extra=None: sent.append((code, obj))
    h._error = lambda code, kind, hint, extra=None: sent.append((code, kind))
    fs.Handler.api_thread(h, "t1")
    code, d = sent[0] if sent else (0, {})
    msgs = d.get("messages", []) if isinstance(d, dict) else []
    ok(code == 200 and [m.get("text") for m in msgs] == [r["text"] for r in recs]
       and msgs[0].get("mode") == "read" and not any("source" in m for m in msgs) and "Tickets" not in json.dumps(d),
       "/api/threads/<id>: a /read's words and fields go to the page, its file's text does not", sent)


def page_units(ok):
    """The page's side without a server: the verbs it may run and the
    ones that end with its own restart, the https facts in each mode,
    the one-command restart through the unit, and the newest tag the
    checkout knows."""
    import re as _re
    from spark import REPO, config, forgeserve, qr, run, version
    rv = forgeserve.RUN_VERBS
    ok(rv["update"]([]) and rv["update"](["--dry-run"]) and not rv["update"](["--converge"]) and rv["serve"](["https", "own"])
       and not rv["serve"](["https", "off"]) and not rv["serve"](["https"]) and rv["serve"]([]) and rv["serve"](["--login", "--new"]),
       "RUN_VERBS: update (bare or --dry-run), and serve https own, are the page's; --converge, https off and bare https stay the terminal's")
    rs = forgeserve.RESTARTS
    ok(rs["update"]([]) and rs["serve"](["https", "own"]) and not rs["serve"](["--login", "--new"]) and "model" not in rs,
       "RESTARTS names the verbs whose stream ends with the page: update, serve https")

    class Cfg:
        forge_scheme, forge_cert, forge_name = "http", "", ""
    saved = (forgeserve.link_url, forgeserve.tls.is_own)
    try:
        forgeserve.link_url = lambda cfg, url=None: "http://127.0.0.1:8081"
        d = forgeserve.https_facts(Cfg())
        ok(d == {"mode": "off", "link": "http://127.0.0.1:8081/login"}, "https_facts over plain http: mode off, the page's link, nothing else", d)
        Cfg.forge_scheme, Cfg.forge_cert = "https", "/nowhere/leaf.crt"
        forgeserve.link_url = lambda cfg, url=None: "https://192.0.2.9:8081"
        forgeserve.tls.is_own = lambda c: True
        d = forgeserve.https_facts(Cfg())
        ok(d.get("mode") == "own" and d.get("link") == "https://192.0.2.9:8081/login" and d.get("ca") == "http://192.0.2.9:8082/ca"
           and d.get("ca_qr") == qr.encode("http://192.0.2.9:8082/ca"),
           "https_facts in own mode: the root's link on the port plus one, and its QR as qr.encode draws it", sorted(d))
        forgeserve.tls.is_own = lambda c: False
        d = forgeserve.https_facts(Cfg())
        ok(d.get("mode") == "pair" and "ca" not in d and "ca_qr" not in d, "https_facts with your pair: mode pair, no root", d)
    finally:
        forgeserve.link_url, forgeserve.tls.is_own = saved

    calls = []
    saved = (forgeserve.engine.forge_service_state, forgeserve.engine.kickstart, forgeserve._pid,
             forgeserve.cmd_stop, forgeserve.cmd_start, forgeserve.config.load)
    try:
        forgeserve.config.load = lambda: Cfg()
        forgeserve.engine.forge_service_state = lambda cfg, unit="forge": "loaded"
        forgeserve.engine.kickstart = lambda cfg, unit="serve", restart=False: calls.append(("kick", unit, restart)) or True
        forgeserve._pid = lambda: 4242
        forgeserve.cmd_stop = lambda a: calls.append(("stop", tuple(a))) or 0
        forgeserve.cmd_start = lambda a: calls.append(("start", tuple(a))) or 0
        rc = forgeserve._restart_page()
        ok(rc == 0 and calls == [("kick", "forge", True)],
           "_restart_page with a loaded unit: one restart through it, never a stop and then a start", (rc, calls))
        calls[:] = []
        forgeserve.engine.kickstart = lambda cfg, unit="serve", restart=False: calls.append(("kick", unit, restart)) and False
        ok(forgeserve._restart_page() == 1, "_restart_page: a restart the manager refused is rc 1")
        calls[:] = []
        forgeserve.engine.forge_service_state = lambda cfg, unit="forge": "none"
        rc = forgeserve._restart_page()
        ok(rc == 0 and calls == [("stop", ("--force",)), ("start", ())], "_restart_page by hand: stop --force, then start", (rc, calls))
        calls[:] = []
        forgeserve._pid = lambda: 0
        ok(forgeserve._restart_page() == 0 and calls == [], "_restart_page with nothing running: nothing", calls)
    finally:
        (forgeserve.engine.forge_service_state, forgeserve.engine.kickstart, forgeserve._pid,
         forgeserve.cmd_stop, forgeserve.cmd_start, forgeserve.config.load) = saved

    n = version.newest()
    rc, out = run(["git", "-C", REPO, "tag", "-l", "v[0-9]*", "--sort=-v:refname"])
    want = out.split()[0][1:] if rc == 0 and out.split() else ""
    ok(n == want and (n == "" or _re.match(r"^\d+\.\d+(\.\d+)?$", n)),
       "version.newest reads the newest v* tag as git sorts them, no subprocess", (n, want))


# a stand-in document for the page's own functions under node: an
# element keeps its children, a text node is its string, and innerHTML,
# outerHTML and insertAdjacentHTML throw, so a reply is never parsed
PAGE_DOM = r'''
function N(tag) { this.tag = tag; this.kids = []; this.className = ""; this.style = {}; }
N.prototype.appendChild = function (k) { this.kids.push(k); return k; };
N.prototype.addEventListener = function () {};
N.prototype.setAttribute = function () {};
Object.defineProperty(N.prototype, "textContent", { set: function (s) { this.kids = [{ text: String(s) }]; } });
["innerHTML", "outerHTML"].forEach(function (p) {
  Object.defineProperty(N.prototype, p, { set: function () { throw new Error(p + " was set"); } });
});
N.prototype.insertAdjacentHTML = function () { throw new Error("insertAdjacentHTML was called"); };
var document = { createElement: function (t) { return new N(t); }, createTextNode: function (s) { return { text: String(s) }; } };
function tree(n) {
  if (n.text !== undefined) return n.text;
  if (n.tag === "button") return null;
  return [n.tag].concat(n.kids.map(tree).filter(function (k) { return k !== null; }));
}
var cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(cases.map(function (c) { return tree(rich(new N("div"), c[0], c[1])).slice(1); })));
'''


def page_marks(ok):
    """#120: the page draws a reply's **bold** the way text.py's Wrap draws
    it at a tty, built as nodes: a strong holding a text node, never
    HTML. rich() and the helpers it calls are cut from the page's own
    spark.js and run under node against PAGE_DOM. Every case without a
    backtick is also fed to the real Wrap at a stand-in tty, and the two
    must agree on every bold span. Skipped with a notice where there is
    no node, as the page over TLS is without openssl."""
    node = shutil.which("node")
    if not node:
        print("  skip the page's marks   (no node binary here)")
        return
    from spark import text as _text
    with open(os.path.join(REPO, "lib", "spark", "forge", "spark.js"), encoding="utf-8") as f:
        js = f.read()
    ok(not re.search(r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML", js),
       "spark.js: no innerHTML, outerHTML or insertAdjacentHTML anywhere")
    ok('rich(d.appendChild(el("div", "txt")), text || "", role === "assistant")' in js
       and js.count("rich(clear(txt), acc, true)") == 2,
       "spark.js: a reply is marked when it streams in, when it stops and when a stored thread loads; a user's line is not")

    def cut(name):
        """one top-level function of the page, by its two-space indent"""
        m = re.search(r"^  function %s\(.*?^  }$" % name, js, re.S | re.M)
        return m.group(0) if m else ""
    # Exercise the shipped fetch/SSE reader, run panel and task buttons.
    parts = [re.search(r"^  var %s = \{.*?^  \};" % name, js, re.M | re.S).group(0)
             for name in ("api", "run", "doView")]
    probe = r"""
var nodes = {}, face = { think: function () {}, done: function () {} }, config = { load: function () {} };
function $(id) { return nodes[id] || (nodes[id] = new N("div")); }
function atEnd() { return false; }
N.prototype.scrollIntoView = N.prototype.focus = function () {};
N.prototype.querySelectorAll = function () { return []; };
N.prototype.addEventListener = function (evt, cb) { this[evt] = cb; };
var warning = 'event: warning\ndata: {"audit":"not-recorded"}\n\n';
var done = 'event: done\ndata: {"rc":0,"audit":"not-recorded"}\n\n';
var events = [done, warning + done], sent = [];
function fetch(path) {
  var body = events.shift();
  return Promise.resolve({ ok: true, body: {getReader: function () {
    return {read: function () {
      var chunk = body; body = "";
      return Promise.resolve({done: !chunk, value: Buffer.from(chunk)});
    }};
  }}});
}
function tick() { return new Promise(function(resolve) { setImmediate(resolve); }); }
(async function () {
  await run.go("model", ["none"]);
  var first = $("output").kids.map(function(k) { return k.text; }).join("");
  if (first !== "Warning: audit record was not saved.\n[exit 0]\n") throw Error("done");
  await run.go("update");
  var rows = $("output").kids.map(function(k) { return k.text; });
  if (events.length || rows.join("") !== "Warning: audit record was not saved.\n[exit 0]\n") throw Error("audit");
  api.post = function (path, body) {
    sent.push(body);
    if (path === "/api/do/run") return Promise.resolve({rc: body.proof ? 1 : 0});
    return Promise.resolve({task: "goal", thread: null, reply: body.task ? {kind: "done", rc: 1} :
        {kind: "cmd", command: "pwd", proof: "test -f absent"}});
  };
  doView.propose("goal"); await tick();
  var step = $("do-steps").kids[0];
  step.kids[2].kids[0].click(); await tick();
  if (sent.length !== 2) throw Error("proof ran without a click");
  step.kids[4].click(); await tick();
  step.kids[5].click(); await tick();
  if (sent.length !== 4 || sent.slice(1).some(function(b) {return b.task !== "goal";}) ||
      !sent[2].proof || $("do-steps").kids[1].kids[0].kids[0].text !== "failed") throw Error("task");
})().catch(function (err) { console.error(err); process.exitCode = 1; });
"""
    script = PAGE_DOM.split("var cases")[0] + cut("el") + "\n".join(parts) + probe
    p = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=10)
    ok(p.returncode == 0, "the page warns once per audit loss and links actual steps and checks to a goal", p.stderr[:300])
    # Drive the shipped chat and stream reader. No retry until the person sends.
    with open(os.path.join(REPO, "lib", "spark", "forge", "phones.js"), encoding="utf-8") as f:
        phone = f.read()
    chat = re.search(r"^  var chat = \{.*?^  \};", js, re.M | re.S).group(0)
    retry = r"""
var location = {protocol:"https:"}, me = {phone:true}, auth = {ok:true};
var navigator = {language:"en"}, localStorage = {getItem:function () {return "pt-BR";}};
document.documentElement = {};
document.querySelectorAll = function () {return [];};
function coarse() {return true;}
function mkBang() {}
function rich() {}
function clear(n) {n.kids = []; return n;}
var phones = window.sparkPhones($, el, clear, null, auth, me), text, requests = 0;
chat.status = chat.size = chat.load = function () {};
chat.msg = function () {
  text = new N("span");
  return {classList:{add:function(){},remove:function(){},contains:function(){return false;}},
          isConnected:true, querySelector:function () {return text;}, appendChild:function(){}};
};
var serve = fetch;
fetch = function (path) { requests++; return serve(path); };
(async function () {
  var box = $("chat-text");
  for (const kind of ["loading", "timeout", "auth", "done"]) {
    events.push(kind === "done" ? done : 'event: error\ndata: {"kind":"' + kind + '"}\n\n');
    box.value = "sample";
    var before = requests;
    chat.send();
    await tick();
    if (chat.busy || requests !== before + 1 || events.length) throw Error(kind + " request count");
    var line = text.kids[0] && text.kids[0].text;
    if (kind === "loading" && !line.includes("carregando")) throw Error("loading");
    if (kind === "timeout" && !line.includes("demorou")) throw Error("timeout");
    if (kind === "auth" && !line.includes("verificar")) throw Error("failure");
    if (box.value !== (["loading","timeout"].includes(kind) ? "sample" : "")) throw Error(kind + " draft");
  }
  events.push('event: error\ndata: {"kind":"timeout"}\n\n');
  box.value = "first"; chat.send(); box.value = "my edit"; await tick();
  if (box.value !== "my edit") throw Error("draft overwritten");
  events.push('event: error\ndata: {"kind":"timeout","thread":"kept"}\n\n');
  box.value = "partial"; chat.send(); await tick();
  if (box.value || chat.thread !== "kept") throw Error("partial turn");
  for (const [lang, loading, timeout] of [["en","still loading","too long"],["es","sigue cargando","demasiado"]]) {
    localStorage.getItem = function () {return lang;};
    var page = window.sparkPhones($, el, clear, null, auth, me);
    if (!page.retryMessage("loading").includes(loading) || !page.retryMessage("timeout").includes(timeout))
      throw Error(lang);
  }
})().catch(function (err) { console.error(err); process.exitCode = 1; });
"""
    script = (PAGE_DOM.split("var cases")[0] + cut("el") + parts[0] + chat +
              probe.split("(async function")[0] + "events = []; var window = {};\n" + phone + retry)
    p = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=10)
    ok(p.returncode == 0, "the phone explains a slow first reply and waits for an explicit resend", p.stderr[:450])
    # the server never saves a phone for the computer's own login: the page
    # says how to get one that can be saved, with no button that fails
    saving = r"""
(async function () {
  var $0 = $;
  $ = function (id) { var n = $0(id); if (id === "view-config") n.hidden = true; return n; };
  clear = function (n) { n.kids = []; n.text = undefined; return n; };
  fetch = function () { return Promise.resolve({ok:true, status:200, json:function () { return Promise.resolve({scope:"wifi"}); }}); };
  function words(n) { return n.text !== undefined ? n.text : n.kids.map(words).join("|"); }
  function buttons(n) { return (n.kids || []).reduce(function (a, k) { return a + buttons(k); }, n.tag === "button" ? 1 : 0); }
  for (const [lang, name] of [["en","NAME"],["pt-BR","NOME"],["es","NOMBRE"]]) {
    localStorage.getItem = function () {return lang;};
    me = {role:"user", user:"sample", computer:true};
    await window.sparkPhones($, el, clear, null, auth, me).load();
    if (buttons($0("phones")) || !words($0("phones")).includes("sk user invite " + name)) throw Error("own login " + lang);
    me = {role:"user", user:"sample"};
    await window.sparkPhones($, el, clear, null, auth, me).load();
    if (buttons($0("phones")) !== 2) throw Error("separate login " + lang);
  }
})().catch(function (err) { console.error(err); process.exitCode = 1; });
"""
    p = subprocess.run([node, "-e", script.replace(retry, retry.split("(async function")[0] + saving)], capture_output=True, text=True, timeout=10)
    ok(p.returncode == 0, "the page offers to save a phone only to a login the server will save", p.stderr[:450])
    src = "\n".join(cut(n) for n in ("el", "alnum", "marks", "codeSpans", "fenceBlock", "rich"))
    issue = ("1.  **Savory Rice and Egg Scramble with Spinach:** You could cook the rice first, ...\n"
             "2.  **Simple Spinach and Egg Fried Rice:** If you have some oil, ...")
    # [text, marked, the nodes the page builds: a string is a text node]
    want = [
        [issue, True, ["1.  ", ["strong", "Savory Rice and Egg Scramble with Spinach:"],
                       " You could cook the rice first, ...\n2.  ", ["strong", "Simple Spinach and Egg Fried Rice:"],
                       " If you have some oil, ..."]],
        ["rm *.txt, then **/ and 2*3*4 stay as typed", True, ["rm *.txt, then **/ and 2*3*4 stay as typed"]],
        ["*em* is plain, ***both*** is bold", True, ["em is plain, ", ["strong", "both"], " is bold"]],
        ["**not closed here\nnext line", True, [["strong", "not closed here"], "\nnext line"]],
        ["<b>x</b> & **y**", True, ["<b>x</b> & ", ["strong", "y"]]],
        ["`a**b**c` and **d `e` f**", True, [["code", "a**b**c"], " and ", ["strong", "d ", ["code", "e"], " f"]]],
        ["    **kept** in a code line", True, ["    **kept** in a code line"]],
        ["```\n**x**\n```\n**y**", True, [["pre", ["code", "**x**"]], ["strong", "y"]]],
        ["**the user's own** words", False, ["**the user's own** words"]],
    ]
    try:
        p = subprocess.run([node, "-e", src + PAGE_DOM], input=json.dumps([w[:2] for w in want]),
                           capture_output=True, text=True, timeout=30)
        got = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        p, got = None, None
        print("  node: %s" % e)
    ok(got is not None and len(got) == len(want), "the page's rich() runs under node, every case",
       p.stderr[-300:] if p else "")
    for (t, marked, nodes), g in zip(want, got or []):
        ok(g == nodes, "page: %r %s" % (t[:40], "drawn as the terminal draws it" if marked else "(a user's) stays as typed"),
           (g, nodes))

    class Tty(io.StringIO):
        def isatty(self):
            return True

    def wrap(t):
        """the terminal's bold spans for t, as the same nodes"""
        s = Tty()
        w = _text.Wrap(stream=s, mark=False)
        w.width, w.living = 10 ** 6, False
        w.feed(t)
        w.close()
        out, nodes, bold = s.getvalue()[:-1], [], False
        for part in re.split(r"(\x1b\[(?:1|22|0)m)", out):
            if part in ("\x1b[1m", "\x1b[22m", "\x1b[0m"):
                bold = part == "\x1b[1m"
            elif part:
                nodes.append(["strong", part] if bold else part)
        return nodes
    def fold(n):
        """Wrap folds a run of spaces between words into one, as the
        browser does"""
        if isinstance(n, str):
            return re.sub(r"(?<=\S)  +", " ", n)
        return [n[0]] + [fold(k) for k in n[1:]]
    for (t, marked, nodes) in want:
        if marked and "`" not in t:
            ok(wrap(t) == [fold(n) for n in nodes], "page and terminal agree on %r" % t[:40], (wrap(t), nodes))


def main():
    fails = 0

    def ok(cond, what, extra=""):
        nonlocal fails
        print("  %s %s%s" % ("ok  " if cond else "FAIL", what, ("   " + str(extra)[:300]) if extra and not cond else ""))
        fails += not cond

    chat_observation_cases(ok)
    engine_health(ok)
    transport_boundary(ok)
    crashed_logins(ok)
    generation_admission(ok)
    reply_interruptions(ok)
    verb_runner(ok)
    thread_view(ok)
    page_units(ok)
    page_marks(ok)

    stub = HTTPServer(("127.0.0.1", 0), Peek)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    stub_url = "http://127.0.0.1:%d" % stub.server_address[1]

    with tempfile.TemporaryDirectory(prefix="spark-forge-") as tmp:
        home = os.path.join(tmp, "home")
        bins = os.path.join(tmp, "bin")
        state = os.path.join(home, ".local", "state", "spark")
        for d in (home, bins, os.path.join(home, ".config", "spark"), state):
            os.makedirs(d)
        os.chmod(state, 0o700)
        for name in ("launchctl", "systemctl"):
            with open(os.path.join(bins, name), "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(bins, name), 0o755)
        # a tool that refuses an option, and a man that documents it: the
        # page's /api/do/run carries the man excerpt as the prompt does
        for name, body in (("fakeflag", "#!/bin/sh\necho \"fakeflag: unrecognized option '$1'\"\nexit 2\n"),
                           ("man", "#!/bin/sh\nprintf 'OPTIONS\\n     --frob  never an option here\\n'\n")):
            with open(os.path.join(bins, name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(bins, name), 0o755)
        with open(os.path.join(home, ".config", "spark", "soul"), "w") as f:
            f.write("Call yourself Fixture.\n")
        os.chmod(os.path.join(home, ".config", "spark", "soul"), 0o600)
        with open(os.path.join(state, "serve-url"), "w") as f:
            f.write(stub_url + "\n")
        port = free_port()
        url = "http://127.0.0.1:%d" % port
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SPARK_", "XDG_", "SITE_"))}
        env.update({"HOME": home, "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
                    "XDG_DATA_HOME": home + "/.local/share", "PATH": bins + ":" + env.get("PATH", ""),
                    "SPARK_SERVE_HOST": "127.0.0.1", "SPARK_API_KEY": smoke.TOKEN,
                    "SPARK_FORGE_PORT": str(port),
                    "SPARK_NO_APPLY": "1", "SPARK_NO_REFRESH": "1", "SPARK_SERVICE": "none", "SPARK_TIMEOUT": "5",
                    "SITE_NAME": "fixture", "SHELL": "/bin/bash", "TERM": "xterm-256color",
                    "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})

        env.update(smoke.init_env(tmp))

        def spark(*args, extra=None, stdin="", timeout=60):
            e = dict(env)
            e.update(extra or {})
            p = subprocess.run([sys.executable, SPARK] + list(args), input=stdin, capture_output=True, text=True, env=e, timeout=timeout)
            return p.returncode, p.stdout, p.stderr

        print("forge_smoke: stub llama-server at %s, forge at %s, HOME %s" % (stub_url, url, home))

        # No host was configured: the first run below serves at loopback.
        for command in (("forge", "--foreground"), ("forge", "on")):
            rc, out, err = spark(*command, extra={"SPARK_FORGE_HOST": "192.0.2.7"})
            ok(rc == 78 and "sk serve https" in out + err,
               "explicit LAN address without TLS: startup refused with remedy", out + err)
        rc, out, err = spark("serve", "--login", "--show-token", extra={"SPARK_FORGE_HOST": "192.0.2.7"})
        ok(rc == 78 and "token  " not in out and "#t=" not in out,
           "misconfigured off-host cleartext never prints pairing credentials")
        rc, out, _ = spark("check", "--porcelain", extra={"SPARK_FORGE_HOST": "192.0.2.7"})
        ok("configured page address needs https" in out, "check flags a LAN bind without claiming the page is running")
        # refusals before anything binds
        rc, out, err = spark("forge", "--foreground", "--host", "0.0.0.0")
        ok(rc == 78 and "0.0.0.0" in err, "--foreground --host 0.0.0.0 -> 78", err)
        rc, out, err = spark("forge", "--foreground", "--host", "0")
        ok(rc == 78 and "0 is 0.0.0.0, every interface" in err, "--foreground --host 0 (the short spelling) -> 78", err)
        rc, out, err = spark("forge", "--foreground", extra={"SPARK_FORGE_TOKEN": "short"})
        ok(rc == 2 and "sk forge -- SPARK_FORGE_TOKEN is shorter than 32 characters: refused" in out + err,
           "a SPARK_FORGE_TOKEN shorter than 32 characters is refused, exit 2", out + err)
        from spark import bind_check as _bc
        ok(all(_bc(h)[0] == "refuse" for h in ("0", "0.0", "00.0.0.0", "0.0.0.0", "::")),
           "bind_check refuses every spelling of the unspecified address")
        ok(all(_bc(h) == ("", "") for h in ("192.0.2.10", "127.0.0.1", "::1", "localhost", "")),
           "bind_check passes a LAN address, loopback, a hostname")
        ok(_bc("8.8.8.8")[0] == "warn", "bind_check warns on a public address", _bc("8.8.8.8"))
        rc, out, err = spark("forge", "-h")
        ok(rc == 0 and out.splitlines()[0] == "sk forge -- run the page's server", "spark forge -h signs (contract 8)", out)
        ok(all(len(l) <= 80 for l in out.splitlines()), "usage fits 80 columns")
        rc, out, _ = spark("forge")
        ok(rc == 0 and "not running" in out, "status before start: not running", out)
        rc, out, _ = spark("forge", "off")
        ok(rc == 0 and "not running" in out, "stop before start: not running, exit 0", out)

        rc, out, err = spark("forge", "--foreground")
        ok(rc == 78 and "managed page is off" in err, "a managed start respects the saved off", out + err)
        # Restore the default for the managed foreground and duplicate-start tests.
        with open(home + "/.config/spark/spark.env", "w") as cfg:
            cfg.write("SPARK_FORGE=auto\n")
        # the server, in the foreground
        p = subprocess.Popen([sys.executable, "-c", FORGE_WRAP, os.path.join(REPO, "lib"), SPARK, "forge", "--foreground"],
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 20
        st = 0
        while time.time() < deadline and st != 200:
            try:
                st, _, raw = req(url, "GET", "/api/health", timeout=2)
            except OSError:
                st = 0
            if st != 200:
                time.sleep(0.3)
        try:
            ok(st == 200, "--foreground answers /api/health")
            if st == 200:
                # the same probes the hardening row and tests/forge_probe.py run
                for name, held, detail in forge_probe.probe(url):
                    ok(held, "gate: " + name, detail)
            if st != 200:
                p.kill()
                print(p.communicate()[0][-2000:])
                return 1
            h = json.loads(raw)
            ok(h.get("forge") is True and h.get("status") == "ok" and h.get("name") == "fixture", "health: forge true, name", h)
            ok(h.get("model") == "stub-7b-q4" and h.get("upstream") == "ok", "health: the stub's model, upstream ok", h)
            ok(h.get("models") == {"spark": "loaded", "ember": "loaded"}, "health: models lists both roles, loaded", h)
            tok_path = state + "/forge-token"
            ok(os.path.isfile(tok_path) and oct(os.stat(tok_path).st_mode & 0o777) == "0o600", "forge-token 0600")
            token = open(tok_path).read().strip()
            rc0, out0, _ = spark("user", "add", "owner")
            ok(rc0 == 0 and "this machine is owner" in out0, "the box's own account minted and logged in", out0)
            rc0, out0, _ = spark("user", "add", "ualice", "--show-token")
            utoken = next((l.strip() for l in out0.splitlines() if len(l.strip()) >= 40 and " " not in l.strip()), "")
            ok(rc0 == 0 and utoken and "this machine is ualice" not in out0,
               "spark user add ualice: token shown once, login untouched", out0)
            rc0, out0, _ = spark("user", "add", "ubob", "--show-token")
            btoken = next((l.strip() for l in out0.splitlines() if len(l.strip()) >= 40 and " " not in l.strip()), "")
            ok(rc0 == 0 and btoken and btoken != utoken, "a second user, its own token", out0)
            ok(open(state + "/forge-url").read().strip() == url, "forge-url written")
            ok(int(open(state + "/forge.pid").read()) == p.pid, "forge.pid is the foreground pid")
            bearer = {"Authorization": "Bearer " + token}
            ubearer = {"Authorization": "Bearer " + utoken}
            XS = {"X-Spark": "1"}             # the write gate: a login goes through it too

            def login(tok, **kw):
                return req(url, "POST", "/api/login", {"token": tok}, headers=XS, **kw)

            # auth
            st, h, raw = req(url, "GET", "/api/check")
            ok(st == 401 and h.get("Cache-Control") == "no-store", "/api/check bare -> 401, no-store", (st, h))
            st, _, _ = req(url, "GET", "/api/check", headers={"Authorization": "Bearer nope"})
            ok(st == 401, "wrong bearer -> 401")
            t0 = time.time()
            st, _, _ = login("nope")
            ok(st == 401 and time.time() - t0 >= 1.0, "wrong login -> 401 after >= 1 s (%.1f s)" % (time.time() - t0))
            # a non-ASCII token is a WRONG token, never a 500: the compare
            # runs over bytes, so the 1 s cost and the counter still apply
            t0 = time.time()
            st, _, raw = login("café-token")
            ok(st == 401 and time.time() - t0 >= 1.0,
               "a non-ASCII token login -> 401 after >= 1 s, not a 500", (st, raw[:80]))
            st, _, _ = req(url, "GET", "/api/check", headers={"Authorization": "Bearer café"})
            ok(st == 401, "a non-ASCII bearer -> 401, not a 500", st)
            st, _, _ = req(url, "GET", "/api/check", headers={"Cookie": "spark_forge=café"})
            ok(st == 401, "a non-ASCII cookie -> 401, not a 500", st)
            # the handler carries a socket timeout, and the login sleep is
            # bounded: a burst of wrong logins cannot hold 100 threads
            from spark import forgeserve as _fsv
            ok(_fsv.Handler.timeout == 30, "the handler carries a 30 s socket timeout")
            ok(getattr(_fsv._PUNISH, "_initial_value", None) == 8,
               "the login punish sleep is bounded by a semaphore of 8")
            st, h, raw = login(token)
            sc = h.get("Set-Cookie", "")
            ok(st == 200 and sc.startswith("spark_forge=") and "HttpOnly" in sc and "SameSite=Strict" in sc and "Max-Age=7776000" in sc,
               "right login -> cookie HttpOnly, SameSite=Strict, 90 days", sc)
            cookie = {"Cookie": sc.split(";")[0]}
            st, _, raw = req(url, "GET", "/api/me", headers=cookie)
            d = json.loads(raw)
            ok(st == 200 and d.get("role") == "admin" and d.get("name") == "fixture" and d.get("version"),
               "/api/me with the admin cookie: role admin, name, version", raw[:100])
            st, _, raw = req(url, "GET", "/api/me", headers=bearer)
            ok(st == 200 and json.loads(raw).get("role") == "admin", "/api/me with the admin bearer: role admin", raw[:100])
            # the login goes through the write gate like every other POST:
            # a page on another origin cannot log a browser in
            st, _, _ = req(url, "POST", "/api/login", {"token": token})
            ok(st == 403, "login without X-Spark -> 403 (the write gate)", st)
            st, _, _ = req(url, "POST", "/api/login", {"token": token}, headers=dict(XS, Origin="http://evil.example"))
            ok(st == 403, "login with a foreign Origin -> 403", st)
            st, _, raw = req(url, "POST", "/api/login", {"token": token}, headers=dict(XS, **{"Content-Type": "text/plain"}))
            ok(st == 415 and json.loads(raw)["error"]["kind"] == "bad", "login with a text/plain body -> 415", (st, raw[:80]))
            # a session is minted, never derived: two logins, two cookies,
            # neither computable from the token, and a logout kills its own
            st, h2, _ = login(token)
            cookie2 = {"Cookie": h2.get("Set-Cookie", "").split(";")[0]}
            ok(st == 200 and cookie2["Cookie"] != cookie["Cookie"] and token not in cookie2["Cookie"],
               "a second admin login: a different cookie, not the token", (cookie["Cookie"][:30], cookie2["Cookie"][:30]))
            st, _, raw = req(url, "GET", "/api/me", headers=cookie2)
            ok(st == 200 and json.loads(raw).get("role") == "admin", "the second admin cookie works", raw[:80])
            st, _, _ = req(url, "POST", "/api/logout", {}, headers=dict(cookie2, **XS))
            ok(st == 200, "the admin logs the second one out", st)
            st, _, _ = req(url, "GET", "/api/me", headers=cookie2)
            ok(st == 401, "the logged-out admin cookie replayed -> 401 (its session died)", st)
            st, _, _ = req(url, "GET", "/api/me", headers=cookie)
            ok(st == 200, "the first admin cookie is untouched by the other's logout", st)
            with open(state + "/check.json", "w") as f:
                json.dump({"ts": int(time.time()) - 5, "name": "fixture", "version": "0", "counts": {"ok": 1, "fail": 0, "warn": 0, "na": 0},
                           "rows": [{"category": "SOFTWARE", "status": "ok", "name": "x", "value": "y", "remedy": ""}]}, f)
            st, h, raw = req(url, "GET", "/api/check", headers=cookie)
            d = json.loads(raw)
            ok(st == 200 and d["counts"]["ok"] == 1 and isinstance(d.get("age"), int), "cookie reads /api/check (with age)", (st, raw[:100]))
            ok(d.get("rows") and d.get("name") == "fixture" and h.get("X-Content-Type-Options") == "nosniff",
               "the admin's /api/check is check.json whole (rows, name), nosniff", (raw[:120], h))
            st, h, raw = req(url, "GET", "/api/check", headers=ubearer)
            d = json.loads(raw)
            ok(st == 200 and sorted(d) == ["age", "counts", "ts"] and d["counts"]["ok"] == 1
               and isinstance(d["age"], int) and h.get("X-Content-Type-Options") == "nosniff",
               "a user's /api/check: the counts alone -- no rows, no names, no sends", (st, raw[:120]))
            st, _, raw = req(url, "GET", "/api/stats?days=7", headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and "tg_mean" in d and "baseline" in d and "running" in d, "bearer reads /api/stats", raw[:100])
            st, _, _ = req(url, "GET", "/api/stats?days=2", headers=bearer)
            ok(st == 400, "days=2 -> 400")
            st, _, _ = req(url, "POST", "/api/check/refresh", {}, headers=bearer)
            ok(st == 403, "POST without X-Spark -> 403", st)
            st, _, _ = req(url, "POST", "/api/check/refresh", {}, headers=dict(bearer, **{"X-Spark": "1", "Host": "evil.example:1"}))
            ok(st == 400, "wrong Host -> 400", st)
            st, _, _ = req(url, "POST", "/api/check/refresh", {}, headers=dict(bearer, **{"X-Spark": "1", "Origin": "http://evil.example"}))
            ok(st == 403, "foreign Origin -> 403", st)
            st, _, _ = req(url, "POST", "/api/check/refresh", {}, headers=dict(bearer, **{"X-Spark": "1", "Origin": url}))
            ok(st == 202, "POST /api/check/refresh with X-Spark and a same-host Origin -> 202", st)
            st, _, _ = req(url, "POST", "/api/check/refresh", {}, headers=dict(bearer, **{"X-Spark": "1", "Host": "localhost:%d" % port}))
            ok(st == 202, "Host localhost:PORT is this machine", st)
            st, _, _ = req(url, "GET", "/api/nope", headers=bearer)
            ok(st == 404, "unknown /api route -> 404")

            # the OpenAI-compatible face: identity in, api-token on
            SEEN.clear()
            st, h, raw = req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "capital of France?"}], "stream": False}, headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and "Paris" in d["choices"][0]["message"]["content"], "non-stream chat: the stub's JSON comes back", raw[:200])
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0]
            ok(sys0.get("role") == "system" and "Call yourself Fixture." in sys0.get("content", ""), "the stub saw the soul in messages[0]", str(sys0)[:200])
            ok("You are spark, the assistant at" in sys0.get("content", ""), "no client system message: the forge's own is inserted", str(sys0)[:200])
            ok(SEEN.get("body", {}).get("model") == "ember", "no model in the request: ember goes upstream", SEEN.get("body", {}).get("model"))
            ok(SEEN.get("auth") == "Bearer " + smoke.TOKEN, "the api-token went upstream, not the forge token", SEEN.get("auth"))
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"messages": [{"role": "system", "content": "PREFIX-MARK"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            c = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(st == 200 and c.startswith("Call yourself Fixture.") and c.endswith("PREFIX-MARK"), "a client prefix comes after the identity", c[:200])
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"model": "spark", "messages": [{"role": "system", "content": "LINE-MARK"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            c = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(st == 200 and SEEN.get("body", {}).get("model") == "spark" and c == "LINE-MARK" and "Fixture" not in json.dumps(SEEN.get("body", {})),
               "model spark: passed through, the client's system message untouched, no identity", c[:200])
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"model": "ember", "messages": [{"role": "system", "content": "PREFIX-MARK"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            c = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(st == 200 and SEEN.get("body", {}).get("model") == "ember" and c.startswith("Call yourself Fixture."),
               "model ember explicit: the identity goes in", c[:200])
            # v1.78: only the served roles route -- spark, ember, or a
            # role's stem or name as /api/health shows it; the role goes up
            _st, _, _hraw = req(url, "GET", "/api/health")
            _roles = json.loads(_hraw).get("roles") or {}
            for _name, _role in ((_roles.get("ember"), "ember"), (_roles.get("spark"), "spark")):
                SEEN.clear()
                st, _, raw = req(url, "POST", "/v1/chat/completions",
                                 {"model": _name, "messages": [{"role": "user", "content": "what"}], "stream": False},
                                 headers=bearer)
                c = json.dumps(SEEN.get("body", {}))
                ok(st == 200 and bool(_name) and SEEN.get("body", {}).get("model") == _role
                   and ("Call yourself Fixture." in c) == (_role == "ember"),
                   "model %r (the %s role's stem): %s goes upstream" % (_name, _role, _role), (st, c[:200]))
            for _bad in ("gpt-4", "../ember", "Ember", 5, ["ember"], {"x": 1}):
                SEEN.clear()
                st, _, raw = req(url, "POST", "/v1/chat/completions",
                                 {"model": _bad, "messages": [{"role": "user", "content": "what"}], "stream": False},
                                 headers=bearer)
                ok(st == 400 and json.loads(raw)["error"]["kind"] == "model" and not SEEN,
                   "model %r is no role served here -> 400 model, nothing upstream" % (_bad,), (st, raw[:200]))
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"model": "", "messages": [{"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            ok(st == 200 and SEEN.get("body", {}).get("model") == "ember", "model empty: ember, as when missing", st)
            # "identity": false asks for the chat model bare
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"model": "ember", "identity": False, "messages": [{"role": "system", "content": "OWN-PERSONA"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sb = SEEN.get("body", {})
            ok(st == 200 and sb.get("model") == "ember" and sb.get("messages") == [{"role": "system", "content": "OWN-PERSONA"}, {"role": "user", "content": "what"}]
               and "Fixture" not in json.dumps(sb) and "identity" not in sb,
               "identity false: ember keeps the client's messages exactly, no soul, no identity key upstream", json.dumps(sb)[:200])
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"identity": False, "messages": [{"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sb = SEEN.get("body", {})
            ok(st == 200 and sb.get("model") == "ember" and sb.get("messages") == [{"role": "user", "content": "what"}] and "identity" not in sb,
               "identity false, no model: ember, and no system message is inserted", json.dumps(sb)[:200])
            SEEN.clear()
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"identity": True, "messages": [{"role": "system", "content": "PREFIX-MARK"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sb = SEEN.get("body", {})
            c = sb.get("messages", [{}])[0].get("content", "")
            ok(st == 200 and c.startswith("Call yourself Fixture.") and c.endswith("PREFIX-MARK") and "identity" not in sb,
               "identity true: the identity goes in, and the key stays here", c[:200])
            for bad in ("no", 0, None, [False]):
                SEEN.clear()
                st, _, raw = req(url, "POST", "/v1/chat/completions",
                                 {"identity": bad, "messages": [{"role": "user", "content": "what"}], "stream": False}, headers=bearer)
                ok(st == 400 and json.loads(raw) == {"error": {"kind": "bad", "hint": "identity is true or false"}} and not SEEN,
                   "identity %r -> 400, nothing upstream" % (bad,), raw[:200])
            st, h, raw = req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "what"}], "stream": True}, headers=bearer)
            text = raw.decode()
            ok(st == 200 and h.get("Content-Type", "").startswith("text/event-stream") and text.count("data:") >= 5 and "[DONE]" in text,
               "stream chat: the SSE deltas pass through", text[:200])
            st, _, _ = req(url, "POST", "/v1/chat/completions", {"messages": "x"}, headers=bearer)
            ok(st == 400, "messages not a list -> 400")
            # the bearer only: a browser's cookie does not open the model
            st, _, _ = req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "what"}], "stream": False}, headers=cookie)
            ok(st == 401, "/v1/chat/completions with a cookie only -> 401", st)
            # the forwarded request asks for at most V1_MAX_TOKENS
            for asked, expect in ((None, 8192), (99999, 8192), (-1, 8192), (100, 100)):
                SEEN.clear()
                vb = {"messages": [{"role": "user", "content": "what"}], "stream": False}
                if asked is not None:
                    vb["max_tokens"] = asked
                req(url, "POST", "/v1/chat/completions", vb, headers=bearer)
                ok(SEEN.get("body", {}).get("max_tokens") == expect,
                   "max_tokens %s goes upstream as %d" % (asked, expect), SEEN.get("body", {}).get("max_tokens"))
            SEEN.clear()
            req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "what"}], "stream": False, "n_predict": -1}, headers=bearer)
            ok(SEEN.get("body", {}).get("n_predict") == 8192, "n_predict -1 (no limit upstream) is capped too", SEEN.get("body", {}).get("n_predict"))
            st, _, raw = req(url, "GET", "/v1/models", headers=bearer)
            models = (json.loads(raw) if st == 200 else {}).get("data", [])
            ok(st == 200 and [(m.get("id"), m.get("aliases"), m.get("status")) for m in models]
               == [("stub-7b-q4", ["spark"], {"value": "loaded"}), ("stub-ember-q4", ["ember"], {"value": "loaded"})]
               and "/" not in raw.decode() and ".gguf" not in raw.decode(),
               "/v1/models: one entry a served role, the file's stem as id, never a path or the engine's own listing", raw[:200])

            # the monitor: the status line card left the page with v1.97
            st, _, _ = req(url, "GET", "/api/bar", headers=bearer, timeout=30)
            ok(st == 404, "/api/bar is gone (v1.97: the status line card left the page) -> 404", st)
            # what left this machine: the rows of spark stats --sends, for the window
            st, _, raw = req(url, "GET", "/api/stats?days=7", headers=bearer, timeout=30)
            d = json.loads(raw)
            ok(st == 200 and d.get("days") == 7 and isinstance(d.get("sends"), list)
               and all(set(r) == {"day", "dest", "bytes", "turns"} and isinstance(r["bytes"], int) for r in d["sends"]),
               "/api/stats carries sends: day, dest, bytes, turns a row (%d rows)" % len(d.get("sends") or []), raw[:200])
            st, _, raw = req(url, "GET", "/api/stats?days=1", headers=ubearer, timeout=30)
            ok(st == 403 and set(json.loads(raw)) == {"error"}, "/api/stats exposes no host metadata to a named user", raw[:100])
            # /api/models: the box's table for a client's `spark model`, any role
            st, _, raw = req(url, "GET", "/api/models", headers={"Authorization": "Bearer " + utoken}, timeout=30)
            dm = json.loads(raw)
            ok(st == 200 and dm.get("name") == "fixture" and dm.get("total_gb", 0) > 0 and dm.get("backend")
               and isinstance(dm.get("models"), list) and dm["models"] and "fits" in dm["models"][0],
               "/api/models (a user): name, total_gb, backend, the rows with a verdict", raw[:200])
            ok(token not in raw.decode() and utoken not in raw.decode() and home not in raw.decode(), "/api/models carries no token, no path")
            pending = [r for r in dm["models"] if r["name"] in ("qwen3-4b", "qwen3-14b", "qwen3-30b-a3b")]
            ok(len(pending) == 3 and all(r["open"] and r["license"].startswith("unverified ")
                                         and "Apache-2.0" in r["license"] for r in pending),
               "/api/models separates file and base terms for all three quantizations")
            # A local alias of the very same download has its own terms.
            # Use the real table and clients, without applying any model.
            with open(os.path.join(REPO, "models.env")) as f:
                pin = next(line for line in f if line.startswith("MODEL_QWEN3_4B="))
            mirror = (pin.replace("MODEL_QWEN3_4B=", "MODEL_LAB_COPY=")
                      + 'MODEL_LAB_COPY_LICENSE="LabUse https://example.org/terms"\n'
                      + 'MODEL_LAB_COPY_NOTE="Ask before copying"\n')
            catalog = os.path.join(home, ".config", "spark", "models.env")
            with open(catalog, "x") as f:
                f.write(mirror)
            try:
                st, _, raw = req(url, "GET", "/api/models", headers=ubearer, timeout=30)
                alias = next(r for r in json.loads(raw)["models"] if r["name"] == "lab-copy")
                ok(st == 200 and alias["license"] == "LabUse https://example.org/terms"
                   and alias["note"] == "Ask before copying" and not alias["open"]
                   and alias["source"] == "user" and alias["mark"] == "u",
                   "mirror: API keeps user terms, note and origin")
                rc, out, _ = spark("model", "list")
                ok(rc == 0 and any("u lab-copy" in line and "LabUse" in line for line in out.splitlines())
                   and "Ask before copying" in out and out.count("Apache-2.0 covers the base") == 3,
                   "mirror: CLI keeps the local terms beside three built-in warnings")
                rc, out, _ = spark("model", "--porcelain")
                ok(rc == 0 and any(line.startswith("lab-copy\tuser\t") and "\tLabUse\t" in line
                                   for line in out.splitlines()), "mirror: porcelain keeps user declaration")
                listed = subprocess.run(["sh", os.path.join(REPO, "bootstrap.sh"), "--list-models"],
                                        env=dict(env, SITE_AI_MODEL="lab-copy"), text=True, capture_output=True, timeout=60)
                ok(listed.returncode == 0 and "*u lab-copy " in listed.stdout and "? qwen3-4b " in listed.stdout,
                   "mirror: bootstrap keeps the user marker and the built-in warning")
                rc, out, _ = spark("ver", "--sbom")
                item = next(c for c in json.loads(out)["components"] if c["name"] == "lab-copy")
                ok(rc == 0 and item["licenses"] == [{"license": {"name": "NOASSERTION"}}]
                   and {"name": "spark:declared", "value": "LabUse"} in item["properties"],
                   "mirror: SBOM separates declared terms from the artifact review")
            finally:
                os.remove(catalog)
            with tempfile.TemporaryDirectory() as lab:
                os.mkdir(os.path.join(lab, "spark"))
                with open(os.path.join(lab, "spark", "models.env"), "w") as f:
                    f.write(mirror)
                extra = dict(XDG_CONFIG_HOME=lab, XDG_STATE_HOME=lab + "/state")
                for command in (("model", "lab-copy"), ("setup", "--yes", "--no-serve", "--no-demo", "--model", "lab-copy")):
                    rc, out, err = spark(*command, extra=extra)
                    said = "lab-copy licence: LabUse https://example.org/terms" if command[0] == "model" else "lab-copy: LabUse, example.org/terms"
                    ok(rc == 0 and said in out
                       and "Ask before copying" in out, "mirror: " + command[0] + " shows local terms on selection", err[:200])
            # the table follows site.env as it is NOW: `spark model NAME` restarts
            # spark-serve, not the forge, and the forge used to answer from the
            # config it started with (the star stayed on the old pick)
            site_env = os.path.join(home, ".config", "spark", "site.env")
            site_was = open(site_env).read() if os.path.exists(site_env) else None

            def pick_after(name, when):
                with open(site_env, "w") as f:
                    f.write("SITE_AI_MODEL=%s\n" % name)
                os.utime(site_env, (when, when))
                st, _, raw = req(url, "GET", "/api/models", headers={"Authorization": "Bearer " + utoken}, timeout=30)
                return st, [r["name"] for r in json.loads(raw)["models"] if r.get("role") == "spark"]
            st1, pick1 = pick_after("qwen3-5-2b", time.time() + 5)
            st2, pick2 = pick_after("qwen3-4b", time.time() + 10)
            ok(st1 == 200 and pick1 == ["qwen3-5-2b"] and st2 == 200 and pick2 == ["qwen3-4b"],
               "/api/models follows site.env without a restart (the pick moved)", "%s -> %s" % (pick1, pick2))
            if site_was is None:
                os.remove(site_env)
            else:
                with open(site_env, "w") as f:
                    f.write(site_was)
            rc0, out0, _ = spark("model", extra={"SITE_AI_MODEL": "none", "SITE_PEER_AI_URL": url,
                                                 "SPARK_FORGE_TOKEN": utoken, "SPARK_MEM_TOTAL_GB": "1"})
            head0 = " ".join(out0.splitlines()[:2])
            ok(rc0 == 0 and "a client of " + url in head0 and "the other machine's table" in head0 and "%.0f GB for models" % dm["total_gb"] in head0
               and " 1 GB" not in head0,
               "spark model on a client of this FORGE prints the other machine's table, not its own 1 GB", out0[:300])
            ok(any(ln.endswith("tok/s") or ln.endswith("too big") for ln in out0.splitlines()), "the peer's rows carry the peer's verdicts", out0[:300])
            # /api/config with a spark.env naming the secret files (the real
            # paths, so the running forge keeps its token) and a key with
            # TOKEN in its name the reader accepts as it is
            spark_env = os.path.join(home, ".config", "spark", "spark.env")
            spark_was = open(spark_env).read() if os.path.exists(spark_env) else None
            with open(spark_env, "w") as f:
                f.write("SPARK_API_KEY_FILE=%s/api-token\nSPARK_FORGE_TOKEN_FILE=%s/forge-token\nSPARK_PAGE_TOKEN=abc\n"
                        "SPARK_LOOK_MOTION=on\n" % (state, state))   # a key v1.69 removed: it loads, ignored
            st, _, raw = req(url, "GET", "/api/config", headers=bearer, timeout=30)
            d = json.loads(raw)

            def keys(x, acc):
                if isinstance(x, dict):
                    for k, v in x.items():
                        acc.append(k)
                        keys(v, acc)
                elif isinstance(x, list):
                    for v in x:
                        keys(v, acc)
                return acc
            ks = keys(d, [])
            ok(st == 200 and "themes" not in d and "models" in d and "effective" in d
               and not any(k in d["effective"] for k in ("SITE_THEME", "SITE_FONT_FACE", "SITE_QUIET_BOOT",
                                                          "SITE_QUIET_START", "SITE_QUIET_AUDIO", "SPARK_LOOK_MOTION"))
               and "SPARK_LOOK" in d["effective"],
               "/api/config: models, effective (SPARK_LOOK); no palettes, no removed keys", raw[:200])
            hf = d.get("https") or {}
            ok(isinstance(hf, dict) and hf.get("mode") == "off" and hf.get("link", "").endswith("/login") and "ca" not in hf,
               "/api/config carries https: mode off, the page's link, no root over plain http", hf)
            secret = [k for k in ks if re.search("KEY|TOKEN|SECRET", k)]
            ok(not secret, "/api/config never names a key matching KEY|TOKEN|SECRET (spark.env holds three)", secret)
            ok(token not in raw.decode() and smoke.TOKEN not in raw.decode() and "forge-token" not in raw.decode()
               and "api-token" not in raw.decode(), "/api/config carries no token value, no token file path")
            if spark_was is None:
                os.remove(spark_env)
            else:
                with open(spark_env, "w") as f:
                    f.write(spark_was)
            st, _, _ = req(url, "GET", "/api/theme", headers=bearer)
            ok(st == 404, "/api/theme is gone (v1.62: the look left core) -> 404", st)
            st, _, raw = req(url, "GET", "/api/serve", headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and d["url"] == stub_url and d["health"] == "ok" and d["model"] == "stub-7b-q4" and "log" not in d,
               "/api/serve sees the upstream, and carries no log tail (v1.97)", raw[:200])
            st, _, raw = req(url, "GET", "/api/gpu", headers=bearer)
            ok(st == 200 and isinstance(json.loads(raw), dict), "/api/gpu")
            st, _, raw = req(url, "GET", "/api/bench", headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and "now" in d and "baseline" in d and "tune" in d, "/api/bench", raw[:100])
            # the request line lands after the response left (it carries the
            # time taken), and the server is threaded: give it a moment.
            # The window has to be wider than the poll can fill -- every
            # poll writes a log line of its own, so waiting on a tail of 3
            # pushes the line being waited for out of its own window the
            # moment the server is slow enough to need a second look.
            st, _, _ = req(url, "GET", "/api/log?n=30", headers=bearer)
            ok(st == 404, "/api/log is gone (v1.97: nothing on the page read it) -> 404", st)
            lg = forge_log(state, lambda t: "login failed" in t and "wrong bearer" in t)
            ok(oct(os.stat(state + "/forge.log").st_mode & 0o777) == "0o600" and token not in lg and smoke.TOKEN not in lg, "forge.log 0600, no token in it")
            ok("login failed" in lg and "wrong bearer" in lg, "forge.log has the login events", lg[-300:])
            # events: the first bytes carry the snapshot
            u = urllib.parse.urlsplit(url)
            c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            c.request("GET", "/api/events", None, bearer)
            r = c.getresponse()
            head = ""
            while "event: serve" not in head and len(head) < 4000:
                line = r.readline().decode()
                if not line:
                    break
                head += line
            c.close()
            ok(r.status == 200 and "event: check" in head and "event: serve" in head
               and "event: bar" not in head and "event: log" not in head,
               "/api/events opens with check and serve, and no bar or log event (v1.97)", head[:200])
            # a browser that hangs up mid-stream must not kill the server
            # (bin/spark sets SIGPIPE to SIG_DFL for pipes; the forge ignores it)
            import socket as _socket
            c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            c.request("POST", "/api/chat", json.dumps({"text": "count"}).encode(),
                      dict(bearer, **{"X-Spark": "1", "Origin": url, "Content-Type": "application/json"}))
            sk = c.sock
            r = c.getresponse()
            r.read(1)
            sk.setsockopt(_socket.SOL_SOCKET, _socket.SO_LINGER,
                          __import__("struct").pack("ii", 1, 0))
            sk.close()
            time.sleep(1.0)
            st, _, raw = req(url, "GET", "/api/health")
            ok(st == 200 and b"forge" in raw, "the forge outlives a client that hung up mid-stream", st)
            for f in __import__("glob").glob(state + "/users/*/threads/*.sealed"):
                os.remove(f)  # the hung-up chat's thread; later cases start clean
            # the header's food: /api/health names each role's model
            st, _, raw = req(url, "GET", "/api/health")
            hj = json.loads(raw)
            ok(st == 200 and hj.get("roles", {}).get("spark") and hj.get("roles", {}).get("ember"),
               "/api/health carries roles with each model's stem", hj.get("roles"))
            st, _, raw = req(url, "POST", "/api/chat", {"text": "count"},
                             headers=dict(bearer, **{"X-Spark": "1", "Origin": url, "Content-Type": "application/json"}), timeout=30)
            dn = [d for e, d in sse(raw) if e == "done"]
            ok(hj.get("names", {}).get("ember") and set(hj.get("names", {})) == set(hj.get("roles", {})),
               "/api/health carries names: each role's model by its name in the list", hj.get("names"))
            ok(st == 200 and dn and dn[0].get("model") == hj["names"]["ember"],
               "the chat's done event names the ember's model by its name", dn)
            for f in __import__("glob").glob(state + "/users/*/threads/*.sealed"):
                os.remove(f)

            # the page, when the sibling has written it
            if os.path.isfile(os.path.join(REPO, "lib", "spark", "forge", "index.html")):
                st, h, raw = req(url, "GET", "/")
                ok(st == 200 and h.get("Content-Type", "").startswith("text/html") and h.get("Content-Security-Policy") == "default-src 'self'"
                   and h.get("X-Frame-Options") == "DENY" and h.get("X-Content-Type-Options") == "nosniff" and "ETag" in h,
                   "GET / is the page with CSP, DENY, nosniff", (st, h))
                st, _, _ = req(url, "GET", "/", headers={"If-None-Match": h["ETag"]})
                ok(st == 304, "ETag round trip -> 304")
                st, _, _ = req(url, "GET", "/login")
                ok(st == 200, "/login is the page too")
            st, _, _ = req(url, "GET", "/static/../__init__.py")
            ok(st == 404, "no path traversal under /static/", st)
            st, _, _ = req(url, "GET", "/static/nope.js")
            ok(st == 404, "unknown static name -> 404")

            # the standalone face: manifest, favicon, the drawn touch icon
            # (the two files ride with the page; the icon is always there)
            if os.path.isfile(os.path.join(REPO, "lib", "spark", "forge", "manifest.webmanifest")):
                st, h, raw = req(url, "GET", "/manifest.webmanifest")
                d = {}
                try:
                    d = json.loads(raw)
                except ValueError:
                    pass
                ok(st == 200 and h.get("Content-Type", "").startswith("application/manifest+json")
                   and d.get("start_url") == "/", "/manifest.webmanifest: 200, its type, start_url /, no token", (st, h, raw[:200]))
                st, _, _ = req(url, "GET", "/manifest.webmanifest", headers={"If-None-Match": h.get("ETag", "")})
                ok(st == 304, "manifest ETag round trip -> 304", st)
            if os.path.isfile(os.path.join(REPO, "lib", "spark", "forge", "favicon.svg")):
                st, h, raw = req(url, "GET", "/static/favicon.svg")
                ok(st == 200 and h.get("Content-Type", "").startswith("image/svg+xml"),
                   "/static/favicon.svg: 200, image/svg+xml, no token", (st, h))
            st, h, raw = req(url, "GET", "/apple-touch-icon.png")
            dims = struct.unpack(">II", raw[16:24]) if len(raw) >= 24 else (0, 0)
            ok(st == 200 and h.get("Content-Type") == "image/png" and raw[:8] == b"\x89PNG\r\n\x1a\n" and dims == (180, 180),
               "/apple-touch-icon.png: 200, a real 180x180 PNG, no token", (st, h.get("Content-Type"), dims))
            st, _, _ = req(url, "GET", "/apple-touch-icon.png", headers={"If-None-Match": h.get("ETag", "")})
            ok(st == 304, "touch icon ETag round trip -> 304", st)


            # the page's food: threads, chat, soul, memory, do, the verb runner
            post = dict(bearer, **{"X-Spark": "1", "Origin": url})
            st, _, raw = req(url, "GET", "/api/threads?n=30", headers=bearer)
            ok(st == 200 and json.loads(raw) == {"threads": []}, "/api/threads: empty at first", raw[:100])
            SEEN.clear()
            observation = {"schema": 1, "kind": "fixture", "workload": "native_forge_chat",
                           "held_out_quality": "not_run"}
            st, h, raw = req(url, "POST", "/api/chat", {"text": "count"}, headers=post, timeout=30,
                             observation=observation)
            print("chat-observation: " + json.dumps(observation, sort_keys=True))
            first, done_ms = observation["first_content_delta_ms"], observation["done_event_ms"]
            ok(observation["outcome"] == "complete" and first is not None and done_ms is not None and done_ms >= first >= 0,
               "chat timing: content and done reached the loopback fixture client in order", observation)
            evs = sse(raw)
            deltas = "".join(d["t"] for e, d in evs if e == "delta")
            done = [d for e, d in evs if e == "done"]
            ok(st == 200 and h.get("Content-Type", "").startswith("text/event-stream") and h.get("Cache-Control") == "no-store",
               "/api/chat answers SSE, no-store", (st, h))
            ok(deltas == "2" and done and done[0].get("thread") and isinstance(done[0].get("ms"), int),
               "chat: the deltas join to the stub's answer (system + line = 2), done names a thread", evs)
            ok(SEEN.get("auth") == "Bearer " + smoke.TOKEN, "chat went upstream with the api-token, not back into the forge", SEEN.get("auth"))
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(sys0.startswith("You are on ") and "Call yourself Fixture." in sys0 and "This is a conversation" in sys0,
               "chat: an in-process reply carries the machine line, identity and the chat mode", sys0[:200])
            ok("Preferred when installed" not in sys0 and "Flags that exist" not in sys0,
               "chat through the forge sheds the shell costume", sys0[:200])
            ok(SEEN.get("body", {}).get("model") == "ember", "chat goes upstream as the ember", SEEN.get("body", {}).get("model"))
            tid = done[0]["thread"] if done else ""
            tpaths = __import__("glob").glob(state + "/users/*/threads/" + tid + ".sealed")
            tpath = tpaths[0] if tpaths else ""
            ok(bool(tpath) and oct(os.stat(tpath).st_mode & 0o777) == "0o600"
               and open(tpath, "rb").read(23) == b"spark-sealed-v1 thread ",
               "the thread file exists, 0600, sealed", tpath)
            st, _, raw = req(url, "GET", "/api/threads", headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and len(d["threads"]) == 1 and d["threads"][0]["id"] == tid and d["threads"][0]["turns"] == 1, "/api/threads lists it with 1 turn", raw[:200])
            st, _, raw = req(url, "GET", "/api/threads/" + tid, headers=cookie)
            d = json.loads(raw)
            ok(st == 200 and d["id"] == tid and [m["role"] for m in d["messages"]] == ["user", "assistant"] and d["messages"][1]["text"] == "2",
               "/api/threads/<id>: the 2 messages", raw[:200])
            st, _, raw = req(url, "POST", "/api/chat", {"thread": tid, "text": "count", "mode": "ask"}, headers=post, timeout=30)
            evs = sse(raw)
            ok(st == 200 and "".join(d["t"] for e, d in evs if e == "delta") == "4", "a second chat on the thread: the stub saw 4 messages", evs)
            st, _, raw = req(url, "GET", "/api/threads?n=30", headers=bearer)
            ok(json.loads(raw)["threads"][0]["turns"] == 2, "the thread has 2 turns now", raw[:200])
            # the page going on with a thread a terminal chat's /read began
            # (seeded in the owner's store, then removed): the file rides the
            # history to the model, and never the thread's view to the page
            seed = ("import sys; sys.path.insert(0, sys.argv[1]); from spark import config, forge; "
                    "cfg = config.load(); st = forge.local_store(provision=True); t = st.new_thread(cfg); "
                    "st.append(cfg, t, 'user', '/read @gate.txt when', mode='read', "
                    "source_origin=%r, " % stub_url +
                    "source='File gate.txt:\\nTickets are two dollars'); "
                    "st.append(cfg, t, 'assistant', 'It opens at nine', kind='read'); print(t)")
            sp = subprocess.run([sys.executable, "-c", seed, os.path.join(REPO, "lib")], env=env,
                                capture_output=True, text=True, timeout=30)
            rtid = sp.stdout.strip()
            st, _, raw = req(url, "POST", "/api/chat", {"thread": rtid, "text": "and for children?", "mode": "ask"},
                             headers=post, timeout=30)
            hist = SEEN.get("body", {}).get("messages", [])
            ok(st == 200 and rtid and any("Tickets are two dollars" in (m.get("content") or "") for m in hist[1:-1]),
               "the page going on with a /read's thread: the file rides the history to the model",
               sp.stderr[-200:] + json.dumps(hist)[-300:])
            st, _, raw = req(url, "GET", "/api/threads/" + rtid, headers=cookie)
            view = raw.decode("utf-8", "replace")
            ok(st == 200 and '"/read @gate.txt when"' in view and "Tickets" not in view and '"source"' not in view,
               "GET /api/threads/<id> of that thread: its words, never the file's text", view[:300])
            subprocess.run([sys.executable, "-c", "import os, sys; sys.path.insert(0, sys.argv[1]); from spark import forge; "
                            "os.remove(forge.local_store()._path(sys.argv[2]))", os.path.join(REPO, "lib"), rtid],
                           env=env, capture_output=True, timeout=30)
            st, _, _ = req(url, "POST", "/api/chat", {"thread": "2099-01-01-000000", "text": "x"}, headers=post)
            ok(st == 404, "chat on an unknown thread -> 404", st)
            st, _, _ = req(url, "POST", "/api/chat", {"thread": "../etc", "text": "x"}, headers=post)
            ok(st == 400, "chat with a bad thread id -> 400", st)
            st, _, _ = req(url, "GET", "/api/threads/../etc", headers=bearer)
            ok(st == 404, "GET /api/threads/../etc -> 404 (two segments: off the table, no handler sees it)", st)
            st, _, _ = req(url, "GET", "/api/threads/bad.id", headers=bearer)
            ok(st == 400, "GET /api/threads/<bad id> -> 400", st)
            st, _, _ = req(url, "POST", "/api/chat", {"text": "  "}, headers=post)
            ok(st == 400, "chat with empty text -> 400", st)
            st, _, _ = req(url, "POST", "/api/chat", {"text": "x", "mode": "do"}, headers=post)
            ok(st == 400, "chat mode do -> 400", st)
            st, _, raw = req(url, "POST", "/api/chat", {"thread": tid, "text": "count", "mode": "chat"}, headers=post, timeout=30)
            ok(st == 200 and any(e == "done" for e, _d in sse(raw)), "mode chat works", st)
            st, _, raw = req(url, "POST", "/api/chat", {"thread": tid, "text": "count", "mode": "talk"}, headers=post, timeout=30)
            ok(st == 200 and any(e == "done" for e, _d in sse(raw)), "mode talk still accepted (the old name of chat)", st)

            # the stop button: a client that hangs up mid-stream still
            # lands the turn -- the user line and the partial (partial=True)
            u2 = urllib.parse.urlsplit(url)
            c2 = http.client.HTTPConnection(u2.hostname, u2.port, timeout=10)
            c2.request("POST", "/api/chat", json.dumps({"text": "dripfeed"}).encode(),
                       dict(post, **{"Content-Type": "application/json"}))
            r2 = c2.getresponse()
            buf, t_end = b"", time.time() + 10
            while b"event: delta" not in buf and time.time() < t_end:
                chunk = r2.read1(512)
                if not chunk:
                    break
                buf += chunk
            # stop: the socket just goes away (RST, like a browser abort);
            # the OS socket sits under the response once the SSE detaches
            r2.fp.raw._sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            r2.close()
            c2.close()
            got, t_end = None, time.time() + 10
            while got is None and time.time() < t_end:
                time.sleep(0.2)
                st, _, raw = req(url, "GET", "/api/threads?n=10", headers=bearer)
                for t in json.loads(raw).get("threads", []):
                    st2, _, raw2 = req(url, "GET", "/api/threads/" + t["id"], headers=bearer)
                    ms2 = json.loads(raw2).get("messages", [])
                    if (any(m["role"] == "user" and m["text"] == "dripfeed" for m in ms2)
                            and ms2[-1]["role"] == "assistant"):
                        got = ms2
                        break
            ok(got is not None and got[-1]["role"] == "assistant" and got[-1].get("partial") is True
               and got[-1]["text"] and set(got[-1]["text"]) == {"a"},
               "a hung-up chat records the user line and the partial reply, partial=True", got)

            # a client that hangs up WHILE QUEUED pays no prefill and
            # lands no thread: A holds the model with a dripfeed, B gets
            # `queued` and vanishes -- the server logs 499, nothing lands
            st, _, raw = req(url, "GET", "/api/threads?n=50", headers=bearer)
            n_before = len(json.loads(raw)["threads"])
            a_done = []

            def _chat_a():
                a_done.append(req(url, "POST", "/api/chat", {"text": "dripfeed"}, headers=post, timeout=30))
            ta = threading.Thread(target=_chat_a)
            ta.start()
            time.sleep(0.4)                    # A holds the chat lock now
            cb = http.client.HTTPConnection(u2.hostname, u2.port, timeout=10)
            cb.request("POST", "/api/chat", json.dumps({"text": "leftbehind"}).encode(),
                       dict(post, **{"Content-Type": "application/json"}))
            rb = cb.getresponse()
            bufb, t_end = b"", time.time() + 10
            while b"event: queued" not in bufb and time.time() < t_end:
                ch = rb.read1(256)
                if not ch:
                    break
                bufb += ch
            rb.fp.raw._sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            rb.close()
            cb.close()
            ta.join(timeout=30)
            time.sleep(0.5)
            st, _, raw = req(url, "GET", "/api/threads?n=50", headers=bearer)
            th = json.loads(raw)["threads"]
            leftover = []
            for t in th:
                _st2, _, raw2 = req(url, "GET", "/api/threads/" + t["id"], headers=bearer)
                if any(m.get("text") == "leftbehind" for m in json.loads(raw2).get("messages", [])):
                    leftover.append(t["id"])
            ok(b"event: queued" in bufb and not leftover and len(th) == n_before + 1,
               "a client that left while queued lands no thread",
               (bufb[:40], n_before, len(th), leftover))

            # a reply cut mid-stream keeps its thread: the error event
            # carries the id the partial landed on, and the next message
            # continues that same thread
            st, h, raw = req(url, "POST", "/api/chat", {"text": "cutfeed"}, headers=post, timeout=30)
            evs = sse(raw)
            cut_err = next((d for e, d in evs if e == "error"), None)
            ctid = (cut_err or {}).get("thread", "")
            ok(st == 200 and cut_err and cut_err.get("kind") == "cut" and ctid,
               "a cut reply's error event names the thread the partial landed on", evs)
            st, _, raw2 = req(url, "GET", "/api/threads/" + str(ctid), headers=bearer)
            ms3 = json.loads(raw2).get("messages", []) if st == 200 else []
            ok(st == 200 and any(m.get("text") == "cutfeed" for m in ms3)
               and ms3 and ms3[-1].get("partial") is True,
               "the cut thread holds the user line and the partial", (st, ms3))
            st, _, raw3 = req(url, "POST", "/api/chat", {"text": "count", "thread": ctid}, headers=post, timeout=30)
            evs3 = sse(raw3)
            ok(st == 200 and next((d.get("thread") for e, d in evs3 if e == "done"), "") == ctid,
               "the next message continues the same thread", evs3)

            # Timeouts use the same saved-thread contract as disconnects.
            for prompt in ("emptytimeoutfeed", "timeoutfeed"):
                st, _, raw = req(url, "POST", "/api/chat", {"text": prompt}, headers=post, timeout=30)
                evs = sse(raw)
                err = next((d for e, d in evs if e == "error"), {})
                ok(err.get("kind") == "timeout" and not any(e == "done" for e, d in evs),
                   "a timeout emits an error, never a successful done", evs)
                if prompt == "emptytimeoutfeed":
                    ok(not err.get("thread") and not any(e == "delta" for e, d in evs),
                       "a timeout before content lands no turn", evs)
                    continue
                tid = err.get("thread")
                st, _, raw = req(url, "GET", "/api/threads/" + str(tid), headers=bearer)
                rows = json.loads(raw).get("messages", [])
                ok(st == 200 and len(rows) == 2 and rows[-1].get("partial") is True
                   and rows[-1]["text"] == "half an ", "timeout saves one incomplete assistant turn", rows)
                st, _, raw = req(url, "POST", "/api/chat", {"text": "go on", "thread": tid}, headers=post)
                ok(next((d.get("thread") for e, d in sse(raw) if e == "done"), None) == tid
                   and any(m.get("content") == "half an " for m in SEEN["body"]["messages"]),
                   "timeout follow-up reaches the model with the partial on its original thread")

            st, _, raw = req(url, "GET", "/api/soul", headers=bearer)
            d = json.loads(raw)
            ok(st == 200 and d == {"text": "Call yourself Fixture.", "source": "file"}, "/api/soul: the fixture soul", raw[:100])
            st, _, raw = req(url, "POST", "/api/soul", {"text": "New soul."}, headers=post)
            soulf = home + "/.config/spark/soul"
            ok(st == 200 and json.loads(raw) == {"chars": 9, "cut": False, "part": "soul"} and open(soulf).read() == "New soul.\n"
               and oct(os.stat(soulf).st_mode & 0o777) == "0o600", "POST /api/soul writes the file 0600", raw[:100])
            st, _, raw = req(url, "GET", "/api/soul", headers=bearer)
            ok(json.loads(raw)["text"] == "New soul.", "GET /api/soul reflects it", raw[:100])
            SEEN.clear()
            req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok("New soul." in sys0 and "Fixture" not in sys0, "the next /v1 request carries the new soul", sys0[:200])
            st, _, _ = req(url, "POST", "/api/soul", {"text": "Call yourself Fixture."}, headers=post)
            ok(st == 200 and open(soulf).read() == "Call yourself Fixture.\n", "and back to the fixture soul")
            rc, out, _ = spark("serve", "--audit", "--porcelain")
            souls = [l.split("\t") for l in out.splitlines() if l.split("\t")[2:3] == ["soul"]]
            ok(rc == 0 and len(souls) == 2 and souls[0][3] == "chars=9 part=soul",
               "POST /api/soul writes an audit record each time: the part and its length, never the text", out[-300:])

            st, _, raw = req(url, "GET", "/api/memory", headers=bearer)
            ok(st == 200 and json.loads(raw) == {"facts": [], "on": True}, "/api/memory: nothing yet, on", raw[:100])
            st, _, raw = req(url, "POST", "/api/memory", {"text": "the box is  called forge"}, headers=post)
            ok(st == 200 and json.loads(raw) == {"n": 1, "text": "the box is called forge"}, "POST /api/memory keeps a fact (spaces folded)", raw[:100])
            rc, out, _ = spark("memory")
            ok(rc == 0 and "1 fact" in out and "1   the box is called forge" in out, "spark memory on the same HOME lists it", out)
            st, _, raw = req(url, "GET", "/api/memory", headers=bearer)
            ok(json.loads(raw)["facts"] == [{"n": 1, "text": "the box is called forge"}], "GET /api/memory lists it numbered", raw[:100])
            st, _, _ = req(url, "POST", "/api/memory", {"text": "The box is called forge"}, headers=post)
            ok(st == 409, "the same fact again -> 409", st)
            st, _, _ = req(url, "POST", "/api/memory", {"text": " "}, headers=post)
            ok(st == 400, "an empty fact -> 400", st)
            st, _, _ = req(url, "POST", "/api/memory", {"text": "x" * 201}, headers=post)
            ok(st == 400, "a 201-char fact -> 400", st)
            SEEN.clear()
            req(url, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok("- the box is called forge" in sys0, "the fact rides in the identity", sys0[:300])
            SEEN.clear()
            req(url, "POST", "/v1/chat/completions",
                {"identity": False, "messages": [{"role": "system", "content": "OWN-PERSONA"}, {"role": "user", "content": "what"}], "stream": False}, headers=bearer)
            sb = json.dumps(SEEN.get("body", {}))
            ok("OWN-PERSONA" in sb and "the box is called forge" not in sb and "Fixture" not in sb,
               "identity false: neither the fact nor the soul rides", sb[:300])
            st, _, _ = req(url, "DELETE", "/api/memory/1", headers=bearer)
            ok(st == 403, "DELETE without X-Spark -> 403", st)
            st, _, _ = req(url, "DELETE", "/api/memory/9", headers=post)
            ok(st == 404, "DELETE a fact that is not there -> 404", st)
            st, _, raw = req(url, "DELETE", "/api/memory/1", headers=post)
            ok(st == 200 and json.loads(raw) == {"text": "the box is called forge"}, "DELETE /api/memory/1", raw[:100])
            st, _, raw = req(url, "GET", "/api/memory", headers=bearer)
            ok(json.loads(raw)["facts"] == [], "GET /api/memory: empty again", raw[:100])
            rc, out, _ = spark("memory")
            ok(rc == 0 and "0 facts" in out, "spark memory agrees", out)

            st, _, raw = req(url, "POST", "/api/do/propose", {"text": "malformed-proposal-fixture"},
                             headers=post, timeout=30)
            d = json.loads(raw)
            ok(st == 502 and d.get("error", {}).get("kind") == "bad" and "reply" not in d,
               "/api/do/propose rejects an invalid command without proposing a step", raw[:120])
            st, _, raw = req(url, "POST", "/api/do/propose", {"text": "say hello"}, headers=post, timeout=30)
            d = json.loads(raw)
            ok(st == 200 and d.get("thread") and d["reply"] == {"kind": "cmd", "command": "echo STEP-ONE",
                                                                "hint": "say hello", "danger": False, "proof": ""}
               and isinstance(d.get("ms"), int), "/api/do/propose: the step, a thread, nothing run", raw[:300])
            dtid = d.get("thread", "")
            first_sent = SEEN["body"]["messages"]
            dturns = [json.loads(l) for f in sorted(os.listdir(state + "/turns")) for l in open(state + "/turns/" + f)
                      if l.strip() and json.loads(l).get("mode") == "do"]
            dturn = dturns[-1] if dturns else {}
            ok(dturn.get("kind") == "cmd" and dturn.get("pp_n") == 40 and dturn.get("cache_n") == 30
               and dturn.get("model") == hj["roles"]["ember"] and dturn.get("thread") == dtid,
               "/api/do/propose records its turn: mode do, pp_n/cache_n, the ember's stem", dturns)
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo hi"}, headers=post)
            ok(st == 200 and json.loads(raw) == {"rc": 0, "tail": "hi\n"}, "/api/do/run echo hi -> rc 0, tail", raw[:100])
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo do-run-marker-words"}, headers=post)
            digest = hashlib.sha256(b"echo do-run-marker-words").hexdigest()[:12]
            lg = [l for l in forge_log(state, lambda t: " do/run %s rc 0\n" % digest in t).splitlines() if " do/run " in l]
            ok(st == 200 and any(l.endswith(" do/run %s 24 chars" % digest) for l in lg)
               and any(l.endswith(" do/run %s rc 0" % digest) for l in lg)
               and not any("marker" in l or "echo" in l for l in lg),
               "forge.log keeps a do/run's digest and length, never its text", lg[-4:])
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "false"}, headers=post)
            ok(st == 200 and json.loads(raw)["rc"] == 1, "/api/do/run false -> rc 1 (run as clicked, not re-judged)", raw[:100])
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "fakeflag --frob"}, headers=post)
            d = json.loads(raw) if st == 200 else {}
            ok(st == 200 and d.get("rc") == 2 and "unrecognized option" in d.get("tail", "")
               and d.get("man") == "From man fakeflag:\nOPTIONS\n     --frob  never an option here",
               "/api/do/run of a step refused for an option -> {rc, tail, man}: its man page's lines", raw[:300])
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "pwd", "cwd": tmp}, headers=post)
            ok(st == 200 and json.loads(raw)["tail"].strip().endswith(os.path.basename(tmp)), "/api/do/run honours cwd", raw[:100])
            # the cwd of a do route: one line, absolute, a directory -- else 400
            for route, extra in (("/api/do/run", {"command": "pwd"}), ("/api/do/propose", {"text": "say hello"})):
                for bad in ("relative/dir", os.path.join(tmp, "no-such-dir"), tmp + "\x1b[2K", tmp + "\u202e"):
                    st, _, raw = req(url, "POST", route, dict(extra, cwd=bad), headers=post, timeout=30)
                    err = json.loads(raw).get("error", {}) if st == 400 else {}
                    ok(st == 400 and err.get("kind") == "bad" and "cwd" in err.get("hint", ""),
                       "%s with cwd %r -> 400 {error: {kind: bad}}" % (route, bad[-14:]), (st, raw[:120]))
            # a new thread's goal: do.DO_GOAL_MAX at most
            st, _, raw = req(url, "POST", "/api/do/propose", {"text": "x" * 9000}, headers=post, timeout=30)
            err = json.loads(raw).get("error", {}) if st == 400 else {}
            ok(st == 400 and err.get("kind") == "bad" and err.get("hint") == "a goal is at most 8 kB -- this one is 9 kB",
               "/api/do/propose: a goal over 8 kB -> 400, the house error shape", (st, raw[:120]))
            st, _, _ = req(url, "POST", "/api/do/run", {"command": ""}, headers=post)
            ok(st == 400, "/api/do/run with no command -> 400", st)
            # v1.70: a block -- lines a line feed separates -- runs whole;
            # any other control character in it is still refused
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo one\necho two", "cwd": tmp}, headers=post)
            ok(st == 200 and json.loads(raw) == {"rc": 0, "tail": "one\ntwo\n"},
               "/api/do/run of a block (two lines) runs both lines", (st, raw[:80]))
            for bad, what in (("echo one\recho two\necho three", "a CR"), ("echo one\n\techo two", "a TAB"),
                              ("echo one\necho \x1b[2K two", "an escape"), ("echo one\necho \u202e two", "a bidi mark")):
                st, _, raw = req(url, "POST", "/api/do/run", {"command": bad, "cwd": tmp}, headers=post)
                ok(st == 400 and json.loads(raw).get("error", {}).get("kind") == "bad",
                   "/api/do/run of a block carrying %s -> 400" % what, (st, raw[:80]))
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo one\n" + "x" * 16400}, headers=post)
            ok(st == 400 and json.loads(raw).get("error", {}).get("hint") == "a block is at most 16384 characters",
               "/api/do/run of a block over 16 kB -> 400, before any pattern", (st, raw[:120]))
            st, _, raw = req(url, "POST", "/api/do/run",
                             {"command": "cat > blk.txt <<'EOF'\na\n" + "y" * 6000 + "\nEOF", "cwd": tmp}, headers=post)
            ok(st == 200 and json.loads(raw)["rc"] == 0
               and open(os.path.join(tmp, "blk.txt")).read() == "a\n" + "y" * 6000 + "\n",
               "/api/do/run of a block past a line's 4096 characters runs (one here-document, a new file: no danger)",
               (st, raw[:80]))
            os.remove(os.path.join(tmp, "blk.txt"))
            st, _, raw = req(url, "POST", "/api/do/run",
                             {"command": "printf 'a\\n' > blk.txt\necho done", "cwd": tmp}, headers=post)
            ok(st == 400 and json.loads(raw).get("error", {}).get("kind") == "confirm"
               and not os.path.exists(os.path.join(tmp, "blk.txt")),
               "/api/do/run of a redirect, then another line -> 400 confirm (only a lone here-document is read past)",
               (st, raw[:80]))
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "printf 'a\\n' > blk.txt", "cwd": tmp,
                                                          "confirmed": True}, headers=post)
            ok(st == 200 and open(os.path.join(tmp, "blk.txt")).read() == "a\n",
               "/api/do/run of a one-line redirect runs with confirmed: true (v1.69's verdict)", (st, raw[:80]))
            # one line plus a trailing newline is a line: its 4096 cap, not a block's 16 kB
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo hey\n", "cwd": tmp}, headers=post)
            ok(st == 200 and json.loads(raw) == {"rc": 0, "tail": "hey\n"},
               "/api/do/run of one line and a trailing newline runs as that line", (st, raw[:80]))
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo " + "z" * 5000 + "\n\n"}, headers=post)
            ok(st == 400 and json.loads(raw).get("error", {}).get("hint")
               == "a command is at most %d characters" % _fsv.DO_COMMAND_MAX,
               "/api/do/run of a 5000-character line and a trailing newline -> 400, a line's cap (never a block's)",
               (st, raw[:120]))
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo one\necho b > blk.txt", "cwd": tmp}, headers=post)
            ok(st == 400 and json.loads(raw).get("error", {}).get("kind") == "confirm",
               "/api/do/run of a block that overwrites a file that is there -> 400 confirm", (st, raw[:80]))
            st, _, raw = req(url, "POST", "/api/do/propose", {"text": "blockstep", "cwd": tmp}, headers=post, timeout=30)
            d = json.loads(raw) if st == 200 else {}
            ok(st == 200 and d.get("reply") == {"kind": "cmd", "command": smoke.BLOCK_STEP, "hint": "write the script",
                                                "danger": False, "proof": ""},
               "/api/do/propose returns a block as it is: its lines, no danger for a new file", raw[:300])
            # v1.56: the length is capped before any pattern reads the
            # command -- a 100 kB line once pinned a thread in is_dangerous
            from spark import forgeserve as _fsv_cap
            t0 = time.time()
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo " + "-u " * 30000}, headers=post)
            err = json.loads(raw).get("error", {}) if st == 400 else {}
            ok(st == 400 and err.get("hint") == "a command is at most %d characters" % _fsv_cap.DO_COMMAND_MAX
               and time.time() - t0 < 2,
               "/api/do/run of a command over 4096 characters -> 400 at once, before any pattern", (st, raw[:120]))
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo " + "x" * (_fsv_cap.DO_COMMAND_MAX - 5)}, headers=post)
            ok(st == 200 and json.loads(raw)["rc"] == 0, "/api/do/run of a command of exactly 4096 characters still runs", (st, raw[:80]))
            gone =os.path.join(tmp, "gone")
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "rm -rf " + gone}, headers=post)
            kind = json.loads(raw).get("error", {}).get("kind") if st == 400 else ""
            ok(st == 400 and kind == "confirm", "/api/do/run of a dangerous command without confirmed -> 400 confirm", (st, raw[:80]))
            st, _, _ = req(url, "POST", "/api/do/run", {"command": "rm -rf " + gone, "confirmed": "yes"}, headers=post)
            ok(st == 400, "confirmed must be true, not a word", st)
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "rm -rf " + gone, "confirmed": True}, headers=post)
            ok(st == 200 and json.loads(raw)["rc"] == 0, "with confirmed: true the dangerous command runs", raw[:80])
            st, _, raw = req(url, "POST", "/api/do/propose", {"thread": dtid, "text": "Output of `echo STEP-ONE` (exit 0):\nSTEP-ONE"}, headers=post, timeout=30)
            d = json.loads(raw)
            ok(st == 200 and d["thread"] == dtid and d["reply"]["kind"] == "done", "/api/do/propose on the thread: done", raw[:200])
            replay = SEEN["body"]["messages"]
            ok(replay[1]["content"].startswith("[cwd ") and replay[1] == first_sent[1] and replay[0] == first_sent[0]
               and replay[2] == {"role": "assistant", "content": "`echo STEP-ONE` -- say hello"},
               "a replayed page do thread: the goal as it was sent, [cwd] line and all -- the prefix the cache holds",
               (replay[1]["content"][:60], first_sent[1]["content"][:60]))
            ok(d.get("driver") == hj["roles"]["ember"] and d.get("unchecked") == [],
               "/api/do/propose done: driver is the ember's stem, unchecked empty", (d.get("driver"), d.get("unchecked")))
            st, _, raw = req(url, "GET", "/api/threads/" + dtid, headers=bearer)
            ok(st == 200 and len(json.loads(raw)["messages"]) == 4, "the do thread holds goal / step / output / done", raw[:300])
            st, _, raw = req(url, "POST", "/api/do/propose", {"text": "badsum count"}, headers=post, timeout=30)
            d = json.loads(raw)
            btid = d.get("thread", "")
            ok(st == 200 and d["reply"]["command"] == "echo 21; echo 5" and d.get("unchecked") == [],
               "/api/do/propose badsum: the counting step; a cmd is never flagged", raw[:300])
            st, _, raw = req(url, "POST", "/api/do/propose", {"thread": btid, "text": "Output of `echo 21; echo 5` (exit 0):\n21\n5"}, headers=post, timeout=30)
            d = json.loads(raw)
            ok(st == 200 and d["reply"]["kind"] == "done" and d.get("unchecked") == ["96"],
               "/api/do/propose: a done number no output backs comes back unchecked", raw[:300])
            lg = forge_log(state, lambda t: re.search(r"do/run [0-9a-f]{12} rc 1$", t, re.M))
            ok(re.search(r"do/run [0-9a-f]{12} 7 chars$", lg, re.M) and re.search(r"do/run [0-9a-f]{12} 5 chars$", lg, re.M)
               and re.search(r"do/run [0-9a-f]{12} rc 1$", lg, re.M)
               and not re.search(r"do/run [0-9a-f]{12} (echo hi|false)$", lg, re.M),
               "forge.log names the commands run by a sha256 prefix and a length, never the text; the rc after",
               lg[-300:])
            # the audit trail: one sealed record per admin action in the box
            # account's store, numbers and names only, never the command
            import base64 as _b64
            import hashlib as _hl
            from spark import vault as _vault
            adk = _b64.b64decode(open(state + "/account-key").read().split()[-1])

            def audit_recs():
                return [json.loads(r) for r in _vault.read_sealed(state + "/users/owner/audit", adk, "audit", "owner")]
            arecs = audit_recs()
            runs = [r for r in arecs if r.get("action") == "do/run"]
            hi = [r for r in runs if r.get("digest") == _hl.sha256(b"echo hi").hexdigest()[:12]]
            ok(len(hi) == 1 and set(hi[0]) == {"ts", "ip", "action", "digest", "rc"} and hi[0]["rc"] == 0
               and hi[0]["ip"] == "127.0.0.1", "do/run echo hi landed one audit record: {ts, ip, action, digest, rc}", hi)
            # 11: the marker run, the 4096-character run, the two blocks,
            # the confirmed one-line redirect and the line with its trailing
            # newline count; the refused 90 kB one and the refused blocks do not
            ok(len(runs) == 11 and all(isinstance(r["rc"], int) and re.match(r"^[0-9a-f]{12}$", r["digest"]) for r in runs),
               "every do/run that ran (11) has its record: rc a number, digest 12 hex", runs)
            blob = json.dumps(arecs)
            ok("echo hi" not in blob and "rm -rf" not in blob and "pwd" not in blob and tmp not in blob,
               "no command text, no path in the trail", blob[:200])
            ok(oct(os.stat(state + "/users/owner/audit").st_mode & 0o777) == "0o600", "the trail is 0600")
            # nobody watches a page step at a terminal: do.STEP_TIMEOUT is its leash
            t0 = time.time()
            st, _, raw = req(url, "POST", "/api/do/run", {"command": "echo started; sleep 30"}, headers=post, timeout=30)
            took = time.time() - t0
            d = json.loads(raw) if st == 200 else {}
            ok(d.get("rc") == 124 and "started" in d.get("tail", "") and STEP_TIMEOUT <= took < STEP_TIMEOUT + 8,
               "/api/do/run of a hanging step: rc 124 at do.STEP_TIMEOUT, the tail so far", (st, raw[:100], round(took, 1)))
            # a continued page thread's text is a step's output: held before the model sees it
            gh = "ghp_Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"  # spark:allow-secret
            st, _, raw = req(url, "POST", "/api/do/propose",
                             {"thread": dtid, "text": "Output of `cat creds` (exit 0):\ndeploy token " + gh}, headers=post, timeout=30)
            sent = json.dumps(SEEN["body"])
            dturns = [json.loads(l) for f in sorted(os.listdir(state + "/turns")) for l in open(state + "/turns/" + f)
                      if l.strip() and json.loads(l).get("mode") == "do"]
            ok(st == 200 and gh not in sent and "deploy token [held]" in sent and dturns and dturns[-1].get("held") == 1,
               "/api/do/propose on a thread: a secret in the step's output is held; held=1 on the turn", sent[-200:])

            def page_task(off):
                def post_do(route, body):
                    code, _, payload = req(url, "POST", "/api/do/" + route, body, headers=post, timeout=30)
                    ok(code == 200, "task API " + route, payload[:128])
                    return json.loads(payload)
                for case in ("success", "failure", "standalone", "different", "proof", "tracked"):
                    first = post_do("propose", {"text": "mixed-goal-fixture"})
                    link = dict(task=first["task"], thread=first["thread"])
                    ok(first["reply"].get("command") == "pwd", "mixed task starts with pwd")
                    post_do("run", dict(command="pwd", task=first["task"]))
                    second = post_do("propose", dict(link, text="Output of `pwd` (exit 0):\nmixed-next-fixture"))
                    ok(second["reply"].get("command") == "ls absent", "second command proposed")
                    rc = int(case == "failure")
                    if case == "proof":
                        post_do("run", dict(task=first["task"], command="test -d .", proof=True))
                    if case in ("standalone", "different", "tracked"):
                        body = dict(command="pwd" if case == "different" else "ls absent", cwd=tmp)
                        if case != "standalone":
                            body["task"] = first["task"]
                        rc = post_do("run", body)["rc"]
                        ok((rc == 0) == (case == "different"), "actual mixed result")
                    result = post_do("propose", dict(link, text="Output of `ls absent` (exit %s):\n" % rc))["reply"]
                    ok(result.get("kind") == "done" and result.get("rc") == 1,
                       "earlier success cannot verify later " + case + " feedback, off=" + str(off), result)
                    if case == "tracked":
                        with open(os.path.join(tmp, "absent"), "x"):
                            try:
                                post_do("run", dict(command="ls absent", cwd=tmp, task=first["task"]))
                                fixed = post_do("propose", dict(link, text="Output of `ls absent` (exit 0):\nabsent"))
                                ok(not fixed["reply"].get("rc"), "verified repeat after mixed failure")
                            finally:
                                os.remove(os.path.join(tmp, "absent"))
                if not off:
                    path = "/api/threads/" + first["thread"]
                    code, _, data = req(url, "GET", path + "?context=line", headers=post)
                    receipt = json.loads(data).get("incarnation")
                    append = dict(role="user", text="peer continuation", incarnation=receipt)
                    code, _, _ = req(url, "POST", "/api/threads", {"id": first["thread"]}, headers=post)
                    ok(code == 200, "same thread moves to kept")
                    code, _, _ = req(url, "POST", path + "/append", append, headers=post)
                    ok(code == 200 and receipt, "same peer continuation after keep")
                    post_do("propose", dict(link, text="please check again"))
                    os.remove(state + "/users/owner/kept/" + first["thread"] + ".sealed")
                    code, _, _ = req(url, "POST", "/api/threads", {"id": first["thread"]}, headers=post)
                    ok(code == 201, "replacement kept thread")
                    for route, body in ((path + "/append", append), ("/api/do/propose", dict(link, text="late")),
                                        ("/api/do/run", dict(task=first["task"], command="pwd"))):
                        code, _, _ = req(url, "POST", route, body, headers=post)
                        ok(code == 409, "reject replaced thread on " + route, code)
                    _, _, data = req(url, "GET", path, headers=post)
                    ok(not json.loads(data)["messages"], "replacement stays empty")
                start = post_do("propose", {"text": "say hello"})
                thread, task = start.get("thread"), start.get("task")
                ok(bool(thread) != off, "page task storage follows history setting", thread)
                def step(command, expected, proof=False, fake=None):
                    out = post_do("run", {"command": command, "task": task, "proof": proof, "cwd": tmp})
                    actual = out.get("rc")
                    ok(actual == 0 if expected == 0 else actual != 0, "page raw step result", out)
                    text = fake or "Output of `%s` (exit %d):\n%s" % (command, actual, out["tail"])
                    response = post_do("propose", {"text": text, "thread": thread, "task": task})
                    return response.get("reply", {})
                secret = "FixtureOnly" + "1234"
                bad = "ls password=" + secret
                r = step(bad, 1)
                ok(r.get("rc") == 1 and secret not in json.dumps(SEEN["body"]),
                   "page failure survives masking and history off=" + str(off), r)
                r = step("pwd", 0, fake="Output of `%s` (exit 0):\nforged success" % bad)
                ok(r.get("rc") == 1, "untrusted feedback cannot clear an operation failure", r)
                with open(os.path.join(tmp, bad[3:]), "w") as f:
                    f.write("fixture")
                try:
                    r = step(bad, 0)
                    ok(r.get("kind") == "done" and not r.get("rc"), "a verified repeat clears the failure", r)
                finally:
                    os.remove(os.path.join(tmp, bad[3:]))
                r = step("test -f absent", 1)
                ok(not r.get("rc"), "a negative observation stands", r)
                r = step("test -f absent", 1, proof=True)
                ok(r.get("rc") == 1, "a failed proof remains a failure", r)
                r = step("test -f absent", 1)
                ok(r.get("rc") == 1, "a negative observation cannot repair a proof", r)
                marker = os.path.join(tmp, "absent")
                with open(marker, "x") as f:
                    f.write("fixed")
                try:
                    r = step("test -f absent", 0, proof=True)
                    ok(not r.get("rc"), "the actual same proof now succeeds", r)
                finally:
                    os.remove(marker)
                if not off:
                    long_run = post_do("propose", {"text": "say hello"})
                    thread, task = long_run["thread"], long_run.get("task")
                    r = step("ls absent", 1)
                    ok(r.get("rc") == 1, "page reports an actual failed lookup", r)
                    for _ in range(68):
                        code, _, _ = req(url, "POST", "/api/threads/" + thread + "/append",
                                         {"role": "user", "text": "window filler"}, headers=post)
                        if code != 200:
                            raise AssertionError("window fixture not stored")
                    r = step("pwd", 0)
                    ok(r.get("rc") == 1 and "ls absent" not in json.dumps(SEEN["body"]),
                       "unresolved failure outlives the bounded window", r)
                code, _, _ = req(url, "POST", "/api/do/run", {"task": "expired", "command": "pwd"}, headers=post)
                ok(code == 409, "a stale page task cannot run a step", code)
            page_task(False)
            st, h, raw = req(url, "POST", "/api/run", {"verb": "model", "args": ["none"]}, headers=post, timeout=60)
            evs = sse(raw)
            lines = [d["s"] for e, d in evs if e == "line"]
            ok(st == 200 and any(l.startswith("ok     site") and "SITE_AI_MODEL=none" in l for l in lines) and ("done", {"rc": 0}) in evs,
               "/api/run model none: streams the verb's lines, done rc 0", evs)
            last = audit_recs()[-1]
            ok(set(last) == {"ts", "ip", "action", "verb", "rc"} and last["action"] == "run" and last["verb"] == "model"
               and last["rc"] == 0 and last["ip"] == "127.0.0.1",
               "/api/run model none landed one audit record: {ts, ip, action, verb, rc}", last)
            ok("none" not in json.dumps(last), "the run record carries the verb, not its arguments", last)
            rc, out, _ = spark("forge", "audit", "--porcelain")
            cols = out.rstrip("\n").split("\n")[-1].split("\t")
            ok(rc == 0 and len(cols) == 4 and cols[1] == "127.0.0.1" and cols[2] == "run" and cols[3] == "rc=0 verb=model",
               "spark forge audit --porcelain: four tab-separated columns, the newest last", out[-200:])
            rc, out, _ = spark("forge", "audit", "2")
            ok(rc == 0 and len(out.splitlines()) == 2 and "echo hi" not in out and "do/run" in out and "run" in out,
               "spark forge audit 2 (the older spelling): two lines, no command text", out)
            rc, out2, _ = spark("serve", "--audit", "2")
            ok(rc == 0 and out2 == out, "spark serve --audit 2: the same two lines", out2)
            ok(any(r.get("action") == "user add" and r.get("name") == "ualice" and r.get("ip") == "cli"
                   and set(r) == {"ts", "ip", "action", "name"} for r in audit_recs()),
               "spark user add landed {ts, ip: cli, action, name}")
            rc, out, _ = spark("serve", "--audit", "x")
            ok(rc == 2 and out.startswith("sk serve -- --audit takes a count"), "spark serve --audit x: signed, exit 2", out)
            ok("SITE_AI_MODEL=none" in open(home + "/.config/spark/site.env").read(), "site.env has SITE_AI_MODEL=none (SPARK_NO_APPLY)")
            st, h, raw = req(url, "POST", "/api/run", {"verb": "ember", "args": ["none"]}, headers=post, timeout=60)
            evs = sse(raw)
            lines = [d["s"] for e, d in evs if e == "line"]
            ok(st == 200 and any(l.startswith("ok     site") and "SITE_EMBER_MODEL=none" in l for l in lines) and ("done", {"rc": 0}) in evs,
               "/api/run ember none: streams the verb's lines, done rc 0", evs)
            ok("SITE_EMBER_MODEL=none" in open(home + "/.config/spark/site.env").read(), "site.env has SITE_EMBER_MODEL=none (SPARK_NO_APPLY)")
            st, _, raw = req(url, "DELETE", "/api/threads", headers=post)
            ok(st == 200 and not __import__("glob").glob(state + "/users/owner/threads/*"),
               "DELETE /api/threads empties the requester's own store", raw[:100])
            st, _, _ = req(url, "POST", "/api/run", {"verb": "check", "args": []}, headers=post)
            ok(st == 400, "/api/run check -> 400", st)
            for gone in ("theme", "font", "quiet"):
                st, _, _ = req(url, "POST", "/api/run", {"verb": gone, "args": ["none"]}, headers=post)
                ok(st == 400, "/api/run %s is no verb the page may run (v1.62) -> 400" % gone, st)
            for args in (["off"], ["off", "--force"], ["boot", "on"], ["share", "on"], ["on"], ["--login", "--show-token"]):
                st, _, _ = req(url, "POST", "/api/run", {"verb": "serve", "args": args}, headers=post)
                ok(st == 400, "/api/run serve %s: the page never switches the server -> 400" % " ".join(args), st)
            st, _, _ = req(url, "POST", "/api/run", {"verb": "history", "args": ["clear"]}, headers=post)
            ok(st == 400, "/api/run history is gone (DELETE /api/threads instead) -> 400", st)
            st, _, _ = req(url, "POST", "/api/run", {"verb": "model", "args": ["none; rm -rf /"]}, headers=post)
            ok(st == 400, "/api/run with a ; in an arg -> 400", st)
            st, _, _ = req(url, "POST", "/api/run", {"verb": "model", "args": "none"}, headers=post)
            ok(st == 400, "/api/run args not a list -> 400", st)
            st, _, _ = req(url, "POST", "/api/run", {"verb": "model", "args": ["none"]}, headers=bearer)
            ok(st == 403, "/api/run without X-Spark -> 403", st)
            st, _, _ = req(url, "POST", "/api/chat", {"text": "x"}, headers=bearer)
            ok(st == 403, "/api/chat without X-Spark -> 403", st)
            st, _, _ = req(url, "GET", "/api/threads", headers={})
            ok(st == 401, "/api/threads bare -> 401", st)

            # the user role: a personal token
            st, h, raw = login(utoken)
            usc = h.get("Set-Cookie", "")
            ok(st == 200 and usc.startswith("spark_forge=") and json.loads(raw).get("role") == "user"
               and json.loads(raw).get("user") == "ualice",
               "user login (personal token) -> cookie, role user, the name", (st, raw[:100]))
            ok(usc.split(";")[0] != sc.split(";")[0], "the user cookie differs from the admin cookie")
            ucookie = {"Cookie": usc.split(";")[0]}
            st, _, raw = req(url, "GET", "/api/me", headers=ucookie)
            ok(st == 200 and json.loads(raw).get("role") == "user", "/api/me with the user cookie: role user", raw[:100])
            st, _, raw = req(url, "GET", "/api/me", headers=ubearer)
            ok(st == 200 and json.loads(raw).get("role") == "user", "/api/me with the user bearer: role user", raw[:100])
            # logout revokes the SESSION, not only the cookie: the same
            # cookie replayed afterwards is 401
            st, _, _ = req(url, "POST", "/api/logout", {}, headers=dict(ucookie, **{"X-Spark": "1", "Origin": url}))
            ok(st == 200, "the user logs out", st)
            st, _, _ = req(url, "GET", "/api/me", headers=ucookie)
            ok(st == 401, "the logged-out cookie replayed -> 401 (the session died with it)", st)
            st, h, raw = login(utoken)
            usc = h.get("Set-Cookie", "")
            ucookie = {"Cookie": usc.split(";")[0]}
            st, _, raw = req(url, "GET", "/api/me", headers=ucookie)
            ok(st == 200 and json.loads(raw).get("role") == "user", "a fresh login mints a working session again", raw[:100])
            upost = dict(ubearer, **{"X-Spark": "1", "Origin": url})
            st, h, raw = req(url, "POST", "/api/chat", {"text": "count"}, headers=upost, timeout=30)
            evs = sse(raw)
            ok(st == 200 and h.get("Content-Type", "").startswith("text/event-stream")
               and "".join(d["t"] for e, d in evs if e == "delta") == "2" and any(e == "done" for e, d in evs),
               "a user chats: the SSE streams and finishes", evs)
            atid = next((d.get("thread") for e, d in evs if e == "done"), "")
            apath = state + "/users/ualice/threads/" + str(atid) + ".sealed"
            ok(atid and os.path.isfile(apath) and open(apath, "rb").read(23) == b"spark-sealed-v1 thread ",
               "alice's thread lands sealed under users/ualice", apath)
            st, _, raw = req(url, "GET", "/api/threads", headers=ubearer)
            ok(st == 200 and any(t["id"] == atid for t in json.loads(raw)["threads"]), "alice lists her thread", raw[:150])
            # prune reaches every store the server holds a key for --
            # alice's key is cached from her login -- and a header-only
            # file from a failed first turn goes after a day, key or not
            # (35 days old prunes under the default SPARK_HISTORY too)
            import shutil as _sh
            oldp = state + "/users/ualice/threads/2020-01-01-000001.sealed"
            hdrp = state + "/users/ualice/threads/2020-01-01-000002.sealed"
            _sh.copyfile(apath, oldp)
            with open(hdrp, "w") as f:
                f.write("spark-sealed-v1 thread 2020-01-01-000002\n")
            oldt = time.time() - 35 * 86400
            os.utime(oldp, (oldt, oldt))
            hdt = time.time() - 2 * 86400
            os.utime(hdrp, (hdt, hdt))
            st, _, _ = req(url, "POST", "/api/chat", {"text": "count"},
                           headers=dict(ubearer, **{"X-Spark": "1", "Origin": url}), timeout=30)
            t_end = time.time() + 5
            while (os.path.exists(oldp) or os.path.exists(hdrp)) and time.time() < t_end:
                time.sleep(0.2)
            ok(not os.path.exists(oldp) and not os.path.exists(hdrp),
               "prune reaches alice's store and drops her stale header-only file",
               (os.path.exists(oldp), os.path.exists(hdrp)))

            # A legacy login with no recorded origin is not sent to a remote
            # Forge. Positive cross-machine continuation is tested over TLS.
            with tempfile.TemporaryDirectory(prefix="spark-unbound-thread-") as chome:
                cenv = thread_client_env(env, chome)
                cenv.update({"SITE_AI_MODEL": "none", "SITE_PEER_AI_URL": url})
                state2 = chome + "/.local/state/spark"
                os.makedirs(state2, mode=0o700)
                account = os.path.join(state2, "account")
                with open(account, "w") as f:
                    f.write("name=ualice\ntoken=%s\n" % utoken)
                os.chmod(account, 0o600)
                st, _, raw = req(url, "GET", "/api/threads?n=1", headers=ubearer)
                tid = json.loads(raw)["threads"][0]["id"]
                st, _, before = req(url, "GET", "/api/threads/" + tid, headers=ubearer)
                p3 = subprocess.run([sys.executable, SPARK, "line", "--cwd", chome, "--shell", "zsh"],
                                    input="?? count", capture_output=True, text=True, env=cenv, timeout=30)
                st, _, after = req(url, "GET", "/api/threads/" + tid, headers=ubearer)
                ok(p3.returncode != 0 and "token refused" in p3.stdout + p3.stderr and st == 200 and after == before,
                   "an unbound legacy login cannot continue a remote plaintext Forge thread",
                   (p3.returncode, p3.stdout[:80], p3.stderr[:120]))

            bbearer = {"Authorization": "Bearer " + btoken}
            st, _, raw = req(url, "GET", "/api/threads", headers=bbearer)
            ok(st == 200 and json.loads(raw)["threads"] == [], "bob's thread list is empty", raw[:100])
            st, _, _ = req(url, "GET", "/api/threads/" + str(atid), headers=bbearer)
            ok(st == 404, "bob cannot read alice's thread", st)
            st, _, raw = req(url, "GET", "/api/threads", headers=bearer)
            ok(st == 200 and not any(t["id"] == atid for t in json.loads(raw)["threads"]),
               "the admin's list is the box account's, never alice's", raw[:150])
            st, _, raw = req(url, "GET", "/api/users", headers=bearer)
            du = json.loads(raw)
            ok(st == 200 and any(u["name"] == "ualice" and u["threads"] >= 1 for u in du["users"]),
               "/api/users: names, counts and stamps", raw[:200])
            ok(len(du["users"]) >= 3 and all(set(u) == {"name", "threads", "kept", "last", "account"} for u in du["users"])
               and sum(1 for u in du["users"] if u["account"]) <= 1,
               "every /api/users entry carries exactly {name, threads, kept, last, account}, one account at most", raw[:200])
            st, _, _ = req(url, "GET", "/api/users", headers=ubearer)
            ok(st == 403, "a user cannot list the users", st)

            # a user minted from the page: the admin's POST /api/users, the
            # token once with its login link and the link's QR as a matrix
            xs = {"X-Spark": "1"}
            st, _, raw = req(url, "POST", "/api/users", {"name": "upage"}, headers=dict(bearer, **xs))
            dn = json.loads(raw) if st == 200 else {}
            ok(st == 200 and set(dn) == {"name", "token", "link", "qr"} and dn["name"] == "upage"
               and len(dn["token"]) >= 40 and dn["link"] == "" and dn["qr"] == [],
               "POST /api/users: local token returned once, no phone link or QR")
            st, _, raw = req(url, "GET", "/api/me", headers={"Authorization": "Bearer " + dn.get("token", "x")})
            ok(st == 200 and json.loads(raw).get("user") == "upage", "the minted token opens /api/me as that user", raw[:100])
            st, _, _ = req(url, "POST", "/api/users", {"name": "upage"}, headers=dict(bearer, **xs))
            ok(st == 409, "POST /api/users: a name in use is 409", st)
            st, _, _ = req(url, "POST", "/api/users", {"name": "Bad Name"}, headers=dict(bearer, **xs))
            ok(st == 400, "POST /api/users: a name the verb refuses is 400", st)
            st, _, _ = req(url, "POST", "/api/users", {"name": "uother"}, headers=dict(ubearer, **xs))
            ok(st == 403, "a user cannot mint a user", st)
            st, _, raw = req(url, "GET", "/api/users", headers=bearer)
            ok(st == 200 and any(u["name"] == "upage" for u in json.loads(raw)["users"]), "the minted user is listed", raw[:120])
            # /api/me: the newest release the checkout knows, for the admin alone
            st, _, raw = req(url, "GET", "/api/me", headers=bearer)
            dme = json.loads(raw)
            ok(st == 200 and isinstance(dme.get("newest"), str) and (dme["newest"] == "" or re.match(r"^\d+\.\d+(\.\d+)?$", dme["newest"])),
               "/api/me (admin) carries newest, the newest v* tag as X.Y or X.Y.Z", raw[:160])
            st, _, raw = req(url, "GET", "/api/me", headers=ubearer)
            ok(st == 200 and "newest" not in json.loads(raw), "/api/me (a user) carries no newest", raw[:160])
            # removed from the page: the store gone, the token dead, the row gone
            ptoken = dn.get("token", "x")
            st, _, _ = req(url, "DELETE", "/api/users/upage", headers=dict(ubearer, **xs))
            ok(st == 403, "a user cannot remove a user (403)", st)
            st, _, _ = req(url, "DELETE", "/api/users/Upage", headers=dict(bearer, **xs))
            ok(st == 400, "DELETE /api/users/NAME: a name the verb refuses is 400", st)
            st, _, _ = req(url, "DELETE", "/api/users/unobody", headers=dict(bearer, **xs))
            ok(st == 404, "DELETE /api/users/NAME: an unknown name is 404", st)
            st, _, _ = req(url, "DELETE", "/api/users/upage", headers=bearer)
            ok(st == 403, "DELETE /api/users/NAME goes through the write gate: no X-Spark is 403", st)
            st, _, raw = req(url, "DELETE", "/api/users/upage", headers=dict(bearer, **xs))
            ok(st == 200 and json.loads(raw) == {"name": "upage", "removed": True} and not os.path.isdir(state + "/users/upage"),
               "DELETE /api/users/upage: 200, the store gone", raw[:120])
            st, _, _ = req(url, "GET", "/api/me", headers={"Authorization": "Bearer " + ptoken})
            ok(st == 401, "the removed user's token is dead", st)
            st, _, _ = req(url, "DELETE", "/api/users/upage", headers=dict(bearer, **xs))
            ok(st == 404, "removed twice is 404", st)
            st, _, raw = req(url, "GET", "/api/users", headers=bearer)
            ok(st == 200 and not any(u["name"] == "upage" for u in json.loads(raw)["users"]), "the removed user is not listed", raw[:120])
            acct = ""
            try:
                with open(state + "/account", encoding="utf-8") as f:
                    acct = next((ln.split("=", 1)[1].strip() for ln in f if ln.startswith("name=")), "")
            except OSError:
                pass
            if acct:
                st, _, raw = req(url, "DELETE", "/api/users/" + acct, headers=dict(bearer, **xs))
                ok(st == 409 and json.loads(raw)["error"]["kind"] == "self" and os.path.isdir(state + "/users/" + acct),
                   "DELETE of the box account is 409 self, and the store stays", (st, raw[:120]))
            else:
                ok(True, "(no box account in this HOME: the 409 self case is skipped)")
            # the look's files: the tokens, the theme script and a font
            st, hd, raw = req(url, "GET", "/static/tokens.css")
            ok(st == 200 and b"--page:" in raw and b"@font-face" in raw, "tokens.css is served", st)
            st, hd, raw = req(url, "GET", "/static/theme.js")
            ok(st == 200 and b"spark-theme" in raw, "theme.js is served", st)
            st, hd, raw = req(url, "GET", "/static/fonts/monaspace-neon-400.woff2")
            ok(st == 200 and hd.get("Content-Type") == "font/woff2" and raw[:4] == b"wOF2", "a font is served as font/woff2", st)
            st, _, _ = req(url, "GET", "/static/fonts/monaspace-neon-400.woff2", headers={"If-None-Match": hd.get("ETag", "")})
            ok(st == 304, "a font comes back 304 on its ETag", st)
            st, _, _ = req(url, "GET", "/static/fonts/../spark.js")
            ok(st in (400, 404), "a path outside the static map is refused", st)
            st, _, raw = req(url, "GET", "/api/me", headers=bearer)
            dm = json.loads(raw)
            ok(st == 200 and isinstance(dm.get("faces"), dict) and dm["faces"].get("idle") and isinstance(dm.get("blink"), int),
               "/api/me carries the machine's faces and the blink rate", raw[:160])

            # kept threads: a program keeps a thread with no model turn, in
            # its OWN store (kept/ beside threads/); SPARK_HISTORY and a
            # clear never reach it, and an append says whether it was kept.
            # The forge runs with forge.KEEP_MAX = KEEP_MAX (FORGE_WRAP).
            from spark import forge as _forge
            HMAX = _forge.HISTORY_MAX_CHARS
            akept = state + "/users/ualice/kept/"
            SEEN.clear()
            st, _, raw = req(url, "POST", "/api/threads", {}, headers=upost)
            d = json.loads(raw)
            kid = str(d.get("id", ""))
            ok(st == 201 and d.get("kept") is True and re.fullmatch(r"\d{4}-\d\d-\d\d-\d{6}(-\d+)?", kid)
               and os.path.isfile(akept + kid + ".sealed") and oct(os.stat(akept + kid + ".sealed").st_mode & 0o777) == "0o600"
               and oct(os.stat(akept).st_mode & 0o777) == "0o700"
               and open(akept + kid + ".sealed").read() == "spark-sealed-v1 thread %s\n" % kid and not SEEN,
               "POST /api/threads {}: 201, a minted id, kept/ 0700, the file 0600, header only, no model turn", (st, raw[:120]))
            st, _, raw = req(url, "POST", "/api/threads", {"id": "notes-1"}, headers=upost)
            st2, _, raw2 = req(url, "POST", "/api/threads", {"id": "notes-1"}, headers=upost)
            ok(st == 201 and json.loads(raw) == {"id": "notes-1", "kept": True}
               and st2 == 200 and json.loads(raw2) == {"id": "notes-1", "kept": True},
               "POST /api/threads {id}: 201 made, the same id again 200 as it is", (st, st2, raw2[:80]))
            st, _, raw = req(url, "POST", "/api/threads", {"id": "notes-1"}, headers=bearer)
            ok(st == 403, "POST /api/threads without X-Spark -> 403 (the write gate)", st)
            st, _, raw = req(url, "POST", "/api/threads/notes-1/append", {"role": "user", "text": "note one"}, headers=upost)
            ok(st == 200 and json.loads(raw) == {"ok": True, "chars": 8, "cut": False},
               "append to a kept thread: 200 {ok, chars, cut false}", raw[:120])
            st, _, raw = req(url, "POST", "/api/threads/notes-1/append",
                             {"role": "assistant", "text": "y" * (HMAX + 5)}, headers=upost)
            ok(st == 200 and json.loads(raw) == {"ok": True, "chars": HMAX, "cut": True},
               "an append past the history cap is cut there and says so (cut true)", raw[:120])
            st, _, raw = req(url, "GET", "/api/threads/notes-1", headers=ubearer)
            ms = json.loads(raw).get("messages", [])
            ok(st == 200 and [m["text"][:8] for m in ms] == ["note one", "y" * 8] and len(ms[1]["text"]) == HMAX,
               "the kept thread reads back: 2 messages, the second at the cap", raw[:120])
            for tag in ("chat", "do"):
                st, _, raw = req(url, "POST", "/api/threads/notes-1/append", {
                    "role": "user", "text": "sample: sk-" + "M" * 27, "mode": tag}, headers=upost)
                last = json.loads(req(url, "GET", "/api/threads/notes-1", headers=ubearer)[2])["messages"][-1]
                ok(st == 200 and last["text"] == "sample: [held]" and json.loads(raw) ==
                   {"ok": True, "chars": 14, "bytes": 14, "cut": False, "redacted": True},
                   "append receipt matches held text even for caller attribution " + tag, raw[:120])
            st, _, raw = req(url, "GET", "/api/threads?n=50", headers=ubearer)
            rows = json.loads(raw)["threads"]
            ok(st == 200 and any(t["id"] == "notes-1" and t["kept"] is True for t in rows)
               and all(t["kept"] is False for t in rows if t["id"] != "notes-1") and rows[0]["id"] != kid,
               "GET /api/threads rows say kept, and a header-only kept thread is not the newest", raw[:200])
            st, _, raw = req(url, "GET", "/api/threads/notes-1", headers=bbearer)
            ok(st == 404, "bob cannot read alice's kept thread", st)
            # a regular thread's id: moved to kept/, a rename -- the header is
            # the AAD, so every record still opens
            n_at = len(json.loads(req(url, "GET", "/api/threads/" + str(atid), headers=ubearer)[2])["messages"])
            st, _, raw = req(url, "POST", "/api/threads", {"id": atid}, headers=upost)
            st2, _, raw2 = req(url, "GET", "/api/threads/" + str(atid), headers=ubearer)
            ok(st == 200 and json.loads(raw) == {"id": atid, "kept": True} and os.path.isfile(akept + atid + ".sealed")
               and not os.path.exists(state + "/users/ualice/threads/" + atid + ".sealed")
               and st2 == 200 and n_at >= 2 and len(json.loads(raw2)["messages"]) == n_at,
               "a regular thread kept by its id: moved (200), every record still opens", (st, raw[:80], n_at))
            # an id in both directories is left as it is
            with open(state + "/users/ualice/threads/notes-1.sealed", "w") as f:
                f.write("spark-sealed-v1 thread notes-1\n")
            st, _, raw = req(url, "POST", "/api/threads", {"id": "notes-1"}, headers=upost)
            ok(st == 409 and json.loads(raw)["error"]["kind"] == "both", "an id in threads/ and kept/ at once -> 409 both", raw[:120])
            os.remove(state + "/users/ualice/threads/notes-1.sealed")
            # the id: 1 to 64 letters, digits, - and _, checked before any path
            sts = [req(url, "POST", "/api/threads", {"id": bad}, headers=upost)[0]
                   for bad in ("a" * 65, "../etc", "", "a.b", "a/b", 5)]
            ok(sts == [400] * 6, "POST /api/threads with a bad id (65 long, a path, empty, a dot, not a string) -> 400", sts)
            ok(req(url, "GET", "/api/threads/" + "a" * 65, headers=ubearer)[0] == 400,
               "GET /api/threads/<65 characters> -> 400")
            st, _, raw = req(url, "POST", "/api/threads", {"id": "a" * 64}, headers=upost)
            ok(st == 201, "a 64-character id is one", (st, raw[:80]))
            # a clear takes the regular threads and says how many kept stay
            for block in ("threads.generation", "threads/blocked.sealed"):
                path = state + "/users/ualice/" + block
                os.mkdir(path)
                try:
                    st, _, raw = req(url, "DELETE", "/api/threads", headers=upost)
                    ok(st == 500 and b"incomplete" in raw and block.encode() not in raw,
                       "failed history clear reports incomplete without a path", raw[:120])
                finally:
                    os.rmdir(path)
            nkept = len([f for f in os.listdir(akept) if f.endswith(".sealed")])
            st, _, raw = req(url, "DELETE", "/api/threads", headers=upost)
            d = json.loads(raw)
            ok(st == 200 and d.get("kept") == nkept == 4 and not os.listdir(state + "/users/ualice/threads")
               and len(os.listdir(akept)) == nkept,
               "DELETE /api/threads clears the regular threads, the kept ones stay and are counted", raw[:100])
            st, _, raw = req(url, "GET", "/api/users", headers=bearer)
            ua = next((u for u in json.loads(raw)["users"] if u["name"] == "ualice"), {})
            ok(st == 200 and ua.get("threads") == 2 and ua.get("kept") == 2,
               "/api/users counts alice's kept threads without her key (the 2 that hold a record)", ua)
            # SPARK_HISTORY=off: a regular thread refuses an append (409 off),
            # a kept one takes it, and a new kept thread is made
            spark_env = os.path.join(home, ".config", "spark", "spark.env")
            spark_was = open(spark_env).read() if os.path.exists(spark_env) else None
            with open(spark_env, "w") as f:
                f.write("SPARK_HISTORY=off\n")
            with open(state + "/users/ualice/threads/2020-02-02-000000.sealed", "w") as f:
                f.write("spark-sealed-v1 thread 2020-02-02-000000\n")
            try:
                page_task(True)
                st, _, raw = req(url, "POST", "/api/threads/2020-02-02-000000/append",
                                 {"role": "user", "text": "x"}, headers=upost)
                ok(st == 409 and json.loads(raw)["error"]["kind"] == "off",
                   "history off: an append to a regular thread -> 409 off, nothing stored", raw[:120])
                st, _, raw = req(url, "POST", "/api/threads/notes-1/append", {"role": "user", "text": "under off"},
                                 headers=upost)
                ok(st == 200 and json.loads(raw) == {"ok": True, "chars": 9, "cut": False},
                   "history off: a kept thread still takes an append", raw[:120])
                st, _, raw = req(url, "POST", "/api/threads", {"id": "made-while-off"}, headers=upost)
                ok(st == 201 and os.path.isfile(akept + "made-while-off.sealed"),
                   "history off: POST /api/threads still makes a kept thread", raw[:120])
            finally:
                if spark_was is None:
                    os.remove(spark_env)
                else:
                    with open(spark_env, "w") as f:
                        f.write(spark_was)
                os.remove(state + "/users/ualice/threads/2020-02-02-000000.sealed")
            # a kept thread whose file breaks cannot take an append: 500 store
            with open(akept + "made-while-off.sealed", "w") as f:
                f.write("spark-sealed-v1 thread someone-else\n")
            st, _, raw = req(url, "POST", "/api/threads/made-while-off/append", {"role": "user", "text": "x"},
                             headers=upost)
            ok(st == 500 and json.loads(raw)["error"]["kind"] == "store",
               "an append the store refuses (a foreign header) -> 500 store, never a quiet ok", raw[:120])
            # KEEP_MAX: bob keeps up to the cap, then 409 full; a kept id still answers
            bpost = dict(bbearer, **{"X-Spark": "1", "Origin": url})
            sts = [req(url, "POST", "/api/threads", {"id": "b%d" % i}, headers=bpost)[0] for i in range(KEEP_MAX)]
            st, _, raw = req(url, "POST", "/api/threads", {}, headers=bpost)
            ok(sts == [201] * KEEP_MAX and st == 409 and json.loads(raw)["error"]["kind"] == "full",
               "past KEEP_MAX kept threads a create -> 409 full", (sts, st, raw[:120]))
            ok(req(url, "POST", "/api/threads", {"id": "b0"}, headers=bpost)[0] == 200
               and sorted(os.listdir(state + "/users/ubob/kept")) == ["b%d.sealed" % i for i in range(KEEP_MAX)],
               "at the cap a kept id still answers 200, and bob's kept threads are his alone")
            # the admin keeps into the box account's own store
            st, _, raw = req(url, "POST", "/api/threads", {"id": "admin-kept"}, headers=post)
            ok(st == 201 and os.path.isfile(state + "/users/owner/kept/admin-kept.sealed")
               and len(__import__("glob").glob(state + "/users/*/kept/admin-kept.sealed")) == 1,
               "the admin's kept thread lands in the box account's store", raw[:80])
            st, _, _ = req(url, "GET", "/api/soul", headers=ubearer)
            ok(st == 200, "user GET /api/soul 200", st)
            st, _, _ = req(url, "POST", "/api/soul", {"text": "Call yourself Fixture."}, headers=upost)
            ok(st == 403, "user POST /api/soul -> 403 (the soul is the box's one identity)", st)
            st, _, raw = req(url, "POST", "/api/memory", {"text": "a user fact"}, headers=upost)
            ok(st == 200, "user POST /api/memory 200", raw[:100])
            st, _, _ = req(url, "DELETE", "/api/memory/1", headers=upost)
            ok(st == 200, "user DELETE /api/memory/1 200", st)
            st, _, _ = req(url, "GET", "/api/check", headers=ubearer)
            ok(st == 200, "user /api/check 200", st)
            st, _, _ = req(url, "GET", "/api/stats?days=1", headers=ubearer)
            ok(st == 403, "user /api/stats needs admin", st)
            st, _, _ = req(url, "GET", "/api/bar", headers=ubearer, timeout=30)
            ok(st == 404, "user /api/bar 404 (gone with v1.97)", st)
            st, _, raw = req(url, "POST", "/v1/chat/completions",
                             {"messages": [{"role": "user", "content": "capital of France?"}], "stream": False}, headers=ubearer)
            ok(st == 200 and "Paris" in json.loads(raw)["choices"][0]["message"]["content"], "/v1 with the user bearer 200", raw[:200])
            st, _, _ = req(url, "GET", "/v1/models", headers=ubearer)
            ok(st == 200, "user /v1/models 200", st)
            for method, path, body in (("POST", "/api/run", {"verb": "model", "args": ["none"]}),
                                       ("GET", "/api/config", None),
                                       ("POST", "/api/do/propose", {"text": "x"}),
                                       ("POST", "/api/do/run", {"command": "echo hi"}),
                                       ("GET", "/api/bench", None), ("DELETE", "/api/users/nobody", {}),
                                       ("GET", "/api/serve", None), ("GET", "/api/gpu", None),
                                       ("POST", "/api/check/refresh", {})):
                st, _, raw = req(url, method, path, body, headers=upost if body is not None else ubearer)
                kind = ""
                try:
                    kind = json.loads(raw)["error"]["kind"]
                except (ValueError, KeyError):
                    pass
                ok(st == 403 and kind == "role", "user %s %s -> 403 role" % (method, path), (st, raw[:100]))
            # user events: check/bar/serve, never the log event
            uc = http.client.HTTPConnection(u.hostname, u.port, timeout=4)
            uc.request("GET", "/api/events", None, ubearer)
            ur = uc.getresponse()
            req(url, "GET", "/api/health")          # touches forge.log
            head = ""
            try:
                while len(head) < 8000:
                    line = ur.readline().decode()
                    if not line:
                        break
                    head += line
            except OSError:
                pass
            uc.close()
            ok("event: check" in head and "event: serve" in head and "event: log" not in head,
               "user /api/events: check and serve, never log", head[:300])

            # the verbs while it runs
            rc, out, _ = spark("forge", "--print-url")
            ok(rc == 0 and out.strip() == url + "/login", "--print-url: the login URL only (no tty)", out)
            rc, out, _ = spark("forge", "--print-url", "--show-token")
            ok(rc == 0 and out.splitlines()[1] == "token  " + token, "--print-url --show-token", out)
            ok("\u2588" not in out and "#t=" not in out,
               "piped --print-url: no QR block, no login link", out)

            # at a pty the QR and the link appear -- the block must be
            # exactly what spark.qr renders for the login link
            def at_pty(*args, extra=None):
                """(rc, every byte spark wrote) with a pty as its stdio.
                OPOST off on the slave: with ONLCR, macOS writes the CR of
                a newline, finds the output queue full for the LF, and
                writes the CR again on the retry -- a stray \\r inside the
                QR block whenever this reader falls behind (under load).
                The slave stays open here until spark has exited and the
                master is drained: nothing is lost to a hangup, and no
                sleep decides when the output is complete."""
                import pty as _pty
                import select as _select
                import termios as _termios
                m, s = _pty.openpty()
                a = _termios.tcgetattr(s)
                a[1] &= ~_termios.OPOST
                _termios.tcsetattr(s, _termios.TCSANOW, a)
                e = dict(env)
                e.update(extra or {})
                p = subprocess.Popen([sys.executable, SPARK] + list(args),
                                     stdout=s, stderr=s, stdin=s, env=e, close_fds=True)
                buf = b""
                deadline = time.time() + 60
                try:
                    while True:
                        gone = p.poll() is not None
                        # once spark is gone every byte it wrote is queued:
                        # drain without waiting, stop at the first empty poll
                        ready, _, _ = _select.select([m], [], [], 0 if gone else 0.05)
                        if ready:
                            buf += os.read(m, 65536)
                        elif gone:
                            break
                        elif time.time() > deadline:
                            p.kill()
                            p.wait()
                            break
                finally:
                    os.close(s)
                    os.close(m)
                return p.returncode, buf.decode("utf-8", "replace")

            sys.path.insert(0, os.path.join(REPO, "lib"))
            rc, out = at_pty("forge", "--print-url")
            ok(rc == 0 and out.splitlines()[0] == url + "/login"
               and "token  " + token in out, "--print-url at a pty: url and token", out[:200])
            ok("#t=" not in out and "scan:" not in out, "no phone pairing link on loopback")
            rc, out = at_pty("forge", "--print-url", "--no-qr")
            ok(rc == 0 and "\u2588" not in out and "#t=" not in out
               and len([l for l in out.splitlines() if l.strip()]) == 2,
               "--print-url --no-qr: the two legacy lines", out)
            rc, out = at_pty("serve", "--login")
            ok(rc == 0 and out.splitlines()[0] == url + "/login" and "token  " + token in out
               and "sk serve https" in out and "#t=" not in out and ("spark client " + url) not in out,
               "local login offers HTTPS setup for a phone, not a loopback QR", out[-300:])
            rc, out, _ = spark("serve", "--login")
            ok(rc == 0 and out.splitlines()[0] == url + "/login" and token not in out and "#t=" not in out,
               "serve --login piped: the url and the joining steps, never the token", out)

            rc, out = at_pty("user", "add", "qrguy")
            got_tok = ""
            for l in out.splitlines():
                s = l.strip()
                if len(s) == 43 and all(c.isalnum() or c in "-_" for c in s):
                    got_tok = s
            ok(rc == 0 and got_tok, "user add at a pty: a token printed", out[:200])
            ok("scan on qrguy's phone" not in out and "#t=" not in out,
               "a local user gets the token, not a cross-device login link")

            # the page carries the fragment-login wiring
            st, _, body = req(url, "GET", "/static/spark.js")
            body = body.decode("utf-8", "replace")
            ok(st == 200 and "history.replaceState" in body and "#t=" in body,
               "spark.js: the fragment login is wired (replaceState, #t=)")
            ok("confirmed: !!r.danger" in body, "spark.js: do/run carries confirmed after the second click")
            ok('el("pre", "block")' in body and 'r.command.indexOf("\\n") >= 0' in body,
               "spark.js: a block's command is shown in a <pre>, a line stays <code>")
            # a streamed answer follows the end only while the reader is at
            # the end: a reader who scrolled up is not pulled back (#73)
            ok("scrollTop = 1e9" not in body and "function atEnd(" in body
               and body.count("atEnd(") >= 4,
               "spark.js: the transcript and the output follow the end only from the end")
            rc, out, _ = spark("forge", "--print-url", "--user", "--show-token")
            ok(rc == 2 and "sk user add" in out, "--print-url --user: gone, names spark user add", out)
            rc, out, _ = spark("forge", "--print-client")
            ok(rc == 0 and "SITE_PEER_AI_URL=" not in out and "sk serve https" in out,
               "--print-client: no plain peer URL; instructions to configure HTTPS", out)
            ok(token not in out and "forge-token" not in out, "--print-client never hands out the admin token", out)
            rc, out, _ = spark("forge")
            ok(rc == 0 and ("page     " + url + "/login") in out and "stub-7b-q4" in out
               and "admin token" in out and "4 users" in out,   # alice, bob, the box account, qrguy (upage was removed)
               "spark forge (bare, the serve view): the page, the model, the admin token, the user count", out)
            rc, out2, _ = spark("serve")
            ok(rc == 0 and out2 == out, "bare spark serve is the same view", out2)
            rc, out, _ = spark("forge", "on")
            ok(rc == 0 and "already running" in out, "start while running: already running", out)

            # a client through the forge
            client = {"SPARK_BASE_URL": url, "SPARK_FORGE_TOKEN": token, "SPARK_API_KEY": ""}
            rc, out, _ = spark("brain", "--porcelain", extra=client)
            ok(rc == 0 and out.strip() == url + "\tstub-7b-q4\tforge", "spark brain --porcelain: url, model, forge", out)
            SEEN.clear()
            rc, out, _ = spark("line", "--cwd", "/tmp", "--shell", "zsh", stdin="? files bigger than 1G this week", extra=client)
            ok(rc == 0 and out.splitlines()[0] == "cmd\tfind . -type f -size +1G -mtime -7", "sk line through the forge: the cmd protocol", out)
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(SEEN.get("body", {}).get("model") == "spark", "the line through the forge names the spark role", SEEN.get("body", {}).get("model"))
            ok("Fixture" not in sys0 and sys0.startswith("You are spark, the assistant at") and "shell zsh" in sys0
               and "typed a question at the shell prompt" in sys0,
               "a spark request passes the forge untouched: machine facts and the mode, no identity", sys0[:200])
            SEEN.clear()
            rc, out, _ = spark("what", "does", "this", "mean", extra=client)
            sys0 = SEEN.get("body", {}).get("messages", [{}])[0].get("content", "")
            ok(rc == 0 and SEEN.get("body", {}).get("model") == "ember" and sys0.startswith("Call yourself Fixture.")
               and "You are spark, the assistant at" in sys0,
               "a sentence through the forge: ember, the identity then the client's prefix", sys0[:200])
            rc, out, _ = spark("brain", "--porcelain", extra=dict(client, SPARK_FORGE_TOKEN="wrong"))
            ok(rc == 0, "brain needs no token (health is open)", out)
            rc, out, _ = spark("line", stdin="x?", extra=dict(client, SPARK_FORGE_TOKEN="wrong"))
            ok(rc == 1 and "sk user" in out, "a wrong forge token -> error naming spark user", out)
            rc, out, _ = spark("status", extra=client)
            ok(rc == 0 and "(the page too)" in out, "spark status names the page's server", out)

            # token rotation takes effect live, one principal at a time
            rc, out, _ = spark("forge", "token", "--new", "--user")
            ok(rc == 2 and "sk user token --new" in out, "forge token --new --user: gone, names spark user", out)
            st, _, raw = req(url, "POST", "/api/user/token", {}, headers=upost)
            drot = json.loads(raw)
            utoken2 = drot.get("token", "")
            ok(st == 200 and utoken2 and utoken2 != utoken, "POST /api/user/token: a fresh token, returned once", raw[:80])
            ok(set(drot) == {"token", "link", "qr"} and drot["link"] == "" and drot["qr"] == [],
               "POST /api/user/token: no phone pairing link or QR in local mode", sorted(drot))
            st, _, _ = req(url, "POST", "/api/user/token", {}, headers=dict(bearer, **{"X-Spark": "1", "Origin": url}))
            ok(st == 403, "the admin has no personal token to rotate here", st)
            st, _, _ = req(url, "GET", "/api/check", headers=ubearer)
            ok(st == 401, "the old user bearer died with the rotation")
            st, _, _ = req(url, "GET", "/api/check", headers=ucookie)
            ok(st == 401, "the old user cookie died too")
            st, _, _ = req(url, "GET", "/api/check", headers=cookie)
            ok(st == 200, "the admin cookie survived the user rotation")
            st, _, raw = req(url, "GET", "/api/me", headers={"Authorization": "Bearer " + utoken2})
            ok(st == 200 and json.loads(raw).get("role") == "user", "the new user token works without a restart", raw[:100])
            rc, out, _ = spark("serve", "--login", "--new")
            token2 = open(tok_path).read().strip()
            ok(rc == 0 and "admin" in out and "log in again" in out and token2 != token, "serve --login --new rewrites the file", out)
            last = audit_recs()[-1]
            ok(set(last) == {"ts", "ip", "action"} and last["action"] == "forge token" and last["ip"] == "cli",
               "spark forge token --new landed {ts, ip: cli, action}", last)
            ok(any(r.get("action") == "user token" and r.get("name") == "ualice" and r.get("ip") == "127.0.0.1"
                   and set(r) == {"ts", "ip", "action", "name"} for r in audit_recs()),
               "POST /api/user/token landed {ts, ip, action, name}")
            st, _, _ = req(url, "GET", "/api/check", headers=cookie)
            ok(st == 401, "the old admin cookie died with the old token")
            st, _, _ = req(url, "GET", "/api/check", headers={"Authorization": "Bearer " + token2})
            ok(st == 200, "the new admin token works without a restart")
            st, _, _ = req(url, "GET", "/api/check", headers={"Authorization": "Bearer " + utoken2})
            ok(st == 200, "the user token survived the admin rotation")

            # a second --foreground on the taken port: exit 1, and the
            # FIRST one's records survive (the url used to be written
            # before the bind, so the loser forget()'d the winner's)
            url_before = open(state + "/forge-url").read()
            pid_before = open(state + "/forge.pid").read()
            rc2, out2, err2 = spark("forge", "--foreground")
            ok(rc2 == 1 and "cannot bind" in (out2 + err2) and "records stay" in (out2 + err2),
               "a second --foreground on the taken port refuses, naming the running FORGE", out2 + err2)
            ok(os.path.exists(state + "/forge-url") and open(state + "/forge-url").read() == url_before
               and open(state + "/forge.pid").read() == pid_before,
               "the running FORGE's forge-url and forge.pid survive the failed second start")

            # a machine that holds only its own login (no admin token) still answers the line
            os.rename(tok_path, tok_path + ".aside")
            try:
                only = {"SPARK_BASE_URL": url, "SPARK_API_KEY": ""}
                rc, out, _ = spark("line", "--cwd", "/tmp", "--shell", "zsh", stdin="? files bigger than 1G this week", extra=only)
                ok(rc == 0 and out.splitlines()[0] == "cmd\tfind . -type f -size +1G -mtime -7",
                   "sk line with only the personal login answers the cmd protocol", out)
            finally:
                os.rename(tok_path + ".aside", tok_path)

            # lockout: ten wrong logins in a minute, then 429 -- on the
            # login and on a bearer alike, while a cookie (never a guess)
            # still opens. LAST, with the burst below: it poisons
            # 127.0.0.1 for a minute
            st, h3, _ = login(token2)
            cookie3 = {"Cookie": h3.get("Set-Cookie", "").split(";")[0]}
            ok(st == 200, "a fresh admin login after the rotation", st)

            wrong = []

            def bad():
                try:
                    wrong.append(login("nope")[0])
                except Exception as e:
                    wrong.append(repr(e))
            ts = [threading.Thread(target=bad) for _ in range(10)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            st, _, _ = login(token2)
            ok(st == 429, "after 10 wrong logins even the right one is 429", (st, wrong))
            st, _, raw = req(url, "GET", "/api/me", headers={"Authorization": "Bearer " + token2})
            ok(st == 429 and json.loads(raw)["error"]["kind"] == "locked",
               "a locked-out address gets 429 on a right bearer too", (st, raw[:80]))
            st, _, _ = req(url, "GET", "/api/me", headers=cookie3)
            ok(st == 200, "a cookie is not a guess: the session still opens while locked out", st)

            # a burst of wrong logins: the sleepers are capped, the answers
            # come fast, and the lockout holds -- LAST here, because
            # it poisons 127.0.0.1 for a minute
            burst = []
            t0 = time.time()

            def _wrong():
                burst.append(login("wrong-burst")[0])
            ths = [threading.Thread(target=_wrong) for _ in range(6)]
            for th_ in ths:
                th_.start()
            for th_ in ths:
                th_.join(timeout=15)
            took = time.time() - t0
            ok(burst.count(401) + burst.count(429) == 6 and took < 5,
               "six wrong logins in parallel share the punish second, not six of them", (burst, round(took, 1)))
        finally:
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(timeout=10)
                ok(p.returncode == 0, "SIGTERM ends the foreground forge (exit %s)" % p.returncode)
            except subprocess.TimeoutExpired:
                p.kill()
                ok(False, "foreground forge ignored SIGTERM")
        ok(not os.path.exists(state + "/forge-url") and not os.path.exists(state + "/forge.pid"), "forge-url and forge.pid removed")
        rc, out, _ = spark("forge", "off")
        ok(rc == 0 and "not running" in out, "stop afterwards: not running", out)

        # start / stop in the background
        rc, out, err = spark("forge", "on")
        ok(rc == 0 and "ready (pid" in out and url in out, "spark forge start: background, waits for health", out + err)
        try:
            st, _, _ = req(url, "GET", "/api/health")
            ok(st == 200, "the background forge answers")
            rc, out, _ = spark("forge", "off")
            ok(rc == 0 and "SPARK_FORGE=off" in out and "stopped" in out, "spark forge off: writes spark.env, stops", out)
            ok("SPARK_FORGE=off" in open(home + "/.config/spark/spark.env").read(), "spark.env has SPARK_FORGE=off")
            time.sleep(0.3)
            try:
                st, _, _ = req(url, "GET", "/api/health", timeout=2)
            except OSError:
                st = 0
            ok(st == 0, "the background forge is gone")
            rc, out, _ = spark("forge", "on")
            ok(rc == 0 and "SPARK_FORGE=on" in out and "ready (pid" in out, "spark forge on: writes spark.env, starts", out)
        finally:
            spark("forge", "off", "--force")
        rc, out, _ = spark("forge", "off")
        ok(rc == 0 and "not running" in out, "stopped for good", out)
        with open(home + "/.config/spark/spark.env", "w") as cfg:
            cfg.write("SPARK_FORGE=auto\n")
        # v1.91: the page over TLS. A scratch pair from the openssl binary,
        # skipped with a notice where there is none, as shellcheck is
        exe = shutil.which("openssl")
        if not exe:
            print("  skip the page over TLS   (no openssl binary here)")
        else:
            env["SPARK_FORGE_HOST"] = "127.0.0.1"  # TLS fixture stays on loopback too
            tls_cases(ok, spark, env, home, state, exe)
        # v1.64: a unit here (runit, played by an sv stub under SPARK_OS=
        # Linux): `forge on` starts the page's server through it and waits
        # on its health -- never a Popen beside the unit
        svbins = os.path.join(tmp, "svbin")
        os.makedirs(svbins)
        os.makedirs(os.path.join(tmp, "runit"))
        with open(os.path.join(svbins, "sv"), "w") as f:
            f.write('#!/bin/sh\necho "sv $*" >> "$SV_LOG"\nd=$2; pf="$d/stub.pid"\n'
                    'alive() { [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; }\n'
                    'case $1 in\n'
                    '    status) [ -d "$d/supervise" ] || { echo "fail: $d: runsv not running"; exit 1; }\n'
                    '            if alive; then echo "run: $d: (pid $(cat "$pf")) 1s"; else echo "down: $d: 1s, normally up"; fi ;;\n'
                    '    up) alive || { "$SPARK_PY" "$SPARK_BIN" forge --foreground >> "$d/fg.log" 2>&1 & echo $! > "$pf"; } ;;\n'
                    '    down) if alive; then kill "$(cat "$pf")"; fi ;;\n'
                    'esac\nexit 0\n')
        os.chmod(os.path.join(svbins, "sv"), 0o755)
        svlog = os.path.join(tmp, "sv.log")
        fsvd = home + "/.config/spark/sv/spark-forge"
        os.makedirs(fsvd + "/supervise")
        open(fsvd + "/down", "w").close()
        unit = {"SPARK_OS": "Linux", "SPARK_ETC_RUNIT": os.path.join(tmp, "runit"), "SV_LOG": svlog,
                "PATH": svbins + ":" + env["PATH"], "SPARK_PY": sys.executable, "SPARK_BIN": SPARK}
        rc, out, err = spark("forge", "on", extra=unit)
        calls = open(svlog).read() if os.path.exists(svlog) else ""
        try:
            upid = int(open(fsvd + "/stub.pid").read())
        except (OSError, ValueError):
            upid = 0
        fpid = open(state + "/forge.pid").read().strip() if os.path.exists(state + "/forge.pid") else ""
        ok(rc == 0 and "ready" in out and ("sv up " + fsvd) in calls and not os.path.exists(fsvd + "/down")
           and upid and fpid == str(upid),
           "a unit here: forge on starts it through sv up and waits on health; the page's server is the unit's pid, no Popen",
           out + err + calls + " unit %s forge.pid %s" % (upid, fpid))
        ok(oct(os.stat(state + "/forge.pid").st_mode & 0o777) == "0o600", "forge.pid is 0600")
        rc, out, err = spark("forge", "off", extra=unit)
        gone = False
        for _ in range(30):
            try:
                os.kill(upid, 0)
            except OSError:
                gone = True
                break
            time.sleep(0.2)
        ok(rc == 0 and gone and ("sv down " + fsvd) in open(svlog).read(), "forge off: sv down, the unit's server gone", out + err)
        shutil.rmtree(home + "/.config/spark/sv")
        os.remove(state + "/serve-url")
        rc, out, err = spark("forge", "--foreground", "--host", "127.0.0.1")
        ok(rc == 78 and "no model" in err, "no serve-url, no engine, no model -> 78", err)

    stub.shutdown()
    print("forge_smoke: %s" % ("all ok" if not fails else "%d FAILED" % fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
