# spark.session -- the turns on disk, and the Session that asks a brain
# and retries once with a fresh resolution when the cached one is gone.

import json
import os
import sys
import time

from . import TURNS_DIR, log_exc, state_dir
from . import bounded, vault
from . import forge, persona, wire
from . import text as textmod


def _turns_dir():
    state_dir()
    os.makedirs(TURNS_DIR, exist_ok=True)
    try:
        os.chmod(TURNS_DIR, 0o700)
    except OSError:
        pass
    return TURNS_DIR


# Turn records describe the work, not the prompt, headers or answer.
TEXT_FIELDS = ("line", "command", "hint", "answer", "cwd", "context", "proof", "prompt", "messages",
               "content", "headers", "authorization", "token")
# Providers may send their own labels; the activity file keeps only fixed names.
TURN_LABELS = (
    ("finish", ("stop", "length", "tool_calls", "content_filter", "function_call")),
    ("failed", ("auth", "bad", "cut", "down", "loading", "timeout")),
)


def _destination(url):
    """Path/credential-free HTTP origin and the report's existing destination
    label. Loopback is one private bucket; its address and port stay out."""
    try:
        scheme, host, port = wire._origin(url)
        if any(ch.isspace() or not ch.isprintable() for ch in host):
            return "?", "?"
    except (ValueError, TypeError, AttributeError):
        return "?", "?"
    label = wire.dest_of(url)
    if label == "local":
        return "local", "local"
    authority = "[" + host + "]" if ":" in host else host
    return "%s://%s:%d" % (scheme, authority, port), label


def record(cfg, **fields):
    """Append one turn to today's JSONL (0600). SPARK_HISTORY=off keeps none."""
    if cfg.history <= 0:
        return
    try:
        for k in TEXT_FIELDS:
            fields.pop(k, None)
        for k, labels in TURN_LABELS:
            if k in fields and (not isinstance(fields[k], str) or fields[k] not in labels):
                fields[k] = "other"
        fields["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
        path = os.path.join(_turns_dir(), fields["ts"][:10] + ".jsonl")
        fd = vault.open_private(path, os.O_RDWR | os.O_APPEND | os.O_CREAT)
        with os.fdopen(fd, "ab") as f:
            # A partial final line must not swallow the next complete turn.
            size = os.fstat(fd).st_size
            sep = b"\n" if size and os.pread(fd, 1, size - 1) != b"\n" else b""
            f.write(sep + json.dumps(textmod.clean(fields), ensure_ascii=False).encode() + b"\n")
    except OSError:
        log_exc("record turn")


def prune(cfg):
    """Delete turn files older than SPARK_HISTORY days."""
    if cfg.history <= 0:
        return
    try:
        cutoff = time.time() - cfg.history * 86400
        for name in os.listdir(TURNS_DIR):
            p = os.path.join(TURNS_DIR, name)
            if name.endswith(".jsonl") and os.path.getmtime(p) < cutoff:
                os.remove(p)
    except OSError:
        pass


def clear():
    n = 0
    try:
        names = os.listdir(TURNS_DIR)
    except FileNotFoundError:
        return 0
    for name in names:
        if name.endswith(".jsonl"):
            try:
                os.remove(os.path.join(TURNS_DIR, name))
                n += 1
            except FileNotFoundError:
                continue
    return n


def recent_turns(n=8):
    """Newest complete objects first; one bounded suffix budget across all days."""
    out = []
    budget = bounded.HISTORY_BYTES
    from . import config
    cfg = config.load()
    if n <= 0 or cfg.history <= 0:
        return out
    try:
        names = sorted(x for x in os.listdir(TURNS_DIR) if x.endswith(".jsonl"))
    except OSError:
        return out
    for name in reversed(names):
        if not forge._current(os.path.join(TURNS_DIR, name), cfg.history):
            continue
        if budget <= 0:
            break
        try:
            with bounded.regular(os.path.join(TURNS_DIR, name), nofollow=True) as f:
                window = min(os.fstat(f.fileno()).st_size, budget)
                budget -= window
                for line in bounded.newest_lines(f, budget=window):
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        out.append(row)
                        if len(out) >= n:
                            return out
        except OSError:
            continue
    return out


def last_turn():
    return next(iter(recent_turns(1)), None)


READ_MAX = 800          # what the reading pass looks at: the first chars


READING_LINE = "reading ..."


def _tell(s):
    """Write `s` to stderr when stderr is a terminal (flushed, no
    newline of its own); False when it is not -- a status line for a
    person, never for a pipe. Returns whether it wrote."""
    try:
        if not sys.stderr.isatty():
            return False
        sys.stderr.write(s)
        sys.stderr.flush()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def reading(cfg, data, shell="", start=0, act="Answer", answer="source"):
    """(`You read this as: LANGUAGE, KIND.\n`, `\n\n<act> in LANGUAGE.`) --
    the model's own reading of READ_MAX chars of `data` from `start`
    (persona.MODE_EDIT_READ), restated to it above the text, and the
    language it named repeated as the last line of the request: a small
    model answers a Portuguese draft in English otherwise, whatever the
    brief says. `act` is the verb of that last line -- "Answer" for a
    contract that replies, "Ask" for `spark ask`, which replies with
    questions: "Answer in ..." pushed small models to answer the text
    instead of questioning it. `answer` names WHICH language the last
    line asks for: "source" (the text's own -- an author editing their
    draft wants notes in the draft's language) or "question" (the
    reader's, from the words they typed -- a reader discussing a
    published source is answered in the language they asked in, not the
    source's; `spark edit ? --source`). Every grounded contract that
    shows a text to the model opens with this, but spark read: its
    reading is the answer's own first line (read.Reading), one request. Any failure is two empty
    strings: the request goes on without it."""
    # the wait is something to read: at a terminal, stderr says `reading
    # ...` while the pass runs and then the language and kind it named,
    # one line -- the seconds before a grounded answer's first line were
    # a blank screen. Nothing in a pipe (an editor's job, spark-w3m's
    # capture, a test): the contracts' stdout and stderr stay theirs.
    tell = _tell(READING_LINE)
    try:
        s = Session(cfg, "edit-read", shell or "sh", "", role="spark")
        s.protect_source = answer == "question"
        # greedy: the reading is restated ABOVE the text in the request
        # that follows, so a word sampled differently on the same source
        # breaks the served prompt's cached prefix right before the text
        # and the whole source is processed again
        chunk = data[start:start + READ_MAX]
        reply, ms = s.ask_json(chunk, persona.READ_SCHEMA, max_tokens=30, timeout=180, temperature=0)
        lang, kind = [" ".join(str(reply.get(k, "")).split()) for k in ("language", "kind")]
        # its own turn (numbers): the pass is paid before every grounded
        # answer, so its cost has to be visible beside the answer's
        s.record(kind="reading", chars=len(chunk), ms=ms)
    except Exception:
        if tell:
            _tell("\n")
        return "", ""
    parts = [p for p in (lang, kind) if p]
    if tell:
        _tell((" " + ", ".join(parts) if parts else "") + "\n")
    if not parts:
        return "", ""
    if answer == "question":
        # the reader is answered in their language, not the source's --
        # "translate to english" of a Portuguese page must not be
        # overridden into Portuguese by the pass
        tail = "\n\n%s in the language of the question." % act
    else:
        tail = "\n\n%s in %s." % (act, lang) if lang and lang.lower() not in ("code", "source code", "none", "n/a") else ""
    return "You read this as: %s.\n" % ", ".join(parts), tail


def _resolve(cfg, fresh):
    """The default brain: whatever wire finds, its cache dropped on a retry."""
    if fresh:
        wire.drop_cache()
    return wire.resolve_brain(cfg, fresh=fresh)


# the kinds of brain failure a long-running loop rides out rather than dies on
LIVE_TRANSIENT = ("down", "loading", "busy", "timeout", "cut")


def once(make_session, run):
    """One model interaction for a loop that must not die of a transient
    brain. `make_session()` builds a fresh Session -- so a moved or
    restarted brain is picked up on the next call -- and `run(session)`
    does the request. Returns (True, result) on success, or (False, hint)
    on a transient failure (the served model down, loading, busy with other
    clients, timing out, or cut off mid-reply): the cache is dropped so the next call re-resolves,
    and the caller skips this turn and goes on. Any other BrainError (auth,
    a bad response) is a real fault and is raised, as it is for the one-shot
    contracts. The one-shot contracts do not use this: they ask once and
    die on any error, which is right when there is no loop to keep alive."""
    try:
        return True, run(make_session())
    except wire.BrainError as e:
        if e.kind in LIVE_TRANSIENT:
            wire.drop_cache()
            return False, e.hint
        raise


class Session:
    def __init__(self, cfg, mode, shell, cwd="", history=None, brain=None, mem=None, role=None):
        """`brain` is a callable(fresh) -> wire.Brain, else wire.resolve_brain:
        the FORGE passes its own upstream so an in-process reply never
        resolves to the FORGE itself. `mem` names whose remembered facts
        ride the identity (memory.store_of); None is this machine's own.
        `role` overrides the rule below (the editor's completion is spark:
        fast, no identity)."""
        self.cfg, self.mode, self.shell, self.cwd = cfg, mode, shell, cwd
        self.mem = mem
        # The rule: the prompt line is spark; every sentence is an ember.
        # Every request names its role in the `model` field.
        self.role = role or ("spark" if mode == "line" else "ember")
        self.history = list(history or [])      # earlier turns of a continued thread
        self.timings = {}
        self._sends = {}  # safe origin -> [legacy destination label, bytes, acknowledged requests]
        self.empties = 0        # the prompt line: replies of this turn that were a thought and no answer
        self._brain = brain or (lambda fresh: _resolve(cfg, fresh))
        self.url, self.model, self.forge = self._brain(False)

    def _system(self):
        """The identity (soul, memory) rides only with the ember. The
        spark role gets machine facts + the mode, nowhere the identity
        (a FORGE passes a spark request through untouched). An ember
        against a FORGE gets prefix + mode (the FORGE adds the identity);
        an ember against a raw server gets the whole thing."""
        if self.role == "spark" or self.forge:
            return persona.mode_prefix(self.cfg, self.mode, self.shell, local=True) + "\n\n" + persona.MODES[self.mode]
        return forge.system(self.cfg, self.mode, self.shell, self.mem)

    def _messages(self, text, context="", now=""):
        # the [cwd] line is for the modes that propose commands relative
        # to it; in a conversation it is noise a chatty model narrates
        # back ("your current working directory is ..."). `now` is the
        # prompt line's [now] block, on its first request alone
        cwd = self.cwd if self.mode in ("line", "do", "explain") else ""
        messages = ([{"role": "system", "content": self._system()}]
                    + self.history
                    + [{"role": "user", "content": persona.user_message(text, cwd, context, now)}])
        return self.protected(messages)

    def protected(self, messages):
        """Apply the same holding policy to replay, new input and the system prefix."""
        if not getattr(self, "protect_source", False) and self.mode not in (
                "line", "do", "chat", "answer", "read", "read-source", "edit-discuss", "explain"):
            return messages
        out = []
        for message in messages:
            if self.mode == "do":
                from . import do
                content, _, names = do.hold(message["content"])
            else:
                content, names = textmod.hold_secrets(message["content"])
            if names and not getattr(self, "_held", False):
                print("! held back possible secrets from the model", file=sys.stderr)
                self._held = True
            out.append(dict(message, content=content))
        return out

    def _retry_fresh(self, fn, can_retry=None):
        """A cached brain may have gone away: on `down`, resolve once more
        and try again, unless the caller has already delivered content;
        any other error is the answer."""
        try:
            return fn()
        except wire.BrainError as e:
            if e.kind != "down" or (can_retry is not None and not can_retry()):
                raise
            previous = self.url
            self.url, self.model, self.forge = self._brain(True)
            if getattr(self, "bound_history", False) and not wire.same_origin(previous, self.url):
                raise wire.BrainError("bad", "the model address changed -- start a new conversation")
            return fn()

    def ask_json(self, text, schema=None, max_tokens=None, timeout=None, temperature=None, messages=None):
        """One JSON reply shaped by `schema` (the line's by default).
        `temperature` None takes the wire's default; 0 is greedy."""
        t0 = time.time()
        schema = schema or persona.LINE_SCHEMA
        kw = {} if temperature is None else {"temperature": temperature}
        reply, self.timings = self._retry_fresh(lambda: wire.chat_json(
            self.cfg, self.url, self._messages(text) if messages is None else messages, schema, max_tokens=max_tokens or 200,
            forge=self.forge, model=self.role, timeout=timeout, **kw))
        self.note_sent(self.timings)        # the one request that answered: its pair is in its timings
        return reply, int((time.time() - t0) * 1000)

    def ask_stream(self, text, context, on_delta, max_tokens=None, timeout=None):
        t0 = time.time()
        delivered = False

        def feed(delta):
            nonlocal delivered
            delivered = delivered or bool(delta)
            on_delta(delta)

        out, self.timings = self._retry_fresh(lambda: wire.chat_stream(
            self.cfg, self.url, self._messages(text, context), feed, max_tokens=max_tokens or 600,
            forge=self.forge, model=self.role, timeout=timeout, sent=self.note_sent), can_retry=lambda: not delivered)
        return out, int((time.time() - t0) * 1000)

    @property
    def sent_bytes(self):
        return sum(bucket[1] for bucket in self._sends.values())

    def note_sent(self, pair):
        """One encoded body acknowledged by an HTTP response. This synchronous
        callback runs before a retry can change self.url. Never keep the body."""
        n = pair.get("out_bytes") if isinstance(pair, dict) else None
        if type(n) is not int or n < 0:
            return
        origin, label = _destination(self.url)
        if pair.get("dest") != label:
            origin, label = "?", "?"  # do not invent an origin for a mismatched receipt
        bucket = self._sends.setdefault(origin, [label, 0, 0])
        bucket[1] += n
        bucket[2] += 1

    def answered_model(self):
        """The stem of the model this session's role got: the roles map
        from the brain cache, or /v1/models once; the brain's default
        (the spark role's stem, contract 5) only as the last resort."""
        if getattr(self, "_role_model", None):
            return self._role_model
        m = self.model
        try:
            rs = wire.brain_roles(self.cfg, self.url, self.forge)
            if not rs:
                rs = dict((a, st) for a, st, _l in wire.models(self.cfg, self.url, forge=self.forge))
            m = rs.get(self.role) or self.model
        except Exception:
            pass
        self._role_model = m
        return m

    def record(self, **fields):
        """Record each acknowledged body once, without charging a retry to its last host."""
        if getattr(self.cfg, "history", 1) <= 0:
            self._sends.clear()
            self.timings = {}
            return
        timings = dict(self.timings or {})
        if not self._sends:
            self.note_sent(timings)  # direct JSON callers return their completed request's receipt
        for k in ("out_bytes", "dest"):
            timings.pop(k, None)
            self.timings.pop(k, None)  # a later record must not consume this receipt again
        backend, _ = _destination(self.url)
        if self._sends:
            timings["out_bytes"] = self.sent_bytes
            timings["send_requests"] = sum(bucket[2] for bucket in self._sends.values())
            single = len(self._sends) == 1
            timings["dest"] = next(iter(self._sends.values()))[0] if single else "multiple"
            # The common case already has backend, dest and out_bytes. Keep the
            # buckets only for a switch, including a final host that never answered.
            if not single or backend not in self._sends:
                timings["sends_by_origin"] = self._sends
            self._sends = {}
        record(self.cfg, backend=backend, model=self.answered_model(), mode=self.mode, **dict(timings, **fields))
