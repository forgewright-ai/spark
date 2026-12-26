# spark.wire -- HTTP to a llama-server: the token, /health, which server
# answers (the brain), and the two chat shapes: JSON-constrained in one
# piece, and streamed (the CLI's, and the prompt line's JSON as it comes,
# in its own slot). Nothing here spawns anything.

import collections
from contextvars import ContextVar
import http.client
import ipaddress
import json
import os
import re
import socket
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import BRAIN_CACHE, EMBER_TOKEN_FILE, IS_MAC, SERVE_URL_FILE, SHARE_TOKEN, SHARE_URL, STATE_DIR, TOKEN_FILE, debug, forge_url, run, state_dir
from . import bounded, vault
from . import text as textmod
from . import tls

HEALTH_TIMEOUT = 2.0
CERT_TIMEOUT = 1.5              # the one look at a certificate after every server failed
CERT_COLS = 76                  # of 80: a cut at a word, and its mark, keep what stands before it
CACHE_TTL = 60

# What answers: a raw llama-server (forge False, bearer = api-token) or a
# FORGE in front of one (forge True, bearer = forge-token, identity added
# there). Unpacks as (url, model, forge).
Brain = collections.namedtuple("Brain", "url model forge")


class BrainError(Exception):
    """kind: down | loading | auth | bad | timeout | cut ; hint: one line
    for a human. Three marks say the MODEL ended a reply, not the wire,
    each False unless set: `thought` (it opened a thought where a JSON
    reply was asked), `clean` (and nothing of that reply had reached the
    caller yet, so asking again repeats nothing), `capped` (the token
    cap ended the reply before its JSON closed)."""

    thought = clean = capped = False

    def __init__(self, kind, hint):
        super().__init__(hint)
        self.kind, self.hint = kind, hint


# Body limits start after HTTP headers; the socket's idle timeout still applies.
REPLY_BYTES = 8 * 1024 * 1024
FRAME_BYTES = 256 * 1024
FRAME_LINES = 32768
META_BYTES = 1024 * 1024
ERROR_BYTES = 16 * 1024
BODY_SECONDS = 30 * 60
READ_BYTES = 32 * 1024
# The active page request only. Ordinary CLI calls have no downstream peer.
BODY_PEER = ContextVar("body_peer", default=None)
GENERATION_END = ContextVar("generation_end", default=None)
PEER_INTERVAL = 0.2


class BodyLimit(ValueError):
    def __init__(self, hint, kind="cut"):
        super().__init__(hint)
        self.kind = kind


def _socket_timeout(exc):
    # socket.timeout did not become an alias of TimeoutError until Python 3.10.
    return isinstance(exc, (socket.timeout, TimeoutError))


class Body:
    """One bounded HTTP body. Close its caller-owned response on leaving
    the outer with. A deadline also interrupts an in-progress socket read,
    including partial HTTP chunk framing that read1 itself may wait for."""
    def __init__(self, response, limit, seconds):
        self.response, self.left = response, limit
        self.seconds = seconds
        self.stop = threading.Event()
        self.gone = False

    def __enter__(self):
        self.deadline = min(time.monotonic() + self.seconds, GENERATION_END.get() or float("inf"))
        peer = BODY_PEER.get()
        # HTTPError wraps HTTPResponse. urllib's HTTP(S) file owns the socket;
        # an in-memory response needs only the monotonic checks below.
        r = self.response.fp if isinstance(self.response, urllib.error.HTTPError) else self.response
        sock = getattr(getattr(getattr(r, "fp", None), "raw", None), "_sock", None)
        if sock is not None:
            def watch():
                while True:
                    left = self.deadline - time.monotonic()
                    if self.stop.wait(max(0, min(left, PEER_INTERVAL) if peer else left)):
                        return
                    self.gone = bool(peer and not peer())
                    if self.gone or time.monotonic() >= self.deadline:
                        try:
                            sock.shutdown(socket.SHUT_RD)
                        except OSError:  # response already closed
                            pass
                        return
            threading.Thread(target=watch, name="spark-response", daemon=True).start()
        return self

    def __exit__(self, *_):
        self.stop.set()

    def check_time(self):
        if self.gone:
            raise BodyLimit("the page reader disconnected", "gone")
        if time.monotonic() >= self.deadline:
            raise BodyLimit("the response body exceeded its time limit", "timeout")

    def chunks(self):
        # read1 returns after one buffered/raw read, even before a line
        # ends. Never allocate from a peer's length or wait for a newline.
        while True:
            self.check_time()
            try:
                b = self.response.read1(min(READ_BYTES, self.left + 1))
            except http.client.HTTPException:
                self.check_time()
                raise BodyLimit("the response body ended early") from None
            except OSError as e:
                self.check_time()
                if _socket_timeout(e):
                    raise BodyLimit("the upstream went quiet", "timeout") from e
                raise BodyLimit("the upstream connection closed early") from e
            self.check_time()
            if not b:
                if getattr(self.response, "length", None):
                    raise BodyLimit("the response body ended early")
                return
            if len(b) > self.left:
                if self.left:
                    yield b[:self.left]
                raise BodyLimit("the response body exceeded its byte limit")
            self.left -= len(b)
            yield b

    def lines(self, json_fallback=False):
        buf, count, frame_size = bytearray(), 0, 0
        chunks = self.chunks()
        for b in chunks:
            pos = 0
            while pos < len(b):
                self.check_time()
                end = b.find(b"\n", pos)
                piece = b[pos:] if end == -1 else b[pos:end + 1]
                first = piece.lstrip() if json_fallback else b""
                if first.startswith(b"{"):
                    # One JSON completion, including a minified single line:
                    # the body cap applies, not the smaller SSE line cap.
                    buf.extend(b[pos:])
                    for rest in chunks:
                        buf.extend(rest)
                    yield bytes(buf)
                    return
                if first:
                    json_fallback = False
                frame_size += len(piece)
                if frame_size > FRAME_BYTES:
                    raise BodyLimit("an upstream stream frame exceeded its byte limit")
                buf.extend(piece)
                if end < 0:
                    break
                count += 1
                if count > FRAME_LINES:
                    raise BodyLimit("the stream exceeded its line limit")
                line = bytes(buf)
                if line in (b"\n", b"\r\n"):
                    frame_size = 0
                buf.clear()
                yield line
                pos = end + 1
        if buf:
            if count >= FRAME_LINES:
                raise BodyLimit("the stream exceeded its line limit")
            yield bytes(buf)


def read_body(response, limit, seconds):
    with Body(response, limit, seconds) as body:
        data = bytearray()
        for chunk in body.chunks():
            data.extend(chunk)
        return bytes(data)


def _metadata(r, timeout):
    try:
        return json.loads(read_body(r, META_BYTES, min(timeout, 30.0)))
    except RecursionError:
        raise ValueError("invalid response nesting") from None


REDIRECT_REFUSED = "a redirect spark did not follow -- use the server's direct URL on the configured origin"


def _origin(url):
    """Scheme, case-insensitive host and effective port; never DNS identity."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("invalid HTTP origin")
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, parsed.hostname, port


class _OriginRedirect(urllib.request.HTTPRedirectHandler):
    """A private Forge request or a bearer stays on the origin the
    request went to. Any other target is refused as the HTTP error the
    redirect was: the caller sees the status, and the request counts
    as sent, since it did leave, to the configured origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        private = getattr(req, "_spark_private_forge", False)
        if private or req.has_header("Authorization"):
            try:
                same = _origin(req.full_url) == _origin(newurl)
            except ValueError:
                same = False
            if not same:
                raise urllib.error.HTTPError(req.full_url, code, REDIRECT_REFUSED, headers, fp)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            if private:
                redirected._spark_private_forge = True
            if fp is not None:
                # urllib would drain the unused redirect body with read() before
                # opening the next URL. A closed HTTPResponse reads as EOF.
                fp.close()
        return redirected


# Installed once, on the opener every urlopen in the process uses (cli
# imports wire). A public request without a bearer keeps urllib's
# own rules. The trust handler is spark's https:
# the system store plus SPARK_CA_FILE, a saved root for its own host
# alone, and a pinned connection for a pinned host (tls.py).
urllib.request.install_opener(urllib.request.build_opener(_OriginRedirect(), tls.HANDLER))
# Local Forge conversations and tokens must not reach an environment/system proxy.
_LOCAL_FORGE = urllib.request.build_opener(urllib.request.ProxyHandler({}), _OriginRedirect())


# ------------------------------------------------------------------ token
def origin_url(url):
    """A canonical, non-secret binding: never persist a URL path or query."""
    try:
        scheme, host, port = _origin(url)
    except ValueError:
        return ""
    return "%s://%s:%d" % (scheme, "[" + host + "]" if ":" in host else host, port)


def same_origin(url, bound):
    """Only the configured HTTP origin; never resolve DNS or infer a LAN."""
    try:
        return _origin(url) == _origin(bound)
    except ValueError:
        return False


def loopback_host(host):
    """A loopback IP literal or localhost, never a LAN address or DNS alias."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


FORGE_TLS_HINT = "remote Forge conversations and tokens need HTTPS -- configure HTTPS on the serving machine, then run spark client HTTPS_URL"


def private_forge_transport(url):
    """The HTTPS opener verifies certificates. Plain HTTP is for loopback only."""
    try:
        scheme, host, _ = _origin(url)
    except ValueError:
        return False
    return scheme == "https" or loopback_host(host)


class ForgeTransportError(OSError):
    """A local policy refusal, not a failed connection or a sent request."""


class _WatchHeaders:
    """Watch the owned upstream socket while urllib waits for HTTP headers.
    Delegate connection creation, including TLS and pinning, unchanged."""

    def do_open(self, factory, req, **kwargs):
        peer = BODY_PEER.get()
        if peer is None:
            return super().do_open(factory, req, **kwargs)
        stop = threading.Event()
        end = GENERATION_END.get() or time.monotonic() + BODY_SECONDS
        reason = []

        def watched(*args, **options):
            conn = factory(*args, **options)

            def watch():
                while not stop.wait(min(PEER_INTERVAL, max(0, end - time.monotonic()))):
                    gone = not peer()
                    if gone or time.monotonic() >= end:
                        reason.append("cut" if gone else "timeout")
                        sock = conn.sock
                        if sock is not None:
                            try:
                                sock.shutdown(socket.SHUT_RDWR)
                            except OSError:
                                pass
                            return
                        if stop.wait(PEER_INTERVAL):
                            return

            threading.Thread(target=watch, name="spark-headers", daemon=True).start()
            return conn

        try:
            response = super().do_open(watched, req, **kwargs)
            if reason:
                response.close()
                raise BrainError(reason[0], "upstream request interrupted")
            return response
        except (OSError, http.client.HTTPException):
            if reason:
                raise BrainError(reason[0], "upstream request interrupted") from None
            raise
        finally:
            stop.set()


class _PageHTTP(_WatchHeaders, urllib.request.HTTPHandler):
    pass


class _PageHTTPS(_WatchHeaders, tls.TrustHandler):
    pass


def open_request(req, timeout, *, forge=False):
    """A known Forge's account, store and model requests are private even
    without a token. Public discovery uses forge_health, not this path."""
    if forge:
        if not private_forge_transport(req.full_url):
            raise ForgeTransportError(FORGE_TLS_HINT)
        req._spark_private_forge = True  # also constrain redirects without a bearer
        if req.type == "http":
            return _LOCAL_FORGE.open(req, timeout=timeout)
    if BODY_PEER.get() is not None and req.get_method() == "POST":
        opener = urllib.request.build_opener(_OriginRedirect(), _PageHTTP(), _PageHTTPS())
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _read_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def shared_engine(cfg, url):
    """The engine published by an owner on this box, not an arbitrary peer."""
    return same_origin(url, _read_file(SHARE_URL) or cfg.loopback_url())


def _local_forge(cfg, url):
    return (same_origin(url, forge_url())
            or same_origin(url, "%s://127.0.0.1:%d" % (cfg.forge_scheme, cfg.forge_port)))


def _env_target():
    # An environment bearer and destination can be supplied together for a
    # one-off. A saved or newly selected peer alone never claims that key.
    return (os.environ.get("SPARK_BASE_URL") or os.environ.get("SPARK_PREFER_URL")
            or os.environ.get("SITE_PEER_AI_URL") or "")


def api_key(cfg, url):
    """Select a raw-engine key by origin. The fallback is the LOCAL engine's
    file, never a configured peer's key. Changing the candidate is not trust."""
    local = same_origin(url, serve_url()) or same_origin(url, cfg.loopback_url())
    target = _env_target()
    value = os.environ.get("SPARK_API_KEY")
    if value and (same_origin(url, target) if target else local):
        return value
    path, bound = cfg.engine_key_binding()
    if path == SHARE_TOKEN:
        return _read_file(path) if shared_engine(cfg, url) else ""
    if bound and path != TOKEN_FILE and same_origin(url, bound) and (cfg.client or not local):
        return _read_file(path)
    return _read_file(cfg.local_token_file) if local else ""


def account_token(cfg, url):
    """Only the matching personal login (never the administrator's token).
    Legacy logins retain local use, but remote use needs an explicit login."""
    from . import users
    if not private_forge_transport(url):
        return ""
    name, token, origin = users.login_record()
    if not token:
        return ""
    if not origin:
        # Never guess where an old peer login came from. A machine serving
        # its own Forge can verify its own legacy login without using HTTP.
        if cfg.peer_ai_url or not _local_forge(cfg, url) or users.verifier(name) != vault.token_hash(token):
            return ""
        return token
    if origin == "local":
        return token if _local_forge(cfg, url) else ""
    return token if same_origin(url, origin) else ""


def forge_token(cfg, url):
    """A peer needs its own login or explicit override. The local admin file
    is only for this machine's Forge, never for a discovered Forge."""
    if not private_forge_transport(url):
        return ""
    target = _env_target()
    value = os.environ.get("SPARK_FORGE_TOKEN")
    if value and (same_origin(url, target) if target else _local_forge(cfg, url)):
        return value
    return account_token(cfg, url) or (_read_file(cfg.forge_token_file) if _local_forge(cfg, url) else "")


def ensure_token(cfg):
    """Create the api-token file if missing (O_EXCL, 0600); repair its mode
    if loose. Returns the token. Never prints it."""
    return ensure_token_file(cfg.local_token_file)


def ensure_token_file(path):
    """The same for any token file (the FORGE has its own)."""
    try:
        with open(path, encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            st = os.stat(path)
            if st.st_mode & 0o077:
                os.chmod(path, 0o600)
            return tok
    except OSError:
        pass
    import secrets
    state_dir()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = vault.open_private(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    with os.fdopen(fd, "w") as f:
        f.write(tok + "\n")
    return tok


def request_headers(cfg, url, forge=False):
    """Pick a credential using both the request's origin and server kind."""
    h = {"Content-Type": "application/json"}
    key = forge_token(cfg, url) if forge else api_key(cfg, url)
    if key:
        h["Authorization"] = "Bearer " + key
    return h


def _auth_hint(cfg, url, forge):
    if forge:
        if not private_forge_transport(url):
            return FORGE_TLS_HINT
        return "token refused by %s -- spark user login NAME" % url
    if plain(cfg) or (cfg.client and same_origin(url, cfg.peer_ai_url)):
        return "the engine refused the key -- spark client URL --key-file FILE"
    return "token refused by %s -- copy %s from the machine that serves" % (url, cfg.token_file)


# the one line a wait on a model loading says, everywhere
LOADING = "loading the model -- ask again in a moment"


# ----------------------------------------------------------------- health
def health(url, timeout=HEALTH_TIMEOUT):
    """'ok' | 'loading' | 'down' for a llama-server base URL"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/health"), timeout=timeout) as r:
            return "ok" if r.status == 200 else "down"
    except urllib.error.HTTPError as e:
        return "loading" if e.code == 503 else "down"
    except (urllib.error.URLError, OSError, ValueError):
        return "down"


def forge_health(url, timeout=HEALTH_TIMEOUT, cfg=None):
    """GET /api/health: the FORGE's answer (a dict with "forge": true), or
    "down" when nothing listens there, or None for anything that is not a
    FORGE (a llama-server says 404, 401 or 503). This discovery route is
    public. A response may identify a server kind, never authorize a key."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/api/health"), timeout=timeout) as r:
            d = _metadata(r, timeout)
        return _plain_tree(d) if isinstance(d, dict) and d.get("forge") is True else None
    except urllib.error.HTTPError:
        return None
    except (urllib.error.URLError, OSError, ValueError):
        return "down"


# ------------------------------------------------------------------ gates
# The FORGE's gates as a client sees them from the wire (contract 9): the
# eight probes below, in this order. tests/forge_probe.py runs them against
# a real server; check's hardening row asks them of the FORGE served here
# (or the peer's). Nothing rides a probe: no token, no words.
GATES = ("health", "csp", "frame", "referrer", "nosniff", "write-gate", "auth", "bearer-only")
_PAGE_HEADERS = (("csp", "Content-Security-Policy", ""), ("frame", "X-Frame-Options", "DENY"),
                 ("referrer", "Referrer-Policy", ""), ("nosniff", "X-Content-Type-Options", "nosniff"))


def _status(url, path, method="GET", headers=None, body=None, timeout=5.0):
    """(HTTP status, headers) of one request; (0, {}) when nothing answers."""
    req = urllib.request.Request(url + path, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.headers
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


def _http(st):
    return "HTTP %d" % st if st else "no answer"


def probe_gates(url, timeout=5.0):
    """[(gate, held, detail)] for every name in GATES, probed at `url`:
    /api/health says forge: true; the page carries its four headers
    (Content-Security-Policy, X-Frame-Options DENY, Referrer-Policy,
    X-Content-Type-Options nosniff); a POST to /api/login without X-Spark
    is 403; a bare GET /api/users is 401; a cookie alone does not open
    POST /v1/chat/completions (401). A server that is down fails every
    gate with `no answer` -- a caller says na before asking."""
    url = url.rstrip("/")
    out = []
    fh = forge_health(url, timeout)
    out.append(("health", isinstance(fh, dict),
                "/api/health says forge: true" if isinstance(fh, dict) else
                ("/api/health: nothing answers" if fh == "down" else "/api/health: not the page's server")))
    st, h = _status(url, "/", timeout=timeout)
    for gate, header, want in _PAGE_HEADERS:
        got = (h.get(header) or "").strip() if st else ""
        held = bool(got) and (not want or got.lower() == want.lower())
        out.append((gate, held, "GET / %s: %s" % (header, got or ("no answer" if not st else "HTTP %d, no header" % st))))
    json_ = {"Content-Type": "application/json"}
    st, _h = _status(url, "/api/login", "POST", json_, b'{"token":"probe"}', timeout)
    out.append(("write-gate", st == 403, "POST /api/login without X-Spark: %s (403 expected)" % _http(st)))
    st, _h = _status(url, "/api/users", timeout=timeout)
    out.append(("auth", st == 401, "GET /api/users with no token: %s (401 expected)" % _http(st)))
    st, _h = _status(url, "/v1/chat/completions", "POST", dict(json_, Cookie="spark_forge=probe"),
                     b'{"messages":[]}', timeout)
    out.append(("bearer-only", st == 401,
                "POST /v1/chat/completions with a cookie only: %s (401 expected)" % _http(st)))
    return out


def _stem(s):
    return os.path.basename(str(s)).replace(".gguf", "")


def models(cfg, url, timeout=HEALTH_TIMEOUT, forge=False):
    """[(alias, file stem, loaded)] from /v1/models. The router lists one
    entry per role (id = the alias, status.value loaded|unloaded, the
    file in status.args after --model); a single server lists its one
    model (id = the file stem, `spark` among its aliases, loaded); a
    FORGE (forge=True: the forge-token goes on) proxies its upstream's.
    BrainError(auth) when the token is refused; [] when nothing answers."""
    try:
        req = urllib.request.Request(url + "/v1/models", headers=request_headers(cfg, url, forge=forge))
        with open_request(req, timeout, forge=forge) as r:
            d = _plain_tree(_metadata(r, timeout))
        out = []
        for e in d["data"]:
            if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"].strip():
                continue
            if not isinstance(e.get("aliases", []), list):
                e = dict(e, aliases=[])
            st = e.get("status") if isinstance(e.get("status"), dict) else {}
            args = st.get("args") if isinstance(st.get("args"), list) else []
            stem = _stem(args[args.index("--model") + 1]) if "--model" in args[:-1] else ""
            names = [e["id"]] + [a for a in (e.get("aliases") or []) if isinstance(a, str)]
            alias = "spark" if "spark" in names else ("ember" if "ember" in names else e["id"])
            if not stem:
                stem = _stem(next((n for n in names if n not in ("spark", "ember")), e["id"]))
            loaded = st.get("value", "loaded") == "loaded" if st else True
            out.append((alias, stem, loaded))
        return out
    except urllib.error.HTTPError as e:
        if e.code == 401:
            e.close()
            raise BrainError("auth", _auth_hint(cfg, url, forge))
        return []
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError):
        return []


def model_stem(cfg, url, timeout=HEALTH_TIMEOUT):
    """The spark role's model, by file stem (contract 5): the entry aliased
    spark, else the first one. "?" when the server does not say."""
    rows = models(cfg, url, timeout)
    for alias, stem, _loaded in rows:
        if alias == "spark":
            return stem
    return rows[0][1] if rows else "?"


def dest_of(url):
    """Where a request goes, as the turn record keeps it: `host:port` of
    the URL (the host alone when it names no port), or `local` when the
    host is loopback. A label, never a path, never a token."""
    try:
        u = urllib.parse.urlsplit(url)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return "?"
    if not host:
        return "?"
    if host == "localhost" or host.endswith(".localhost"):
        return "local"
    try:
        if ipaddress.ip_address(host).is_loopback:
            return "local"
    except ValueError:
        pass
    return "%s:%d" % (host, port) if port else host


def host_of(dest):
    """The host of a destination label `dest_of` made: `host:port`
    without its port, a bare host as it is. A label with more than one
    colon (an IPv6 literal) is returned whole."""
    return dest.rsplit(":", 1)[0] if dest.count(":") == 1 else dest


# ------------------------------------------------------------------ brain
def serve_url():
    try:
        with open(SERVE_URL_FILE, encoding="utf-8") as f:
            return f.read().strip().rstrip("/")
    except OSError:
        return ""


def candidates(cfg):
    """Where to look, in order: a hard client URL alone (SPARK_BASE_URL);
    else the other machine when one is named (SPARK_PREFER_URL, or
    SITE_PEER_AI_URL -- `spark client off` empties it, so the other
    machine is never asked again until `spark client URL`), then the
    page's server bound here, then the engine bound here, then
    loopback."""
    if cfg.base_url:
        return [cfg.base_url]
    out = []
    for u in (cfg.prefer_url, forge_url(), serve_url(), cfg.loopback_url()):
        if u and u not in out:
            out.append(u)
    return out


def _cache_key(cfg, urls):
    import hashlib
    # Role aliases belong to the responding principal. Bind the snapshot
    # without ever writing a bearer or a URL query into the cache key.
    key = [(url, request_headers(cfg, url).get("Authorization"),
            request_headers(cfg, url, forge=True).get("Authorization")) for url in urls]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def _valid_cache(d, key):
    return (isinstance(d, dict) and d.get("key") == key and type(d.get("t")) in (float, int)
            and 0 <= time.time() - d["t"] < CACHE_TTL and isinstance(d.get("model"), str)
            and isinstance(d.get("url"), str) and isinstance(d.get("forge"), bool)
            and isinstance(d.get("roles"), dict)
            and all(isinstance(v, str) for v in d["roles"].values()))


def _read_cache(key):
    try:
        d = bounded.cached_object(BRAIN_CACHE)
        if _valid_cache(d, key):
            return Brain(d["url"], d["model"], bool(d.get("forge")))
    except (OSError, ValueError, KeyError):
        pass
    return None


def _write_cache(key, url, model, forge, roles=None):
    try:
        from . import vault
        state_dir()
        vault.write_private(BRAIN_CACHE, json.dumps({"t": time.time(), "key": key, "url": url, "model": model,
                                                     "forge": forge, "roles": roles or {}}).encode("utf-8"))
    except OSError:
        pass


def brain_roles(cfg, url=None, forge=None):
    """{role: model file stem} of the cached brain, {} when unknown. The
    turn log records the model that answered, not the brain's default."""
    try:
        d = bounded.cached_object(BRAIN_CACHE)
        if (_valid_cache(d, _cache_key(cfg, candidates(cfg))) and (url is None or d["url"] == url)
                and (forge is None or forge == d["forge"])):
            return d.get("roles") or {}
    except (OSError, ValueError, KeyError):
        pass
    return {}


# ------------------------------------------------------------------- peer
# What a client's other machine is, kept beside the brain cache: a spark
# machine (a FORGE answers /api/health) or a plain engine (a llama-server
# the user runs: /health alone). Written by the probes spark already
# makes -- resolve_brain, spark client, the peer row -- and only when the
# answer changed, so a message tells the truth with no request of its
# own. A plain engine's context size (GET /props) rides with it.
PEER_FILE = os.path.join(STATE_DIR, "peer")
_KIND = {}


def _peer_read(url):
    try:
        with open(PEER_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("url") == url else {}
    except (OSError, ValueError):
        return {}


def props_ctx(cfg, url, timeout=HEALTH_TIMEOUT):
    """n_ctx of a llama-server (GET /props, default_generation_settings),
    0 when it does not say."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/props", headers=request_headers(cfg, url)), timeout=timeout) as r:
            n = _metadata(r, timeout)["default_generation_settings"]["n_ctx"]
        return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
        return 0


def props_slots(cfg, url, timeout=HEALTH_TIMEOUT):
    """(slots, cells a slot) of a llama-server: GET /props, total_slots
    and default_generation_settings.n_ctx; (0, 0) when it does not say.
    With a unified cache the slots share one pool of that size (#157)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url + "/props", headers=request_headers(cfg, url)), timeout=timeout) as r:
            d = _metadata(r, timeout)
        slots, n = d.get("total_slots"), d["default_generation_settings"]["n_ctx"]
        ok = all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in (slots, n))
        return (slots, n) if ok else (0, 0)
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
        return (0, 0)


def note_peer(cfg, url, kind):
    """Record what answered at the client's peer URL: kind is `spark` or
    `engine`. Any other URL is not the peer and is not recorded."""
    url = url.rstrip("/")
    if not url or url != cfg.peer_ai_url.rstrip("/"):
        return
    _KIND[url] = kind
    old = _peer_read(url)
    n = 0
    if kind == "engine":
        n = props_ctx(cfg, url) or (old.get("n_ctx", 0) if old.get("kind") == kind else 0)
    new = {"url": url, "kind": kind, "n_ctx": n}
    if new == old:
        return
    try:
        from . import vault
        state_dir()
        vault.write_private(PEER_FILE, json.dumps(new).encode("utf-8"))
    except OSError:
        pass


def forget_peer():
    _KIND.clear()
    try:
        os.remove(PEER_FILE)
    except OSError:
        pass


def peer_kind(cfg, probe=True):
    """`spark` | `engine` | '' (not known): what the client's peer is,
    from the record; with none, one probe (probe=True), asked once."""
    url = cfg.peer_ai_url.rstrip("/")
    if not url:
        return ""
    if url in _KIND:
        return _KIND[url]
    kind = _peer_read(url).get("kind", "")
    if kind not in ("spark", "engine"):
        kind = ""
        if probe:
            fh = forge_health(url, cfg=cfg)
            if isinstance(fh, dict):
                kind = "spark"
            elif fh is None and health(url) in ("ok", "loading"):
                kind = "engine"
            if kind:
                note_peer(cfg, url, kind)
    if kind or probe:
        _KIND[url] = kind
    return kind


def plain(cfg, probe=False):
    """True on a client of the user's own llama-server: the peer is a
    plain engine, and it is not this machine's shared engine (that one
    is a spark machine's, joined with its group token)."""
    if not cfg.client or (cfg.token_file == SHARE_TOKEN and shared_engine(cfg, cfg.peer_ai_url)):
        return False
    return peer_kind(cfg, probe) == "engine"


def ctx(cfg):
    """The context size a budget counts with: SPARK_CTX when the user
    set it, else what a plain engine said (/props), else the default."""
    if not cfg.get("SPARK_CTX", "") and plain(cfg):
        n = _peer_read(cfg.peer_ai_url.rstrip("/")).get("n_ctx", 0)
        if isinstance(n, int) and n > 0:
            return str(n)
    return cfg.ctx


def drop_cache():
    try:
        os.remove(BRAIN_CACHE)
    except OSError:
        pass


def _cert_hint(cfg, url):
    """The one line for an https server whose certificate this machine
    does not trust, '' for any other failure. Asked once, after every
    candidate failed; the thread bounds the whole of it, a slow name
    lookup and a server that trickles its answer included. `spark line`
    cuts a hint at 80 columns: what to do comes whole in the first
    CERT_COLS, a long host shortened, and the reason last."""
    if not url.lower().startswith("https://"):
        return ""
    said = []
    th = threading.Thread(target=lambda: said.append(tls.verify_error(url, CERT_TIMEOUT, cert_only=True)), daemon=True)
    th.start()
    th.join(CERT_TIMEOUT)
    why = said[0] if said else ""
    if not why:
        return ""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    name, dated = "mismatch" in why, "expired" in why or "not yet valid" in why
    pin = tls.pin_file(host) if why == tls.NOT_PINNED else ""
    if not cfg.base_url and same_origin(url, cfg.peer_ai_url):
        # a pin holds whatever the name and the dates say; a root does not
        other = name or dated or (why == tls.NOT_PINNED and not pin)
        rest = " FINGERPRINT" + ("" if other else ", or --ca FILE") + " (%s)" % why
        whole = "untrusted certificate -- spark client %s --pin" % cfg.peer_ai_url.rstrip("/")
        if len(whole) <= CERT_COLS:
            return whole + rest
        remedy = "spark client URL --pin"
    elif why == tls.NOT_PINNED:
        # a pin outranks SPARK_CA_FILE, so that file would change nothing
        if not pin:
            return "untrusted certificate at %s (%s)" % (host, why)
        remedy, rest = "if it was renewed there", ", remove %s (%s)" % (pin.replace(os.path.expanduser("~"), "~"), why)
    elif name:
        remedy, rest = "use a name it carries", " (%s)" % why
    elif dated:
        remedy, rest = "renew it there, or set the clock here", " (%s)" % why
    else:
        remedy, rest = "set SPARK_CA_FILE in spark.env", " to its root (%s)" % why
    lead = "untrusted certificate at %s -- "
    room = CERT_COLS - len(lead % "") - len(remedy)
    return lead % (host if len(host) <= room else host[:room - 3] + "...") + remedy + rest


def no_brain_hint(cfg, look=True):
    """One honest line: how to get a brain on this machine. The page's
    server passes look=False: no request of its reader's waits on a look
    at a certificate, or reads a path of this machine."""
    hint = _cert_hint(cfg, cfg.base_url or cfg.prefer_url) if look else ""
    if hint:
        return hint
    if cfg.base_url:
        return "no answer from SPARK_BASE_URL %s" % cfg.base_url
    if cfg.prefer_url:
        return "no answer from the other machine at %s -- is it up? (%s)" % (
            cfg.prefer_url, "spark client off serves here instead" if cfg.client else "spark serve on serves here")
    from . import engine
    st = engine.service_state(cfg)
    if st == "loaded":
        if IS_MAC:
            dom = engine.service_domain(cfg)
            return "no engine awake -- %slaunchctl kickstart -k %s" % ("sudo " if dom == "system" else "", engine.service_target(cfg))
        return "no engine awake -- " + engine.restart_line("serve")
    if st == "disabled":
        return "no engine awake -- it is off on purpose; spark serve on starts it and keeps it"
    m = engine.model_file(cfg)
    if not m:
        hint = engine.unavailable_model_hint(cfg)
        if hint:
            return "no engine awake -- " + hint
        return "no engine awake -- no model in %s (./bootstrap.sh downloads one)" % cfg.models_dir
    gb = os.path.getsize(m) / 2**30
    return "no engine awake -- spark serve on loads %s (%.1f GB)" % (os.path.basename(m), gb)


def resolve_brain(cfg, fresh=False):
    """Brain(url, model, forge) of the first candidate that answers: a
    FORGE whose /api/health says its upstream is ok, or a llama-server
    whose /health is 200. Cached for 60 s, keyed on the candidate list so
    a different SPARK_BASE_URL in this shell is never answered from
    another shell's cache."""
    cands = candidates(cfg)
    key = _cache_key(cfg, cands)
    if not fresh:
        hit = _read_cache(key)
        if hit and hit.url in cands:
            return hit
    loading = None
    for url in cands:
        fh = forge_health(url, cfg=cfg)
        if fh == "down":
            debug("health %s -> down" % url)
            continue
        if fh:
            up = fh.get("upstream", "ok")
            debug("forge %s -> upstream %s" % (url, up))
            if up == "ok":
                b = Brain(url, str(fh.get("model") or "?"), True)
                _write_cache(key, b.url, b.model, True, fh.get("roles"))
                note_peer(cfg, url, "spark")
                return b
            if up == "loading" and not loading:
                loading = url
            continue
        st = health(url)
        debug("health %s -> %s" % (url, st))
        if st == "ok":
            rows = models(cfg, url)
            rs = {a: stem for a, stem, _ in rows}
            model = rs.get("spark") or (rows[0][1] if rows else "?")
            _write_cache(key, url, model, False, rs)
            note_peer(cfg, url, "engine")
            return Brain(url, model, False)
        if st == "loading" and not loading:
            loading = url
    if loading:
        raise BrainError("loading", LOADING)
    raise BrainError("down", no_brain_hint(cfg))


# ------------------------------------------------------------------- chat
def _post(cfg, url, body, timeout, stream=False, forge=False):
    return _send(cfg, url, _encode(body), timeout, forge=forge)


def _encode(body):
    """The bytes a request sends -- text.clean is the gate before the wire
    -- so their count is a fact of the encoding, not an estimate."""
    return json.dumps(textmod.clean(body)).encode()


def _sent(url, data):
    """What the turn record keeps of a request: its size and where it
    went (dest_of) -- numbers and a host, never the words."""
    return {"out_bytes": len(data), "dest": dest_of(url)}


def _plain(said, limit=160):
    """What a server sent, fit for a one-line hint: escapes, control and
    bidi characters gone (text.printable), whitespace folded, cut at a
    word. A hint reaches the terminal raw (die, faced), so an OSC 52 or
    a clear screen in a server's message must never ride it. Anything
    that is not a string is no text."""
    if not isinstance(said, str):
        return ""
    said = " ".join(textmod.printable(said).split())
    if len(said) > limit:
        said = said[:limit - 4].rsplit(" ", 1)[0] + " ..."
    return said


def _plain_tree(d, depth=0):
    """A server's JSON answer with every string in it made plain: a name,
    a model or a version from /api/health or /v1/models is printed, and
    must carry no escape either. Keys stay as they came."""
    if depth > 64:
        raise ValueError("server metadata is nested too deeply")
    if isinstance(d, str):
        return _plain(d, 200)
    if isinstance(d, dict):
        return {k: _plain_tree(v, depth + 1) for k, v in d.items()}
    if isinstance(d, list):
        return [_plain_tree(v, depth + 1) for v in d]
    return d


def _engine_error(url, code, err, detail):
    """An engine's refusal in one plain line, never its JSON (#101).
    llama-server answers {"error": {"code", "message", "type"}}; one that
    the context cannot hold says how big the request was and how big the
    context is. Any other body is its first line, cut."""
    n, ctx = err.get("n_prompt_tokens"), err.get("n_ctx")
    if err.get("type") == "exceed_context_size_error" and isinstance(n, int) and isinstance(ctx, int):
        return "the request is %d tokens, more than the model's context of %d -- send less" % (n, ctx)
    said = _plain(err.get("message") if isinstance(err.get("message"), str) else detail)
    return "%s answered HTTP %d%s" % (url, code, ": " + said if said else "")


def _send(cfg, url, data, timeout, forge=False, sent=None):
    """POST `data` to the chat endpoint: the open response, or BrainError.
    `sent`, when given, is called with _sent(url, data) once the server
    answered -- with a reply or with an HTTP refusal: the request left
    this machine either way. A server nothing reached is not a send."""
    req = urllib.request.Request(url + "/v1/chat/completions", data=data, headers=request_headers(cfg, url, forge=forge))
    try:
        r = open_request(req, timeout, forge=forge)
    except ForgeTransportError as e:
        raise BrainError("auth", str(e))  # do not re-resolve elsewhere or count a send
    except urllib.error.HTTPError as e:
        if sent is not None:
            sent(_sent(url, data))
        if e.code == 401:
            e.close()
            raise BrainError("auth", _auth_hint(cfg, url, forge))
        if e.code == 503:
            e.close()
            raise BrainError("loading", LOADING)
        if e.code in (301, 302, 303, 307, 308):
            e.close()
            raise BrainError("bad", "%s answered HTTP %d, %s" % (url, e.code, REDIRECT_REFUSED))
        # a FORGE classifies its own failures: the body is
        # {"error": {"kind", "hint"}}. Honour it -- a 502 while the forge
        # re-resolves a just-restarted upstream is "loading", not a raw
        # HTTP dump in the reader's face. A bare 502/504 from any proxy
        # is the same transient: the server is coming back.
        detail = ""
        try:
            detail = read_body(e, ERROR_BYTES, min(timeout, 5.0)).decode(errors="replace")
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            e.close()
        try:
            err = json.loads(detail).get("error", {})
        except (ValueError, AttributeError, RecursionError):
            err = {}
        if not isinstance(err, dict):
            err = {}
        if isinstance(err.get("kind"), str) and err["kind"]:
            kind = "loading" if err["kind"] in ("loading", "down") else _plain(err["kind"], 20)
            raise BrainError(kind, _plain(err.get("hint")) or "the server is coming back -- ask again in a moment")
        if e.code in (502, 504):
            raise BrainError("loading", "the server is restarting -- ask again in a moment")
        raise BrainError("bad", _engine_error(url, e.code, err, detail))
    except urllib.error.URLError as e:
        reason = str(getattr(e, "reason", e))
        if "timed out" in reason:
            raise BrainError("timeout", "%s took longer than %ss" % (url, timeout))
        raise BrainError("down", "%s: %s" % (url, reason))
    except OSError as e:
        if "timed out" in str(e):
            raise BrainError("timeout", "%s took longer than %ss" % (url, timeout))
        raise BrainError("down", "%s: %s" % (url, e))
    if sent is not None:
        sent(_sent(url, data))
    return r


# A request shaped by a schema never thinks. A thinking model (qwen3-8b
# as the ember: the router's [ember] preset keeps the model's default,
# because a chat gains from it) otherwise spends the whole max_tokens in
# reasoning_content and answers content "" -- every JSON ask came back
# empty. This is the template's own switch, read by llama-server; a
# template without one ignores it, and a FORGE passes the field through.
# A model may think with the switch off: Gemma 4 E2B opens a thought
# channel on its own and spends the cap there. NO_THINK_BUDGET is the
# sampler's hard stop for that: llama-server ends a thought after that
# many tokens, on a template with thinking tags alone. (`reasoning_budget`
# is not a field llama-server reads; `reasoning_budget_tokens` is.) A
# streamed chat or explain carries no schema and keeps the default.
# A model may think past both (Gemma 4 E4B, 14 of 551 prompt-line
# questions). llama-server binds a `response_format` schema only after
# the template's thought channel closes, so the model was free to open
# it and spend the cap there. The schema therefore goes as a GRAMMAR
# (gbnf, below): a `grammar` binds from the first token, the reply opens
# with `{`, and a thought cannot start. Measured on that model, on the
# questions that had come back empty: 0 of 120 with the grammar, 15 of
# 72 without. The net stays: a streamed request with a schema stops at
# the first reasoning delta (chat_stream), and the error says whether
# asking again repeats nothing (_thought).
NO_THINKING = {"enable_thinking": False}
NO_THINK_BUDGET = {"reasoning_budget_tokens": 0}
THOUGHT_OUT = "the model gave no answer -- ask again"
CUT_OUT = "the answer was cut at %d tokens before it finished -- say the goal in smaller steps"


def _thought(clean):
    """THOUGHT_OUT as chat_stream raises it: kind `bad` (a FORGE hands the
    kind on over its API), marked `thought`, and `clean` when nothing of
    the reply had been written to the caller's on_delta."""
    e = BrainError("bad", THOUGHT_OUT)
    e.thought, e.clean = True, bool(clean)
    return e


# The grammar's fixed rules, llama.cpp's GBNF. `ws` is what may stand
# between two tokens of the object: nothing, one space, or a line break
# and its indent -- bounded, so a model cannot write white space to the
# cap. A string is JSON's: no raw control character, the JSON escapes.
GRAMMAR_BASE = (
    'ws ::= | " " | "\\n" [ \\t]{0,20}\n'
    'string ::= "\\"" char* "\\""\n'
    'char ::= [^"\\\\\\x7F\\x00-\\x1F] | "\\\\" (["\\\\bfnrt/] | "u" [0-9a-fA-F]{4})\n'
    'boolean ::= "true" | "false"\n'
    'integer ::= "-"? ("0" | [1-9] [0-9]{0,15})\n'
    'number ::= integer ("." [0-9]{1,16})? ([eE] [-+]? [0-9]{1,3})?\n'
)
_GRAMMARS = {}


def _lit(value):
    """A JSON value as a GBNF literal: its JSON text, quoted once more."""
    return json.dumps(json.dumps(value))


def gbnf(schema):
    """The grammar (GBNF) that holds a reply to `schema`, for the subset
    spark's own schemas use: an object's properties in the order listed,
    every one of them; a choice of objects; a string, a string enum, a boolean, an integer, a
    number; an array of one item shape. A shape outside it raises
    ValueError: a schema spark cannot hold the model to fails in a test,
    it never loosens in silence."""
    key = json.dumps(schema, sort_keys=False)
    got = _GRAMMARS.get(key)
    if got is not None:
        return got
    rules = {}

    def rule(node, name):
        if not isinstance(node, dict):
            raise ValueError("schema %s: not an object" % name)
        kind = node.get("type")
        if "oneOf" in node:
            choices = node["oneOf"]
            if (len(node) != 1 or not isinstance(choices, list) or not choices
                    or not all(isinstance(c, dict) and c.get("type") == "object" for c in choices)):
                raise ValueError("schema %s: expected a choice of objects" % name)
            body = " | ".join(rule(c, "%s-%d" % (name, i)) for i, c in enumerate(choices))
        elif "enum" in node:
            if not node["enum"] or not all(isinstance(v, str) for v in node["enum"]):
                raise ValueError("schema %s: an enum of strings" % name)
            body = " | ".join(_lit(v) for v in node["enum"])
        elif kind == "object":
            props = list((node.get("properties") or {}).items())
            if not props or set(node.get("required", ())) != {k for k, _ in props}:
                raise ValueError("schema %s: every property is required" % name)
            parts = ['"{" ws']
            for i, (prop, sub) in enumerate(props):
                parts.append('%s ws ":" ws %s' % (_lit(prop), rule(sub, "%s-%s" % (name, re.sub(r"[^A-Za-z0-9]", "-", prop)))))
                parts.append('ws "," ws' if i < len(props) - 1 else 'ws "}"')
            body = " ".join(parts)
        elif kind == "array":
            item = rule(node.get("items") or {}, name + "-item")
            body = '"[" ws (%s (ws "," ws %s)*)? ws "]"' % (item, item)
        elif kind in ("string", "boolean", "integer", "number"):
            return kind
        else:
            raise ValueError("schema %s: type %r" % (name, kind))
        rules[name] = body
        return name

    top = rule(schema, "obj")
    got = "\n".join(["root ::= %s" % top] + ["%s ::= %s" % kv for kv in rules.items()]) + "\n" + GRAMMAR_BASE
    _GRAMMARS[key] = got
    return got


GRAMMAR_STRING_MAX = 256    # a string a tool's schema caps at this or less is capped in its grammar too


def _tool_value(p, name, rules, task):
    """Add rules for one tool argument and return its GBNF rule name."""
    if not isinstance(p, dict):
        raise ValueError("schema %s: not an object" % name)
    if "enum" in p:
        if not isinstance(p["enum"], list):
            raise ValueError("schema %s: enum is not a list" % name)
        if task and p.get("type") == "integer" and p["enum"] and all(type(v) is int for v in p["enum"]):
            rules[name] = " | ".join(_lit(v) for v in p["enum"])
            return name
        if p.get("type") != "string" or not p["enum"] or not all(isinstance(v, str) for v in p["enum"]):
            raise ValueError("schema %s: an enum of strings" % name)
        rules[name] = " | ".join(_lit(v) for v in p["enum"])
        return name
    t = p.get("type")
    if t == "string":
        n = p.get("maxLength")
        if isinstance(n, int) and not isinstance(n, bool) and 0 < n <= GRAMMAR_STRING_MAX:
            rules[name] = '"\\"" char{0,%d} "\\""' % n
            return name
        return "string"
    if t in ("integer", "number", "boolean"):
        return t
    if t == "array":
        items = p.get("items") or {}
        if not isinstance(items, dict) or items.get("type") in ("array", "object"):
            raise ValueError("schema %s: an array of arrays or objects" % name)
        item = _tool_value(items, name + "-item", rules, task)
        rules[name] = '"[" ws (%s (ws "," ws %s)*)? ws "]"' % (item, item)
        return name
    raise ValueError("schema %s: type %r" % (name, t))


def tool_value_supported(schema):
    """Whether the steps grammar can express a value of this schema."""
    try:
        _tool_value(schema, "value", {}, False)
    except ValueError:
        return False
    return True


def tools_gbnf(tools, steps_max, task=False):
    """The grammar (GBNF) of contract 16's reply: {"answer": string,
    "steps": [step, ...]}, `steps_max` steps at most, each step one of the
    tools -- {"name": its name, "arguments": its arguments}, the name a
    literal and each argument typed by its schema. `tools` is [(name,
    [(arg, schema, required)])], the credentials already left out: a
    model never writes one. An argument is a string (bounded where its
    schema bounds it at GRAMMAR_STRING_MAX or less), a string enum, an
    integer, a number, a boolean, or an array of one of those; an
    optional one may be left out. A tool with a required argument of
    another shape cannot be held to a grammar: ValueError, and the
    caller does not offer it. The client checks every step after. The task
    adapter requires one step, omits answer and adds complete_after;
    older callers keep their shape."""
    rules = {}

    def members(props, name):
        # Build suffixes backwards. The two states indicate whether a
        # previous member needs a comma. A required key ends the prefix
        # where the empty state is reachable.
        first = next((i for i, (_, _, req) in enumerate(props) if req), len(props))
        rest = {True: "", False: ""}
        for i in reversed(range(len(props))):
            arg, sch, req = props[i]
            value = _tool_value(sch, "%s-v%d" % (name, i), rules, task)
            following = rest.copy()
            for started in (True, False):
                if (started and not i) or (not started and i > first):
                    continue
                key = "%s-%d%s" % (name, i, "s" if started else "")
                sep = 'ws "," ws ' if started else ""
                item = ('%s%s ws ":" ws %s %s' % (sep, _lit(arg), value, following[True])).strip()
                skip = following[started]
                rules[key] = item if req else ("(%s) | %s" % (item, skip) if skip else "(%s)?" % item)
                rest[started] = key
        return rest[False]

    alts = []
    for n, (tool, props) in enumerate(tools):
        name = "t%d" % n
        inner = members(list(props), name)
        args = '"{" ws %s ws "}"' % inner if inner else '"{" ws "}"'
        rules[name + "-args"] = args
        rules[name] = '"{" ws "\\"name\\"" ws ":" ws %s ws "," ws "\\"arguments\\"" ws ":" ws %s ws "}"' % (
            _lit(tool), name + "-args")
        alts.append(name)
    if not alts:
        raise ValueError("no tool to hold a step to")
    rules["step"] = " | ".join(alts)
    more = '(ws "," ws step){0,%d}' % (steps_max - 1) if steps_max > 1 else ""
    rules["steps"] = '"[" ws step ws "]"' if task else '"[" ws (step %s)? ws "]"' % more
    if task:
        top = '"{" ws "\\"steps\\"" ws ":" ws steps ws "," ws "\\"complete_after\\"" ws ":" ws boolean'
    else:
        # A question, clarification or unavailable action cannot accompany
        # an executable subset. Keep the task adapter's separate shape.
        rules["plan"] = '%s ws "," ws "\\"steps\\"" ws ":" ws steps' % _lit("")
        rules["answer-only"] = 'string ws "," ws "\\"steps\\"" ws ":" ws "[" ws "]"'
        top = '"{" ws "\\"answer\\"" ws ":" ws (plan | answer-only)'
    top += ' ws "}"'
    return "\n".join(["root ::= %s" % top] + ["%s ::= %s" % kv for kv in rules.items()]) + "\n" + GRAMMAR_BASE


def chat_grammar(cfg, url, messages, grammar, max_tokens=400, temperature=0.2, forge=False, model=None, timeout=None):
    """One JSON object held by `grammar`, parsed: chat_json for a grammar
    made elsewhere (tools_gbnf). (reply, timings)."""
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature,
            "stream": True, "cache_prompt": True, "grammar": grammar,
            "chat_template_kwargs": dict(NO_THINKING)}
    body.update(NO_THINK_BUDGET)
    if model is not None:
        body["model"] = model
    return _json_reply(cfg, url, body, max_tokens, timeout, forge)


def _json_body(body, schema):
    """A request's JSON shape: the schema as a grammar (it binds from the
    first token), and no thinking before it."""
    body["grammar"] = gbnf(schema)
    body["chat_template_kwargs"] = dict(NO_THINKING)
    body.update(NO_THINK_BUDGET)
    return body


def _thought_out(text, finish, reasoning):
    """Did the cap end a reply that went to thinking and left no JSON: the
    content empty or not JSON, finish_reason length, and reasoning there."""
    if finish != "length" or not reasoning:
        return False
    try:
        json.loads(text)
        return False
    except (ValueError, TypeError):
        return True


def chat_json(cfg, url, messages, schema, max_tokens=200, temperature=0.2, forge=False, model=None, timeout=None,
              identity=True):
    """One JSON object shaped by `schema`, parsed. `model` names the role
    the request is for (spark | ember); the caller decides, the wire
    only carries it. None sends no model field at all. `timeout` (seconds)
    overrides SPARK_TIMEOUT for this one request: the wait for the next
    token, since the reply streams (_json_reply). The request asks for no
    thinking (NO_THINKING). `identity` False asks a FORGE for the chat
    model bare (contract 9): no soul and no remembered facts in front."""
    body = _json_body({"messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                       "stream": True, "cache_prompt": True}, schema)
    if model is not None:
        body["model"] = model
    if forge and not identity:
        body["identity"] = False
    return _json_reply(cfg, url, body, max_tokens, timeout, forge)


def check_envelope(reply):
    """Provider failure takes precedence over any accompanying choices."""
    if not isinstance(reply, dict) or "error" in reply or reply.get("type") == "error":
        raise BrainError("bad", "the model server reported an error -- the answer above is incomplete")


def check_finish(choice, structured=True):
    """An explicit failed generation outranks even a complete JSON delta."""
    reason = choice.get("finish_reason")
    if reason is None:
        return
    if (not isinstance(reason, str) or reason.strip().lower() in (
            "error", "abort", "aborted", "cancelled", "canceled", "failure", "failed",
            "timeout", "content_filter", "refusal", "blocked", "interrupted")
            or (structured and reason not in ("", "stop", "length", "eos", "end_turn"))):
        raise BrainError("bad", "model generation failed -- the answer is incomplete")


def proposal(reply, terminal):
    """Validate before coercion. Older providers omit unused fields."""
    if (not isinstance(reply, dict) or reply.get("kind") not in ("cmd", terminal)
            or not isinstance(reply.get("danger", False), bool)
            or any(not isinstance(reply.get(k, ""), str) for k in ("command", "proof", "hint"))
            or (reply["kind"] == terminal and (reply.get("command", "").strip() or reply.get("proof", "").strip()))
            or not reply.get("command" if reply["kind"] == "cmd" else "hint", "").strip()):
        raise BrainError("bad", "the model returned an invalid proposal")
    return reply


def _json_reply(cfg, url, body, max_tokens, timeout, forge):
    """A JSON ask (chat_json, chat_grammar), streamed and joined: (the
    object, timings). Streamed, because a server sends the headers of a
    request in one piece only when the whole reply is written, and the
    socket timeout then limits the whole generation: a 60-line step at
    20 tokens a second never arrived within 20 s (#102). Streamed, the
    timeout is the wait for the next token. The first reasoning delta
    ends the reply (THOUGHT_OUT), as it does for chat_stream's schema;
    the cap cutting the object says so (CUT_OUT)."""
    data = _encode(body)
    wait = timeout or cfg.timeout
    with _send(cfg, url, data, wait, forge=forge) as r:
        text, timings, thought = _read_reply(r, url, wait, None, True)
    try:
        return json.loads(text), dict(timings, **_sent(url, data))
    except (ValueError, TypeError, RecursionError):
        if _thought_out(text, timings.get("finish"), thought):
            raise BrainError("bad", THOUGHT_OUT)
        if timings.get("finish") == "length":
            generated = timings.get("tg_n")
            if isinstance(generated, int) and 0 <= generated < max_tokens:
                raise BrainError("bad", "the server ended the answer after %d tokens, below the %d-token allowance -- reduce the input context or use a larger context window"
                                 % (generated, max_tokens))
            raise BrainError("bad", CUT_OUT % max_tokens)
        raise BrainError("bad", "the model did not return JSON: %s" % _plain(text, 80))


def timings_of(d):
    """llama-server's per-request throughput, as spark records it: tokens
    in, tokens out, tokens per second each way, prompt-cache hits. The
    two chat shapes add _sent's pair to it: what the request weighed and
    where it went ride the same turn record."""
    t = d.get("timings") if isinstance(d, dict) else None
    if not isinstance(t, dict):
        return {}
    out = {}
    for src, dst in (("prompt_n", "pp_n"), ("prompt_per_second", "pp_tps"), ("predicted_n", "tg_n"),
                     ("predicted_per_second", "tg_tps"), ("cache_n", "cache_n")):
        v = t.get(src)
        if isinstance(v, (int, float)):
            out[dst] = round(v, 1) if isinstance(v, float) else v
    return out


# The prompt line's own slot on the llama-server (the request's `id_slot`):
# every line request asks for it, so the line's prefix -- its system
# message and a thread's earlier turns -- stays in that slot's cache and
# the next line reads only its new tokens. Nothing else in spark names a
# slot; chat, read, ask, drill, do and edit take whichever is free. A
# FORGE passes the field through untouched; a router hands it to the
# spark model's own server, whose slots are its own.
LINE_SLOT = 0


def chat_stream(cfg, url, messages, on_delta, max_tokens=600, temperature=0.3, forge=False, model=None, timeout=None,
                schema=None, slot=None, extra=None, sent=None):
    """Stream the answer through on_delta(text); returns (text, timings).
    `model` as in chat_json: the role, or None for no model field;
    `timeout` as in chat_json (the socket timeout: the connect, then each
    read; BODY_SECONDS separately bounds the whole response body). `schema`
    shapes the answer as chat_json's does, the text then that JSON as it
    streams, with no thinking before it (NO_THINKING); `slot` asks for one
    llama-server slot (LINE_SLOT). A server that refuses the request with
    the slot in it is asked once more without it: the slot is a speed,
    never a reason to fail. `extra` is top-level body fields merged in
    last, over any field above (the prompt line's second ask). `sent` is
    called with _sent's pair for every request made here, before its
    reply is read: a caller sums what one turn sent, a stopped or failed
    request too.

    With a schema, the first reasoning delta ends the stream at once:
    BrainError `bad`, THOUGHT_OUT, marked `thought`, and `clean` when no
    chunk had gone to on_delta. Leaving the response closes the socket,
    which is how the server learns to stop writing a thought nobody will
    read. Without a schema (chat, explain) a thought is the model's own
    business and the stream runs on."""
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature,
            "stream": True, "cache_prompt": True}
    if model is not None:
        body["model"] = model
    if schema is not None:
        _json_body(body, schema)
    if slot is not None:
        body["id_slot"] = slot
    if extra:
        body.update(extra)
    data = _encode(body)
    wait = timeout or cfg.timeout
    try:
        r = _send(cfg, url, data, wait, forge=forge, sent=sent)
    except BrainError as e:
        if slot is None or e.kind != "bad":
            raise
        debug("the server refused id_slot (%s): asked again without it" % e.hint[:80])
        body.pop("id_slot", None)
        data = _encode(body)
        r = _send(cfg, url, data, wait, forge=forge, sent=sent)
    with r:
        text, timings, thought = _read_reply(r, url, wait, on_delta, schema is not None)
    if schema is not None and _thought_out(text, timings.get("finish"), thought):
        # the net under the stop in _read_reply: a reply that reached its
        # end with a thought seen, the cap spent and no JSON
        raise _thought(not text)
    return text, dict(timings, **_sent(url, data))


def _read_reply(r, url, wait, on_delta, json_ask):
    """The reply on the open response `r`, read as it comes: (text,
    timings, thought). SSE is read chunk by chunk, each delta to
    `on_delta` (None: nobody shows it); a body that opens with `{` is a
    server (a stub, a proxy) that answered a streamed request in one JSON
    completion, read whole. `json_ask`:
    the first reasoning delta ends the reply at once -- BrainError `bad`,
    THOUGHT_OUT, marked `thought`, and `clean` when no chunk had gone to
    on_delta. Leaving the response closes the socket, which is how the
    server learns to stop writing a thought nobody will read. Without it
    (chat, explain) a thought is the model's own business and the stream
    runs on. Every reply read is noted for SPARK_RECORD (_record)."""
    with Body(r, REPLY_BYTES, BODY_SECONDS) as body:
        return _reply_lines(body.lines(json_fallback=True), url, wait, on_delta, json_ask)


def _reply_lines(lines, url, wait, on_delta, json_ask):
    out, timings, done, thought, sse = [], {}, False, False, False
    try:
        for raw in lines:
            line = raw.decode("utf-8", errors="replace").strip()
            if not sse and line.startswith("{"):
                # the whole completion in one JSON body: a server (a stub,
                # a proxy) that answered a streamed request in one piece
                try:
                    d = json.loads(raw.decode("utf-8", errors="replace"))
                    check_envelope(d)
                    choice = d["choices"][0]
                    check_finish(choice, json_ask)
                    msg = choice.get("message") or {}
                    text = msg.get("content") or ""
                    if not isinstance(text, str):
                        raise TypeError("content is not text")
                except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
                    raise BrainError("bad", "%s returned something that is not a chat completion" % url)
                timings = timings_of(d)
                if isinstance(choice.get("finish_reason"), str):
                    timings["finish"] = choice["finish_reason"]
                thought = bool(msg.get("reasoning_content"))
                if text:
                    out.append(text)
                    if on_delta:
                        on_delta(text)
                done = True
                break
            if line.startswith("event:") and line[6:].strip() == "error":
                raise BrainError("bad", "the model server reported an error -- the answer above is incomplete")
            if not line.startswith("data:"):
                continue
            sse = True
            payload = line[5:].strip()
            if payload == "[DONE]":
                done = True
                break
            try:
                chunk = json.loads(payload)
            except (ValueError, RecursionError):
                continue
            if not isinstance(chunk, dict):
                continue
            check_envelope(chunk)
            if "timings" in chunk:
                timings = dict(timings_of(chunk), **({"finish": timings["finish"]} if "finish" in timings else {}))
            try:
                check_finish(chunk["choices"][0], json_ask)
                fin = chunk["choices"][0].get("finish_reason")
                if fin and isinstance(fin, str):
                    timings["finish"] = fin      # "stop", or "length": the cap ended it
            except (KeyError, IndexError, TypeError, AttributeError):
                pass
            try:
                part = chunk["choices"][0]["delta"]
                delta = part.get("content") or ""
                if not isinstance(delta, str):
                    delta = ""                   # a content that is not text is none
                thinking = bool(part.get("reasoning_content"))
            except (KeyError, IndexError, TypeError, AttributeError):
                continue
            if thinking:
                thought = True
                if json_ask:
                    # stop at the thought: the cap would be spent on it
                    # and the reply come back empty at the end. The raise
                    # leaves `with r`, the socket closes, and the server
                    # drops the task (as _Stop does)
                    debug("the model opened a thought where JSON was asked: the stream stopped there")
                    raise _thought(not out)
            if delta:
                out.append(delta)
                if on_delta:
                    on_delta(delta)
    except BodyLimit as e:
        _record(out, None)
        if _socket_timeout(e.__cause__):
            raise BrainError("timeout", "%s went quiet for %ss mid-reply -- the answer above is incomplete" % (url, wait)) from None
        raise BrainError("cut" if e.kind == "gone" else e.kind, "%s -- the answer above is incomplete" % e) from None
    except (OSError, http.client.HTTPException) as e:
        # the socket died or went quiet MID-REPLY (a server restarted
        # under the answer, a model that stalled past the timeout):
        # _send's try covers the connect only, so this is the read's
        # own one-line answer -- never a traceback in a chat
        _record(out, None)
        if isinstance(e, BrokenPipeError):
            # on_delta's own write failed: the reader's pipe closed
            # (`spark ... | head`), not the brain. bin/spark ends it
            raise
        if "timed out" in str(e):
            raise BrainError("timeout", "%s went quiet for %ss mid-reply -- the answer above is incomplete" % (url, wait))
        raise BrainError("cut", "%s dropped mid-reply (%s) -- the answer above is incomplete" % (url, e))
    except BrainError:
        _record(out, None)
        raise
    _record(out, timings.get("finish") if done else None)
    if not done:
        # a severed connection is not an end of stream: readline() answers
        # b"" and the loop simply stops, so half an answer would come back
        # looking whole. Every server spark talks to (llama-server, and a
        # FORGE proxying its bytes) closes with [DONE]; its absence means
        # the reply was cut off, and the caller must say so.
        raise BrainError("cut", "%s stopped mid-reply -- the answer above is incomplete" % url)
    return "".join(out), timings, thought


def _record(out, finish):
    """SPARK_RECORD, a test seam: when it names a file, every model reply
    read (_read_reply) appends one JSON line there, 0600 --
    {"stream": true, "content", "finish"}, ASCII -- what the use-case audition
    replays in CI (tests/use_cases.py replay). The reply's text alone:
    nothing of the request, no URL, no token, no timings. `finish` is
    the server's finish_reason, None for a reply cut or failed. A reply
    with no request answered (an HTTP refusal) is no record: the replay
    serves the next one to the request that follows."""
    path = os.environ.get("SPARK_RECORD")
    if not path:
        return
    # never a reply's failure: an unwritable path, a lone surrogate, a file
    # that is not ours are each a debug line, and the reply goes on
    try:
        line = (json.dumps({"stream": True, "content": "".join(out), "finish": finish}) + "\n").encode("ascii")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | vault.PRIVATE_FLAGS, 0o600)
    except (OSError, ValueError, TypeError) as e:
        debug("SPARK_RECORD: %s" % e)
        return
    try:
        st = os.fstat(fd)
        # O_NOFOLLOW refused a symlink; a hard link or another's file is
        # refused here, on the opened file, before anything is changed
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid():
            debug("SPARK_RECORD: %s is not a file of ours alone -- nothing written" % path)
            return
        if st.st_mode & 0o077:
            os.fchmod(fd, 0o600)
        os.write(fd, line)
    except OSError as e:
        debug("SPARK_RECORD: %s" % e)
    finally:
        os.close(fd)
