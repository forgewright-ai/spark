# spark.uninstall -- `spark uninstall`: take spark off this machine.
#
# Everything spark made goes: the units, the look an older spark
# painted (handback.py, the one undo), the rc line, the engine and the
# models, the state, the links, the clone.
# What is yours stays -- the soul and its personality, the memory, the
# sealed users' stores (and the account keys that open them), your
# models.env, your themes, privacy-terms -- unless --purge. The packages
# spark installed are a question. The plan prints first (bootstrap's row
# shape), then the typed word `yes` (spark do's danger shape); --dry-run
# shows only.
#
# Order matters (the traps): the one bootstrap pass -- headless undone
# through its own rows first, so bootstrap does not skip them -- runs
# BEFORE anything is removed; nothing calls bootstrap or check.refresh
# after that (each would put things back).
# Root steps try sudo and become a `todo` row naming the command when it
# refuses; the clone goes last, only when it is the default clone and
# clean.

import os
import pwd
import re
import shutil
import sys

from . import (BIN_DIR, CONFIG_DIR, DATA_DIR, FORGE_PID, FORGE_URL_FILE, HOME, IS_MAC, MARK, REPO, STATE_DIR,
               VAR_SERVICE, config, init_shape, is_wsl, run, say)
from . import lifecycle
from . import handback
from . import packages as pkg

USAGE = """%s uninstall -- remove spark: shows the plan, then asks

  spark uninstall              show the plan, then ask you to type yes
  spark uninstall --dry-run    show the plan, change nothing
  spark uninstall --yes        no question (or SPARK_YES=1)
  --purge                      also your soul, memory, users and word list
  --packages | --keep-packages remove or keep the packages spark installed
                               (asked at a terminal, else kept)

  A few things stay (like the hostname); spark prints how to undo each.
  The clone goes only when it is ~/.spark and has no changes.
""" % MARK

KEEP_CONFIG = ("soul", "personality", "memory", "models.env", "themes", "privacy-terms")
KEEP_STATE = ("users", "account", "account-key")
# faces and voice (the voice it kept) are spark awaken's, and words the
# file an older awaken wrote (the state's look, news, news-seen and
# loads.json go with the whole state dir); the personality is the soul's
SPARK_CONFIG = ("site.env", "spark.env", "keys.env", "theme.env", "console-colors", "console-colors.rgb", "check.log",
                "words", "faces", "voice")
SV_UNITS = ("forge", "serve", "check")            # runit: ~/.config/spark/sv/spark-<unit>, the same three
ETC_SV = os.environ.get("SPARK_ETC_SV", "/etc/sv")    # runit's service definitions (bootstrap's seam too)
SV_USER = re.compile(r"^[a-z_][a-z0-9_-]*$")      # a user name that may ride in a root path (bootstrap's rule)
SV_MARK = "rendered by spark bootstrap.sh"        # what marks /etc/sv/runsvdir-USER/run as spark's
RC_CANDIDATES = (".bashrc", ".zshrc", ".bash_profile", ".zprofile")


class Ctx(handback.Ctx):
    """handback's row and root (one shape for both), plus the plan's own."""

    def __init__(self, dry, purge, packages):
        super(Ctx, self).__init__(dry)
        self.purge, self.packages = purge, packages
        self.cfg = config.load()
        self.kept = []          # paths that stayed on purpose
        self.freed = 0          # bytes the data dir held

    def remove(self, what, path, detail=None):
        """Remove a file, a link or a tree the user's way (no root)."""
        detail = detail or _tilde(path)
        if not os.path.lexists(path):
            return False
        if self.dry:
            self.row("would", what, detail)
            return True
        if os.path.islink(path) or not os.path.isdir(path):
            os.remove(path)
        else:
            shutil.rmtree(path, ignore_errors=True)
        self.row("ok", what, detail)
        return True


def _tilde(path):
    for home in (HOME, os.path.realpath(HOME)):
        if path.startswith(home + "/"):
            return "~" + path[len(home):]
    return path


def _spark_link(path):
    from . import site
    return site._spark_link(path)


def _rmdir_empty(path):
    try:
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)
    except OSError:
        pass


# ---------------------------------------------------------------- the steps
def step_bootstrap_undo(ctx):
    """The one bootstrap pass: headless undone through its own rows, the
    key flipped first. Before anything is removed."""
    from . import site
    if not ctx.cfg.headless:
        ctx.row("skip", "undo", "headless was never on")
        return
    if ctx.dry:
        ctx.row("would", "undo", "headless off (sudo)")
        return
    site.set_keys(_quiet=True, SITE_HEADLESS="no")
    os.environ["SPARK_HEADLESS_UNDO"] = "1"
    rc = site.apply(["handback", "sleep", "lid", "daemons", r"spark\.(serve|forge|check)"], stream=True)
    if rc == 0:
        ctx.row("ok", "undo", "headless off")
        return
    # The undo is the one root step that runs bootstrap rather than a
    # command of its own -- it is bootstrap that knows how to unmask sleep
    # and drop the lid file. So the remedy has to be "run ./bootstrap.sh",
    # and the clone has to still be there to run: step_clone reads this.
    ctx.undo_pending = True
    ctx.row("todo", "undo", "headless is still on (no sudo) -- cd %s && ./bootstrap.sh" % _tilde(REPO))


def step_services(ctx):
    """Stop the FORGE and the server, disable every unit and timer, drop the
    unit files. Nothing of spark's runs after this."""
    from . import engine        # never forgeserve: its import writes the version cache
    cfg = ctx.cfg
    # A client transition may have saved its settings but failed before
    # detaching the timer. Never hand a scheduled command to a restored tool.
    if IS_MAC:
        for unit in ("forge", "serve", "check"):
            name = engine.unit_name(unit)
            if engine.service_domain(cfg, unit) == "system":
                ctx.root(unit, ["launchctl", "bootout", "system/" + name], "%s stopped" % name)
                ctx.root(unit, ["rm", "-f", "/Library/LaunchDaemons/%s.plist" % name], "/Library/LaunchDaemons/%s.plist removed" % name)
            target = "gui/%d/%s" % (os.getuid(), name)
            plist = os.path.join(HOME, "Library", "LaunchAgents", name + ".plist")
            if not ctx.dry and os.path.isfile(plist):
                run(["launchctl", "bootout", target], timeout=20)
            if os.path.exists(plist):
                ctx.remove(unit, plist, "%s stopped, %s removed" % (name, _tilde(plist)))
            elif not ctx.dry:
                ctx.row("ok", unit, "%s not loaded" % name)
    elif init_shape() == "runit":
        # Keep down in place across runsvdir rescans. Stop all supervised
        # services before removing even one script or unlinking a supervisor.
        svdir = os.path.join(CONFIG_DIR, "sv")
        for unit in SV_UNITS:
            d = engine.service_dir(unit)
            if not os.path.isdir(d):
                continue
            if ctx.dry:
                ctx.row("would", "units", "%s stopped, %s removed" % (engine.unit_name(unit), _tilde(d)))
                continue
            lifecycle.stop_runit(unit)
        supervisor_stopped = _runit_root(ctx)
        if not ctx.dry:
            for unit in SV_UNITS:
                d = engine.service_dir(unit)
                if not os.path.isdir(d):
                    continue
                if (not supervisor_stopped and os.path.lexists(os.path.join(d, "supervise"))
                        and engine.svctl(["exit", d])[0]):
                    raise ValueError("could not exit supervisor -- inspect " + d)
                for rel in ("run", "finish", "log/run", "down"):
                    path = os.path.join(d, rel)
                    if os.path.isfile(path):
                        os.unlink(path)
                for rel in ("log/supervise", "log", "supervise", ""):
                    _rmdir_empty(os.path.join(d, rel))
                detail = "scripts removed, other files kept" if os.path.exists(d) else "removed"
                ctx.row("ok", "units", "%s %s" % (_tilde(d), detail))
            _rmdir_empty(svdir)
    else:
        for name in lifecycle.UNITS:
            if lifecycle.detach(name, ctx.dry):
                ctx.row("would" if ctx.dry else "ok", "units", "%s stopped, %s removed" %
                        (name, _tilde(str(lifecycle.USER / name))))
    # whatever still runs under a pidfile or the port, ours -- the pid
    # file's pid only when its command line is the page's server (a pid
    # long since reused by another program is not signalled)
    if not ctx.dry and not cfg.client:
        pid = engine.pid_of(FORGE_PID, engine.FORGE_MARKS)
        if pid:
            engine.terminate([pid])
            left = engine.wait_gone([pid], 10)
            if left:
                engine.terminate(left, force=True)
        pids = engine.own_pids(cfg)          # never a llama-server spark did not start
        if pids:
            engine.terminate(pids)
            left = engine.wait_gone(pids, 15)
            if left:
                engine.terminate(left, force=True)
        for p in (FORGE_URL_FILE, FORGE_PID):
            try:
                os.remove(p)
            except OSError:
                pass
        engine.forget()
        ctx.row("ok", "processes", "the page and the engine stopped")
    launchd = os.path.join(CONFIG_DIR, "launchd")
    if IS_MAC and not os.path.islink(launchd):
        for unit in ("check", "serve", "forge"):
            ctx.remove("launchd", os.path.join(launchd, "spark.%s.plist" % unit))
        if not ctx.dry:
            _rmdir_empty(launchd)


def foreign_svdir(text):
    """The directory a runsvdir-USER of your own supervises: the last word
    of its `runsvdir` line, quotes off, `$HOME` spelled out (bootstrap
    reads it the same way). '' when it cannot be read (a space or a quote
    left in it). Pure."""
    line = next((l for l in reversed(text.splitlines()) if "runsvdir" in l), "")
    word = (line.split() or [""])[-1].strip("\"'").replace("$HOME", HOME)
    return word if word and not re.search(r"[\s\"']", word) else ""


def _runit_root(ctx):
    """The user's runsvdir service (/etc/sv/runsvdir-USER, linked into
    /var/service): spark's to remove when bootstrap recorded writing it
    (state/made), else a todo naming both paths. A runsvdir-USER of your
    own keeps running; only spark's three links in its directory go."""
    user = pwd.getpwuid(os.getuid()).pw_name
    if not SV_USER.match(user):
        return
    root_sv = os.path.join(ETC_SV, "runsvdir-" + user)
    link = os.path.join(VAR_SERVICE, "runsvdir-" + user)
    try:
        with open(os.path.join(root_sv, "run"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return
    if SV_MARK not in text:
        d = foreign_svdir(text)
        for unit in SV_UNITS:
            p = os.path.join(d, "spark-" + unit) if d else ""
            if p and os.path.islink(p) and os.readlink(p) == os.path.join(CONFIG_DIR, "sv", "spark-" + unit):
                ctx.remove("units", p, "%s unlinked from your runsvdir-%s" % (_tilde(p), user))
        return
    if os.path.lexists(link) and (not os.path.islink(link) or os.readlink(link) != root_sv):
        raise ValueError("unrecognized supervisor link -- inspect " + link)
    if "runsvdir" not in _made():
        ctx.row("todo", "supervisor", "spark did not record writing %s -- inspect it and %s" % (root_sv, link))
        return
    # Leave any local files, including extra controls, intact. Never delete
    # the service definition unless the supervisor is confirmed down.
    removed = ctx.root("supervisor", ["sh", "-ec", """
        sv -w 60 stop "$1"
        case $(sv status "$1") in down:*) ;; *) exit 1 ;; esac
        rm -f "$2" "$1/run" "$1/control/t"
        rmdir "$1/control" "$1" 2>/dev/null || :
    """, "spark", root_sv, link], "runsvdir-%s stopped, link and scripts removed" % user,
        "inspect %s and %s before retrying" % (root_sv, link))
    if not ctx.dry and not removed:
        raise ValueError("could not confirm supervisor shutdown -- inspect " + root_sv)
    return removed


def step_look(ctx):
    """What an older spark left in the way: a pre-v1.10 install's plugin
    links (the micro bootstrap row's twin)."""
    plug = os.path.join(HOME, ".config", "micro", "plug", "spark")
    if _spark_link(os.path.join(plug, "spark.lua")):
        if ctx.dry:
            ctx.row("would", "micro", "spark's old plugin links removed, bindings.json back")
        else:
            for f in ("spark.lua", "repo.json", os.path.join("help", "spark.md")):
                p = os.path.join(plug, f)
                if os.path.islink(p):
                    os.remove(p)
            _rmdir_empty(os.path.join(plug, "help"))
            _rmdir_empty(plug)
            b = os.path.join(HOME, ".config", "micro", "bindings.json")
            if os.path.islink(b):
                os.remove(b)
                if os.path.isfile(b + ".bak"):
                    os.rename(b + ".bak", b)
            ctx.row("ok", "micro", "spark's old plugin links removed")


def rc_tracked(path):
    """The file a symlinked rc path points at when that file holds the
    spark line and sits inside a git work tree (a `.git` in a directory
    above it): another project's tracked file, never rewritten from
    here. '' for anything else."""
    from . import site
    if not os.path.islink(path) or site._spark_link(path) or not os.path.isfile(path):
        return ""
    real = os.path.realpath(path)
    try:
        with open(real, "rb") as f:
            if site.RC_MARKER.encode() not in f.read():
                return ""
    except OSError:
        return ""
    d = os.path.dirname(real)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return real
        up = os.path.dirname(d)
        if up == d:
            return ""
        d = up


def tracked_line(target):
    """The one line said for an rc link left alone (rc_tracked): the
    file it points at, by name."""
    return "! %s is in a git repository -- take spark's line out there" % _tilde(target)


def strip_rc_line(path):
    """Remove the marked spark line (and the blank line bootstrap put before
    it) from an rc file; True when a line went. A symlinked rc file is
    followed, as bootstrap's append follows it: the file it points at
    loses the line and the link stays. Two links are never followed: one
    into the repository (spark's own file), and one into a git work tree
    (rc_tracked: the caller says where the line is). Bytes in, bytes
    out: every other byte of the file stays as it was, through a temp
    file renamed over the target."""
    from . import site
    if site._spark_link(path) or not os.path.isfile(path) or rc_tracked(path):
        return False
    path = os.path.realpath(path)
    with open(path, "rb") as f:
        lines = f.read().split(b"\n")
    marker = site.RC_MARKER.encode()
    keep = []
    for line in lines:
        if marker in line:
            if keep and keep[-1] == b"":
                keep.pop()
            continue
        keep.append(line)
    if keep == lines:
        return False
    data = b"\n".join(keep)
    import tempfile
    try:
        fd, tmp = tempfile.mkstemp(prefix=".spark-rc-", dir=os.path.dirname(path))
    except OSError:
        # a directory this user cannot write in: the file itself, in place;
        # the user's own rc file keeps its modes
        with open(path, "wb") as f:
            f.write(data)
        return True
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return True


def step_rc_lines(ctx):
    from . import site
    for name in RC_CANDIDATES:
        path = os.path.join(HOME, name)
        if site._spark_link(path) or not os.path.isfile(path):
            continue
        target = rc_tracked(path)
        if target:
            say(tracked_line(target))
            continue
        try:
            with open(path, "rb") as f:
                has = site.RC_MARKER.encode() in f.read()
        except OSError:
            continue
        if not has:
            continue
        if ctx.dry:
            ctx.row("would", "rc", "%s: the spark line removed" % _tilde(path))
            continue
        try:
            if strip_rc_line(path):
                ctx.row("ok", "rc", "%s: the spark line removed" % _tilde(path))
        except OSError as e:
            ctx.row("todo", "rc", "%s: %s -- take the spark line out by hand" % (_tilde(path), e.strerror or e))


def step_handback(ctx):
    """The look an older spark painted: handback.walk, the one undo
    bootstrap's handback row runs too (the palette, the console font,
    motd and issue, a quiet boot, Terminal.app's spark profiles). A font
    set before v1.12 kept no original: said, never guessed."""
    handback.walk(ctx)
    face = ctx.cfg.get("SITE_FONT_FACE", "")
    setup = handback.CONSOLE_SETUP
    if (face and not IS_MAC and not os.path.exists(setup + ".spark-orig")
            and re.search(r'^FONTFACE="?%s"?$' % re.escape(face), handback._read(setup) or "", re.M)):
        ctx.row("todo", "console", "the font stays %s -- sudo dpkg-reconfigure console-setup" % face)


def _made():
    """The root-side changes bootstrap recorded (state/made): what spark
    may undo. Linger a user enabled, a render group they joined
    themselves, are not spark's to take away."""
    try:
        with open(os.path.join(STATE_DIR, "made"), encoding="utf-8") as f:
            return set(f.read().split())
    except OSError:
        return set()


def step_headless_leftovers(ctx):
    cfg = ctx.cfg
    made = _made()
    user = os.environ.get("USER") or os.path.basename(HOME)
    if not IS_MAC and not is_wsl():
        # runit has no logind and no linger: the supervisor went with step_services
        if init_shape() != "runit":
            rc, out = run(["loginctl", "show-user", user, "-p", "Linger"], timeout=5)
            if rc == 0 and "Linger=yes" in out:
                if "linger" in made:
                    ctx.root("linger", ["loginctl", "disable-linger", user], "linger off")
                else:
                    ctx.row("todo", "linger", "spark did not turn linger on -- yours to decide: loginctl disable-linger %s" % user)
        rc, out = run(["id", "-nG", user], timeout=5)
        if rc == 0 and "render" in out.split():
            if "render" in made:
                ctx.root("render", ["gpasswd", "-d", user, "render"], "%s leaves the render group at the next login" % user)
            else:
                ctx.row("todo", "render", "spark did not add %s to render -- yours to decide: sudo gpasswd -d %s render" % (user, user))
    elif IS_MAC and cfg.headless:
        ctx.row("todo", "pmset", "Apple's defaults: sudo pmset -a sleep 1 disksleep 10 womp 0 autorestart 0")
    if cfg.get("SITE_SET_HOSTNAME", "no") == "yes":
        # by presence, as bootstrap set it: hostnamectl where there is one, else the file and the kernel
        line = ("sudo scutil --set LocalHostName NAME (ComputerName, HostName likewise)" if IS_MAC
                else "sudo hostnamectl set-hostname NAME" if shutil.which("hostnamectl")
                else "echo NAME | sudo tee /etc/hostname; sudo sysctl -qw kernel.hostname=NAME")
        ctx.row("todo", "hostname", "spark named it %s -- to rename: %s" % (cfg.name, line))


def step_bin(ctx):
    for name in ("spark", "explain"):
        if lifecycle.tool(name, "plan" if ctx.dry else "remove"):
            ctx.row("would" if ctx.dry else "ok", "tools", _tilde(os.path.join(BIN_DIR, name)))


def _du(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def step_data(ctx):
    """The data dir whole: the engine, the models and the voice's engine
    (voice/, spark voice's download)."""
    if not os.path.isdir(DATA_DIR):
        return
    ctx.freed = _du(DATA_DIR)
    what = "the engine, the models and the voice" if os.path.isdir(os.path.join(DATA_DIR, "voice")) \
        else "the engine and the models"
    ctx.remove("data", DATA_DIR, "%s -- %s, %.1f GB" % (_tilde(DATA_DIR), what, ctx.freed / 2**30))


def step_packages(ctx):
    """The packages bootstrap installed, from the distro file (Linux) or the
    Brewfile (macOS): what a removal names. bash, anything the manager
    calls essential, and the AI's four prerequisites (git curl
    ca-certificates python3) are never removed (packages.removable)."""
    pkgs = pkg.removable()
    if not pkgs:
        return
    line = pkg.remove_line(pkgs)
    if ctx.packages is not True:
        ctx.row("skip", "packages", "kept -- %s removes them" % line)
        return
    if not IS_MAC:
        # simulate first: apt's reverse-dependency removal can take a
        # desktop with the engine libraries. More than the named packages
        # would go -> say the whole list and remove nothing.
        would = pkg.remove_would(pkgs)
        extra = sorted(set(would) - set(pkgs)) if would is not None else None
        if would is None:
            ctx.row("todo", "packages", "the manager cannot say what a removal takes -- kept; by hand: %s" % line)
            return
        if extra:
            ctx.row("todo", "packages", "removing them would also take: %s -- kept; by hand: %s"
                    % (" ".join(extra), line))
            return
    if ctx.dry:
        ctx.row("would", "packages", line)
        return
    if IS_MAC:
        for p in pkgs:
            run(["brew", "uninstall", p], timeout=300)
        ctx.row("ok", "packages", "brew uninstall %s" % " ".join(pkgs))
    else:
        ctx.root("packages", pkg.remove_argv(pkgs), " ".join(pkg.remove_argv(pkgs)), timeout=1800)


def step_state_config(ctx):
    keep_state = () if ctx.purge else KEEP_STATE
    keep_config = () if ctx.purge else KEEP_CONFIG
    if os.path.isdir(STATE_DIR):
        for name in sorted(os.listdir(STATE_DIR)):
            p = os.path.join(STATE_DIR, name)
            if name in keep_state:
                ctx.kept.append(p)
                continue
            ctx.remove("state", p)
        if not ctx.dry:
            _rmdir_empty(STATE_DIR)
    if os.path.isdir(CONFIG_DIR):
        for name in sorted(os.listdir(CONFIG_DIR)):
            p = os.path.join(CONFIG_DIR, name)
            if name in keep_config:
                ctx.kept.append(p)
                continue
            # with --purge, spark's kept files (soul, memory, ...) are
            # known by name and go too; a file spark cannot name is not
            # spark's to delete, purge or no purge
            known = name in SPARK_CONFIG or (ctx.purge and name in KEEP_CONFIG)
            if _spark_link(p) or (os.path.islink(p) and not os.path.exists(p)) or known:
                ctx.remove("config", p)
            elif name == "words.d" or name.startswith("spark-") and name.endswith(".terminal"):
                ctx.remove("config", p)
            else:
                ctx.kept.append(p)          # not ours to judge: named at the end
        if not ctx.dry:
            _rmdir_empty(CONFIG_DIR)


def _default_clone():
    return os.path.realpath(os.environ.get("SPARK_HOME") or os.path.join(HOME, ".spark"))


def clone_status():
    """"default" (the clone get made, clean), "dirty", "foreign" (a
    checkout elsewhere: a developer's), or "not-git"."""
    if os.path.realpath(REPO) != _default_clone():
        return "foreign"
    rc, out = run(["git", "-C", REPO, "status", "--porcelain"], timeout=20)
    if rc != 0:
        return "not-git"
    return "dirty" if out.strip() else "default"


def step_clone(ctx):
    st = clone_status()
    if st == "foreign":
        ctx.row("skip", "clone", "%s is yours (a developer clone)" % _tilde(REPO))
        return
    if st == "dirty":
        ctx.row("skip", "clone", "%s has changes: commit or drop them, then rm -rf it" % _tilde(REPO))
        return
    if getattr(ctx, "undo_pending", False):
        # never delete the script the report just told them to run
        ctx.row("todo", "clone", "%s stays: run ./bootstrap.sh there, then rm -rf it" % _tilde(REPO))
        return
    if ctx.dry:
        ctx.row("would", "clone", "%s removed" % _tilde(REPO))
        return
    shutil.rmtree(REPO, ignore_errors=True)
    ctx.row("ok", "clone", "%s removed" % _tilde(REPO))


STEPS = (step_bootstrap_undo, step_services, step_look, step_rc_lines, step_handback, step_headless_leftovers,
         step_bin, step_data, step_packages, step_state_config, step_clone)


def walk(ctx):
    for step in STEPS:
        step(ctx)
    return ctx


def summary(ctx):
    say()
    if ctx.kept:
        say("* kept (yours): " + ", ".join(sorted(set(_tilde(p) for p in ctx.kept))))
        if not ctx.purge:
            say("  spark uninstall --purge takes those too")
    if ctx.todo:
        say("* left for you:")
        for what, line in ctx.todo:
            say("  %-10s %s" % (what, line))
    if not ctx.dry:
        say("* %s is gone from this machine%s" % (MARK, " -- open a new shell (exec $SHELL)" if not IS_MAC else ""))


def main(argv):
    if argv and argv[0] in ("-h", "--help", "help"):
        say(USAGE.rstrip())
        return 0
    flags = set(argv)
    unknown = flags - {"--dry-run", "--yes", "--purge", "--packages", "--keep-packages"}
    if unknown:
        say("%s uninstall -- no word %s; spark uninstall -h lists them" % (MARK, next(a for a in argv if a in unknown)))
        return 2
    if "--packages" in flags and "--keep-packages" in flags:
        say("%s uninstall -- --packages or --keep-packages, not both" % MARK)
        return 2
    os.environ["SPARK_NO_REFRESH"] = "1"          # nothing re-creates the state dir behind us
    yes = "--yes" in flags or os.environ.get("SPARK_YES") == "1"
    packages = True if "--packages" in flags else (False if "--keep-packages" in flags else None)
    dry = "--dry-run" in flags or bool(os.environ.get("SPARK_NO_APPLY"))
    purge = "--purge" in flags
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    say("%s uninstall -- the plan%s:" % (MARK, ", with --purge" if purge else ""))
    try:
        if not dry:
            lifecycle.check_units()
        plan = walk(Ctx(True, purge, packages))
    except (ValueError, OSError) as exc:
        say("! uninstall stopped -- %s" % exc)
        return 1
    summary(plan)
    if dry:
        return 0
    if not yes:
        if not tty:
            say("%s uninstall -- not a terminal: spark uninstall --yes runs it" % MARK)
            return 2
        try:
            answer = input("remove all of it? type yes: ").strip()
        except EOFError:
            answer = ""
        if answer != "yes":
            say("* nothing changed")
            return 0

    if packages is None and tty and pkg.removable():
        from . import confirm
        packages = confirm("remove the packages spark installed too")
    say()
    try:
        done = walk(Ctx(False, purge, packages))
    except (ValueError, OSError) as exc:
        say("! removal incomplete -- %s" % exc)
        return 1
    summary(done)
    return 0
