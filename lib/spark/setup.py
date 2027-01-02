# spark.setup -- a guided first run. At a terminal it asks on the screens
# of wizard.py, in a pipe it prints a row a step, and a dumb or narrow
# terminal gets plain questions in four steps. Local and remote engines
# use the same steps and the same final check. Re-running keeps settings
# already saved unless a flag changes them.

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile

from . import (HOME, IS_MAC, MARK, REPO, SHARE_TOKEN, SHARE_URL, SPARK_ENV, TOKEN_FILE,
               STATE_DIR, config, mem_total_gb, hinted, question, say)
from . import vault
from . import engine, packages, session, site, wire
from . import text as textmod
from . import wizard
from . import model as modeltab      # `model` is a local name here: the chosen row

SIGN = "%s setup -- set up the name, user, model and voice" % MARK
USAGE = SIGN + hinted("""

  sk setup                    a few questions, then it sets sk up
  sk setup --yes              no questions, every default
  sk setup --model NAME       a model from the list, auto, or none
  sk setup --engine URL       use your own llama-server at URL
  sk setup --name NAME        this machine's name
  sk setup --user NAME        your name
  sk setup --lang en|pt|es    the language of the screens
  sk setup --with NAMES       add parts: keys, read-aloud
  sk setup --without NAMES    leave parts out
  sk setup --quiet            say only what goes wrong
  sk setup --plain            plain lines, no drawn screens
  sk setup --no-serve         set up, but leave the model off
  sk setup --no-demo          skip the first question and the closing hint
""")
QUESTION = "how many files are here"    # the one first question: the site, the README and the page say the same
VALUE = re.compile(r"^[^;`$()|&<>]*$")     # what a KEY=value line may hold (contract 3)


class Abort(Exception):
    """One lowercase line for the user; the exit code rides along."""

    def __init__(self, hint, code=1):
        super().__init__(hint)
        self.code = code


def _valid_url(url):
    return (len(url) <= 2048 and url.isprintable() and site.CLIENT_URL.fullmatch(url)
            and not any(c in url for c in "?#\\") and VALUE.fullmatch(url) and wire.origin_url(url))


def _valid_name(name):
    return len(name) <= 128 and name.isprintable() and VALUE.fullmatch(name)


def _parse(args):
    opts = {"demo": True, "yes": False, "model": None, "name": None, "user": None, "serve": True, "engine": None,
            "lang": None, "with": [], "without": [], "quiet": False}
    it = iter(args)
    for a in it:
        if a == "--yes":
            opts["yes"] = True
        elif a == "--no-demo":
            opts["demo"] = False
        elif a == "--no-serve":
            opts["serve"] = False
        elif a == "--quiet":
            opts["quiet"] = True
        elif a == "--plain":
            os.environ["SPARK_PLAIN"] = "1"
        elif a in ("--with", "--without"):
            for part in (next(it, None) or "").replace(",", " ").split() or [""]:
                if part not in wizard.PARTS:
                    raise Abort("no part named %s -- one of: %s" % (part or "that", " ".join(wizard.PARTS)), 2)
                opts[a[2:]].append(part)
        elif a in ("--model", "--name", "--user", "--engine", "--lang"):
            val = next(it, None)
            if val is None or val.startswith("--"):
                raise Abort(hinted("%s needs a value (sk setup -h)") % a, 2)
            opts[a[2:]] = val
        else:
            raise Abort(hinted("no word %s; sk setup -h lists them") % a, 2)
    # every word is checked here, before the banner and any question
    if opts["lang"] not in [None] + [code for code, _ in wizard.LANGS]:
        raise Abort("no language %s -- one of: en pt es" % opts["lang"], 2)
    for flag, label in (("name", "this machine's name"), ("user", "your name")):
        if opts[flag] is not None and not _valid_name(opts[flag]):
            raise Abort("%s: no shell syntax in a value" % label, 2)
    if opts["engine"] is not None:
        opts["engine"] = opts["engine"].rstrip("/")
        if not _valid_url(opts["engine"]):
            raise Abort("--engine URL is http://host:port", 2)
        if opts["model"] not in (None, "none"):
            raise Abort("--engine uses your server's model: leave --model out", 2)
    elif opts["model"] is not None:
        rows = config.model_tables()
        if opts["model"] not in ["auto", "none"] + [r[0] for r in rows]:
            raise Abort("no model named %s -- one of: auto none %s"
                        % (opts["model"], " ".join(r[0] for r in config.auto_rows(rows))), 2)
    return opts


ASKED = False      # whether any question was printed (the blank line after them)


def _ask(label, default, yes):
    """Enter or EOF keeps the default.
    A value that contract 3 refuses is asked again."""
    global ASKED
    while True:
        if yes:
            return default
        ASKED = True
        if not _valid_name(default):
            raise Abort("invalid default for %s" % label, 2)
        val = question(label, default)
        if _valid_name(val):
            return val
        say("! a value cannot hold ; ` $ ( ) | & < >")


def _decide(cfg, key, flag, cfg_value, label, yes):
    """The flag, else the environment or site.env (no question), else the
    prompt with the default."""
    if flag is not None:
        if not _valid_name(flag):
            raise Abort("%s: no shell syntax in a value" % label, 2)
        return flag
    if key in os.environ or key in cfg.site_file:
        return cfg_value
    return _ask(label, cfg_value, yes)


def _table(cfg, quiet=False):
    """The header and the rows auto may pick (tested on the line, open
    license), the default row (the spark pick) marked *; the name of that
    row, or none. The rest of `models.env` is counted in one line under
    the table, not printed: a first run is no place for twenty rows, and
    naming any of them with --model still works."""
    if quiet:
        return next((r["name"] for r in modeltab.model_rows(cfg)
                     if r["tested"] and r["open"] and r["role"] == "spark"), "none")
    budget = mem_total_gb() * cfg.ai_budget / 100.0
    say("%.0f GB for models, budget %.0f GB (%d%%)%s" % (mem_total_gb(), budget, cfg.ai_budget, modeltab.card_words(cfg)))
    note = engine.cap_note(cfg)
    if note:
        say(note)
    default = "none"
    rest = 0
    for r in modeltab.model_rows(cfg):
        if not (r["tested"] and r["open"]):
            rest += 1
            continue
        say(modeltab.model_line(r))
        if r["role"] == "spark":
            default = r["name"]
    if rest:
        # the table stays the proven few -- a first run is no place for
        # twenty rows -- but nobody should read it as the whole list
        say(hinted("     %d more: sk model list") % rest)
    return default


def _announce_license(rows, name):
    """Show terms for a named row with unverified file terms or a
    declaration outside the automatic list, without another question."""
    match = [r for r in rows if r[0] == name]
    if match and (config.unverified_builtin(match[0]) or not config.is_open(match[0][8])):
        license_, note = modeltab.display_terms(match[0])
        say("%s licence: %s" % (name, license_ or "none on file"))
        if note:
            say("  " + note)


def _model(cfg, opts, default, yes):
    rows = config.model_tables()
    valid = ["auto", "none"] + [r[0] for r in rows]
    choices = "one of: auto none " + " ".join(r[0] for r in config.auto_rows(rows))
    if opts["model"] is not None or "SITE_AI_MODEL" in os.environ or "SITE_AI_MODEL" in cfg.site_file:
        name = opts["model"] if opts["model"] is not None else cfg.model_choice
        if name not in valid:
            raise Abort("no model named %s -- %s" % (name, choices), 2)
        _announce_license(rows, name)
        return name
    while True:
        name = _ask("model", default, yes)
        if name in valid:
            _announce_license(rows, name)
            return name
        say("! no model named %s -- %s" % (name, choices))


def _write(name, user, model, keys_off=None, demo=True):
    """site.env: the documented example first when there is none, then
    the keys decided here; and a no to the keys, KEYS=off in keys.env.
    Nothing is written before this, so a setup that stops at a question
    leaves no file and asks again."""
    keys = {"SITE_NAME": name, "SITE_USER": user, "SITE_AI_MODEL": model}
    if os.environ.get("SITE_CARD_MIB"):
        keys["SITE_CARD_MIB"] = os.environ["SITE_CARD_MIB"]
    site.set_keys(_quiet=True, _seed=os.path.join(REPO, "site.env.example"), **keys)
    if keys_off is not None:
        from . import keys as _keys_mod
        site.set_keys(_file=_keys_mod.KEYS_ENV, _quiet=True, KEYS="off" if keys_off else "on")
    # one row, not one per key: bootstrap's own `site` row names the file
    if demo:
        say("ok     site         " + " ".join("%s=%s" % kv for kv in keys.items()))


def _plan():
    p = subprocess.run(["sh", os.path.join(REPO, "bootstrap.sh"), "--dry-run"], capture_output=True, text=True)
    if p.returncode:
        for line in p.stderr.splitlines():
            if line.startswith("! sk -- "):
                raise Abort(line[len("! sk -- "):])
        raise Abort(hinted("could not plan setup -- sk check"))
    return p.stdout.splitlines()


def _packages_pending(plan):
    for line in plan:
        m = re.match(r"^would\s+packages\s+install:(.*?)\s*\(sudo\)\s*$", line)
        if m:
            return m.group(1).strip()
    return ""


def _sudo(plan, yes, every=False):
    """sudo once, before bootstrap needs it: for the packages, or with
    `every` for any step (the screens leave bootstrap no room to ask).
    Returns the packages still waiting when sudo is not to be had
    without a terminal."""
    pkgs = _packages_pending(plan)
    steps = []
    for line in plan:
        m = re.match(r"^would\s+([a-z-]{1,32})\s+.*\(sudo[;)]", line)
        if m and m[1] not in steps:
            steps.append(m[1])
    if steps:
        say("* sudo is needed for %s" % ", ".join(steps))
    if not pkgs and not (every and steps):
        return ""
    try:
        if not yes:
            if pkgs:
                say("* packages to install -- %s" % pkgs)
            if subprocess.run(["sudo", "-v"]).returncode != 0:
                if not pkgs:
                    raise Abort("no sudo -- nothing set up yet")
                raise Abort(hinted("no sudo -- %s, then sk setup again") % packages.install_line(pkgs.split()))
        elif subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0:
            return pkgs
    except OSError as exc:
        raise Abort(hinted("sudo unavailable -- ask an administrator to install %s, then sk setup again") % pkgs) from exc
    return ""


def _serve(cfg):
    """The brain up: the unit bootstrap enabled, waited for (as
    modeltab._restart_server does), else `spark serve`."""
    from . import serve
    if engine.service_state(cfg) != "loaded":
        return serve.cmd_serve([])
    if engine.wait_load(cfg, "ok     server       loading the model ...",
                        lambda: wire.health(wire.serve_url() or cfg.loopback_url()) == "ok", 180, 5):
        sys.stdout.write(" ready\n")
        return 0
    say(hinted("todo   server       not ready yet -- sk check"))
    return 1


def _start(cfg, demo):
    if demo:
        return _serve(cfg)
    # The interactive server reports its address and may quote a log.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = _serve(cfg)
    if rc:
        say(hinted("! the model could not start -- sk check serve"))
    return rc


def _first_question(cfg):
    """`? how many files are here` through `spark line`, shown as the widget
    would show it; then the speed the server reported for it. True when
    the model answered."""
    say()
    say("? " + QUESTION)
    cmd = [sys.executable, os.path.join(REPO, "bin", "spark"), "line", "--cwd", HOME, "--shell", site.login_shell()]
    try:
        # a slow but chosen model still gets its first answer: the line's own
        # 20 s budget is for the prompt, not for a demo on a cold server
        env = dict(os.environ)
        env.setdefault("SPARK_TIMEOUT", "120")
        env.pop("SPARK_HINT_ROW", None)     # the child draws no pulse of its own
        # its output is captured, so the wait shows here: today's dots
        # (text.Busy on stderr, a terminal only), not a silent terminal
        with textmod.Busy(sys.stderr):
            p = subprocess.run(cmd, input="? " + QUESTION, capture_output=True, text=True, timeout=300, env=env)
    except subprocess.TimeoutExpired:
        say(hinted("! no answer in 300 s -- sk check"))
        return False
    lines = p.stdout.splitlines()
    head = lines[0] if lines else "error"
    body = lines[1] if len(lines) > 1 else ""
    kind, _, command = head.partition("\t")
    if kind in ("cmd", "danger"):
        say("%s %s" % ("!" if kind == "danger" else "*", body))
        say("  " + command)
    elif kind == "answer":
        say("* " + body)
    else:
        say("! " + (body or p.stderr.strip() or "no answer"))
        return False
    say()
    t = session.last_turn() or {}
    if t.get("tg_tps"):
        say("* %.1f tok/s on your first question" % t["tg_tps"])
        return True
    row = engine.chosen_rows(cfg).get("spark")
    if row:
        speed, kind = engine.speed_of(cfg, row)
        say("* %s%d tok/s on this machine%s" % ("~" if kind == "estimate" else "", speed,
                                              " (a guess)" if kind == "estimate" else ""))
    return True


def _account(user, yes, demo):
    """The box's own sealed account, minted here so the very first chat
    is encrypted at rest. The driver never gets the login token."""
    from . import users
    have = users.account()[0]
    if have:
        if demo:
            say("ok     account      this machine is %s" % have)
        return
    base = users.sanitize(user)
    name, n = base, 2
    while users.exists(name):
        name, n = "%s-%d" % (base, n), n + 1
    token = users.add(name)
    users.write_login(name, token, users.unlock(name, token))
    if demo:
        say("ok     account      %s -- your token, shown once:" % name)
        say("                    %s" % token)
    else:
        say("* your account is ready")
    left = users.legacy_threads()
    if left and not yes:
        label = "seal the %d old thread%s into %s" % (left, "" if left == 1 else "s", name)
        if _consent(label):
            users.cmd_claim()


def _consent(label):
    return os.environ.get("SPARK_YES") == "1" or question(label, "no").lower() in ("y", "yes")


def _closing():
    say()
    # the README's first hour, its first three steps, word for word
    say("* open a new shell (exec $SHELL), then try:")
    say(hinted("  sk check                 what needs attention"))
    say(hinted("  sk chat                  ask a harmless question, such as What is 2 + 2?"))
    say("  ? how many files are here   a command lands in your line; Enter runs it")
    from . import voice
    gone = voice.missing()
    if gone and voice.player():
        say(hinted("  sk voice clear           read aloud; downloads the voice (%d MB)") % voice._mb(sum(x["size"] for x in gone)))
    door(line=NEW_SHELL_DOOR)


DOOR = hinted("next: sk awaken -- give this machine a personality and a look")
# setup's own shell has no spark on its PATH yet, so its line says where
NEW_SHELL_DOOR = hinted("next, in a new shell: sk awaken -- give this machine a personality and a look")
OFFERED = os.path.join(STATE_DIR, "awaken-offered")


def door(once=False, line=DOOR):
    """The one suggestion the living layer makes before it is asked for:
    printed while this machine is not awakened. once=True (spark update)
    prints it a single time ever, at a terminal, and marks it offered in
    the state dir; setup prints it every run, and marks it offered too,
    so an update after this setup does not say it again."""
    try:
        from . import look
        if look.awake():
            return False
    except Exception:       # noqa: BLE001 -- a suggestion is never a reason to fail
        return False
    if once and (os.path.exists(OFFERED) or not sys.stdout.isatty()):
        return False
    say(line)
    try:
        os.makedirs(os.path.dirname(OFFERED), mode=0o700, exist_ok=True)
        os.close(vault.open_private(OFFERED, os.O_WRONLY | os.O_CREAT | os.O_APPEND))
    except OSError:
        pass
    return True


# get shows the warning first, then the selected program's terms.
NOTICE_ID = "AGPL-3.0-only"
NOTICE = ("* sk code is AGPL-3.0-only with no warranty -- see LICENSE",
          "* a model can be wrong -- read a command before you run it")
NOTICE_QUESTION = "go on"
NOTICED = os.path.join(STATE_DIR, "notice-shown")


def notice(ask=False, shown=False):
    """The notice, once per license on this machine: the two lines, then with
    ask (setup at a terminal, no --yes) the one question -- a no prints
    `* nothing changed` and returns False, nothing written. Shown
    without a question, or answered yes, it is marked in the state dir
    and never printed again. spark update calls it bare. shown: `get`
    printed the lines a moment ago (SPARK_NOTICE_SHOWN), so setup asks
    only the question, and a no names how to come back to the clone."""
    marker = (NOTICE_ID + "\n").encode()
    try:
        # Older versions left this marker empty. It does not acknowledge
        # a later change of terms.
        with os.fdopen(os.open(NOTICED, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
            if f.read(len(marker) + 1) == marker:
                return True
    except OSError:
        pass
    if not shown:
        for line in NOTICE:
            say(line)
    if ask:
        if not _consent(NOTICE_QUESTION):
            say("* nothing set up -- %s setup when you are ready" % _tilde(os.path.join(REPO, "bin", "spark"))
                if shown else "* nothing changed")
            return False
    if ask or not shown:
        say()
    try:
        os.makedirs(os.path.dirname(NOTICED), mode=0o700, exist_ok=True)
        vault.write_private(NOTICED, marker)
    except OSError:
        pass
    return True


def _tilde(path):
    return "~" + path[len(HOME):] if path.startswith(HOME + os.sep) else path


VOICE_QUESTION = "read aloud to you (for low vision)"


def _voice_question(cfg, yes):
    """One question, default no, before any awaken: the clear voice. Not
    asked when SPARK_VOICE is already set, or nobody is there to answer."""
    global ASKED
    if yes or os.environ.get("SPARK_VOICE") or "SPARK_VOICE" in cfg.spark_file:
        return False
    ASKED = True
    return question(VOICE_QUESTION, "no").lower() in ("y", "yes")


def _voice(want):
    """The answer acted on, last: `spark voice clear` (its download, its
    screen reader rule)."""
    if want:
        from . import voice
        say()
        return voice.cmd_voice(["clear"])
    return 0


KEYS_QUESTION = "add the keys"
KEYS_NO = hinted("* no key added -- sk keys on adds them")


def _keys(cfg, yes):
    """The keys spark can add to this user's shell, what each replaces
    there, then one question, default yes. The rc line is added either
    way. Not asked when keys.env already has a KEYS= line, the rc file
    already has the line, the shell has no prompt line, or nobody is
    there to answer. Returns None when not asked, else True for a no:
    nothing is written here -- _write records the answer in keys.env
    with the other writes."""
    global ASKED
    from . import keys
    shell = site.login_shell()
    state, path = site.rc_hook_state(shell)
    if yes or "KEYS" in config.parse_env(keys.KEYS_ENV) or state == "hook" or not path:
        return None
    ASKED = True
    say("* sk adds one line to ~%s: PATH, TAB completion, ? words" % path[len(HOME):])
    say("   and the row above the prompt. It can also add these keys to %s:" % shell)
    for _, key, does, old in keys.rows(shell):
        say(("   %-7s %-36s %s" % (key, does, "replaces " + keys.plain(old) if old else "")).rstrip())
    held = [k for k, _ in keys.wrapped(shell)]
    say("   %s and %s stay as they are" % (", ".join(held[:-1]), held[-1]))
    if any(key.startswith("Esc") for _, key, _, _ in keys.rows(shell)):
        say("   with the keys, " + keys.ESC_WAIT)
    say(hinted("   sk keys moves one, or turns them all off"))
    if question(KEYS_QUESTION, "yes").lower() in ("y", "yes"):
        return False
    say(KEYS_NO)
    return True


USE_IT = "use it, and download no model"
# llama-server's own default port is 9931 since b11960 (8080 before, which
# SPARK_PORT's default still is): a stock server started with no --port
# listens there, so setup looks on both, SPARK_PORT first
ENGINE_PORTS = (9931,)


def _own_url(cfg):
    """The URL of a llama-server of the user's on this machine, or "":
    SPARK_PORT first, then ENGINE_PORTS. A spark machine's page there is
    not one, and on SPARK_PORT neither is spark's own engine."""
    for port in (cfg.port,) + tuple(p for p in ENGINE_PORTS if p != cfg.port):
        url = "http://127.0.0.1:%d" % port
        if wire.health(url) != "ok" or wire.forge_health(url, cfg=cfg) is not None:
            continue
        if port == cfg.port and engine.own_pids(cfg):
            continue
        return url
    return ""


def _joining(yes):
    """This box shares an engine; join it? Default yes (it is the point of a
    shared box, and running your own would need root a joining user lacks)."""
    if yes:
        return True
    say("* this machine shares its model")
    return question(USE_IT, "yes").lower() in ("y", "yes")


def _engine_probe(cfg, url, demo=True):
    """`--engine URL` asked before anything is written: a spark machine
    there is `spark client URL`'s to join (it holds the accounts, so
    none is made here), and a URL nothing answers at is no engine."""
    fh = wire.forge_health(url, cfg=cfg)
    if isinstance(fh, dict):
        if not demo:
            raise Abort(hinted("this is an sk machine -- sk client URL"), 2)
        raise Abort(hinted("%s is an sk machine -- sk client %s") % (url, url), 2)
    if fh == "down" or wire.health(url) not in ("ok", "loading"):
        if not demo:
            raise Abort("no answer -- start your llama-server first", 2)
        raise Abort("no answer from %s -- start your llama-server first" % url, 2)


def _own_engine(cfg, name, user, opts, yes, voice, keys_off=None):
    """The user's own llama-server: `--engine URL` (_parse checked its
    shape, _run probed it), or at a terminal one that answers on this
    machine's SPARK_PORT or llama-server's own default port (_own_url)
    and is not spark's, with no model chosen yet
    and no shared engine here -- asked once. The join's rc when it is
    used, None when setup goes on as before."""
    global ASKED
    url = opts["engine"]
    if url is None:
        if (yes or opts["model"] is not None or "SITE_AI_MODEL" in os.environ or "SITE_AI_MODEL" in cfg.site_file
                or os.access(SHARE_TOKEN, os.R_OK)):
            return None
        url = _own_url(cfg)
        if not url:
            return None
        ASKED = True
        say("* a llama-server of yours answers at %s" % url if opts.get("demo", True) else "* your server is answering")
        if question(USE_IT, "yes").lower() not in ("y", "yes"):
            return None
    return _join(name, user, opts, yes, voice, url, keys_off)


def _join(name, user, opts, yes, voice=False, own="", keys_off=None):
    """The userspace join: a client of this box's shared engine. No model,
    no console, no units, no sudo -- only this user's ~/.config and
    ~/.local/state, and their own sealed account. Mirrors spark client.
    `own` is the user's own llama-server instead (_own_engine): the same
    shape, with no shared token."""
    url = own
    if not url:
        from . import bounded
        try:
            with bounded.regular(SHARE_URL, nofollow=True) as f:
                raw = f.read(2050)
            if len(raw) > 2049:
                raise Abort("invalid engine address", 2)
            url = raw.decode("utf-8").removesuffix("\n")
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            raise Abort("cannot read the shared engine address", 2)
    if not url:
        default = config.load().loopback_url()
        url = default if yes else question("its address", default)
    if not _valid_url(url):
        raise Abort("invalid engine address", 2)
    say()
    _step(2)
    _write(name, user, "none", keys_off, opts["demo"])                    # SITE_AI_MODEL=none
    site.set_keys(_quiet=True, SITE_PEER_AI_URL=url)
    if own:
        # what the peer is, recorded before the account is made: its
        # token must never ride a request to the user's own server
        wire.forget_peer()
        wire.note_peer(config.load(), url, "engine")
        if opts["demo"]:
            say("ok     engine       %s, your own llama-server" % url)
    else:
        site.set_keys(_file=SPARK_ENV, _quiet=True, SPARK_API_KEY_FILE=SHARE_TOKEN)
        if opts["demo"]:
            say("ok     join         %s, the shared model" % url)
    _account(user, yes, opts["demo"] and not opts.get("ui"))
    return _finish(config.load(), opts, voice, remote=True)


STEPS = ("choose your settings", "save your choices", "set up sk", "check this machine")


def _step(n):
    say("* step %d of %d -- %s" % (n, len(STEPS), STEPS[n - 1]))


def _shown(cfg, opts, voice, remote, local):
    """_finish behind the screens or the rows of wizard.Steps: the same
    work, the voice before the check, every line kept in the log."""
    from . import check, progress
    from . import voice as voicemod
    ui, waiting = opts["ui"], ""
    _keep_off(opts, remote)
    with tempfile.TemporaryDirectory(prefix="spark-setup-") as tmp:
        with wizard.moving("packages", page=ui.page) if ui.drawn else contextlib.nullcontext():
            plan = [] if os.environ.get("SPARK_NO_APPLY") else _plan()
        try:
            downloads = progress.planned(cfg, plan, tmp)
        except ValueError as e:
            raise Abort(str(e)) from e
        if not remote:
            waiting = _sudo(plan, not ui.asks, every=ui.asks)
        ui.begin(downloads, ui.model_said if local or remote else "", voice)
        rc = site.apply([], settings_saved=True, setup_tmp=tmp, setup_quiet=not opts["demo"], on_stage=ui.go)
    if rc:
        return rc
    if waiting:
        todo = hinted("still to install: %s -- %s, then sk setup again") % (waiting, packages.install_line(waiting.split()))
        ui.over("packages", ui.page.w("below") if ui.drawn else todo, bad=True)
        if ui.drawn:
            ui.left.append(todo)
    ui.go("read-aloud" if voice else "check")
    if voice:
        gone = {x["name"]: x["size"] for x in voicemod.missing()}
        total = sum(gone.values())
        ui.fetching([(total, lambda: total - sum(x["size"] for x in voicemod.missing()) + voicemod.partial())])
        if _voice(voice):
            rc = 1
            ui.over("read-aloud", ui.page.w("below") if ui.drawn else hinted("not set up -- sk voice clear"), bad=True)
            if ui.drawn:
                ui.left.append(ui.page.w("read-aloud") + hinted(": {sk voice clear}"))
    ui.go("check")
    ui.ready = True
    # as chosen, or an earlier install whose servers were off: apply starts none
    ui.off = local and config.load().service != "auto"
    if ui.off and ui.drawn:
        ui.left.append(ui.page.w("start"))
    if os.environ.get("SPARK_NO_APPLY") and not opts["demo"]:
        return rc
    silent = False
    if opts["serve"] and (local or remote or cfg.prefer_url):
        cfg = config.load()
        up = 0
        if local and not os.environ.get("SPARK_NO_APPLY") and cfg.service != "auto":
            up = 1          # serving is off: nothing to ask
        elif local and not os.environ.get("SPARK_NO_APPLY"):
            up = _start(cfg, False)
            if up:
                ui.ready, rc, silent = False, up, True
        if not up and opts["demo"]:
            silent = not _first_question(cfg)
            ui.speed = int((session.last_turn() or {}).get("tg_tps") or 0) if not silent else 0
    left = []
    if not os.environ.get("SPARK_NO_APPLY"):
        ctx = check.Ctx(fresh=True)
        rows = check.run_rows(ctx)
        if not os.environ.get("SPARK_NO_REFRESH"):
            check.write_snapshot(ctx, rows)
        # a new terminal has the shell's part, as the last page says, and
        # no model is what the person chose
        left = [r.status for r in check.needs_you(rows) if r.value != "no shell has it yet"
                and not (r.name == "ai" and not (local or remote or cfg.prefer_url))]
    if silent:
        ui.over("check", ui.page.w("silent"), bad=True)
    elif left:
        ui.over("check", ui.page.w("look", len(left)), bad=check.FAIL in left)
    else:
        ui.over("check", ui.page.w("speed", ui.speed) if ui.speed else "")
    return rc


def _keep_off(opts, remote):
    """--no-serve, saved before apply: the service manager can start both
    servers while it runs."""
    if not opts["serve"] and not remote:
        site.set_keys(_file=SPARK_ENV, _quiet=True, SPARK_SERVICE="none", SPARK_FORGE="off")
        os.environ.update(SPARK_SERVICE="none", SPARK_FORGE="off")


def _finish(cfg, opts, voice, remote=False, local=False):
    if opts.get("ui"):
        return _shown(cfg, opts, voice, remote, local)
    _step(3)
    _keep_off(opts, remote)
    waiting = ""
    with tempfile.TemporaryDirectory(prefix="spark-setup-") as tmp:
        from . import progress
        plan = [] if os.environ.get("SPARK_NO_APPLY") else _plan()
        try:
            downloads = progress.planned(cfg, plan, tmp)
        except ValueError as e:
            raise Abort(str(e)) from e
        if not remote:
            waiting = _sudo(plan, opts["yes"] or not sys.stdin.isatty())
        with progress.watch(downloads):
            rc = site.apply([], settings_saved=True, setup_tmp=tmp, setup_quiet=not opts["demo"])
        if not rc:
            for item in downloads:
                item.finish()
    if waiting:
        say(hinted("todo   packages     still to install: %s -- %s, then sk setup again")
            % (waiting, packages.install_line(waiting.split())))
    if rc:
        return rc
    if not local and not remote:
        say(hinted("* no model chosen -- sk model NAME, or sk client URL"))
    if opts["serve"] and (local or remote or cfg.prefer_url):
        cfg = config.load()
        if local and not os.environ.get("SPARK_NO_APPLY"):
            if cfg.service != "auto":
                say(hinted("* serving is off -- sk serve on starts the engine and page"))
                opts["demo"] = False
            else:
                rc = _start(cfg, opts["demo"])
        if not rc and opts["demo"]:
            _first_question(cfg)
    if not rc:
        rc = _voice(voice)
    _step(4)
    if not os.environ.get("SPARK_NO_APPLY"):
        from . import check
        ctx = check.Ctx(fresh=True)
        rows = check.run_rows(ctx)
        if not os.environ.get("SPARK_NO_REFRESH"):
            check.write_snapshot(ctx, rows)
        for line in check.first_run_summary(rows):
            say(line)
    if opts["demo"]:
        _closing()
    return rc


def _offers(cfg, opts, rows):
    """What the model row goes through, and where it starts: this
    machine's shared model or the user's own server when one is there,
    the models that fit, then none. [(choice, what is shown)]; a choice
    is a name for SITE_AI_MODEL, or `own` or `shared`."""
    out, url = [], opts["engine"] or ""
    named = opts["model"] or ("" if url else os.environ.get("SITE_AI_MODEL") or cfg.site_file.get("SITE_AI_MODEL", ""))
    if named not in ["", "auto", "none"] + [r["name"] for r in rows]:
        raise Abort("no model named %s -- one of: auto none %s"
                    % (named, " ".join(r[0] for r in config.auto_rows(config.model_tables()))), 2)
    if url:
        return [("own", "own")], 0, url
    if not named and os.access(SHARE_TOKEN, os.R_OK) and not os.path.exists(TOKEN_FILE):
        out.append(("shared", "shared"))
    elif not named and opts["ask"]:
        url = _own_url(cfg)
        if url:
            out.append(("own", "own"))
    start = 0 if out else None
    for r in rows:
        pick = r["role"] == "spark"
        if not (r["fits"] or pick or r["name"] == named):
            continue
        if start is None and (r["name"] == named or pick and named in ("", "auto")):
            start = len(out)
        out.append(("auto" if pick and named == "auto" else r["name"], r))
    out.append(("none", "none"))
    return out, len(out) - 1 if start is None or named == "none" else start, url


def _guided(cfg, opts, yes):
    """Setup on the screens of wizard.py, or as rows in a pipe. The choices
    first, all of them written after the person's [ENTER]; then the work,
    its lines in setup.log."""
    from . import cli, keys as keysmod
    from . import voice as voicemod
    drawn = wizard.able() and not opts["quiet"]
    page = wizard.Page(wizard.language(opts["lang"]) if drawn else "en")
    opts["ask"] = drawn and not yes
    rows = [dict(r, base=config.unverified_builtin(m)) for r, m in zip(modeltab.model_rows(cfg), config.model_tables())]
    offers, start, url = _offers(cfg, opts, rows)
    shell = site.login_shell()
    _, rc_path = site.rc_hook_state(shell)
    gone = voicemod.missing()
    can_speak = bool(voicemod.player()) and all(x["url"] for x in gone) and not voicemod.screen_reader()
    if "read-aloud" in opts["with"] and not can_speak:
        raise Abort("no sound player, no voice for this machine, or a screen reader is on: leave read-aloud out", 2)
    speaks = voicemod.mode(cfg) == "clear"
    keys_set = config.parse_env(keysmod.KEYS_ENV).get("KEYS")
    want = {"models": [shown for _, shown in offers], "model": start, "rc": _tilde(rc_path) if rc_path else "",
            "keys": (keys_set != "off" and "keys" not in opts["without"] or "keys" in opts["with"]) if rc_path else None,
            "voice": (speaks and "read-aloud" not in opts["without"] or "read-aloud" in opts["with"]) if can_speak else None,
            "voice_mb": voicemod._mb(sum(x["size"] for x in gone)), "root": not IS_MAC,
            "machine": opts["name"] or cfg.name, "you": opts["user"] or cfg.user}
    if drawn:
        cli.banner(page.w("about"), page.w("license"))
        say()
        if opts["ask"] and not (opts["lang"] or wizard.pick_language(page)) or opts["ask"] and not wizard.choose(page, want, _valid_name):
            say(page.w("nothing"))
            return 0
    for label, key in (("this machine's name", "machine"), ("your name", "you")):
        if not _valid_name(want[key]):
            raise Abort("%s: no shell syntax in a value" % label, 2)
    notice(shown=True)
    choice, model = offers[want["model"]]
    voice = bool(want["voice"]) and not speaks
    hush = speaks and want["voice"] is False or "read-aloud" in opts["without"] and voicemod.mode(cfg) != "off"
    if not drawn and not opts["quiet"]:
        wizard.rows_before(model, voice)
    # a person at the keys can type the password; --yes in a pipe never waits for one
    ui = wizard.Steps(page, drawn, opts["quiet"])
    ui.asks = drawn and sys.stdin.isatty()
    ui.model_said = wizard.model_lines(page, model)[0] if page.cols >= 80 or not isinstance(model, dict) \
        else wizard.model_lines(page, model)[0].rsplit(", ", 1)[0]
    opts["ui"] = ui
    # KEYS is written when it changes; unset, the keys are on
    keys_off = None
    if want["keys"] is not None and want["keys"] != (keys_set != "off"):
        keys_off = not want["keys"]
    log, rc = io.StringIO(), 1
    fresh = not users_account()
    path = os.path.join(STATE_DIR, "setup.log")
    try:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            if hush:
                voicemod.cmd_voice(["off"])
            if choice in ("own", "shared"):
                rc = _join(want["machine"], want["you"], dict(opts, yes=True), True, voice, url if choice == "own" else "", keys_off)
            else:
                _write(want["machine"], want["you"], choice, keys_off, opts["demo"])
                if choice != "none":
                    _account(want["you"], True, False)
                rc = _finish(config.load(), opts, voice, local=choice != "none")
    finally:
        if rc:
            ui.fail()
        ui.end()
        try:
            os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
            vault.write_private(path, log.getvalue().encode())
        except OSError:
            pass
    ui.left[:0] = [line for line in log.getvalue().splitlines() if line.startswith("todo ")]
    account = fresh and users_account()
    ui.left += [page.w(key) if drawn else line for key, line in _card_lines(opts, choice)]
    if not ui.ready:
        tail = [line for line in log.getvalue().splitlines() if line.strip()][-12:]
        say("\n" + "\n".join("  " + line for line in tail) if drawn else "\n".join(tail))
        return rc
    if drawn:
        from . import users
        left = users.legacy_threads()
        if left:
            ui.left.append(page.w("old-threads", left))
        wizard.finish(page, ui, "none" if choice == "none" else model, voice, _tilde(path), account, opts["demo"])
    else:
        for line in ui.left:
            say(line)
        if opts["demo"] and not opts["quiet"]:
            wizard.rows_after(choice, account, ui.off)
    return rc


def users_account():
    from . import users
    return bool(users.account()[0])


def _count_card(cfg, opts):
    """A first setup counts an NVIDIA card's memory and keeps it in
    site.env. An installation that is there already stays as it is."""
    if "SITE_AI_MODEL" in cfg.site_file or engine.engine_bin(cfg) or cfg.has("SITE_CARD_MIB"):
        return cfg
    mib = engine.nvidia_mib()
    opts["card_silent"] = mib < 0
    if engine.card_choice(cfg, mib):
        os.environ["SITE_CARD_MIB"] = str(mib)
    return cfg


def _card_lines(opts, choice):
    """What setup's end says of a graphics card that did not answer."""
    if engine.card_is_off(config.load()):
        return [("card-off", hinted("todo   gpu          %s: sk serve off; then sk serve on" % engine.NO_CARD))]
    if opts.get("card_silent") and choice not in ("none", "own", "shared"):
        return [("card-silent", hinted("todo   gpu          " + engine.SILENT_CARD))]
    return []


def _run(opts):
    from . import cli
    yes = opts["yes"] or not sys.stdin.isatty()
    cfg = _count_card(config.load(), opts)
    if opts["engine"] is not None:
        _engine_probe(cfg, opts["engine"], opts["demo"])
    if wizard.able() or not sys.stdout.isatty() or opts["quiet"] or yes and not wizard.drawn():
        return _guided(cfg, opts, yes)
    if opts["demo"]:
        cli.cmd_ver([])
        say()
    _step(1)
    if not notice(ask=not yes, shown=os.environ.get("SPARK_NOTICE_SHOWN") == NOTICE_ID):
        return 0
    name = _decide(cfg, "SITE_NAME", opts["name"], cfg.name, "this machine's name", yes)
    user = _decide(cfg, "SITE_USER", opts["user"], cfg.user, "your name", yes)
    # a shared engine already runs on this box (spark serve share on) and this user
    # has no server of their own: join it -- no model to download, no root
    told = opts["with"] + opts["without"]        # a part named on the line is not asked about
    voice = "read-aloud" in opts["with"] if "read-aloud" in told else _voice_question(cfg, yes)
    keys_off = "keys" not in opts["with"] if "keys" in told else _keys(cfg, yes)
    if "read-aloud" in told and not voice:
        from . import voice as voicemod
        if voicemod.mode(cfg) != "off":
            voicemod.cmd_voice(["off"])
    own = _own_engine(cfg, name, user, opts, yes, voice, keys_off)
    if own is not None:
        return own
    if os.access(SHARE_TOKEN, os.R_OK) and not os.path.exists(TOKEN_FILE) and _joining(yes):
        return _join(name, user, opts, yes, voice, keys_off=keys_off)
    if ASKED:
        say()          # one blank line after the questions; none when there were none
    default = _table(cfg, quiet=yes and not opts["demo"])
    model = _model(cfg, opts, default, yes)
    if model == "auto" and not cfg.model:
        pick = engine.chosen_rows(cfg)["spark"]
        if pick and config.unverified_builtin(pick):
            _announce_license([pick], pick[0])
    say()
    _step(2)
    _write(name, user, model, keys_off, opts["demo"])
    if model == "none":
        # no brain here yet, so no account yet: a box mints its own on the
        # first thread write (spark model NAME), and a client of a FORGE
        # logs in with a token minted THERE -- a client never mints, the
        # FORGE it answers from is the account authority
        say(hinted("skip   account      no model here -- on a client: sk user login NAME"))
    else:
        _account(user, yes, opts["demo"])
    rc = _finish(config.load(), opts, voice, local=model != "none")
    for _, line in _card_lines(opts, model):
        say(line)
    return rc


def main(args):
    if args and args[0] in ("-h", "--help", "help"):
        say(USAGE.rstrip())
        return 0
    try:
        return _run(_parse(args))
    except Abort as e:
        say("%s setup -- %s" % (MARK, e))
        return e.code
    except wire.BrainError as e:
        say("%s setup -- %s" % (MARK, e.hint))
        return 1

    except KeyboardInterrupt:
        say()
        return 130
