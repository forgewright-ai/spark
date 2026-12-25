# spark.update -- `spark update`: move this checkout to the newest tag (a
# release clone) or pull main (a developer clone on a branch), then
# converge -- bootstrap.sh applies whatever changed and check re-reads.
# The converge runs in a fresh exec of the NEW tree: this process was
# imported from the old one, and mixing the two ends in ImportError.
#
# A release is a signed tag: before a release clone moves, the tag's ssh
# signature is verified against the tree's own `allowed-signers` (one
# line per key, principal `spark-release`), and a tag nobody known
# signed is refused with nothing moved. Whoever can push a tag does not
# thereby run code on every install; whoever holds a key in that file does.
# The signature covers the tag object, not the ref that names it: an old
# signed release pushed again as `v99.0` verifies. So the name inside the
# object must be the ref's name, the tag must be at or ahead of HEAD
# (forward only), and the walk takes the newest tag that passes all
# three, saying which newer ones it passed over and why -- a bad tag is
# skipped, never a freeze.

import fcntl
import os
import re
import shutil
import subprocess
import sys
import tempfile

from . import MARK, REPO, STATE_DIR, run, say, state_dir
from . import vault
from .text import pulse as _pulse   # the fetch, the pull, the move

UPDATE_LOCK = os.path.join(STATE_DIR, "update.lock")
SIGNERS = "allowed-signers"     # at the repo root: `spark-release namespaces="git" <keytype> <base64>`

USAGE = """%s update -- get the newest spark and set it up

  spark update             the newest signed release, or main on a branch
  spark update --dry-run   preview the release and check server settings

  If asked, choose local access, keep the current address or cancel.
""" % MARK


def _git(args, timeout=15):
    return run(["git", "-C", REPO] + list(args), timeout=timeout)


_USERINFO = re.compile(r"://[^/@\s]+@")    # a credential in a remote URL never reaches the terminal


def _git_said(args, timeout=15, env=None):
    """(rc, git's own last line) of `git ARGS`, for a refusal that says
    why. rc is -1 when git hangs or is missing; the line is "" then."""
    try:
        p = subprocess.run(["git", "-C", REPO] + list(args), capture_output=True, text=True,
                           errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""
    lines = [ln.strip() for ln in p.stderr.splitlines() if ln.strip()]
    # git's own verdict is its last fatal: or error: line; the lines after
    # it are advice ("and the repository exists.")
    said = [ln for ln in lines if ln.startswith(("fatal:", "error:"))] or lines
    return p.returncode, _USERINFO.sub("://", said[-1]) if said else ""


NOT_SIGNED = "not signed by a known key"
BEHIND = "behind this checkout"


def _named(tag, repo=None):
    """"" when `tag` is an annotated tag whose object says `tag <tag>`,
    else one short reason. A lightweight tag carries no signature; an
    object named otherwise is another release under a new name."""
    repo = repo or REPO
    ref = "refs/tags/" + tag
    rc, kind = run(["git", "-C", repo, "cat-file", "-t", ref], timeout=15)
    if rc != 0 or kind.strip() != "tag":
        return NOT_SIGNED
    rc, body = run(["git", "-C", repo, "cat-file", "tag", ref], timeout=15)
    name = ""
    for line in body.splitlines():
        if not line:
            break               # the headers end at the first blank line
        if line.startswith("tag "):
            name = line[4:]
            break
    if rc == 0 and name == tag:
        return ""
    return "named %s inside" % (re.sub(r"[^A-Za-z0-9._+-]", "?", name)[:40] or "nothing")


def verified(tag, repo=None):
    """(principal, why): who signed `tag` per the tree's allowed-signers
    ("spark-release", ""), or ("", one short reason) when nobody known
    did or the object inside names another tag (_named). `git
    verify-tag` reads the ssh signature itself (git >= 2.34) and hands
    it to ssh-keygen; its verdict comes back on stderr, so this is the
    one git call here that does not go through run()."""
    repo = repo or REPO
    if not shutil.which("ssh-keygen"):
        return "", "unverifiable: no ssh-keygen here (openssh)"
    why = _named(tag, repo)
    if why:
        return "", why
    cmd = ["git", "-C", repo, "-c", "gpg.ssh.allowedSignersFile=" + os.path.join(repo, SIGNERS),
           "verify-tag", tag]
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return "", "unverifiable: git verify-tag did not run"
    m = re.search(r'^Good "git" signature for (\S+) with ', p.stdout, re.M)
    if p.returncode == 0 and m:
        return m.group(1), ""
    _, v = run(["git", "--version"])
    m = re.search(r"(\d+)\.(\d+)", v)
    if m and (int(m.group(1)), int(m.group(2))) < (2, 34):
        return "", "unverifiable by git %s.%s: an ssh signature needs git >= 2.34" % m.groups()
    return "", NOT_SIGNED


def here(repo=None):
    """The release tag HEAD sits on: the newest v* tag at HEAD whose
    object names it, else what `git describe --exact-match` says (a
    lightweight tag, put there by hand), else ""."""
    repo = repo or REPO
    rc, out = run(["git", "-C", repo, "tag", "--points-at", "HEAD", "-l", "v[0-9]*",
                   "--sort=-v:refname"], timeout=15)
    for t in out.split() if rc == 0 else []:
        if not _named(t, repo):
            return t
    rc, out = run(["git", "-C", repo, "describe", "--tags", "--exact-match"], timeout=15)
    return out.strip() if rc == 0 else ""


def pick(tags, repo=None, forward=True):
    """(tag, principal, skipped): the first of `tags` (newest first) that
    is a release to land on -- named as its object says, at or ahead of
    HEAD when `forward` (an update; a fresh clone has nothing to be
    ahead of), signed by a known key -- and [(tag, why)] for each one
    passed over on the way. ("", "", skipped) when none passes. An
    unverifiable signature (no ssh-keygen, an old git) ends the walk:
    no other tag would fare better."""
    repo = repo or REPO
    skipped = []
    for t in tags:
        why = _named(t, repo)
        if not why and forward:
            rc, _ = run(["git", "-C", repo, "merge-base", "--is-ancestor", "HEAD", t], timeout=15)
            why = "" if rc == 0 else BEHIND
        who = ""
        if not why:
            who, why = verified(t, repo)
        if who:
            return t, who, skipped
        skipped.append((t, why))
        if why.startswith("unverifiable"):
            break
    return "", "", skipped


def skipped_line(skipped):
    """The tags a walk passed over, each with its reason, three at most."""
    shown = ", ".join("%s (%s)" % tw for tw in skipped[:3])
    more = len(skipped) - 3
    return shown + (" and %d more" % more if more > 0 else "")


def _door():
    """The suggestion to awaken, once ever (setup.door marks it offered)."""
    try:
        from . import setup
        setup.door(once=True)
    except Exception:       # noqa: BLE001 -- a suggestion is never a reason to fail
        pass


def _notice():
    """The notice, once ever on a machine installed before it: the three
    lines, no question, a terminal or not (setup.notice marks it shown)."""
    try:
        from . import setup
        setup.notice()
    except Exception:       # noqa: BLE001 -- the notice is never a reason to fail
        pass


def _voice_pins(cfg):
    """The voice follows its pins: with it on or clear, a part whose pin
    changed (its sha file differs) is fetched again, the old one removed
    (voice._fetch_said: the size said first). A failure is said, never
    the update's."""
    try:
        from . import voice
        if voice.mode(cfg) != "off" and voice.missing() and not os.environ.get("SPARK_NO_APPLY"):
            voice._fetch_said(cfg)
    except Exception:       # noqa: BLE001 -- the voice never fails an update
        pass


def _preflight(dry):
    """Before checkout on new updaters, before bootstrap on old ones.
    Never take a network decision from a pipe, a default or a model."""
    from . import SPARK_ENV, config, engine, lifecycle, site
    if os.environ.get("SPARK_NO_APPLY"):
        return
    try:
        lifecycle.activation(False, updating=True)
        if dry:
            cfg = config.load()
            if not (cfg.client or cfg.base_url) and engine.own_pids(cfg):
                host = cfg.own("SPARK_SERVE_HOST", "127.0.0.1")
                if engine.bound_host(cfg) != host:
                    say("! running engine differs from spark.env -- spark update")
    except lifecycle.AddressChoice as choice:
        if dry or not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise
        snapshot = site._config_lines(SPARK_ENV, "spark.env")
        cfg = config.load()
        if cfg.own("SPARK_SERVE_HOST"):
            raise ValueError("settings changed -- retry spark update")
        old = choice.host if choice.host and engine.bound_host(cfg) == choice.host else ""
        options = "local (127.0.0.1)"
        if old:
            options += ", keep %s (network)" % old
        try:
            answer = input("engine access -- %s or cancel [cancel]? " % options).strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer == "local":
            host = "127.0.0.1"
        elif answer == "keep" and old and engine.bound_host(cfg) == old:
            host = old
        else:
            raise ValueError("address unchanged -- run spark update to choose again") from None
        site.set_keys(_file=SPARK_ENV, _quiet=True, _expected=snapshot[0] if snapshot else "",
                      SPARK_SERVE_HOST=host)


def _pending():
    from . import version
    say("! spark %s installed, setup pending -- services may still be running"
        % version.version())
    return 1


def _converge():
    """bootstrap.sh over the tree. At a terminal it owns the screen (a
    sudo prompt, curl's bar), so no pulse draws over it; captured, it is
    silent, and the pulse shows the wait."""
    from . import site
    if sys.stdout.isatty():
        return site.apply((), stream=True, updating=True)
    with _pulse():
        return site.apply((), stream=True, updating=True)


def _ready(cfg, unit):
    """An accepted restart need not produce a running or answering service."""
    import time
    from . import engine, forge_url, wire
    deadline = time.monotonic() + (180 if unit == "serve" else 30)
    while time.monotonic() < deadline:
        state = engine.unit_state(cfg, unit)[0]
        if state == "down" and engine.init_shape() == "systemd":
            break
        if state == "run":
            if unit == "check":
                return True
            if unit == "serve":
                host = cfg.own("SPARK_SERVE_HOST", "127.0.0.1")
                url = "http://%s:%d" % (host, cfg.port)
                if wire.serve_url() == url and engine.bound_host(cfg) == host and wire.health(url) == "ok":
                    from . import site
                    key = wire._read_file(cfg.local_token_file)
                    anonymous = site._key_status(host, cfg.port, None)
                    if anonymous == 200:
                        raise ValueError("engine accepts requests without an API key")
                    if anonymous not in (401, 403) or not key or engine.bound_host(cfg) != host:
                        raise ValueError("cannot verify engine authentication")
                    status = site._key_status(host, cfg.port, key)
                    if status in (401, 403):
                        raise ValueError("engine rejected the local API key")
                    if status != 200:
                        raise ValueError("cannot verify engine authentication")
                    return True
            else:
                from . import version
                url = forge_url()
                health = wire.forge_health(url) if url else None
                if isinstance(health, dict) and health.get("version") == version.version():
                    return True
        time.sleep(1)
    return False


def _restart_units(cfg, *, restart=True, expected=(), states=None, stale_page=False):
    """Check or restart each loaded unit on this tree: the engine, the page,
    and on runit spark-check too (runit has no timer: that loop holds the
    old tree and its environment until runsv restarts it)."""
    from . import engine, wire
    if cfg.client or cfg.base_url:
        return 0
    failed = False
    units = ["serve", "forge"] + (["check"] if engine.init_shape() == "runit" else [])
    verify = not os.environ.get("SPARK_NO_APPLY")
    for unit in units:
        if (unit == "serve" and (cfg.service != "auto" or cfg.model_choice == "none")) or (
                unit == "forge" and (cfg.model_choice == "none" or cfg.forge == "off")):
            if verify and unit == "serve" and engine.own_pids(cfg):
                say("! engine still running -- spark serve")
                return 1
            continue
        loaded = engine.service_state(cfg, unit) == "loaded"
        name = engine.unit_name(unit)
        if states and name in states:
            # A boot schedule does not authorize starting a stopped unit.
            _, state = states[name]
            if state not in ("active", "inactive"):
                raise ValueError("%s is %s -- run spark check services" % (name, state))
            loaded = state == "active"
        if unit == "forge" and stale_page and not loaded and unit not in expected:
            say("%s update -- older version running -- restart the page with its original command" % MARK)
        bounce = restart
        if unit == "serve" and verify and (engine.unit_state(cfg, unit)[0] == "run" or engine.own_pids(cfg)):
            host = cfg.own("SPARK_SERVE_HOST", "127.0.0.1")
            url = "http://%s:%d" % (host, cfg.port)
            changed = wire.serve_url() != url or engine.bound_host(cfg) != host
            bounce = bounce or changed
            if not loaded and changed:
                say("! engine address differs -- spark serve")
                return 1
        if not loaded:
            if unit in expected:
                say("! cannot confirm %s service -- spark check services" % unit)
                return 1
            continue
        if bounce and not engine.kickstart(cfg, unit, restart=True, only_running=True):
            failed = True
            continue
        if verify:
            try:
                with _pulse():
                    ready = _ready(cfg, unit)
            except ValueError as exc:
                say("! %s" % exc)
                failed = True
                continue
            if not ready:
                say("! cannot verify %s -- spark check %s" % (unit, "services" if unit == "check" else unit))
                failed = True
                continue
        if bounce:
            say("* the %s restarted" % {"serve": "engine", "forge": "page"}.get(unit, unit))
    return int(failed)


def _page_is_stale():
    """True when the page's server here answers /api/health with a version
    other than this tree's; False when it matches, or nothing answers."""
    from . import forge_url, version, wire
    url = forge_url()
    h = wire.forge_health(url) if url else None
    return isinstance(h, dict) and bool(h.get("version")) and h.get("version") != version.version()


def _lock():
    """Take the update lock, or None when another update holds it. The
    lock covers the half that cannot be run twice -- the fetch and the
    move -- and is dropped before the converge exec: two bootstraps at
    once are idempotent, two checkouts of the same tree are not."""
    state_dir()
    fd = vault.open_private(UPDATE_LOCK, os.O_WRONLY | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _finish(moved):
    from . import check, config, engine, lifecycle
    try:
        if moved:
            _preflight(False)
        cfg = config.load()
        expected = set()
        if not (cfg.client or cfg.base_url or os.environ.get("SPARK_NO_APPLY")):
            for unit in ("serve", "forge"):
                if engine.unit_state(cfg, unit)[0] == "run":
                    expected.add(unit)
        if _converge():
            return _pending()
        cfg = config.load()
        _voice_pins(cfg)
        if moved:
            try:
                from . import look
                look.fresh(cfg)
            except Exception:       # noqa: BLE001 -- derived state, rebuilt at the next look
                pass
        _notice()
        states = None
        if not (cfg.client or cfg.base_url or os.environ.get("SPARK_NO_APPLY")):
            states = lifecycle.check_units(applying=True)
        stale = not moved and not (cfg.client or cfg.base_url) and _page_is_stale()
        # The page can be this process's parent, so restart it last.
        if _restart_units(cfg, restart=moved or stale, expected=expected, states=states, stale_page=stale):
            return _pending()
    except SystemExit as exc:
        # Settings errors from die() already have a diagnostic and exit code.
        if moved and exc.code:
            _pending()
        raise
    except (ValueError, OSError) as exc:
        say("! %s" % (exc if isinstance(exc, ValueError) else "cannot read service settings"))
        return _pending()
    if not os.environ.get("SPARK_NO_APPLY"):
        check.refresh()
    _door()
    return 0


def cmd_update(args):
    if list(args) == ["--converge"]:
        return _finish(True)
    dry = False
    for a in args:
        if a in ("-h", "--help"):
            say(USAGE.rstrip())
            return 0
        if a == "--dry-run":
            dry = True
            continue
        say("%s update -- no word %s; spark update -h lists them" % (MARK, a))
        return 2
    lock = None if dry else _lock()
    if not dry and lock is None:
        say("%s update -- another spark update is running" % MARK)
        return 2

    rc, out = _git(["--no-optional-locks", "status", "--porcelain"])
    if rc != 0:
        say("%s update -- not a git checkout: %s" % (MARK, REPO))
        return 1
    if out.strip():
        say("%s update -- the clone is dirty: commit or stash first (git -C %s status)" % (MARK, REPO))
        return 1

    try:
        _preflight(dry)
    except (ValueError, OSError) as exc:
        say("! %s" % (exc if isinstance(exc, ValueError) else "cannot read service settings"))
        return 1

    if dry:
        # Preview signatures and ancestry without publishing tags, tracking
        # refs or FETCH_HEAD. Borrow the installed objects and trust file.
        try:
            with tempfile.TemporaryDirectory(prefix="spark-preview-") as repo:
                rc, url = _git(["remote", "get-url", "origin"])
                if rc or _git(["clone", "-q", "--bare", "--shared", ".", repo])[0]:
                    say("! cannot preview this checkout -- check git remote -v")
                    return 1
                if os.path.isfile(os.path.join(REPO, SIGNERS)):
                    shutil.copyfile(os.path.join(REPO, SIGNERS), os.path.join(repo, SIGNERS))
                return _release(repo, None, url.strip())
        except OSError:
            say("! cannot create a temporary checkout for the preview")
            return 1
    return _release(REPO, lock)


def _release(repo, lock, origin=None):
    dry = origin is not None
    moved = False
    with _pulse():
        if dry:
            # Keep credentials out of argv. A relative origin is relative
            # to the installed checkout, even for this temporary fetch.
            rc, why = _git_said(["--git-dir", repo, "--config-env=remote.preview.url=SPARK_PREVIEW_URL",
                                "fetch", "-q", "--tags", "preview", "+refs/heads/*:refs/remotes/origin/*"],
                               timeout=30, env=dict(os.environ, SPARK_PREVIEW_URL=origin))
        else:
            rc, why = _git_said(["fetch", "-q", "--tags", "origin"], timeout=30)
    if rc != 0:
        say("%s update -- could not reach origin (git fetch failed)" % MARK)
        say("  " + (why or "git fetch did not finish in 30 seconds"))
        return 1
    # a fetched tag can land on the sha already cached: drop the version
    # cache so `spark ver` says the release, not <old>+N (the box said
    # 1.2+29 at the very commit v1.3 pointed to)
    if not dry:
        try:
            os.unlink(os.path.join(STATE_DIR, "version"))
        except OSError:
            pass

    rc, _ = _git(["symbolic-ref", "-q", "HEAD"])
    if rc == 0:
        rc, upstream = _git(["rev-parse", "--symbolic-full-name", "@{upstream}"])
        if rc != 0:
            say("%s update -- no upstream: git -C %s branch --set-upstream-to=origin/<branch>" % (MARK, REPO))
            return 1
        _, branch = _git(["symbolic-ref", "--short", "HEAD"])
        branch = branch.strip()
        rc, out = _git(["-C", repo, "rev-list", "--count", "HEAD.." + upstream.strip()])
        if rc or not out.strip().isdigit():
            say("! cannot compare the upstream branch")
            return 1
        n = int(out.strip())
        if n == 0:
            say("%s update -- up to date" % MARK)
        elif dry:
            say("%s update -- would pull %s: %d new commit%s" % (MARK, branch, n, "" if n == 1 else "s"))
        else:
            with _pulse():
                rc, _ = _git(["pull", "-q", "--ff-only"])
            if rc != 0:
                say("%s update -- git pull failed: git -C %s status" % (MARK, REPO))
                return 1
            say("%s update -- %s: %d new commit%s" % (MARK, branch, n, "" if n == 1 else "s"))
            moved = True
    else:
        cur = here()
        rc, tags = _git(["-C", repo, "tag", "-l", "v[0-9]*", "--sort=-v:refname"])
        tags = tags.split() if rc == 0 else []
        if not tags:
            say("%s update -- no release found: git -C %s checkout main" % (MARK, REPO))
            return 1
        # the name, the direction and the signature, --dry-run or not: a
        # tag that fails one moves nothing and the walk goes on to the
        # next newest, so a bad tag is skipped, never a freeze; a dry run
        # says the same
        newest, who, skipped = pick(tags, repo)
        if skipped and skipped[-1][1].startswith("unverifiable"):
            say("%s update -- %s is %s: refused" % ((MARK,) + skipped[-1]))
            return 1
        if skipped:
            say("! skipped %s" % skipped_line(skipped))
        if not newest:
            say("%s update -- no signed release ahead of this checkout: it stays at %s"
                % (MARK, cur or "an untagged commit"))
            return 1
        _, at = _git(["rev-parse", "HEAD"])
        _, there = _git(["-C", repo, "rev-parse", newest + "^{commit}"])
        if at.strip() == there.strip():
            say("%s update -- already at %s" % (MARK, newest))
        else:
            if dry:
                say("%s update -- would move to %s (signed by %s; was %s)"
                    % (MARK, newest, who, cur or "an untagged commit"))
            else:
                with _pulse():
                    rc, _ = _git(["checkout", "-q", "--detach", newest])
                if rc != 0:
                    say("%s update -- could not move to %s (git checkout failed)" % (MARK, newest))
                    return 1
                say("%s update -- %s (signed by %s; was %s)" % (MARK, newest, who, cur or "an untagged commit"))
                moved = True

    if dry:
        return 0
    # the move is done: the converge is idempotent, and holding a lock
    # across an exec only leaks it into bootstrap's own children
    os.close(lock)
    if moved:
        os.execv(sys.executable, [sys.executable, os.path.join(REPO, "bin", "spark"),
                                  "update", "--converge"])
    return _finish(False)
