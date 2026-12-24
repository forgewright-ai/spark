# spark.cli -- the client subcommands: line (what the widgets call),
# explain, last, brain, status, off, on, history, ver, and the thin
# wrappers to soul / memory / chat / do / lua (imported only when
# called). Dispatch lives in bin/spark's VERBS table; main() here is the
# fallback -- bare spark, or a question.

import json
import os
import re
import signal
import stat
import sys
import time

from . import CONFIG_DIR, MARK, OFF_FLAG, REPO, WIDGETS_DIR, config, die, glyph, paged, paint, say, state_dir
from . import vault
from . import bar, engine, forge, ledger, persona, session, version, wire
from . import text as textmod

HINT_COLS = 80             # a hint labels a command: terse
ANSWER_MAX = 300           # an answer IS the content: the widget fits it
                           # to the terminal's own width
STDIN_TAIL = 6000          # what `explain` sends at most: the last 6 kB

# Grammar rule 4: every verb answers -h first, signed per contract 8.
LINE_USAGE = """spark line -- the prompt line, for the shell widgets

  spark line --cwd D --shell S   read the prompt line on stdin; print the
                                 command or the answer, then the hint, then
                                 a check that it worked, when there is one
  spark line --paste             a pasted block on stdin: one line on what
                                 it does; nothing runs

  Commands keep their spaces. A command too long for one line is refused.
"""
EXPLAIN_USAGE = """spark explain -- what went wrong, and the fix

  cmd 2>&1 | explain [words]  explain the output piped in (its last 6 kB)
  --reveal [N|auto|off]       the reply pace at a terminal
"""
LAST_USAGE = """spark last -- the last exchange

  spark last                  the last question, the answer, the model and
                              its speed
"""
STATUS_USAGE = """spark status -- what answers, and how this machine is set

  spark status                the model, the prompt line, the server, the
                              soul, the memory, the last answer and what
                              the last check found
  spark brain --porcelain     for a program: url<TAB>model<TAB>forge|model,
                              exit 1 when nothing answers (--fresh asks again)
"""
OFF_USAGE = """spark off -- turn the prompt line off, in every shell

  spark off                   stop the ? line and the failure hint; Esc s
                              still works
"""
ON_USAGE = """spark on -- turn the prompt line back on

  spark on                    ? words and words? ask the model again
"""
HISTORY_USAGE = """spark history -- the threads kept on this machine

  spark history               the newest threads and the fixes remembered
  spark clear --history       remove every thread but the kept ones
"""
CLEAR_USAGE = """spark clear -- remove the history this machine keeps

  spark clear --history       remove every turn and thread but the kept
                              ones (/keep in spark chat), and what
                              spark check --history shows
"""
VER_USAGE = """spark ver -- the version

  spark ver                   the logo, the version, the license, the repo
  spark ver --credits         what spark uses and the notice
  spark ver --sbom            what spark depends on, as CycloneDX JSON
"""


def _help(args, usage):
    """True (and the usage printed) when args ask for help."""
    if args[:1] and args[0] in ("-h", "--help", "help"):
        say(usage.rstrip())
        return True
    return False


def _one_line(s, width=HINT_COLS):
    """One line, cut at a word when it must be cut -- and the ellipsis
    from the glyph table, so a console shows ... and not a blank box.
    Escape sequences and control characters are scrubbed first: the
    widgets print this into a live terminal."""
    s = " ".join(textmod.scrub(s or "").split())
    if len(s) <= width:
        return s
    e = glyph("cut")
    s = s[:width - len(e)]
    if " " in s[-20:]:
        s = s[:s.rfind(" ")]
    return s + e


# The model's own name as a word, lowercase as spark writes it: never a
# piece of a path, a flag, a file name or a longer name.
SPARK_WORD = re.compile(r"(?<![\w/.~$=-])(?<!Apache )Spark(?![\w/-]|\.\w)")


def _tidy(s, hint=True, head=""):
    """The model's words as the hint row paints them. `Spark` as a word
    becomes `spark`, outside backticks (a command is never touched). A
    hint, not an answer, is a whole sentence: its first letter a capital
    and a full stop at its end (kept, or added after anything but `?`,
    `!` and an ellipsis). The capital never touches a command or a
    quoted span: not a first word in backticks or quotes, not spark's
    own name, not a word holding anything but letters, not `head` (the
    command's program)."""
    parts = (s or "").split("`")
    parts[::2] = [SPARK_WORD.sub("spark", p) for p in parts[::2]]
    s = "`".join(parts)
    if hint:
        s = _capital(s.strip(), head)
        if s and not s.endswith((".", "?", "!", glyph("cut"))):
            s += "."
    return s


def _capital(s, head=""):
    """`s` with its first letter a capital when its first word is a plain
    lowercase word: never a word in backticks or quotes, never spark's own
    name, never one holding anything but letters, never `head`."""
    first = s.split(" ", 1)[0].rstrip(",;:")
    if first.isalpha() and first.isascii() and first.islower() and first not in ("spark", head):
        return s[0].upper() + s[1:]
    return s


def _shell_default():
    return os.path.basename(os.environ.get("SHELL") or "sh")


# ------------------------------------------------------------------- line
def _last_proposed(history):
    """The last command a thread's assistant turns proposed: the text
    between the first backticks of the newest cmd-shaped message."""
    for m in reversed(history or []):
        c = m.get("content", "")
        if m.get("role") == "assistant" and c.startswith("`") and "`" in c[1:]:
            return c[1:1 + c[1:].index("`")]
    return None


def _explains(history):
    """Is the thread an explain's: its newest question `[explain] ...`
    (cli.cmd_explain's line) -- what the fix after it goes on with."""
    asked = next((m.get("content", "") for m in reversed(history or []) if m.get("role") == "user"), "")
    return asked.startswith("[explain]")


def _bench_history(path):
    """SPARK_LINE_BENCH_HISTORY's file: a JSON list of {role, content},
    user and assistant turns only; anything else is no history."""
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"role": m["role"], "content": m["content"]} for m in (got if isinstance(got, list) else [])
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]


def _failed_cmd():
    """The failing command and its exit code the widget exports for a
    failure turn (SPARK_EXPLAIN_CMD / _RC), or ('', None). The same two
    variables `explain` reads: a failure turn rides them into the line."""
    cmd = os.environ.get("SPARK_EXPLAIN_CMD", "").strip()
    rc = os.environ.get("SPARK_EXPLAIN_RC", "").strip()
    return cmd, (int(rc) if rc.isdigit() else None)


def _install_line(binary):
    """The `cmd\tinstall-line` for a known missing tool, computed here with
    no model call, or ('', ''). Only tools spark itself installs; anything
    else the model names."""
    from . import packages
    pkg = packages.package_for(binary)
    if not pkg:
        return "", ""
    return packages.install_line([pkg]), "%s installs %s (%s)" % (
        "brew" if packages.IS_MAC else packages.manager(), binary, pkg)


PASTE_MAX = 8000        # what a paste inspection reads, or it says so and sends nothing
# a paste that looks like a secret is never sent: the list
# and the look live in spark.text (SECRET_SHAPES, secret_shape), beside
# the source's own (SOURCE_SHAPES, hold_secrets); the names stay here too
SECRET_SHAPES = textmod.SECRET_SHAPES
secret_shape = textmod.secret_shape


def _paste_verdict(shell):
    """`spark line --paste`: the pasted lines on stdin, no command back --
    one `answer` or `danger` line naming what the paste does (contract
    4's shape, without a command to land: the paste stays in the buffer
    and nothing runs). Over PASTE_MAX is one line saying so, NO model
    call; a paste that looks like a secret (SECRET_SHAPES) is one line
    naming the shape, NO model call, the turn recorded as numbers; a
    line the danger set knows forces `danger` whatever the model says."""
    data = textmod.stdin_text()
    if not data.strip():
        say("error")
        say("nothing pasted")
        return 1
    if len(data) > PASTE_MAX:
        say("answer")
        say("too big to check (%d characters) -- nothing sent" % len(data))
        return 0
    cfg = config.load()
    what = secret_shape(data)
    if what:
        say("answer")
        say("looks like a secret (%s) -- not sent" % what)
        session.record(cfg, mode="paste", kind="paste", chars=len(data), held=True)
        return 0
    # the reading of the whole paste (it skips a here-document's body),
    # then the patterns line by line, as do._dangerous reads a block
    local_danger = persona.is_dangerous(data) or any(persona.danger_shape(l) for l in data.splitlines())
    try:
        with textmod.Busy.hint_row(kind="read"):       # a text being read
            s = session.Session(cfg, "paste", shell, "", role="spark")
            reply, ms = s.ask_json(data, persona.PASTE_SCHEMA, max_tokens=120)
    except wire.BrainError as e:
        if local_danger:
            say("danger")
            say(_one_line("a pasted line can destroy -- read it before Enter", ANSWER_MAX))
            return 0
        say("error")
        say(_one_line(e.hint))
        return 1
    summary = _one_line(_tidy(str(reply.get("summary") or ""), hint=False), ANSWER_MAX) or "a paste"
    danger = bool(reply.get("danger")) or local_danger
    say("danger" if danger else "answer")
    say(summary)
    s.record(kind="paste", chars=len(data), ms=ms, danger=danger)
    return 0


# Executable text is never display text. The line protocol cannot carry
# controls, line separators or invisible direction changes. Refuse them
# whole, along with overlong commands; never fold, scrub or truncate one.
LINE_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")
LINE_COMMAND_MAX = 1000
LINE_REFUSED = "the model's command carried control characters -- refused"
LINE_UNSAFE = "the model's command is not one safe line -- refused"


def _command(value):
    """The accepted command unchanged, or empty when it cannot be carried."""
    return value if (isinstance(value, str) and value.strip()
                     and len(value) <= LINE_COMMAND_MAX and not LINE_CONTROL.search(value)) else ""


LINE_TOKENS = 200          # what a line reply may write: five short fields

# An empty answer is asked again at once (v1.87). A model may open a
# thought where the line's JSON was asked and spend the whole cap there;
# wire.chat_stream stops such a stream at its first reasoning delta, and
# _line_ask asks ONE more time. The same request failed the same way
# twice in a row, so the second ask differs from the first by these two
# and by nothing else -- each applied to the retry alone, in _line_ask:
# LINE_RETRY_BODY is top-level fields merged into the request body
# (wire.chat_stream's `extra`: it wins over the first ask's fields), and
# LINE_RETRY_NUDGE one line appended to the retry's last user message
# ('' appends none). The system message and every earlier message stay
# byte-identical: the slot's cached prefix is read again, not rebuilt.
LINE_RETRY_BODY = {}
LINE_RETRY_NUDGE = "Answer now, with the JSON object alone."
ASKING_AGAIN = "no answer came -- asking again"      # the hint row, while the second ask runs
# line 2 when the MODEL ended a reply after line 1 was written (a
# thought, the cap): the command in the line is whole, its hint is not
HINT_LOST = "the reply was cut before its hint -- read the command before Enter"


def _called(command):
    """A cmd reply's command whose first word is a listed MCP tool's exact
    name, as the spark mcp call line it means (mcp.as_call): the line's
    tool block lists tools by name, and a model writes `out_mute` alone,
    or `spark out_mute` where the word is no verb of spark's tree.
    Done where the command is read, before the judge and the danger
    checks, so persona.tool_danger reads the call (#166)."""
    if not _command(command):
        return command
    from . import grounding, mcp
    return mcp.as_call(command, grounding.spark_tree().verbs)


def _nudged(messages):
    """The retry's messages: `messages` with LINE_RETRY_NUDGE on a line of
    its own after the last user message. A new list; nothing before that
    message changes by a byte."""
    out = list(messages)
    if LINE_RETRY_NUDGE:
        for i in range(len(out) - 1, -1, -1):
            if out[i].get("role") == "user":
                out[i] = dict(out[i], content=out[i].get("content", "") + "\n" + LINE_RETRY_NUDGE)
                break
    return out


def _line_ask(s, text, on_delta=None, context="", again=None, now=""):
    """One prompt-line request: streamed, the line's schema, the line's own
    slot (wire.LINE_SLOT), every chunk to on_delta as it comes. Returns
    (reply, ms). A reply that is not one JSON object is BrainError `bad`,
    worded as chat_json words it: wire.CUT_OUT (marked `capped`) when the
    cap ended it. `context` is a Reference block (the knowledge's
    evidence) and `now` the machine folder's [now] block (#167): they
    ride the user message, never the prefix.

    A reply that was a thought and no answer (BrainError `thought`) is
    asked again ONCE when nothing of it reached on_delta (`clean`): the
    same messages with LINE_RETRY_NUDGE, the same body with
    LINE_RETRY_BODY, the same on_delta. `again()` is called first, for
    the pulse. A second thought is the error. s.empties counts every
    such reply of the turn; every request's bytes go to s.note_sent."""
    t0 = time.time()
    feed = on_delta or (lambda d: None)

    def ask(retry=False):
        messages = s._messages(text, context, now)
        return wire.chat_stream(
            s.cfg, s.url, _nudged(messages) if retry else messages, feed, max_tokens=LINE_TOKENS,
            temperature=0.2, forge=s.forge, model=s.role, schema=persona.LINE_SCHEMA, slot=wire.LINE_SLOT,
            extra=dict(LINE_RETRY_BODY) if retry else None, sent=s.note_sent)

    def counted(fn):
        try:
            return s._retry_fresh(fn)
        except wire.BrainError as e:
            if e.thought:
                s.empties += 1
            raise

    try:
        raw, s.timings = counted(ask)
    except wire.BrainError as e:
        if not (e.thought and e.clean):
            raise
        if again is not None:
            again()
        raw, s.timings = counted(lambda: ask(True))
    try:
        reply = wire.proposal(json.loads(raw), "answer")
        if reply.get("kind") == "cmd" and isinstance(reply.get("command"), str):
            reply["command"] = _called(reply["command"])
    except (ValueError, RecursionError):
        if s.timings.get("finish") == "length":
            # the cap ended the JSON before it closed: said as chat_json
            # says it, never the raw JSON in the hint row
            e = wire.BrainError("bad", wire.CUT_OUT % LINE_TOKENS)
            e.capped = True
            raise e
        raise wire.BrainError("bad", "the model did not return JSON: %s" % raw[:80].replace("\n", " "))
    return reply, int((time.time() - t0) * 1000)


def _reason(e):
    """A failure as line 2 says it: the hint, without the tail a streamed
    verb adds for an answer printed above it -- the line has none."""
    return _one_line(e.hint.split(" -- the answer above is incomplete")[0])


class _Fields:
    """The line's JSON object as it streams. feed(delta) returns the
    (key, value) pairs whose values closed in it, in order; `fields`
    holds every pair so far. One flat object of strings (escapes and all),
    booleans, numbers and null: the line's schema. Anything else stops it
    (`bad`), and the whole reply, parsed at the end, decides. A key seen
    twice keeps its first value: the one already printed."""

    def __init__(self):
        self.fields = {}
        self.state = "start"        # start key? key colon value string atom next done bad
        self.buf = ""
        self.key = None
        self.esc = False

    def _close(self, value, out):
        if self.key not in self.fields:
            if self.key == "command" and self.fields.get("kind") == "cmd":
                value = _called(value)
            self.fields[self.key] = value
            out.append((self.key, value))
        self.state, self.buf = "next", ""

    def _atom(self, out):
        try:
            self._close(json.loads(self.buf), out)
        except ValueError:
            self.state = "bad"

    def feed(self, delta):
        out = []
        for ch in delta:
            st = self.state
            if st in ("done", "bad"):
                break
            if st in ("key", "string"):
                if self.esc or ch == "\\":
                    self.esc = not self.esc
                    self.buf += ch
                elif ch != '"':
                    self.buf += ch
                else:
                    try:
                        text = json.loads('"' + self.buf + '"')
                    except ValueError:
                        self.state = "bad"
                        break
                    if st == "key":
                        self.key, self.state, self.buf = text, "colon", ""
                    else:
                        self._close(text, out)
                continue
            if st == "atom":
                if ch in " \t\r\n,}":
                    self._atom(out)
                    if self.state == "bad" or ch in " \t\r\n":
                        continue
                    st = "next"
                else:
                    self.buf += ch
                    continue
            if ch in " \t\r\n":
                continue
            if st == "start":
                self.state = "key?" if ch == "{" else "bad"
            elif st == "key?":
                self.state = "key" if ch == '"' else ("done" if ch == "}" and not self.fields else "bad")
            elif st == "colon":
                self.state = "value" if ch == ":" else "bad"
            elif st == "value":
                if ch == '"':
                    self.state = "string"
                elif ch in "tfn-0123456789":
                    self.state, self.buf = "atom", ch
                else:
                    self.state = "bad"
            elif st == "next":
                self.state = "key?" if ch == "," else ("done" if ch == "}" else "bad")
        return out


class _Pulse(textmod.Busy):
    """The line's pulse: text.Busy in the hint row until line 1 is out,
    then the reply's own mark (`*`, or `!` whole in warn) until line 2 --
    and stop() then leaves the row as it is, for the widget paints it
    next: the mark never blinks out while the command sits in the line.
    Where the look draws the face it stays beside the dots: thinking
    after line 1 (`* (o.O) ..`), puzzled while a re-ask runs, alarmed on
    a warn-marked row (`! (O.O) ..`)."""

    warn = False
    keep = False
    stop_on_command = False
    words = ""          # what the row says while a re-ask runs (tell)
    _was = None         # (warn, words, keep) of the frame before: a mood's score starts at its change
    _from = 0

    def _faced(self):
        return self.scan and self.face is not None

    def tell(self, words):
        """A whole sentence in the row, the dots after it, until line 1:
        cut to the terminal, so the saved cursor never wraps away."""
        try:
            cols = os.get_terminal_size(self.stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            cols = HINT_COLS
        room = cols - 6 - (len(self._face(0, "puzzled")) + 1 if self._faced() else 0)
        self.words = _one_line(words, max(20, min(HINT_COLS, room))) if words else ""

    def _body(self, i):
        # the mark and the words keep the dots in either motion: the row
        # is the reply's own now, and a scanner there would read as a wait
        if not self.warn and not self.words and not (self.keep and self._faced()):
            return super()._body(i)
        dots = self._dots(i)
        face = ""
        if self._faced():
            now = (self.warn, bool(self.words), self.keep)
            if now != self._was:
                self._was, self._from = now, i
            mood = "alarmed" if self.warn else "puzzled" if self.words else "thinking"
            face = self._face(i - self._from, mood)
        if self.warn:
            return paint(self.mark + " " + (face + " " if face else "") + dots, "warn", self.stream)
        head = paint(self.mark, "accent", self.stream) + " "
        if face:
            head += paint(face, "accent", self.stream) + " "
        return head + self.words + paint(dots, "muted", self.stream)

    def _clear(self):
        return "" if self.keep else super()._clear()


# ------------------------------------------------------ the line's knowledge
# The judge arms (v1.53): the verdict runs before line 1 is written; a
# command it finds wrong is asked again ONCE with the tool's own manual
# lines, and line 1 is never repainted. SPARK_KNOWLEDGE=off is the v1.52
# line exactly (arm off). The measuring seam SPARK_LINE_KNOW (under
# SPARK_LINE_BENCH=1 alone) picks an arm for the audition's A/B: judge =
# the verdict and the one re-ask; full = judge plus evidence up front.
# The shipped arm is one constant: full ships only when the A/B shows it
# earns its prefill (>= 5 points for <= 0.3 s median on the 4B). It did
# (G4, the box, qwen3-4b): full 82 % tools and 66 % spark core against
# judge's 80 % and 38 %, command ready 2.2 s either way.
LINE_KNOW_DEFAULT = "full"
LINE_KNOW_ARMS = ("off", "judge", "full")
ASK_AGAIN = "Answer again with a command that works on this machine."
# An answer in words that names one of spark's own commands (`You can
# check with spark check.`) is asked again, once, for the command itself:
# the brief's own rule for a question about spark (persona.MODE_LINE),
# held by the code. A small model explains the command where it should
# give it. `the spark model`, `a spark user`: a noun phrase names none.
OWN_AGAIN = "That answer names one of spark's own commands. Reply kind=cmd with the command itself in `command`."
OWN_TOLD = "that is one of spark's commands -- asking for it"
# The same for an answer that tells the user which program to run (`please
# use wget or curl`, `use the 'crontab' command`, `use a tool like scp`):
# the word after use, run, try, type, execute or via, past an article and
# `tool like`, when it is a program on this machine. The second reply lands when
# the judge clears it and it is a command of the system, not spark's:
# the answer may have named the wrong program (`use xbps-install` where
# xbps-remove does the job).
TOLD_AGAIN = "That answer tells the user which command to run. Reply kind=cmd with the command itself in `command`."
TOLD_TOLD = "that names a command -- asking for it"
TOLD_CUE = re.compile(r"\b(?:use|using|run|running|try|type|execute|via)\s+(?:(?:the|a|an)\s+)?"
                      r"(?:(?:tool|command|program|utility)\s+(?:like|called|named)\s+)?"
                      r"[`'\"]?([A-Za-z0-9][\w.+-]*)", re.I)
OWN_NAMED = re.compile(r"(?<![\w/.-])(?:(the|a|an|this|that|your|its|my)\s+)?spark\s+([a-z][a-z-]*)")


def _own_named(text):
    """The spark verbs an answer's words name as commands: the tree's own
    verbs, never one a noun phrase holds (`the spark model answers`)."""
    if not isinstance(text, str) or "spark" not in text:
        return []
    from . import grounding
    verbs = grounding.spark_tree().verbs
    return [m.group(2) for m in OWN_NAMED.finditer(text) if not m.group(1) and m.group(2) in verbs]


def _tool_named(text):
    """The programs an answer's words tell the user to run (TOLD_CUE):
    each one a program on this machine, by the judge's own question."""
    if not isinstance(text, str):
        return []
    from . import judge
    found = []
    for m in TOLD_CUE.finditer(text):
        word = m.group(1).rstrip(".")
        if len(word) > 1 and word != "spark" and word not in found and judge.present(word):
            found.append(word)
    return found


def _names_command(text):
    """Does an answer's text name a command to run: spark's own, or a
    program of this machine."""
    return bool(_own_named(text) or _tool_named(text))
REPEATED = "that exact command was already tried and failed; propose a different one."
# the fix after an explain (the widgets' second Esc s): the turn goes on
# with that explain's thread, so the model reads why the command failed
FIX_ASK = ("The command `%s` failed with exit %d%s. Reply with the one command that fixes it: the "
           "command corrected, or the step that removes the cause. When no command fixes it -- a "
           "change inside a file -- answer in words what to change.")
FIX_READ = ", and your explanation of why is above"
# a ?? names the command it goes on with, next to its words: the history
# holds it, but a Reference block stood closer, and the model rewrote
# `du -sh *` as `du -sh` from du's manual (#110)
MORE_ASK = "This changes your last command, `%s`: keep what these words do not ask to change."
NO_FIX = "no other command fixes this -- the reason above says what to change"
NOT_HERE = "Nothing installed here does its job: answer with the package manager's command that installs it."
BY_NAME = "The user asked for %s by name: answer with the package manager's command that installs it."
NOTE_WORD = 24             # a flag or a head in a note: never the whole hint
NOTE_ROOM = 24             # a hint cut shorter than this beside a note is dropped


class _Stop(Exception):
    """The judge found the first command wrong before line 1: raised from
    the stream's own delta callback, so the response closes there (the
    server drops the task) and line 1 is never painted with it."""


class _Moved(BaseException):
    """SIGTERM in `spark line`: the widgets stop a turn still on its way
    once the person moves on -- the next Enter, a key, the next prompt.
    A BaseException, so no `except Exception` on the wire swallows it."""


_TURN = []          # the line turn in flight (_Landing), for a stop mid-turn


def _moved(signum, _frame):
    """SIGTERM and SIGINT while `spark line` runs (_kept). A Ctrl-C's
    SIGINT and the reap's SIGTERM come a moment apart: the first stops the
    turn, and any after it waits for the keeping to finish."""
    turn = _TURN[0] if _TURN else None
    if turn is None:
        raise SystemExit(128 + signum)      # no turn in flight: end as the signal would, quietly
    if turn.done or turn.stopping:
        return                              # being kept, or stopping already: that finishes first
    turn.stopping = True
    raise KeyboardInterrupt() if signum == signal.SIGINT else _Moved()


class _Landing:
    """The line turn on its thread, kept once: at the end, or when the turn
    stops after line 1 -- the widgets' SIGTERM, a Ctrl-C at the prompt
    (the shell's whole group gets the SIGINT), or line 2's write a broken
    pipe once their reader is gone. The person was handed the command, so
    it is what `??` goes on with, and `spark last` shows it."""

    def __init__(self, cfg, thread, remote, text, cwd, head=None):
        self.cfg, self.thread, self.remote, self.text, self.cwd = cfg, thread, remote, text, cwd
        self.head = head            # the FORGE's newest thread when a client's `??` asked
        self.early = self.session = None
        self.done = self.recorded = self.stopping = False

    def keep(self, kind, shown):
        if self.done:
            return
        self.done = True
        if self.remote:
            forge.peer_append(self.cfg, self.thread, "user", self.text, mode="line")
            forge.peer_append(self.cfg, self.thread, "assistant", shown, kind=kind)
        else:
            forge.append(self.cfg, self.thread, "user", self.text, mode="line", cwd=self.cwd)
            forge.append(self.cfg, self.thread, "assistant", shown, kind=kind)
        # a client: where this turn landed, and the FORGE's newest then,
        # for its next `??` (forge.line_mine)
        forge.line_saw(self.cfg, "peer" if self.remote else "local", self.thread, self.head)

    def stopped(self):
        """After a stop: what line 1 and line 2 handed over, kept."""
        e = self.early
        if self.done or e is None or e.head is None:
            return
        if e.head == "answer":
            shown = e.hint or ""
        else:
            shown = "`%s` -- %s" % (e.command, e.hint) if e.hint else "`%s`" % e.command
        if not shown:
            return
        if self.session is not None and not self.recorded:
            self.session.record(kind=e.head, line=self.text, command=e.command, hint=e.hint or "",
                                ms=e.ms(), cmd_ms=e.cmd_ms, thread=self.thread)
        self.keep(e.head, shown)


def _kept(args):
    """_cmd_line, a stop after line 1 keeping its turn (_Landing). The
    handlers are put back before the turn is let go, inside the try: a
    signal at any point is either the turn's stop or the old handler's."""
    old = signal.signal(signal.SIGTERM, _moved), signal.signal(signal.SIGINT, _moved)

    def done():
        signal.signal(signal.SIGTERM, old[0])
        signal.signal(signal.SIGINT, old[1])
        del _TURN[:]
    try:
        rc = _cmd_line(args)
        done()
        return rc
    except (_Moved, KeyboardInterrupt, BrokenPipeError) as e:
        if _TURN:
            _TURN[0].stopping = True
            _TURN[0].stopped()
        done()
        if not isinstance(e, _Moved):
            raise
        return 128 + signal.SIGTERM


def _line_arm(cfg, bench):
    """off | judge | full: SPARK_KNOWLEDGE (on = LINE_KNOW_DEFAULT), or the
    measuring seam SPARK_LINE_KNOW under SPARK_LINE_BENCH=1 alone."""
    if bench and os.environ.get("SPARK_LINE_KNOW") in LINE_KNOW_ARMS:
        return os.environ["SPARK_LINE_KNOW"]
    return LINE_KNOW_DEFAULT if cfg.knowledge else "off"


def _head(command):
    """A command's program: the first word past sudo, env, nohup and any
    assignment -- the head a `??` asks the index about."""
    words = (command or "").split()
    while words and (words[0] in ("sudo", "env", "nohup") or "=" in words[0]):
        words = words[1:]
    return words[0] if words else ""


def _heads(command):
    """Every program of a command line: the head of each stage between
    unquoted operators, past wrappers, in order, once each -- what a ??
    goes on with. An unreadable line supplies no program names."""
    from . import judge
    try:
        stages = judge._stages(command or "")
    except ValueError:
        return []
    out = []
    for stage in stages:
        programs = judge._unwrap(stage)
        # The last entry is the command, or a wrapper running alone
        # (for example, timeout --help). Its own name still belongs.
        if programs and programs[-1][0] not in out:
            out.append(programs[-1][0])
    return out


class _Know:
    """One turn's knowledge: the arm, a verdict per command (kept, so the
    stream and the end never judge twice), the evidence, and the numbers
    the turn records -- know_ms (the index read and every verdict),
    evidence_chars, reasked, findings. Numbers alone: no word of it."""

    def __init__(self, arm):
        self.arm = arm
        self.ms = 0.0
        self.chars = 0
        self.reasked = 0
        self.findings = 0
        self.says = ""              # an answer's note: the manual the evidence named
        self._seen = {}

    def _timed(self, fn, *args, **kw):
        t0 = time.time()
        try:
            return fn(*args, **kw)
        finally:
            self.ms += (time.time() - t0) * 1000

    def verdict(self, command):
        """The findings on `command`: () when the judge finds nothing."""
        if command not in self._seen:
            from . import judge
            self._seen[command] = tuple(self._timed(judge.verdict, command).findings)
        return self._seen[command]

    def evidence(self, question, heads=(), confident=False):
        from . import grounding
        ev = self._timed(grounding.evidence, question, tuple(h for h in heads if h), confident=confident)
        self.chars += ev.chars
        return ev

    def _evidence_follow(self, question, heads):
        from . import grounding
        ev = grounding.evidence(question, tuple(heads), confident=True, follow=True)
        self.chars += ev.chars
        return ev

    def upfront(self, question, previous):
        """Arm full: the Reference block the first request carries (the
        question, and on ?? every program of the command last proposed)
        when grounding is confident of it; '' in the others. On a ?? the
        question's words name no program of their own (#110)."""
        if self.arm != "full":
            return ""
        if not previous:
            ev = self.evidence(question, (), confident=True)
        else:
            # a ?? already holds its command: the manual of a program it
            # has made the model drop its `*` (du's "-s display only a
            # total"), so only a program the words bring in as a tool rides
            from . import grounding
            tools = self._timed(grounding.new_tools, question, _heads(previous))
            if not tools:
                return ""
            ev = self._timed(self._evidence_follow, question, tools)
        if ev.names:
            from . import grounding
            try:
                e = grounding.default_store().entry(ev.names[0])
            except (OSError, ValueError, TypeError, AttributeError):
                e = None
            if e is not None and getattr(e, "source", "") == "man":
                self.says = ", says the %s manual" % _one_line(ev.names[0], NOTE_WORD)
        return ev.text

    def flagged(self, command, model_danger, rode):
        """The `!`: persona.is_dangerous always wins. In the judge arms
        the model's own flag is lowered when spark's read-only argv proof
        (judge.read_only, the proof lists unchanged) holds for every
        stage, and a command whose effect the line cannot show
        (persona.opaque) is marked whenever evidence rode the request
        that produced it. On a line that is spark's own, whole
        (judge.own), spark's list is the whole answer (v1.87): past
        is_dangerous it is never marked, whatever the model says -- the
        audition's model marked `spark update` 5 times in 12. Arm off:
        v1.52's rule."""
        if persona.is_dangerous(command) or persona.tool_danger(command):
            return True
        if self.arm == "off":
            return bool(model_danger)
        if rode and persona.opaque(command):
            return True
        from . import judge
        if judge.own(command):
            return False
        return bool(model_danger) and not judge.read_only(command)

    def numbers(self):
        out = {"arm": self.arm, "reasked": self.reasked}
        if self.arm != "off":
            out.update(know_ms=int(round(self.ms)), evidence_chars=self.chars, findings=self.findings)
        return out


def _nw(s):
    return _one_line(s, NOTE_WORD)


def _own(f):
    """Is the finding about spark itself: its words are its help's, not
    a manual's."""
    return f.head == "spark" or f.head.startswith("spark ")


def _open(f):
    """What a quote finding found open, as a person names it."""
    return {"substitution": "a $(", "backtick": "a backtick"}.get(f.word, "a quote")


def _said(f):
    """A finding as the re-ask tells the model: one whole sentence."""
    if f.kind == "missing":
        return "%s is not installed on this machine." % f.head
    if f.kind == "flag":
        if _own(f):
            return "%s is not in %s's help." % (f.word, f.head)
        return "%s is not in %s's manual here." % (f.word, f.head)
    if f.kind == "command":
        return "%s is not a command in %s's manual here." % (f.word, f.head)
    if f.kind == "verb":
        if f.head == "spark":
            return "spark has no %s %s." % (f.word, "option" if f.word.startswith("-") else "command")
        return "%s is not a word %s takes." % (f.word, f.head)
    if f.kind == "quote":
        return "%s in the command is never closed." % _open(f).capitalize()
    if f.kind == "slot":
        return "%s stands for a value only the user knows; keep it as it is." % f.word
    if f.kind == "value":
        return ("%s copies the tool list's placeholder; write the value itself: the user's, or one its Values name."
                % f.word)
    return ("%s is a placeholder; write the real name, leave it out, or write ONE word in capitals such as NAME."
            % f.word)


def _gap(f):
    """A finding as the hint row says it: lowercase, no end mark."""
    if f.kind == "missing":
        return "%s is not on this machine" % _nw(f.head)
    if f.kind == "flag":
        return "the %s %s has no %s" % (_nw(f.head), "help" if _own(f) else "manual", _nw(f.word))
    if f.kind == "command":
        return "%s has no command %s" % (_nw(f.head), _nw(f.word))
    if f.kind == "verb":
        if f.head == "spark":
            return "spark has no %s %s" % (_nw(f.word), "option" if f.word.startswith("-") else "command")
        return "%s takes no %s" % (_nw(f.head), _nw(f.word))
    if f.kind == "quote":
        return "%s is not closed" % _open(f)
    return "the command still holds %s" % _nw(f.word)


def _left(f):
    """The note on a command that lands with a finding -- still there
    after the re-ask, or a slot, which is never asked again: it is
    never blocked, and the hint says what to check."""
    if f.kind == "placeholder":
        name = " ".join(f.word.strip("<>[]").replace("_", " ").replace("-", " ").split())
        return "type the %s before Enter" % ("file name" if name in ("file", "filename") else _nw(name))
    if f.kind in ("slot", "value"):
        return "type the %s before Enter" % _nw(f.word.split("=", 1)[0])
    if f.kind == "quote":
        return _gap(f) + " -- close it before Enter"
    if f.kind == "command":
        return "the %s manual has no command %s -- check it before Enter" % (_nw(f.head), _nw(f.word))
    return _gap(f) + " -- check it before Enter"


def _asked(found):
    """The findings a re-ask is for: a slot is the user's own value, so
    asking the model again could only invent one."""
    return [f for f in found if f.kind != "slot"]


def _noted(lead, hint, note, width=HINT_COLS):
    """lead + hint + note as one line within `width`. The cut eats the
    model's words, never the lead (a danger's facts) or the note. A note
    starting with a comma follows the words; any other is a clause of
    its own after `; `. The model's end mark goes before a note, and a
    hint with less than NOTE_ROOM columns left is dropped whole rather
    than cut to a fragment (one that fits whole stays)."""
    if not note:
        return _one_line(lead + hint, width)
    hint = (hint or "").rstrip().rstrip(".").rstrip()
    tail = note if note.startswith(",") else "; " + note
    room = width - len(lead) - len(tail)
    if not hint or room < min(len(hint), NOTE_ROOM):
        return _one_line(lead + note.lstrip(", "), width)
    return _one_line(lead + _one_line(hint, room) + tail, width)


def _sentence(build, width=HINT_COLS):
    """A hint line as a whole sentence within `width`: build(width), and a
    full stop at its end when it has none (a note's words, which _noted
    places after the model's own end mark was taken) -- built again one
    column narrower when the stop would not fit."""
    line = build(width)
    if not line or line.endswith((".", "?", "!", glyph("cut"))):
        return line
    if len(line) >= width:
        line = build(width - 1)
        if not line or line.endswith((".", "?", "!", glyph("cut"))):
            return line
    return line + "."


class _Early:
    """Contract 4's lines, written the moment the stream makes each one
    certain. Line 1 goes out only when nothing after it can change it: the
    kind known; for a cmd, the command closed and representable whole, free of
    LINE_CONTROL, earning no guard (a `??` that repeats the failed command;
    in the judge arms a verdict with a finding, which stops the stream --
    in arm off a head word nothing here answers to) and its danger known
    (_Know.flagged). Anything short of that waits for the whole reply and
    the path it always took. Line 2 follows when its field closes, a
    danger's blast facts first, a note last; line 3 is left to the end,
    after persona.proof_ok. A re-ask's stream (retry) lands only a
    command early, and never stops."""

    def __init__(self, cwd, more, history, busy, know=None, rode=False, retry=False, note="", t0=None,
                 tried=None):
        self.cwd, self.more, self.history, self.busy = cwd, more, history, busy
        # the command this turn must not serve again: the one last proposed
        # on a `??`, the one that failed on the fix after an explain
        self.tried = tried if tried is not None else (_last_proposed(history) if more else None)
        self.know = know or _Know("off")
        self.rode = rode            # evidence rode the request this reply answers
        self.retry = retry
        self.note = note            # line 2's last words on a command (_noted)
        self.says = ""              # line 2's last words on an answer
        self.parse = _Fields()
        self.t0 = time.time() if t0 is None else t0
        self.head = None            # cmd | danger | answer, once line 1 is out
        self.command = ""
        self.hint = None            # line 2, once out
        self.cmd_ms = None
        self.off = False            # something the end must weigh: no early line
        self.only = None            # a second ask's test of its command: what may land (_as_command)

    def ms(self):
        return int((time.time() - self.t0) * 1000)

    def feed(self, delta):
        self.parse.feed(delta)
        fields = self.parse.fields
        if (self.parse.state == "bad" or any(not isinstance(fields.get(k, ""), str)
                                              for k in ("hint", "proof", "command"))
                or (fields.get("kind") == "answer" and (fields.get("command") or fields.get("proof")))):
            self.off = True
        if not self.off:
            self._advance()

    def line1(self, head, command=""):
        """Line 1, from whichever path gets there: the time is cmd_ms."""
        self.head, self.command = head, command
        self.cmd_ms = int((time.time() - self.t0) * 1000)
        say(head + "\t" + command if command else head)

    def line2(self, text):
        self.busy.stop()
        self.hint = text
        say(text)

    def _try_first(self, f):
        """Line 1 when the fields so far make it certain: True once out."""
        if f.get("kind") not in ("cmd", "answer") or not isinstance(f.get("danger", False), bool):
            return False
        raw = f.get("command")
        if f["kind"] == "cmd":
            if raw is None:
                return False
            if not isinstance(raw, str) or not _command(raw):
                self.off = True
                return False
        command = _command(raw) if f["kind"] == "cmd" else ""
        if not command:
            if self.retry:
                self.off = True             # a re-ask lands a command early, or waits for the end
                return False
            if self.know.arm != "off":
                # an answer waits for its own words: one that names a
                # spark command is asked again for the command (the end
                # does it, _as_command), so line 1 must not be out
                if "hint" not in f:
                    return False
                if _names_command(f.get("hint")):
                    self.off = True
                    return False
            return self._first("answer")
        if self.tried and command == self.tried:
            self.off = True
            return False
        if self.only is not None and not self.only(command):
            self.off = True             # not the command that was asked for: the end keeps the answer
            return False
        if self.know.arm == "off":
            if persona.missing_word(command):
                self.off = True
                return False
        elif _asked(self.know.verdict(command)):
            # the judge found it wrong: line 1 never shows it. The first
            # stream stops here; a re-ask's runs on, for the end weighs
            # it whole against the first
            self.off = True
            if not self.retry:
                raise _Stop()
            return False
        elif self.know.verdict(command):
            # a slot left as written (NAME, URL): it lands at once, and
            # the hint asks the person for the value
            found = self.know.verdict(command)
            self.know.findings, self.note = len(found), _left(found[0])
        if not persona.is_dangerous(command) and "danger" not in f:
            return False
        danger = self.know.flagged(command, f.get("danger"), self.rode)
        return self._first("danger" if danger else "cmd", command)

    def _advance(self):
        f = self.parse.fields
        if (self.head is None and not self._try_first(f)) or self.hint is not None:
            return
        text = self.second(f)
        if text is not None:
            self.line2(text)

    def second(self, f, final=False):
        """Line 2 from the fields, or None while they cannot tell it yet
        (never None when `final`: the reply is whole)."""
        def s(k):
            v = f.get(k)
            return v if isinstance(v, str) else ""
        hint = f.get("hint")
        if self.head == "answer":
            # an answer is the content, not a label: its budget is
            # characters, and the widget trims to the terminal's own width
            if not final and (hint is None or (not hint and "command" not in f)):
                return None
            return _noted("", _tidy(s("hint"), hint=False) or s("command"), self.says, ANSWER_MAX)
        if hint is None and not final:
            return None
        return self.label(_one_line(s("hint")))

    def label(self, hint):
        """A command's line 2: a danger's persona.blast facts first, the
        model's words (_tidy), then the note -- so contract 4's 80-char
        cut eats the model's words before the numbers or the note."""
        facts = persona.blast(self.command, self.cwd) if self.head == "danger" else ""
        lead = "<- " + facts + " -- " if facts else ""
        head = _head(self.command)
        return _capital(_sentence(lambda w: _noted(lead, _tidy(hint, head=head), self.note, w)), head)

    def _first(self, head, command=""):
        if command and os.environ.get("SPARK_HINT_ROW"):
            # Preview only. The widget installs line 1 into the live shell,
            # so it must wait until even the last field has been checked.
            self.busy.tell(command)
            self.off = True
            return False
        # the pulse turns to the reply's own mark before the line leaves,
        # so the row never shows the old one beside the landed command
        self.busy.words = ""
        self.busy.mark = "!" if head == "danger" else "*"
        self.busy.warn = head == "danger"
        self.busy.keep = True
        if self.busy.stop_on_command:
            # ZLE can move the cursor as soon as this command lands.
            # A background frame can no longer know where its row is.
            self.busy.stop()
        self.line1(head, command)
        return True


def _guards(s, reply, command, hint, text, cwd, tried, ms, now=""):
    """The two re-asks a cmd reply may earn, then the danger verdict:
    (reply, command, hint, kind, ms) with kind `cmd` or `danger`. `now`
    rides the first message again, as it was sent."""
    # the head-word guard: a command whose head word nothing here
    # answers to is re-asked once; failing that, the hint says so.
    # Never blocks, never errors -- the user still sees a reply.
    missing = persona.missing_word(command)
    if missing:
        try:
            s.history.extend([{"role": "user", "content": persona.user_message(text, cwd, now=now)},
                              {"role": "assistant", "content": "`%s` -- %s" % (command, hint)}])
            retry, ms2 = _line_ask(s, "%s is not installed on this machine; use only commands that exist here." % missing)
            ms += ms2
            c2 = _command(retry.get("command"))
            if retry.get("kind") == "cmd" and c2 and not persona.missing_word(c2):
                reply, command, missing = retry, c2, ""
                hint = _one_line(retry.get("hint", ""))
        except wire.BrainError:
            pass
        if missing:
            hint = _one_line("%s: not on this machine -- %s" % (missing, hint))
    if tried and command == tried:
        # the repair guard: a ?? turn must not re-serve the very command
        # the user just said failed, nor the fix the command that just
        # failed. One re-ask; then honesty.
        try:
            s.history.extend([{"role": "user", "content": persona.user_message(text, cwd, now=now)},
                              {"role": "assistant", "content": "`%s` -- %s" % (command, hint)}])
            retry, ms2 = _line_ask(s, "that exact command was already tried and failed; propose a different one.")
            ms += ms2
            c3 = _command(retry.get("command"))
            if retry.get("kind") == "cmd" and c3 and c3 != command:
                reply, command = retry, c3
                hint = _one_line(retry.get("hint", ""))
            else:
                hint = _one_line("already tried above -- %s" % hint)
        except wire.BrainError:
            hint = _one_line("already tried above -- %s" % hint)
    flagged = bool(reply.get("danger")) or persona.is_dangerous(command) or persona.tool_danger(command)
    return reply, command, hint, "danger" if flagged else "cmd", ms


def _line_stream(s, text, early, context="", now=""):
    """One streamed ask through `early`: (reply, ms, error). A _Stop ends
    the stream at the command the judge found wrong -- the reply is the
    fields so far. A BrainError comes back third, never raised. When the
    reply was a thought and no answer, the hint row says ASKING_AGAIN
    while _line_ask asks once more (the pulse alone: stdout stays
    contract 4's lines)."""
    told = []

    def again():
        told.append(1)
        early.busy.tell(ASKING_AGAIN)
    try:
        reply, ms = _line_ask(s, text, early.feed, context, again, now)
        return dict(reply, **early.parse.fields), ms, None     # a key's first value is the one printed
    except _Stop:
        return dict(early.parse.fields), early.ms(), None
    except wire.BrainError as e:
        return None, early.ms(), e
    finally:
        if told and early.head is None:
            early.busy.tell("")         # no line 1 yet: the row goes back to the dots


def _judged(s, reply, command, hint, text, asked, ms, know, early):
    """The judge arms' guard, one re-ask per turn at most. The verdict on
    the command and a `??` that repeats the failed one fold into ONE
    re-ask: a whole sentence per finding, the found heads' evidence as
    its Reference, the pulse saying why. The re-ask streams through a
    fresh _Early sharing the pulse, which paints the moment its command
    passes, the hint then saying what it was checked against. Else the
    reply with fewer findings lands (the re-ask on a tie: the first was
    stopped before its hint), never blocked, its hint naming what is
    left. Returns (reply, command, hint, kind, ms, early, error):
    `early` is the one that painted, or that paints at the end."""
    found = know.verdict(command)
    know.findings = len(found)
    repeat = bool(early.tried) and command == early.tried
    rode = early.rode
    if found and not _asked(found) and not repeat:
        early.note = _left(found[0])            # a slot alone: no re-ask, the hint asks for the value
    elif found or repeat:
        found = _asked(found) + [f for f in found if f.kind == "slot"]     # what is asked again leads
        said = [_said(f) for f in _asked(found)] + ([REPEATED] if repeat else [])
        # a head that is not here: the installed programs that do its job
        # are named, and their entries ride as the evidence
        gone = [f.head for f in found if f.kind == "missing"]
        from . import judge
        # one the user asked for by name is not swapped for another: the
        # command that works on this machine is the one that installs it
        named = [h for h in gone if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(h), text)]
        others = [h for h in gone if h not in named]
        alike = know._timed(judge.installed_alike, text, others) if others else []
        if alike:
            said.append("Installed here: %s." % ", ".join("%s (%s)" % (n, w) if w else n for n, w in alike))
        if named:
            said.append(BY_NAME % ", ".join(named))
        elif gone and not alike:
            # nothing here does its job: the same answer
            said.append(NOT_HERE)
        ev = know.evidence(text, [f.head for f in found if f.kind != "missing"] + [n for n, _w in alike])
        if _asked(found):
            early.busy.tell(_gap(found[0]) + " -- asking again")
        s.history.extend([{"role": "user", "content": asked},
                          {"role": "assistant", "content": "`%s`" % command}])
        again = _Early(early.cwd, early.more, early.history, early.busy, know, rode=bool(ev.text),
                       retry=True, t0=early.t0, tried=early.tried)
        retry, ms2, err = _line_stream(s, " ".join(said) + " " + ASK_AGAIN, again, ev.text)
        know.reasked, ms = 1, ms + ms2
        if again.head is not None:
            return retry or dict(again.parse.fields), again.command, again.hint or "", again.head, ms, again, err
        early.busy.tell("")
        raw = (retry or {}).get("command")
        c2 = _command(raw)
        if retry and retry.get("kind") == "cmd" and c2:
            left = know.verdict(c2)
            rep2 = bool(early.tried) and c2 == early.tried
            if len(left) + rep2 <= len(found) + repeat:
                reply, command, rode, repeat = retry, c2, bool(ev.text), rep2
                hint = _one_line(retry.get("hint", ""))
                found = left
        if found:
            early.note = _left(found[0])
        if repeat:
            hint = _one_line("already tried above -- %s" % hint)
    kind = "danger" if know.flagged(command, reply.get("danger"), rode) else "cmd"
    return reply, command, hint, kind, ms, early, None


def _as_command(s, reply, hint, asked, ms, know, early):
    """An answer that names a command -- one of spark's own (OWN_AGAIN),
    or a program of this machine it tells the user to run (TOLD_AGAIN)
    -- asked again once for the command itself. The second reply lands
    only when the judge finds nothing to ask about and it is a spark
    command, or for a named program a command of the system; else the
    answer stands as it came, and a failure of the second ask is not the
    turn's: the answer was whole. Returns _judged's tuple, the kind
    `answer` when the answer stands."""
    from . import judge
    said = reply.get("hint") if isinstance(reply.get("hint"), str) else hint
    spark_own = bool(_own_named(said))
    tools = [] if spark_own else _tool_named(said)
    early.busy.tell(OWN_TOLD if spark_own else TOLD_TOLD)
    s.history.extend([{"role": "user", "content": asked}, {"role": "assistant", "content": said}])
    def fits(command):
        return judge.own(command) if spark_own else _head(command) != "spark"
    again = _Early(early.cwd, early.more, early.history, early.busy, know, retry=True, t0=early.t0,
                   tried=early.tried)
    again.only = fits
    retry, ms2, err = _line_stream(s, OWN_AGAIN if spark_own else TOLD_AGAIN, again, "")
    know.reasked, ms = 1, ms + ms2
    if again.head is not None:              # its command passed the judge and is out
        return retry or dict(again.parse.fields), again.command, again.hint or "", again.head, ms, again, err
    early.busy.tell("")
    raw = (retry or {}).get("command")
    c2 = _command(raw)
    if err is None and retry and retry.get("kind") == "cmd" and c2 and fits(c2) and not _asked(know.verdict(c2)):
        kind = "danger" if know.flagged(c2, retry.get("danger"), False) else "cmd"
        return retry, c2, _one_line(retry.get("hint", "")), kind, ms, early, None
    return reply, "", hint, "answer", ms, early, None


class _Tee:
    """stdout as it was, every byte the same, and a copy kept: what clear
    mode reads once spark line has written its lines."""

    def __init__(self, out):
        self.out, self.kept = out, []

    def write(self, s):
        self.kept.append(s)
        return self.out.write(s)

    def flush(self):
        self.out.flush()

    def lines(self):
        return "".join(self.kept).splitlines()

    def __getattr__(self, name):
        return getattr(self.out, name)


def cmd_line(args):
    """Contract 4. stdin = the prompt buffer. stdout line 1 = cmd<TAB>command
    | danger<TAB>command | answer | error; line 2 = hint / answer / reason.
    SPARK_VOICE=clear: the lines, once written, are read aloud by a
    detached process (voice.aloud_later) -- the widget waits for no
    speech, and stdout stays byte for byte contract 4. Never in mode on.
    The mode is read from the config alone: the line imports no voice
    unless it speaks."""
    try:
        clear = config.load().get("SPARK_VOICE", "off").strip().lower() == "clear"
    except Exception:       # noqa: BLE001 -- the voice never breaks the line
        clear = False
    if not clear:
        return _kept(args)
    from . import voice
    tee = sys.stdout = _Tee(sys.stdout)
    try:
        return _kept(args)
    finally:
        sys.stdout = tee.out
        if not (args[:1] and args[0] in ("-h", "--help", "help")):
            voice.aloud_later(None, voice.line_words(tee.lines()))


def _cmd_line(args):
    if _help(args, LINE_USAGE):
        return 0
    cwd, shell = "", _shell_default()
    if "--paste" in args:
        return _paste_verdict(shell)
    it = iter(args)
    for a in it:
        if a == "--cwd":
            cwd = next(it, "")
        elif a == "--shell":
            shell = next(it, shell)
    text = textmod.stdin_text().strip()
    more = text.startswith("??")            # `?? words`: go on with the newest thread
    if more:
        text = text[2:].strip()
    elif text.startswith("? "):
        text = text[2:].strip()
    elif text.startswith("?"):
        text = text[1:].strip()
    if text.endswith("?"):
        text = text[:-1].rstrip() + "?"
    if not text.strip("? "):
        say("error")
        say("nothing to ask")
        return 1
    # command not found (127): the failed head word names a tool. If spark
    # installs it, the install line is known here with no model call; else
    # the model is told what is missing and asked to name its package.
    fcmd, frc = _failed_cmd()
    install_ctx = ""
    fix = False
    if frc == 127 and fcmd and text.lower() == "install it":
        head = fcmd.split()[0] if fcmd.split() else ""
        while head in ("sudo", "env", "nohup"):
            rest = fcmd.split()[1:]
            head = rest[0] if rest else ""
            fcmd = " ".join(rest)
        line, why = _install_line(head)
        if line:
            say("cmd\t" + line)
            say(_one_line(why))
            return 0
        install_ctx = ("Command not found: %s. Reply with the single command "
                       "that installs it on this machine, and a hint naming the "
                       "package." % head)
    elif frc is not None and fcmd and text.strip().lower() in ("fix it", "? fix it", "fix"):
        # a second Esc s after an explain: fix the command that failed
        fix = True
    cfg = config.load()
    # `??` on a logged-in client of a FORGE continues the newest thread
    # ON THE FORGE -- one identity, every door: the box's prompt, this
    # prompt and the page share it -- unless this client's own last line
    # turn is newer: it landed here, and the FORGE's newest has not moved
    # since (forge.line_mine). Any trouble falls back to the local store,
    # as before.
    remote, head, mine = False, None, None
    thread, history = None, []
    # a measuring run (spark bench --line, the prompt-line audition) keeps
    # the turn's numbers, marked bench, and no thread: its questions are
    # not the person's history
    bench = os.environ.get("SPARK_LINE_BENCH") == "1"
    if more and cfg.client and cfg.history > 0 and not bench:
        head = forge.peer_head(cfg)
        mine = forge.line_mine(head)
        history = forge.history(mine, origin="") if mine else []
        got = None if history else forge.peer_newest(cfg, head)
        if got:
            thread, history = got
            remote = True
    if history and not remote:
        thread = mine                   # this client's own last turn
    elif not remote and not bench:
        thread, history = forge.pick(cfg, more or fix)
        if fix and not _explains(history):
            thread, history = forge.pick(cfg, False)    # no explain to go on with: a thread of its own
    elif bench and more and os.environ.get("SPARK_LINE_BENCH_HISTORY"):
        # the audition's `??` pair: a bench turn keeps no thread, so the
        # first turn rides this file (a measuring seam; nothing written)
        history = _bench_history(os.environ["SPARK_LINE_BENCH_HISTORY"])
    if fix:
        # the explain's thread, when it is the newest: the model reads why
        # the command failed, and the command that failed is the one this
        # turn must not serve again (_guards, _judged, _Early)
        install_ctx = FIX_ASK % (fcmd, frc, FIX_READ if _explains(history) else "")
    tried = fcmd if fix else (_last_proposed(history) if more else None)
    if more and tried and not install_ctx:
        install_ctx = MORE_ASK % tried
    ask_text = (install_ctx + "\n\n" + text) if install_ctx else text
    land = _Landing(cfg, thread, remote, text, cwd, head)
    _TURN[:] = [land]
    # the knowledge's arm; in arm full the question's evidence rides the
    # first request's user message (the prefix never changes)
    know = _Know(_line_arm(cfg, bench))
    context = know.upfront(text, tried)
    now = persona.machine_now()             # #167: what is in use now, the first request's alone
    # the pulse in the hint row (SPARK_HINT_ROW=1, the widgets' word) from
    # the ask to line 1 -- through the guards' re-asks when a reply earns
    # one -- then in the reply's own mark until line 2
    busy = _Pulse.hint_row().start()
    busy.stop_on_command = shell == "zsh"
    early = _Early(cwd, more, history, busy, know, rode=bool(context), tried=tried)
    early.says = know.says
    land.early = early
    s, extra, err = None, ({"bench": 1} if bench else {}), None
    try:
        s = session.Session(cfg, "line", shell, cwd, history)
        land.session = s
    except wire.BrainError as e:
        err = e
    if s is not None and bench and os.environ.get("SPARK_LINE_ROLE") in ("spark", "ember"):
        # the measuring seam (the audition's --role, SPARK_LINE_BENCH=1
        # alone): the line's own prompt, asked of that role
        prefix = s._system()
        s.role, s._system = os.environ["SPARK_LINE_ROLE"], (lambda: prefix)
        sys.stderr.write("spark: SPARK_LINE_ROLE=%s -- a test seam: the line asks that role\n" % s.role)
    if s is not None:
        reply, ms, err = _line_stream(s, ask_text, early, context, now)
    if err is None and early.head is None:
        # nothing went early: the whole reply, the guards, then the lines
        kind = reply.get("kind")
        command = _command(reply.get("command"))
        hint = _one_line(reply.get("hint", ""))
        is_cmd = kind == "cmd" and bool(command)
        raw = reply.get("command")
        refused = kind == "cmd" and (not isinstance(raw, str) or bool(raw) and not command)
        if is_cmd and not refused:
            if know.arm == "off":
                n = len(s.history)
                reply, command, hint, kind, ms = _guards(s, reply, command, hint, ask_text, cwd, tried, ms, now)
                know.reasked = int(len(s.history) > n)
            else:
                asked = persona.user_message(ask_text, cwd, context, now)
                reply, command, hint, kind, ms, early, err = _judged(s, reply, command, hint, text, asked,
                                                                     ms, know, early)
            refused = not _command(reply.get("command"))      # a re-ask's command too
        elif not refused and not is_cmd and know.arm != "off" and _names_command(reply.get("hint")):
            # the answer whole: the hint's one-line cut can drop the
            # command a long answer names at its end
            asked = persona.user_message(ask_text, cwd, context, now)
            reply, command, hint, kind, ms, early, err = _as_command(s, reply, hint, asked, ms, know, early)
            is_cmd = kind != "answer"
            refused = is_cmd and not _command(reply.get("command"))
    extra = dict(extra, **know.numbers())
    if s is not None and s.empties:
        # replies of this turn that were a thought and no answer: 1 on a
        # turn the second ask answered, 2 when it did not
        extra["empties"] = s.empties
    if err is not None:
        busy.stop()
        if early.head is None:
            say("error")
            say(_reason(err))
            if err.thought:
                # no answer came, asked again or not: the turn is counted
                # (kind `empty`, numbers alone, on no thread), so spark
                # stats and check's answers row can see it
                s.record(kind="empty", ms=early.ms(), **extra)
            return 1
        ms = early.ms()
        if err.kind == "bad" and not err.thought and not err.capped:
            say("error")
            say(_reason(err))
            land.done = land.recorded = True
            s.record(kind="refused", failed=err.kind, ms=ms, thread=thread, **extra)
            return 1
        if early.hint is None:
            # line 1 is out: the reason is line 2, and the exit says so.
            # The model's own end (a thought, the cap) is said as what
            # the reader holds, a command without its hint; the wire's
            # (down, a timeout, a cut socket) keeps its reason
            early.line2(HINT_LOST if err.thought or err.capped else _reason(err))
            land.recorded = True
            s.record(kind=early.head, failed=err.kind, cmd_ms=early.cmd_ms, ms=ms, thread=thread, **extra)
            if early.head != "answer":
                land.keep(early.head, "`%s`" % early.command)
            return 1
        # lines 1 and 2 are whole: the reply stands, without its proof
        reply, extra = dict(early.parse.fields, proof=""), dict(extra, failed=err.kind)
    if early.head is None:
        busy.stop()
        if is_cmd and fix and command == tried:
            # asked again and still the command that failed: never landed
            # as its own fix -- the answer says so
            is_cmd, hint = False, NO_FIX
            reply = dict(reply, kind="answer", hint=NO_FIX)
        if refused:
            say("error")
            say(LINE_REFUSED if isinstance(reply.get("command"), str)
                and LINE_CONTROL.search(reply["command"]) else LINE_UNSAFE)
            s.record(kind="refused", ms=ms, thread=thread, **extra)
            return 1
        if is_cmd:
            early.line1(kind, command)
            early.line2(early.label(hint))
        else:
            early.line1("answer")
            early.line2(early.second(reply, final=True))
    else:
        busy.stop()
        kind, command, is_cmd = early.head, early.command, early.head != "answer"
        if early.hint is None:
            early.line2(early.second(reply, final=True))
        hint = early.hint
    if is_cmd:
        # contract 4's optional third line: one read-only command that
        # shows the change happened. A proof that is not read-only
        # (persona.proof_ok's allowlist) is refused here, never printed.
        proof = _command(reply.get("proof"))
        if proof and persona.proof_ok(proof):
            say("proof\t" + proof)
        else:
            proof = ""
        shown = "`%s` -- %s" % (command, hint)
        land.recorded = True
        s.record(kind=kind, line=text, command=command, hint=hint, proof=proof, ms=ms,
                 cmd_ms=early.cmd_ms, thread=thread, **extra)
    else:
        kind = "answer"
        shown = hint
        land.recorded = True
        s.record(kind=kind, line=text, answer=shown, ms=ms, cmd_ms=early.cmd_ms, thread=thread, **extra)
    land.keep(kind, shown)
    _prune(cfg)
    return 0


def _prune(cfg):
    session.prune(cfg)
    forge.prune(cfg)


# ---------------------------------------------------------------- ask etc.
def _stdin_context():
    if sys.stdin.isatty():
        return ""
    data = textmod.stdin_text(source=True)
    if len(data) > STDIN_TAIL:
        data = "[... %d chars cut ...]\n" % (len(data) - STDIN_TAIL) + data[-STDIN_TAIL:]
    return data


def reveal_flag(args):
    """`--reveal [N|auto|off]` anywhere in args -> (args without it, pace):
    the word after it when it is one of those (N in reveal's 5..200,
    else a refusal, exit 2), `auto` with no word; no flag -> the
    standing choice, SPARK_REVEAL in spark.env (off by default). The
    pace is "auto", 0 (off) or N; stream_turn resolves auto at the turn.
    Piped, the wrap ignores it anyway."""
    from . import reveal
    args = list(args)
    if "--reveal" not in args:
        return args, config.load().reveal
    i = args.index("--reveal")
    word = "auto"
    rest = args[:i] + args[i + 1:]
    if i < len(args) - 1 and (args[i + 1].isdigit() or args[i + 1] in ("auto", "off")):
        word = args[i + 1]
        rest = args[:i] + args[i + 2:]
    return rest, reveal_word(word, lambda m: die(m))


def reveal_word(word, refuse):
    """auto -> "auto", off -> 0, N -> N within reveal's range; anything
    else -> refuse(message), whose return is handed back."""
    from . import reveal
    if word == "auto":
        return "auto"
    if word == "off":
        return 0
    try:
        n = int(word)
    except ValueError:
        n = -1
    if not reveal.CPS_MIN <= n <= reveal.CPS_MAX:
        return refuse("--reveal takes N (%d to %d), auto or off" % (reveal.CPS_MIN, reveal.CPS_MAX))
    return n


def stream_turn(cfg, mode, text, files=(), context="", thread=None, line=None, mark=True, cps=0,
                said=None, voice=None, linger=False):
    """One turn through forge.reply, wrapped to the terminal (80 when
    piped): the mark (mark=False keeps a conversation bare -- a dialog
    needs no mark), the answer as it streams, a trailing newline. `said`
    (a list) gains the turn's two messages, as forge.reply keeps them. `voice` (the chat's
    forge._Spoken, a reply read aloud): with the reveal on at a terminal
    of this machine, the text follows the voice -- each sentence shown as
    its sound starts, at its pace; else the voice has each chunk once the
    wrap wrote it, never ahead of the screen. Where the look's motion and
    words are active the face leads the reply in the mark's place
    (text.reply_face, or the voice's own): it talks while the text
    flows, and rests on a mood's still when the reply ends -- pleased,
    puzzled when the cap cut it, alarmed when the model failed. Nothing
    is drawn after this returns, unless `linger` (the chat: a prompt
    waits next, so the mood's score may play; forge.FACE holds the face
    until a key rests it). Returns the thread id. RefError,
    BrainError and KeyboardInterrupt pass through -- the wrap is closed
    first so a half-printed answer still ends in a newline; forge.reply
    keeps the raw text for the thread record."""
    if cps == "auto":
        from . import reveal
        cps = reveal.auto_cps(cfg)
    # a spoken reply in the chat opens with the talking face where the
    # look draws one (forge._Spoken.screen): its stream and its lead
    out, lead = voice.screen() if voice is not None else (sys.stdout, None)
    if lead is None and mark:
        # a reply not read aloud: the face leads it too, talking while
        # its text flows (a pipe, an unawakened machine: stdout, no lead)
        forge._face_rest()
        out, lead = textmod.reply_face(sys.stdout)
    face = out if lead else None
    wrap = textmod.Wrap(out, mark=mark, cps=cps, lead=lead)
    # the pulse on stderr from the request until the first chunk (a tty
    # only: piped, nothing is drawn); the wrap's mark takes over from it
    busy = textmod.Busy(sys.stderr).start()
    follow = voice is not None and bool(wrap.cps) and voice.follows()
    if follow:
        voice.begin(wrap, busy)
    # the model's escapes and controls go before anything shows or speaks
    # them (the wrap scrubs again: the same text passes unchanged)
    clean = textmod.Printable()

    def feed(delta):
        delta = clean.feed(delta)
        if not delta:
            return
        if follow:
            voice.take(delta)
            return
        busy.stop()
        wrap.feed(delta)
        if voice is not None:
            try:
                voice.feed(delta)
            except Exception:  # noqa: BLE001 -- the voice never breaks the reply it speaks
                pass
    try:
        thread, _, _ = forge.reply(cfg, thread, text, files, os.getcwd(), _shell_default(), mode, feed, context, line,
                                   said=said)
        mood = "puzzled" if forge.FINISH[0] == "length" else "pleased"
        if face:
            face.mood = mood        # known before the voice ends: its thread may finish first
        if follow:
            try:
                voice.end()
            except KeyboardInterrupt as e:
                e.thread = thread
                raise
        elif voice is not None:
            try:
                voice.flush()
            except Exception:  # noqa: BLE001
                pass
    except (wire.BrainError, KeyboardInterrupt) as e:
        if follow:
            voice.stop(rest=isinstance(e, wire.BrainError))
        busy.stop()
        wrap.close()
        if face:
            face.settle("alarmed" if isinstance(e, wire.BrainError) else "idle")
        raise
    except BaseException:
        if face:
            face.rest()
        raise
    finally:
        busy.stop()
    wrap.close()
    if face:
        face.settle(mood, play=linger)
        if linger:
            forge.FACE[0] = face
    _prune(cfg)
    return thread


def _stream(mode, text, files=(), context="", thread=None, line=None, mark=True, cps=0):
    """stream_turn as a command: a refusal or a dead brain ends with exit 1."""
    try:
        stream_turn(config.load(), mode, text, files, context, thread, line, mark, cps)
    except forge.RefError as e:
        die(e.hint)
    except wire.BrainError as e:
        print(textmod.faced("! " + e.hint, "alarmed", sys.stderr), file=sys.stderr, flush=True)
        sys.exit(1)
    return 0


def cmd_ask(words):
    words, cps = reveal_flag(words)
    words, paths = forge.refs(words)
    q = " ".join(words).strip()
    ctx = _stdin_context()
    if not q and not ctx and not paths:
        return cmd_status([])
    mode = "explain" if ctx and not q else "answer"
    return _stream(mode, q, paths, ctx, line=None if q or paths else "[explain]", cps=cps)


def _piped():
    """Is stdin a pipe or a file: something a command was piped or
    redirected into, even when it brought nothing."""
    try:
        mode = os.fstat(sys.stdin.fileno()).st_mode
    except (OSError, ValueError, AttributeError):
        return False                    # no stdin at all
    return stat.S_ISFIFO(mode) or stat.S_ISREG(mode) or stat.S_ISSOCK(mode)


def cmd_explain(words):
    if _help(words, EXPLAIN_USAGE):
        return 0
    words, cps = reveal_flag(words)
    ctx = _stdin_context()
    # the widget's Esc s rides the failed command and its exit code along
    # (one-shot variables, cleared at the next prompt): with them, the
    # answer can name the command and correct it -- and a command that
    # failed in silence still gets an answer instead of a refusal
    cmd = os.environ.get("SPARK_EXPLAIN_CMD", "").strip()
    rc = os.environ.get("SPARK_EXPLAIN_RC", "").strip()
    if not ctx and not cmd:
        if words and not _piped():
            # nothing piped in, words given: a question that opens with
            # "explain" (spark explain why the sky is blue), answered as
            # bare spark WORDS answers it (#106). A terminal, /dev/null or
            # no stdin (a script, cron) is nothing piped. An empty pipe or
            # file is: `make 2>&1 | explain why` that printed nothing keeps
            # the refusal, never a diagnosis made up from no output
            return _stream("answer", " ".join(["explain"] + words).strip(), line=None, cps=cps)
        die("explain reads what is piped in -- cmd 2>&1 | explain")
    if cmd:
        if rc.isdigit() and rc != "0":
            # failure memory: remember this failure's shape until a fix
            # works (ledger.fail_fix, the widgets' second Esc s)
            first = next((l for l in ctx.splitlines() if l.strip()), "") if ctx else ""
            ledger.fail_pending(cmd, int(rc), first)
        ctx = "Command: %s\nExit: %s\nOutput:\n%s" % (cmd, rc or "unknown", ctx or "(none)\n")
    return _stream("explain", " ".join(words).strip(), context=ctx, line="[explain] " + " ".join(words), cps=cps)


# ------------------------------------------------------------ last/status
def _first_line(text, width=70):
    """The first line of a reply that is neither blank nor a code fence,
    cut at a word to about `width` characters (status's one line)."""
    line = next((l.strip() for l in text.splitlines()
                 if l.strip() and not textmod.Fence._is_fence(l)), "")
    if len(line) <= width:
        return line
    cut = line[:width - 3].rsplit(" ", 1)[0].rstrip()
    return (cut or line[:width - 3]) + "..."


def _fmt_turn(t, short=False):
    # a turn is numbers only (session.TEXT_FIELDS); the words come from
    # the sealed thread it names, when this machine can open it. short:
    # status's form, the reply's first line of words only
    if not t:
        return "none yet"
    line = body = ""
    if t.get("thread"):
        if short:
            msgs = [{"role": m["role"], "text": m["content"]} for m in forge.history(t["thread"])]
        else:
            msgs = forge.load(t["thread"])
        asked = [m for m in msgs if m.get("role") == "user"]
        replied = [m for m in msgs if m.get("role") == "assistant"]
        # the thread keeps the model's own bytes: its escapes and controls
        # go before they reach a terminal (`spark last`, /last)
        line = textmod.printable(asked[-1]["text"]) if asked else ""
        body = textmod.printable(replied[-1]["text"]) if replied else ""
        if short:
            body = _first_line(body) or body.strip()[:70]
    head = "%s  %s  %s" % (t.get("ts", "?"), t.get("kind", "?"), line)
    mark = glyph("warn") if t.get("kind") == "danger" else glyph("hammer")
    if t.get("kind") == "empty":
        # the prompt line asked and the model gave no answer: the turn is
        # numbers alone, on no thread -- there were never words to lose
        body = "  (no answer came)"
    else:
        body = "  %s %s" % (mark, body) if body else "  (the words are gone)"
    tail = "  %s, %s" % (config.model_name(t.get("model") or "?"), speed(t))
    if t.get("thread"):
        tail += "  thread %s" % t["thread"]
    return "\n".join([head, body, tail])


def speed(t):
    """'12.3 tok/s (prompt 96 tok/s, 1.1 s)' for a turn, or just the time"""
    ms = t.get("ms")
    secs = "%.1f s" % (ms / 1000.0) if isinstance(ms, (int, float)) else "?"
    if t.get("tg_tps"):
        return "%.1f tok/s (prompt %.0f tok/s, %s)" % (t["tg_tps"], t.get("pp_tps") or 0, secs)
    return secs


# what a history on stdin is cut to before it rides the request: the same
# command typed again is one line, at its newest place, then the newest
# RECALL_LINES of those (the widgets' own count: fc -ln -400), within
# RECALL_MAX characters. A history piped in whole was sent whole, and a
# long one overran the context (#101).
RECALL_LINES = 400
RECALL_MAX = 16000

RECALL_USAGE = """spark recall -- find a command you ran by what it did

  <history> | spark recall <words>   the history on stdin; up to 5 lines
                                     of it that match, best first (Esc r
                                     at the prompt does this)
"""


def newest_history(history):
    """(the lines recall sends, how many different commands there were):
    each command once, at its newest place, oldest first, then the newest
    RECALL_LINES of them within RECALL_MAX characters."""
    newest = {}
    for i, l in enumerate(history.splitlines()):
        if l.strip():
            newest[l.strip()] = i
    lines = [l for l, _i in sorted(newest.items(), key=lambda kv: kv[1])]
    kept, size = [], 0
    for l in reversed(lines[-RECALL_LINES:]):
        if len(l) + 1 > RECALL_MAX:
            continue                # one line past the whole budget is never sent; the rest still goes
        if size + len(l) + 1 > RECALL_MAX:
            break
        size += len(l) + 1
        kept.append(l)
    return kept[::-1], len(lines)


def cmd_recall(args):
    """Intent search over the shell's own history (given on stdin). The
    model matches meaning; every candidate is then checked against the
    history with text.anchor, so a line that was not in it is dropped and
    the answer is always a command that ran. One per line; none -> one line
    on stderr, exit 1. A span that looks like a secret (text.SOURCE_SHAPES)
    is held back before the history leaves, one stderr line says so, and
    the turn records `held`. Nothing is written; the turn record is
    numbers."""
    if _help(args, RECALL_USAGE):
        return 0
    intent = " ".join(args).strip()
    history = textmod.stdin_text()
    if not intent:
        print("! say what the command did -- spark recall <words>", file=sys.stderr)
        return 1
    if not history.strip():
        print("! no history on stdin", file=sys.stderr)
        return 1
    cfg = config.load()
    orig, distinct = newest_history(history)
    if len(orig) < distinct:
        print("* the newest %d of %d different commands were read" % (len(orig), distinct),
              file=sys.stderr, flush=True)
    # the history is held back line by line before it rides the request
    # (an `export TOKEN=...` the user once typed is not the model's): a
    # held line keeps its place, so an answer quoting it maps back to the
    # line that ran, and that one, the user's own text, is printed
    sent, held, names = [], 0, []
    for l in orig:
        spans, found = textmod.held_spans(l)
        sent.append(textmod.hold_spans(l, spans) if spans else l)
        held += len(spans)
        names += found
    history = "\n".join(sent) + "\n"
    if held:
        print(textmod.held_line(held, textmod.shape_order(names)), file=sys.stderr, flush=True)
    prompt = "What I am looking for: %s\n\nMy shell history:\n%s" % (intent, history)
    try:
        # the pulse in the hint row while the model looks (SPARK_HINT_ROW,
        # the widgets' word on Esc r: contract 4's row); silent by hand
        with textmod.Busy.hint_row():
            s = session.Session(cfg, "recall", _shell_default(), "", role="spark")
            reply, ms = s.ask_json(prompt, persona.RECALL_SCHEMA, max_tokens=300)
    except wire.BrainError as e:
        print(textmod.faced("! " + e.hint, "alarmed", sys.stderr), file=sys.stderr)
        return 1
    raw = reply.get("candidates") or []
    # the promise is line-level: a candidate is kept only when it equals
    # a line of the history after fold -- a substring ("rm -rf /" inside
    # "rm -rf /tmp/build") is not a command that ran
    # -- and what prints is the history's own line, as it ran (bash's `fc
    # -ln` indent off): a held one matches as the model saw it ([held])
    # and prints as the user typed it
    lines = {}
    for l, h in zip(orig, sent):
        if l.strip():
            lines.setdefault(textmod.fold(h), l.strip())
            lines.setdefault(textmod.fold(l), l.strip())
    seen, out = set(), []
    for c in raw:
        ran = lines.get(textmod.fold(str(c).strip()))
        if ran is None:
            continue                        # grounding: only a line that ran
        if ran in seen:
            continue
        seen.add(ran)
        out.append(ran)
        if len(out) >= 5:
            break
    s.record(kind="recall", chars=len(history), ms=ms, candidates=len(out), **({"held": held} if held else {}))
    if not out:
        print("! nothing in the history matches", file=sys.stderr)
        return 1
    for line in out:
        # a line that can destroy carries the warn mark, so the widget
        # can show ! before the user re-runs it
        print(("!\t" + line) if persona.is_dangerous(line.strip()) else line)
    return 0


def cmd_last(args):
    if _help(args, LAST_USAGE):
        return 0
    say(_fmt_turn(session.last_turn()))
    return 0


def _role_rows(cfg, url, is_forge):
    """[(role, stem, loaded)] when the brain serves both roles (spark
    first), [] for one model -- the callers then say nothing extra."""
    try:
        rows = wire.models(cfg, url, forge=is_forge)
    except wire.BrainError:
        return []
    if len(rows) < 2:
        return []
    order = {"spark": 0, "ember": 1}
    return sorted(rows, key=lambda r: (order.get(r[0], 2), r[0]))


def cmd_brain(args):
    """`spark brain --porcelain` is contract 5, exactly; bare `spark
    brain` is an older spelling of `spark status`, named nowhere."""
    if _help(args, STATUS_USAGE):
        return 0
    if "--porcelain" not in args:
        return cmd_status([a for a in args if a != "--fresh"])
    cfg = config.load()
    try:
        url, model, is_forge = wire.resolve_brain(cfg, fresh="--fresh" in args)
    except wire.BrainError:
        return 1
    say("%s\t%s\t%s" % (url, model, "forge" if is_forge else "model"))   # contract 5: the spark role's stem
    return 0


def live_widgets():
    """[(shell, pid)] of shells that sourced the widget and are still alive"""
    out = []
    try:
        for name in os.listdir(WIDGETS_DIR):
            try:
                with open(os.path.join(WIDGETS_DIR, name), encoding="utf-8") as f:
                    shell, pid, _ = (f.read().split() + ["", "", ""])[:3]
                os.kill(int(pid), 0)
                out.append((shell, int(pid)))
            except (OSError, ValueError):
                try:
                    os.remove(os.path.join(WIDGETS_DIR, name))
                except OSError:
                    pass
    except OSError:
        pass
    return out


def _health():
    """spark status's check row, from the last check's snapshot as the
    bar reads it (check.json): nothing is run. The rows that need you,
    warn and fail, with the command that names them; else ok and the
    snapshot's age; no snapshot is said too."""
    from . import CHECK_JSON, check
    try:
        with open(CHECK_JSON, encoding="utf-8") as f:
            d = json.load(f)
        n = int(d["counts"]["warn"]) + int(d["counts"]["fail"])
        age = time.time() - float(d["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return "not run yet -- spark check"
    if n:
        return "%d need%s you -- spark check" % (n, "s" if n == 1 else "")
    return "ok, %s ago" % check._span(age)


def cmd_status(args, _bare=False):
    if _help(args, STATUS_USAGE):
        return 0
    # a clone with no site.env yet, at a terminal: the offer, not a status
    from . import SITE_ENV
    if not os.path.exists(SITE_ENV) and sys.stdout.isatty():
        from . import setup
        banner()
        say(setup.SIGN)
        return 0
    cfg = config.load()
    if _bare:
        # bare spark is one line; spark status is the full report
        try:
            url, model, is_forge = wire.resolve_brain(cfg)
            # only a machine that really serves an ember role says "ember";
            # a single model is just the model
            ember = next((s for role, s, _l in _role_rows(cfg, url, is_forge) if role == "ember"), None)
            say("%s %s at %s%s" % (glyph("hammer"), config.model_name(ember or model), url, bar.waiting(", ")))
        except wire.BrainError as e:
            say("%s %s" % (glyph("warn"), e.hint))
        return 0
    from . import is_wsl
    say("%s %s's spark on %s%s" % (glyph("hammer"), cfg.user, cfg.name, " (WSL 2)" if is_wsl() else ""))
    t0 = time.time()
    try:
        url, model, is_forge = wire.resolve_brain(cfg, fresh=True)
        rows = _role_rows(cfg, url, is_forge)
        ms = int((time.time() - t0) * 1000)
        if rows:
            for role, stem, _loaded in rows:
                say("  %-8s %s" % ({"spark": "line", "ember": "chat"}.get(role, role), config.model_name(stem)))
        else:
            say("  model    %s" % config.model_name(model))
        say("  server   %s%s, %d ms" % (url, " (the page too)" if is_forge else "", ms))
    except wire.BrainError as e:
        say("  model    " + e.hint)
    w = live_widgets()
    say("  prompt   %s" % ("off -- spark on turns it on" if os.path.exists(OFF_FLAG)
                           else "on in %s" % ", ".join(sorted({x[0] for x in w})) if w else "on, no shell loaded yet"))
    st = engine.service_state(cfg)
    if wire.plain(cfg):
        say("  service  your engine -- spark never starts or stops it")
    else:
        say("  service  %s" % {"loaded": "always on", "disabled": "off -- spark serve on starts it",
                               "absent": "starts when needed"}[st])
    from . import memory, soul
    _, source = soul.read(cfg)
    if source == "file":
        say("  soul     yours, %d characters" % len(soul.text(cfg)))
    elif source == "env":
        say("  soul     from SPARK_PERSONA_EXTRA -- spark soul edit moves it")
    else:
        say("  soul     built in -- spark soul edit makes it yours")
    nf = len(memory.facts(cfg))
    say("  memory   %s" % ("%d fact%s" % (nf, "" if nf == 1 else "s") if cfg.memory else "off"))
    n = forge.thread_count()
    say("  history  %s" % ("off" if cfg.history <= 0 else "%d days, %d thread%s"
                           % (cfg.history, n, "" if n == 1 else "s")))
    say("  last     " + _fmt_turn(session.last_turn(), short=True).replace("\n", "\n           "))
    say("  check    " + _health())
    runs = bar.waiting()
    if runs:
        say("  runs     %s -- spark do --review" % runs)
    return 0


def _short(path):
    """`path` with the home directory as ~ -- its real path too (a
    sandboxed run's cwd is real)."""
    for home in (os.path.expanduser("~"), os.path.realpath(os.path.expanduser("~"))):
        if path.startswith(home + "/"):
            return "~" + path[len(home):]
    return path


def cmd_off(args):
    if _help(args, OFF_USAGE):
        return 0
    state_dir()
    was = os.path.exists(OFF_FLAG)
    os.close(vault.open_private(OFF_FLAG, os.O_WRONLY | os.O_CREAT | os.O_APPEND))
    if not was:
        say("%s the prompt line is off -- spark on turns it back on" % glyph("hammer"))
    from . import check
    check.refresh()
    return 0


def cmd_on(args):
    if _help(args, ON_USAGE):
        return 0
    try:
        os.remove(OFF_FLAG)
        say("%s the prompt line is on" % glyph("hammer"))
    except OSError:
        pass
    from . import check
    check.refresh()
    return 0


def cmd_history(args):
    if _help(args, HISTORY_USAGE):
        return 0
    if args[:1] == ["--fix-worked"]:
        # plumbing, the widgets' second Esc s: the fix that worked for
        # the pending failure lands in the ledger and the fails index
        return ledger.fail_fix(" ".join(args[1:]), config.load())
    if args[:1] == ["clear"]:
        return _clear_history()      # the older spelling of spark clear --history, kept working
    return paged(_history_show)


def cmd_clear(args):
    """spark clear --history: every turn day file and every regular thread
    go, the kept threads stay and are counted. One flag, nothing bare: a
    clear names what it removes."""
    if _help(args, CLEAR_USAGE):
        return 0
    if not args:
        say(CLEAR_USAGE.rstrip())
        return 2
    if args != ["--history"]:
        bad = next((a for a in args if a != "--history"), args[0])
        say("spark clear -- no word %s; spark clear -h lists them" % bad)
        return 2
    return _clear_history()


def _clear_history():
    from . import check
    try:
        check.clear_history()
        n = session.clear()
        m = forge.clear()
    except OSError:
        say("! history clear incomplete -- check storage and retry")
        return 1
    k = forge.kept_count()
    say("%s removed %d day%s of turns and %d thread%s%s" % (
        glyph("hammer"), n, "" if n == 1 else "s", m, "" if m == 1 else "s",
        "" if not k else "; %d kept thread%s stay%s" % (k, "" if k == 1 else "s", "s" if k == 1 else "")))
    return 0


def _history_show():
    cfg = config.load()
    say("%s history %s" % (glyph("hammer"), "off" if cfg.history <= 0 else "kept %d days" % cfg.history))
    held = forge.thread_count()
    threads = forge.list_threads(5)
    if threads:
        say("  threads%s (?? words goes on with the newest):"
            % (", newest 5 of %d" % held if held > 5 else ""))
        for th in threads:
            say("  %s  %d turn%s  %s%s" % (th["id"], th["turns"], "" if th["turns"] == 1 else "s", th["title"],
                                         "  (kept)" if th.get("kept") else ""))
    k = forge.kept_count()
    if k:
        say("  %d kept thread%s" % (k, "" if k == 1 else "s"))
    fixes = [e for e in ledger.entries(kind=ledger.KIND_FAIL)
             if not ledger._retired(e, "path", None)]
    if fixes:
        say("  fixes remembered:")
        for e in reversed(fixes[-5:]):
            say("  %-10s exit %-3s x%-2d %s" % (e.get("head", "?"), e.get("rc", "?"),
                                                int(e.get("count", 1)), e["note"][:48]))
    return 0


_ORIGIN_RE = re.compile(r"github\.com[:/]([^/]+)/(.+?)(?:\.git)?/?$")


def credits():
    """`github.com/<org>/<repo>`, derived from this clone's `origin` remote
    so a fork shows its own; the literal fallback (2 s timeout, never
    blocks) when there is no remote to read."""
    from . import run
    rc, out = run(["git", "-C", REPO, "remote", "get-url", "origin"], timeout=2)
    m = _ORIGIN_RE.search(out.strip()) if rc == 0 else None
    org, repo = m.groups() if m else ("forgewright-ai", "spark")
    return "github.com/%s/%s" % (org, repo)


def details(more=False):
    """The lines under the logo: `spark X.Y · MIT` and the repo. With more
    (`spark ver --credits` and the end of `spark help`), the engine and its
    repo, then the notice with CREDITS.md before its last line."""
    lines = ["%s %s%sMIT" % (MARK, version.version(), glyph("sep")), credits()]
    if more:
        from . import setup
        lines += ["", "llama.cpp %s%sMIT" % (engine.pinned_version(), glyph("sep")),
                  "github.com/ggml-org/llama.cpp", ""]
        lines += list(setup.NOTICE[:-1]) + ["* additional information -- see CREDITS.md", setup.NOTICE[-1]]
    return lines


LOGO_COLOURS = {"black": 0, "red": 1, "green": 2, "yellow": 3, "blue": 4, "magenta": 5, "cyan": 6, "white": 7}


def recolour(names, logo):
    """The banner's rows in the colours THEME_LOGO names -- one name per
    row, `bright-` allowed, the first row bold -- a row without a name
    keeps its own. The banner file holds the text \\033, not the byte."""
    lines = logo.split("\n")
    for i, name in enumerate(names[: len(lines)]):
        n = LOGO_COLOURS.get(name.replace("bright-", ""))
        if n is None:
            continue
        code = (90 if name.startswith("bright-") else 30) + n
        sgr = "\\033[%s%dm" % ("1;" if i == 0 else "", code)
        lines[i] = re.sub(r"^\\033\[[0-9;]*m", lambda m: sgr, lines[i], count=1)
    return "\n".join(lines)


def logo_names():
    """THEME_LOGO from theme.env (the palette in force), or None."""
    try:
        with open(os.path.join(CONFIG_DIR, "theme.env"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("THEME_LOGO="):
                    return line[len("THEME_LOGO="):].strip().strip('"').split()
    except OSError:
        pass
    return None


def cmd_ver(args):
    """the logo, the version, the license and the repo; --credits adds the
    engine and the notice"""
    if _help(args, VER_USAGE):
        return 0
    if args[:1] == ["--sbom"]:
        # the JSON and one newline, nothing else: no banner, no pager
        from . import sbom
        sys.stdout.write(sbom.dumps())
        sys.stdout.flush()
        return 0
    banner(details(more=args[:1] == ["--credits"]))
    # one blank line before the prompt gives spark its room
    say()
    return 0


def banner(lines=None):
    """The logo, then `spark X.Y` (the setup offer's) or the lines given
    (spark ver's details)."""
    for path in (os.path.join(CONFIG_DIR, "banner"), os.path.join(REPO, "home", ".config", "spark", "banner")):
        try:
            with open(path, encoding="utf-8") as f:
                logo = f.read()
            break
        except OSError:
            logo = ""
    say()
    if logo:
        names = logo_names()
        if names:
            logo = recolour(names, logo)
        logo = logo.replace("\\033", "\033") if sys.stdout.isatty() else re.sub(r"\\033\[[0-9;]*m", "", logo)
        say(logo.rstrip("\n"))
        say()
    # the version is the cached one (lib/spark/version.py): no blocking
    # git call on the common path
    for line in lines or ["%s %s" % (MARK, version.version())]:
        say(line)


# ---------------------------------------------------- soul and memory
# Imported when called: `spark line` (every Enter) must start light.
def cmd_soul(args):
    from . import soul
    return soul.cmd_soul(args)


def cmd_memory(args):
    from . import memory
    return memory.cmd_memory(args)


def cmd_chat(args):
    return forge.cmd_chat(args)


def cmd_lua(args):
    from . import lua
    return lua.cmd_lua(args)


def cmd_do(args):
    from . import do
    return do.cmd_do(args)


# --------------------------------------------------------------- dispatch
def main(argv):
    """The fallback behind bin/spark's VERBS table: bare spark is the
    status in one line, anything else is a question."""
    if not argv:
        return cmd_status([], _bare=True)
    return cmd_ask(argv)
