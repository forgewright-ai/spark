# spark.site -- the site.env custodian and the machine-shape verbs:
# set_keys/apply (every choice lands through them), the rc-hook custody,
# `spark serve boot` and `spark serve share` (their older
# spellings `spark headless` and `spark share`), `spark client` (and
# `spark model` in model.py). Each writes the key, then runs
# bootstrap.sh so the machine follows; editing site.env by hand and
# running bootstrap does the same thing.

import errno
import fcntl
import os
import pwd
import re
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from urllib.parse import urlsplit

from . import (HOME, IS_MAC, MARK, REPO, SHARE_TOKEN, SHARE_URL, SITE_ENV, SPARK_ENV,
               TOKEN_FILE, VAR_SERVICE, config, die, glyph, init_shape, is_wsl, runit_live, say)
from . import vault

# WSL 2 cannot stay on and answer (contract 8 line)
WSL_NO_BRAIN = "WSL 2 stops with its last window: it cannot stay on and answer (a Linux machine can)"
CONFIG_LOCK_WAIT = 5.0


class _ConfigBusy(Exception):
    pass


class _ConfigPrivateFailed(Exception):
    pass


class _ConfigDirSyncFailed(Exception):
    """The file was renamed into place, but the directory sync failed."""

    def __init__(self, error):
        self.unsupported = error.errno in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP)


@contextmanager
def _config_lock(path):
    """Lock a stable, private sibling; closing it or dying releases it."""
    flags = os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | vault.PRIVATE_FLAGS
    fd = os.open(path + ".lock", flags, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_nlink != 1:
            raise OSError(errno.EINVAL, "not a private config lock")
        if stat.S_IMODE(st.st_mode) != 0o600:
            os.fchmod(fd, 0o600)
        end = time.monotonic() + CONFIG_LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                left = end - time.monotonic()
                if left <= 0:
                    raise _ConfigBusy from None
                time.sleep(min(0.05, left))
        yield
    finally:
        os.close(fd)


def _config_lines(path, label, make_private=False):
    """Read and validate from a regular file, or return None if absent."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | vault.PRIVATE_FLAGS)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, encoding="utf-8", newline="") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular config file")
        text = f.read()
        lines = text.removesuffix("\n").split("\n") if text else []
        for i, line in enumerate(lines, 1):
            line = line.removesuffix("\r")
            if not line.strip(" \t\r\v\f") or line.lstrip(" \t\r\v\f").startswith("#"):
                continue
            if "\0" in line or not config.LINE.fullmatch(line):
                die("%s:%d: not KEY=value -- not saved" % (label, i), 2)
        if make_private and stat.S_IMODE(st.st_mode) != 0o600:
            if st.st_uid != os.geteuid() or st.st_nlink != 1:
                raise _ConfigPrivateFailed
            try:
                os.fchmod(f.fileno(), 0o600)
            except OSError:
                raise _ConfigPrivateFailed from None
    return text, lines


def _sync_config_dir(path):
    """Unlike the vault default, distinguish errors after publication."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as e:
        raise _ConfigDirSyncFailed(e) from None


def set_keys(_file=None, _quiet=False, _seed=None, _expected=None, **kv):
    """Publish under the file's lock. A supplied template seeds only a
    missing file. With only a template, keep an existing file's bytes
    and make it private. Return True when a file was published."""
    if not kv and _seed is None:
        return False
    path = os.path.abspath(_file or SITE_ENV)
    label = os.path.basename(path)
    row = "site" if path == os.path.abspath(SITE_ENV) else "spark.env"
    path = os.path.join(os.path.realpath(os.path.dirname(path)), label)
    changes = {}
    for key, val in kv.items():
        val = str(val)
        if (not re.fullmatch(r"[A-Z_][A-Z_0-9]*", key) or re.search(r"[\r\n\0]", val)
                or not config.LINE.fullmatch("%s=%s" % (key, val))):
            die("%s: invalid KEY=value setting -- not saved" % label, 2)
        changes[key] = val
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with _config_lock(path):
            try:
                snapshot = _config_lines(path, label, make_private=not changes)
            except OSError:
                die("%s: cannot read existing settings -- not saved" % label)
            except UnicodeError:
                die("%s: existing settings are not UTF-8 -- not saved" % label, 2)
            if _expected is not None and (snapshot[0] if snapshot else "") != _expected:
                raise ValueError("settings changed -- retry spark update")
            if not changes and snapshot is not None:
                return False             # only seed; preserve existing user choices
            if snapshot is None and _seed is not None:
                try:
                    snapshot = _config_lines(_seed, label + " template")
                except (OSError, UnicodeError):
                    die("%s: cannot read the settings template -- not saved" % label)
                if snapshot is None:
                    die("%s: settings template is missing -- not saved" % label)
            output, lines = snapshot if snapshot is not None else ("", [])
            if changes:
                seen = set()
                for i, line in enumerate(lines):
                    text = line.removesuffix("\r")
                    if text.lstrip(" \t\r\v\f").startswith("#"):
                        continue
                    key = text.split("=", 1)[0]
                    if key in changes:
                        lines[i] = "%s=%s%s" % (key, changes[key], line[len(text):])
                        seen.add(key)
                lines.extend("%s=%s" % (key, val) for key, val in changes.items() if key not in seen)
                output = "\n".join(lines) + "\n"
            # Path and credential origin in spark.env become visible together.
            try:
                data = output.encode("utf-8")
            except UnicodeError:
                die("%s: settings must be UTF-8 -- not saved" % label, 2)
            vault.write_private(path, data, durable=True, sync_parent=_sync_config_dir)
    except _ConfigBusy:
        die("%s: another writer is saving it -- retry this command" % label)
    except _ConfigPrivateFailed:
        die("%s: cannot make existing settings private -- not changed" % label)
    except _ConfigDirSyncFailed as e:
        why = "directory sync is unsupported" if e.unsupported else "directory sync failed"
        die("%s: settings published, but %s; durability is not confirmed" % (label, why))
    except OSError:
        die("%s: could not save settings -- check permissions and free space, then retry" % label)
    if not _quiet:
        for key, val in changes.items():
            say("ok     %-12s %s=%s" % (row, key, val if key in config.KEYS else "[saved]"))
    return True


def _package_failure(stderr):
    """Repeat only known package names, never package-manager output."""
    from . import packages
    known = {name for group in packages.groups().values() for name in group}
    for line in stderr.splitlines():
        match = re.fullmatch(r"! (packages unavailable|apt install failed): (.+)", line)
        if match:
            names = match[2].split()
            if names and all(name in known for name in names):
                reason = "no apt candidate" if match[1] == "packages unavailable" else match[1]
                say("! %s: %s -- check sources, sudo access and sudo apt-get update" % (reason, " ".join(names)))
                return
        missing = re.fullmatch(r"! (\S+) still missing after apt install -- check dpkg", line)
        if missing and missing[1] in known:
            say("! %s still missing after apt install -- check dpkg" % missing[1])
            return


def apply(rows, stream=False, *, settings_saved=False, setup_tmp=None, setup_quiet=False, updating=False):
    """Run bootstrap.sh and show the rows that matter for this change.
    stream=True at a terminal hands bootstrap the terminal unfiltered, so
    a model download shows curl's progress bar live; captured output (a
    pipe, a script) keeps the filtered rows either way. An empty rows shows
    every row that is not ok (the non-stream branch): a caller that does
    not know which rows changed, like `spark update`, wants everything
    bootstrap did.
    SPARK_NO_APPLY=1 (tests) writes the key only. Set settings_saved only
    after publishing the requested settings."""
    if os.environ.get("SPARK_NO_APPLY"):
        return 0
    cmd = ["sh", os.path.join(REPO, "bootstrap.sh")]
    live = stream and sys.stdout.isatty()
    prefix = "! settings saved, but " if settings_saved else "! "
    try:
        if setup_tmp:
            # Setup watches this private scratch directory and runs the
            # check itself once its server and voice are ready.
            p = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, TMPDIR=setup_tmp))
        else:
            options = {"env": dict(os.environ, SPARK_UPDATING="1")} if updating else {}
            p = subprocess.run(cmd, **options) if live else subprocess.run(cmd, capture_output=True, text=True, **options)
    except OSError:
        # A launch or I/O error does not establish whether setup ran.
        say(prefix + "setup could not run to completion; changes may be partly applied")
        return 1
    if setup_tmp:
        for line in p.stdout.splitlines():
            if (not setup_quiet and line.startswith("todo ")) or re.match(r"^skip +migration ", line):
                say(line)
    elif not live:
        if rows:
            pattern = r"^(ok|would|skip|todo)\s+(%s)\b" % "|".join(rows)
            for line in p.stdout.splitlines():
                if re.match(pattern, line) or re.match(r"^skip +migration ", line):
                    say(line)
        else:
            for line in p.stdout.splitlines():
                if not re.match(r"^ok\s", line):
                    say(line)
    if p.returncode != 0:
        detail = "setup failed; changes may be partly applied" if settings_saved else "setup failed"
        if updating:
            if not live and p.stderr:
                say(p.stderr.strip()[-800:])
            return 1
        if setup_quiet:
            from .lifecycle import MANAGER_LOST
            if "! spark -- " + MANAGER_LOST in (p.stderr or "").splitlines():
                say("! " + MANAGER_LOST + " -- services may still be running")
            elif any(line.startswith(("! spark -- cannot confirm launchd state", "! spark -- cannot confirm unload",
                                      "! spark -- cannot remove /Library/LaunchDaemons/"))
                     for line in (p.stderr or "").splitlines()):
                say("! check launchd and administrator access, then retry -- services may still be running")
            _package_failure(p.stderr or "")
            say(prefix + detail + " -- spark check")
        else:
            say(prefix + detail + (" (see above)" if live else ":\n" + (p.stderr or p.stdout)[-800:]))
        return 1
    if not setup_tmp and not updating:
        from . import check
        check.refresh()
    return 0


# --------------------------------------------------------------- headless
HEADLESS_USAGE = """%s serve boot -- keep this machine on and answering

  spark serve boot        what is set, and what is in effect
  spark serve boot on     up from boot, nobody logged in, never asleep
  spark serve boot off    up only while you are logged in
""" % MARK
HEADLESS_ROWS = ["headless", "linger", "render", "sleep", "lid", "daemons", "runit", "supervisor", r"spark\.(serve|forge|check)"]
SLEEP_TARGETS = ("sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target")
LOGIND_DROPIN = "/etc/systemd/logind.conf.d/spark.conf"
PMSET_WANT = (("sleep", "0"), ("disksleep", "0"), ("womp", "1"), ("autorestart", "1"))


def render_fact(node):
    """(label, good, detail): does a server with no seat open the GPU?
    The node says so itself: open to every user (Void's eudev leaves
    renderD128 0666, owned by `video`), or owned by a group that lists
    this user. No distro is assumed to have a `render` group."""
    import grp
    from . import run
    st = os.stat(node)
    name = os.path.basename(node)
    if st.st_mode & 0o006 == 0o006:
        return ("render node", True, "%s is open to every user" % name)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    rc, out = run(["id", "-nG"], timeout=10)
    member = group in out.split()
    return ("%s group" % group, member,
            "the GPU works from boot" if member else "the GPU needs a login")


def headless_facts(cfg):
    """What is in effect on this machine, read-only: [(piece, good, detail)].
    The check row and `spark serve boot` read it; bootstrap.sh changes it."""
    from . import engine, run
    facts = []
    if IS_MAC:
        for unit, wanted in (("serve", cfg.service == "auto"), ("forge", cfg.forge != "off"), ("check", True)):
            dom = engine.service_domain(cfg, unit)
            facts.append(("%s daemon" % unit, dom == "system" or not wanted,
                          "from boot" if dom == "system" else ("at login" if engine.service_state(cfg, unit) == "loaded" else "absent")))
        rc, out = run(["pmset", "-g"], timeout=10)
        pm = {}
        for line in out.splitlines():
            f = line.split()
            if len(f) >= 2:
                pm[f[0]] = f[1]
        for key, want in PMSET_WANT:
            cur = pm.get(key)
            good = cur is None or cur == want
            facts.append(({"sleep": "never sleeps", "disksleep": "disks stay awake", "womp": "wake on LAN",
                           "autorestart": "restarts after power loss"}[key], good,
                          "pmset %s %s" % (key, cur if cur is not None else "(not on this hardware)")))
        return facts
    render = []
    if os.path.exists("/dev/dri/renderD128"):
        render.append(render_fact("/dev/dri/renderD128"))
    user = os.environ.get("USER") or cfg.user
    if init_shape() == "runit":
        # runit: the user's runsvdir is a root service linked into
        # /var/service, so the services run from boot, login or not; there
        # are no sleep targets and no logind, so nothing here sleeps on its
        # own and the lid is elogind's or acpid's -- two facts, not four
        link = os.path.join(VAR_SERVICE, "runsvdir-" + user)
        linked = runit_live() and os.path.lexists(link)
        if linked:
            detail = "runsvdir-%s linked in %s" % (user, VAR_SERVICE)
        elif runit_live():
            detail = "no runsvdir-%s in %s (spark update)" % (user, VAR_SERVICE)
        else:
            detail = "runit is not running here (a container)"
        return [("supervisor from boot", linked, detail)] + render
    rc, out = run(["loginctl", "show-user", user, "-p", "Linger", "--value"], timeout=10)
    facts.append(("linger", out.strip() == "yes", "units run from boot" if out.strip() == "yes" else "units stop at logout"))
    facts += render
    masked = []
    for t in SLEEP_TARGETS:
        rc, out = run(["systemctl", "is-enabled", t], timeout=10)
        if out.strip() == "masked":
            masked.append(t)
    facts.append(("sleep masked", len(masked) == len(SLEEP_TARGETS), "%d of %d targets masked" % (len(masked), len(SLEEP_TARGETS))))
    try:
        with open(LOGIND_DROPIN, encoding="utf-8") as f:
            lid = "HandleLidSwitch=ignore" in f.read()
    except OSError:
        lid = False
    facts.append(("lid ignored", lid, LOGIND_DROPIN if lid else "no logind drop-in"))
    return facts


def cmd_headless(args):
    cfg = config.load()
    if args and args[0] in ("-h", "--help", "help"):
        say(HEADLESS_USAGE.rstrip())
        return 0
    if not args or args[0] == "status":
        say("%s serve boot -- %s" % (MARK, "on: up from boot, never asleep" if cfg.headless
                                     # runit: runsvdir-USER is a root service, from boot either way
                                     else "off, but runit runs it from boot" if not IS_MAC and init_shape() == "runit"
                                     else "off: up while you are logged in"))
        for piece, good, detail in headless_facts(cfg):
            say("  %s %-26s %s" % (glyph("ok") if good else ("!" if cfg.headless else glyph("na")), piece, detail))
        return 0
    if args[0] not in ("on", "off"):
        say(HEADLESS_USAGE.rstrip())
        return 2
    if args[0] == "on" and not IS_MAC and is_wsl():
        say("%s serve boot -- %s" % (MARK, WSL_NO_BRAIN))
        return 2
    set_keys(SITE_HEADLESS="yes" if args[0] == "on" else "no")
    if args[0] == "off":
        os.environ["SPARK_HEADLESS_UNDO"] = "1"    # only this verb unmasks sleep and frees the lid
    return apply(HEADLESS_ROWS, settings_saved=True)


# ------------------------------------------------------------------ share
SHARE_USAGE = """%s serve share -- one model for every user of this machine

  spark serve share       what is set, and what is in effect
  spark serve share on    the other users here use this machine's model
  spark serve share off   withdraw access and rotate the managed key
                          external keys need separate revocation

  a user joins once:  sudo gpasswd -a NAME spark   (then logs in again)
  then, as them:      spark client URL   (spark serve share shows the URL)
""" % MARK
SHARE_ROWS = ["share"]


def no_share():
    """Why a shared engine is not this machine's to set here ('' when it
    is): macOS keeps one user per machine in this version, and WSL 2
    cannot stay on and answer."""
    if IS_MAC:
        return "macOS has one user per machine"
    if is_wsl():
        return WSL_NO_BRAIN
    return ""


def _token_fresh(copy, source):
    """Is the shared copy current? By mtime, not contents: the owner is not
    in the spark group and cannot read the 0640 copy, so a content compare
    would false-alarm. The copy is fresh when it is no older than the source
    (spark serve share on stamps it after any token change). Unknown source (a
    user with no token of their own) is not our concern -- treat as fresh."""
    try:
        return os.stat(copy).st_mtime >= os.stat(source).st_mtime
    except OSError:
        return True


def _share_url():
    """The engine URL a local user points `spark client` at: the published
    /etc/spark/url, else whatever serve bound, else a placeholder."""
    from . import wire
    try:
        with open(SHARE_URL, encoding="utf-8") as f:
            url = f.read().strip()
            if url:
                return url
    except OSError:
        pass
    return wire.serve_url() or "http://<this-host>:8080"


def share_facts(cfg):
    """Read-only: [(piece, good, detail)] -- the group and the shared token,
    whether its perms are right and it still matches the live api-token.
    The verb's status and the check row both read it."""
    why = no_share()
    if why:
        return [("shared engine", not cfg.share, why)]
    import grp
    facts = []
    if os.path.exists(TOKEN_FILE + ".revoking"):
        facts.append(("revocation", False, "incomplete -- repeat spark serve share off"))
    try:
        mem = grp.getgrnam("spark").gr_mem
        facts.append(("spark group", True, "%d member%s%s" % (len(mem), "" if len(mem) == 1 else "s",
                                                              (": " + ", ".join(mem)) if mem else "")))
    except KeyError:
        facts.append(("spark group", not cfg.share, "none yet (spark serve share on)"))
    if os.path.exists(SHARE_TOKEN):
        try:
            st = os.stat(SHARE_TOKEN)
            mode = oct(st.st_mode & 0o777)[-3:]
            gname = grp.getgrgid(st.st_gid).gr_name
        except (OSError, KeyError):
            mode, gname = "???", "?"
        perms = mode == "640" and gname == "spark"
        stale = not _token_fresh(SHARE_TOKEN, TOKEN_FILE)
        facts.append(("shared token", perms and not stale, "%s (%s %s)%s" % (SHARE_TOKEN, mode, gname,
                      " -- out of date: spark serve share on" if stale else "")))
    else:
        facts.append(("shared token", not cfg.share, "%s absent" % SHARE_TOKEN))
    if os.path.exists(SHARE_URL):
        try:
            url = open(SHARE_URL, encoding="utf-8").read().strip()
        except OSError:
            url = "?"
        facts.append(("engine url", bool(url), "%s (%s)" % (SHARE_URL, url or "empty")))
    else:
        facts.append(("engine url", not cfg.share, "%s absent (spark serve on first)" % SHARE_URL))
    return facts


def _key_status(host, port, token):
    """Direct to our owned listener only. No proxy, discovery or redirects."""
    import http.client
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        headers = {} if token is None else {"Authorization": "Bearer " + token}
        conn.request("GET", "/v1/models", headers=headers)
        with conn.getresponse() as response:
            return response.status
    except (OSError, ValueError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


def _sharing_pid(cfg):
    """One verified local listener or none. A failed inventory, stale
    address or managed bearer on a different port is never 'stopped'."""
    from . import engine, own_address, wire
    rc, out = engine.run(["ps", "-axww", "-o", "pid=,command="])
    if rc or not out.strip():
        raise ValueError("process inventory unavailable")
    pids = engine.pids_in_ps(out, cfg.port)
    mine = engine.pidfile_pid()
    mark = " --api-key-file %s " % TOKEN_FILE
    for line in out.splitlines():
        words = line.split()
        if (words and "llama-server" in [os.path.basename(w) for w in words[1:3]]
                and mark in line + " " and int(words[0]) not in pids):
            raise ValueError("managed key on another port")
    saved = wire.serve_url()
    host = urlsplit(saved).hostname
    if saved or os.path.lexists(engine.SERVE_URL_FILE):
        if (not host or saved != "http://%s:%d" % (host, cfg.port)
                or (cfg.has("SPARK_SERVE_HOST") and cfg.serve_host != host) or not own_address(host)):
            raise ValueError("saved listener differs")
    if not pids and not mine:
        if saved:
            raise ValueError("untracked listener")
        return None, None
    if pids != [mine] or not host:
        raise ValueError("ambiguous listener")
    command = " " + engine.pid_cmdline(mine) + " "
    if mark not in command or " --host %s " % host not in command:
        raise ValueError("different listener")
    return mine, host


def _unshare(cfg):
    """Unpublish first, then retire the managed bearer. Leave a private
    retry marker until both the owner and refusal probes have passed."""
    import secrets
    from . import engine, own_address, serve, vault, wire
    pending = TOKEN_FILE + ".revoking"
    if cfg.client or cfg.base_url:
        say("! this is a client -- turn sharing off on the engine's machine")
        return 2
    published = cfg.share or any(os.path.lexists(p) for p in (SHARE_TOKEN, SHARE_URL))
    retry = os.path.exists(pending)
    if cfg.local_token_file != TOKEN_FILE or os.path.islink(TOKEN_FILE):
        if published:
            set_keys(SITE_SHARE="no")
            apply(SHARE_ROWS, settings_saved=True)
        say("! external key unchanged -- revoke it at its source and restart the engine")
        return 1
    if not published and not retry:
        return 0
    try:
        mine, host = _sharing_pid(cfg)
        running = bool(mine)
        if not retry:
            old = wire._read_file(TOKEN_FILE)
            if not old or (running and _key_status(host, cfg.port, old) != 200):
                say("! cannot verify the managed engine key -- sharing may still be active")
                return 1
            # Only the old bearer, already held in the private engine store,
            # is needed for a retry after interruption.
            vault.write_private(pending, ("%s:%d\n%s" % (host or "-", cfg.port, old)).encode(), durable=True)
        from . import bounded
        with bounded.regular(pending, nofollow=True) as f:
            previous, old = f.read(4097).decode().split("\n", 1)
            previous, port = previous.rsplit(":", 1)
            if (port != str(cfg.port) or (previous != "-" and
                    ((host and previous != host) or (cfg.has("SPARK_SERVE_HOST") and previous != cfg.serve_host)
                     or not own_address(previous)))):
                raise ValueError("retry listener differs")
            if not old or len(old) > 4096 or "\n" in old:
                raise ValueError("invalid token")
        set_keys(SITE_SHARE="no")
        if apply(SHARE_ROWS, settings_saved=True) or any(os.path.lexists(p) for p in (SHARE_TOKEN, SHARE_URL)):
            say("! shared files may remain -- repeat spark serve share off")
            return 1
        unit = engine.service_state(cfg) == "loaded"
        if running:
            if _sharing_pid(cfg) != (mine, host):
                raise ValueError("engine changed")
            if unit:
                engine.service_stop(noreload=False)
            else:
                engine.terminate([mine])
            if engine.wait_gone([mine], 20) or engine.server_pids(cfg.port):
                say("! managed engine still running -- repeat spark serve share off")
                return 1
            engine.forget()
        with engine.launch_lock():
            if _sharing_pid(cfg)[0]:
                say("! engine changed during revocation -- repeat spark serve share off")
                return 1
            new = secrets.token_urlsafe(32)
            vault.write_private(TOKEN_FILE, (new + "\n").encode(), durable=True)
            wire.drop_cache()
        if running or previous != "-":
            host = host if running else previous
            if not own_address(host):
                raise OSError("address unavailable")
            rc = serve.cmd_serve([] if unit else ["--host", host], by_hand=not unit)
            if (rc or _sharing_pid(cfg)[1] != host
                    or _key_status(host, cfg.port, old) not in (401, 403)
                    or _key_status(host, cfg.port, new) != 200):
                say("! revocation not verified -- repeat spark serve share off")
                return 1
        os.unlink(pending)
        say("ok     share        managed key rotated" + (" and old key refused" if running or previous != "-"
                                                       else " with engine stopped"))
        return 0
    except (OSError, ValueError, engine.EngineError):
        say("! revocation incomplete -- repeat spark serve share off")
        return 1


def cmd_share(args):
    cfg = config.load()
    if args and args[0] in ("-h", "--help", "help"):
        say(SHARE_USAGE.rstrip())
        return 0
    if not args or args[0] == "status":
        say("%s serve share -- %s" % (MARK, "on: the other users here use this model" if cfg.share
                                      else "off (spark serve share on)"))
        for piece, good, detail in share_facts(cfg):
            say("  %s %-14s %s" % (glyph("ok") if good else ("!" if cfg.share else glyph("na")), piece, detail))
        if cfg.share and not no_share():
            say("  a user joins: sudo gpasswd -a NAME spark, logs in again, then spark client %s" % _share_url())
        return 0
    if args[0] not in ("on", "off"):
        say(SHARE_USAGE.rstrip())
        return 2
    why = no_share()
    if args[0] == "on" and why:
        say("%s serve share -- %s" % (MARK, why))
        return 2
    if args[0] == "off":
        return _unshare(cfg)
    if os.path.exists(TOKEN_FILE + ".revoking"):
        say("! finish spark serve share off before sharing again")
        return 1
    set_keys(SITE_SHARE="yes")
    return apply(SHARE_ROWS, settings_saved=True)


# ----------------------------------------------------------------- client
CLIENT_URL = re.compile(r"^https?://[^/\s]+$")
CLIENT_USAGE = """%s client -- use another machine's model

  spark client          what is set, and whether the other machine answers
  spark client URL      use the model at URL; nothing runs here
  spark client off      stop; spark model auto picks a model for here

  to log in: spark user add NAME there, then spark user login NAME here
  your own llama-server: spark client URL [--key-file FILE]
  a page over https: --pin FINGERPRINT (spark serve --login there shows
  it) pins its certificate, or --ca FILE trusts the people who issued it
""" % MARK


def _trust(url, ca_file, pin):
    """What `spark client URL --ca FILE` and `--pin FINGERPRINT` save
    under ~/.config/spark/trust/, one file a host: the file given, or
    the page's own certificate when the fingerprint is its sha256, or
    the root the page's trust listener serves when the fingerprint is
    the root's. 0 when saved; 2, with the reason, when nothing matched.
    Trust is typed, never assumed: nothing is saved without a match."""
    import ssl
    import urllib.request
    from . import tls
    host = urlsplit(url).hostname or url
    port = urlsplit(url).port or 443
    if ca_file is not None:
        try:
            with open(ca_file, encoding="utf-8", errors="replace") as f:
                path = tls.save_trust(host, f.read())
        except (OSError, tls.TlsError) as e:
            say("%s client -- %s" % (MARK, e))
            return 2
        tls.HANDLER.refresh()
        say("* trust    %s saved for %s" % (path.replace(os.path.expanduser("~"), "~"), host))
        return 0
    pc = tls.peer_certificate(url)
    if pc and tls.same_pin(pc[0], pin):
        tls.save_trust(host, ssl.DER_cert_to_PEM_cert(pc[0]), pin=True)
        tls.HANDLER.refresh()
        say("* trust    the page's certificate is pinned for %s" % host)
        return 0
    root_url = "http://%s:%d/ca" % (host, port + tls.TRUST_PORT_OFFSET)
    try:
        with urllib.request.urlopen(urllib.request.Request(root_url), timeout=5) as r:
            der = r.read(65536)
    except (OSError, ValueError):
        der = b""
    if der and tls.same_pin(der, pin):
        try:
            tls.read_der(der)
            tls.save_trust(host, ssl.DER_cert_to_PEM_cert(der))
        except (tls.TlsError, ValueError) as e:
            say("%s client -- the root at %s does not read: %s" % (MARK, root_url, e))
            return 2
        tls.HANDLER.refresh()
        say("* trust    the root of %s is saved; its pages verify by name" % host)
        return 0
    say("%s client -- the fingerprint matches neither the certificate at %s nor a root at %s" % (MARK, host, root_url))
    if pc:
        say("  the page's certificate is %s" % tls.fingerprint(pc[0]))
    say("  compare with spark serve --login there")
    return 2


def cmd_client(args):
    from . import users, wire
    cfg = config.load()
    if args and args[0] in ("-h", "--help", "help"):
        say(CLIENT_USAGE.rstrip())
        return 0
    if not args or args[0] == "status":
        if not cfg.client:
            say("%s client -- off: this machine runs its own model" % MARK)
            return 0
        fh = wire.forge_health(cfg.peer_ai_url, cfg=cfg)
        st = "" if isinstance(fh, dict) or fh == "down" else wire.health(cfg.peer_ai_url)
        if isinstance(fh, dict) or st in ("ok", "loading"):
            wire.note_peer(cfg, cfg.peer_ai_url, "spark" if isinstance(fh, dict) else "engine")
        if wire.plain(cfg):
            # the user's own llama-server: no login, nothing to run there
            say("%s client -- of your engine at %s" % (MARK, cfg.peer_ai_url))
            peer = "down" if fh == "down" else st
            if st == "ok":
                try:
                    peer = "ok, " + config.model_name(wire.model_stem(cfg, cfg.peer_ai_url))
                except wire.BrainError as e:
                    peer = e.hint
            say("  %s %-12s %s" % (glyph("ok") if peer.startswith("ok") else "!", "engine", peer))
            me = users.account()[0]
            say("  %s %-12s %s" % (glyph("ok"), "account", "this machine is %s" % me if me
                                   else "made here at the first chat"))
            return 0
        say("%s client -- of %s, nothing runs here" % (MARK, cfg.peer_ai_url))
        if isinstance(fh, dict):
            up = fh.get("upstream", "down")
            peer = "ok, " + config.model_name(str(fh.get("model", "?"))) if up == "ok" else "up, its model " + up
        else:
            peer = "down" if fh == "down" else "engine " + st
        say("  %s %-12s %s" % (glyph("ok") if "ok" in peer else "!", "peer", peer))
        me = users.account()[0] if wire.account_token(cfg, cfg.peer_ai_url) else ""
        say("  %s %-12s %s" % (glyph("ok") if me else "!", "account",
                               "this machine is %s" % me if me else "no login -- " + _login_hint(cfg.peer_ai_url)))
        return 0
    if args[0] == "off":
        # the one deliberate promotion: the client shape ends here, then
        # `spark model auto` runs as on any server (cmd_model refuses a
        # choice while the shape holds). Off means off: SITE_PEER_AI_URL
        # goes too, so the other machine is never a candidate again (the
        # brain's order, wire.candidates) until `spark client URL`
        from . import engine
        own = engine.own_pids(cfg)
        joiner = cfg.token_file == SHARE_TOKEN and wire.shared_engine(cfg, cfg.peer_ai_url)
        if not joiner and ([p for p in engine.server_pids(cfg.port) if p not in own]
                           or (not own and wire.health(cfg.loopback_url()) in ("ok", "loading"))):
            # a server spark did not start holds the port (one started
            # with no --port in its command line answers there all the
            # same): spark's own engine would collide with it, and spark
            # never stops it. A joiner of this machine's shared engine
            # goes through, as before: that engine is the owner's
            say("%s client -- another server holds port %d -- stop it, or set SPARK_PORT" % (MARK, cfg.port))
            return 2
        say("* this machine runs its own model now")
        from . import tls
        if tls.forget_trust(urlsplit(cfg.peer_ai_url or "").hostname or "-"):
            say("* the certificate trusted for the other machine is forgotten")
        set_keys(SITE_AI_MODEL="auto", SITE_PEER_AI_URL="")
        wire.forget_peer()
        # a joiner's shared token, the key file of the user's own engine
        # and a preference for the other machine go too: each would still
        # send this machine there, or hand its key to spark's own engine
        gone = {}
        # (by value, whatever the peer record says or lacks: any key file
        # spark.env names was the other server's)
        if cfg.get("SPARK_API_KEY_FILE", "") == SHARE_TOKEN or cfg.spark_file.get("SPARK_API_KEY_FILE"):
            gone["SPARK_API_KEY_FILE"] = ""
        if cfg.spark_file.get("SPARK_API_KEY_ORIGIN"):
            gone["SPARK_API_KEY_ORIGIN"] = ""
        prefer = cfg.get("SPARK_PREFER_URL", "")
        if prefer and urlsplit(prefer).hostname == urlsplit(cfg.peer_ai_url or "").hostname:
            gone["SPARK_PREFER_URL"] = ""
        if gone:
            set_keys(_file=SPARK_ENV, **gone)
        from . import model
        return model.cmd_model(["auto"])
    key_file = None
    if "--key-file" in args:
        i = args.index("--key-file")
        given = args[i + 1] if i + 1 < len(args) else ""
        key_file = os.path.abspath(os.path.expanduser(given)) if given else ""
        args = args[:i] + args[i + 2:]
        if (not key_file or not os.path.isfile(key_file) or not os.access(key_file, os.R_OK)
                or re.search(r"[;`$()|&<>]", key_file)):
            say("%s client -- no file to read at %s -- --key-file FILE holds the key" % (MARK, given or "FILE"))
            return 2
    ca_file = pin = None
    for flag in ("--ca", "--pin"):
        if flag in args:
            i = args.index(flag)
            given = args[i + 1] if i + 1 < len(args) else ""
            args = args[:i] + args[i + 2:]
            if flag == "--ca":
                ca_file = os.path.abspath(os.path.expanduser(given)) if given else ""
                if not ca_file or not os.path.isfile(ca_file) or not os.access(ca_file, os.R_OK):
                    say("%s client -- no file to read at %s -- --ca FILE holds the certificate" % (MARK, given or "FILE"))
                    return 2
            else:
                from . import tls
                pin = tls.normal_pin(given)
                if not pin:
                    say("%s client -- --pin takes the sha256 fingerprint spark serve --login shows there" % MARK)
                    return 2
    if len(args) != 1:
        say(CLIENT_USAGE.rstrip())
        return 2
    url = args[0].rstrip("/")
    origin = wire.origin_url(url)
    if not CLIENT_URL.fullmatch(url) or not origin or urlsplit(url).query or urlsplit(url).fragment:
        say("%s client -- URL is http://host:port or https://host:port (spark serve --login there shows it)" % MARK)
        return 2
    if ca_file is not None or pin is not None:
        if not url.startswith("https://"):
            say("%s client -- --ca and --pin are for a page over https; %s is plain http" % (MARK, url))
            return 2
        rc = _trust(url, ca_file, pin)
        if rc:
            return rc
    if url.startswith("https://"):
        from . import tls
        why = tls.verify_error(url)
        if why:
            host = urlsplit(url).hostname or url
            say("%s client -- the certificate at %s is not trusted here: %s" % (MARK, host, why))
            pc = tls.peer_certificate(url)
            if pc:
                say("  sha256   %s" % tls.fingerprint(pc[0]))
                say("  compare it with spark serve --login there, then: spark client %s --pin FINGERPRINT" % url)
            say("  or the file of the people who issued it: spark client %s --ca FILE" % url)
            return 2
    from . import engine
    # spark's own engine as this machine ran it, read before the keys
    # change (a machine that served under a key file of its own)
    from . import lifecycle
    try:
        lifecycle.check_units()
    except (ValueError, OSError) as exc:
        say("! client -- %s" % exc)
        return 1
    ran = engine.own_pids(cfg)
    if key_file:
        set_keys(_file=SPARK_ENV, SPARK_API_KEY_FILE=key_file, SPARK_API_KEY_ORIGIN=origin)
    elif wire.shared_engine(cfg, url) and os.access(SHARE_TOKEN, os.R_OK) and not (
            cfg.spark_file.get("SPARK_API_KEY_FILE") and wire.same_origin(url, cfg.peer_ai_url)):
        # a shared engine on this box: use its group-readable token rather
        # than mint one of our own (which the engine would not accept)
        set_keys(_file=SPARK_ENV, SPARK_API_KEY_FILE=SHARE_TOKEN, SPARK_API_KEY_ORIGIN="")
        say("* using this machine's shared model")
    elif cfg.spark_file.get("SPARK_API_KEY_FILE") and not wire.same_origin(url, cfg.peer_ai_url):
        set_keys(_file=SPARK_ENV, SPARK_API_KEY_FILE="", SPARK_API_KEY_ORIGIN="")
    set_keys(SITE_PEER_AI_URL=url, SITE_AI_MODEL="none")
    wire.forget_peer()
    wire.drop_cache()
    cfg = config.load()
    its = wire.plain(cfg, probe=True)       # the user's own llama-server answers there
    rc = apply(["configs", "rc", "engine", "model", "services", "token"], settings_saved=True)
    if rc == 0:
        if its:
            say("* using your engine at %s -- spark never starts or stops it" % url)
        elif not wire.account_token(cfg, url):
            say("* then log in: " + _login_hint(url))
        # a machine that served: each unit would bring its server back at
        # boot -- stop and disable both here, remove their links, and say
        # so. The page's server too: it serves nothing on a client, and
        # `spark serve off` has nothing to switch there. The check's unit
        # goes the same way: a client has no check timer
        def drop(unit):
            done = False
            name = engine.unit_name(unit)
            if IS_MAC:
                try:
                    done = lifecycle.detach_jobs(name)
                except (ValueError, OSError) as exc:
                    die("client transition incomplete -- %s" % exc)
            elif init_shape() == "runit":
                # the service dir stays rendered; its `down` file keeps the server off
                if os.path.isfile(os.path.join(engine.service_dir(unit), "run")):
                    try:
                        lifecycle.stop_runit(unit)
                    except (ValueError, OSError) as exc:
                        die("client transition incomplete -- %s" % exc)
                    done = True
            else:
                # the check's timer is what is enabled; its service rides it
                for name in (["spark-check.timer", name] if unit == "check" else [name]):
                    try:
                        done = lifecycle.detach(name) or done
                    except (ValueError, OSError) as exc:
                        die("client transition incomplete -- %s" % exc)
            return done

        stopped = drop("serve")
        from . import forgeserve
        page = drop("forge")
        pid = forgeserve._pid()
        if pid:
            # a page's server started by hand, or one its unit has not let go of yet
            engine.terminate([pid])
            left = engine.wait_gone([pid], 15)
            if left:
                engine.terminate(left, force=True)
            page = True
        if page:
            forgeserve.forget()
        # spark's own engine alone: a llama-server spark did not start
        # on this port (the user's own) is never signalled
        now = engine.own_pids(cfg)
        pids = now + [p for p in ran if p not in now and p in engine.server_pids(cfg.port)]
        if pids:
            engine.terminate(pids)
            left = engine.wait_gone(pids, 15)
            if left:
                engine.terminate(left, force=True)
            stopped = True
        if stopped:
            engine.forget()
            say("* the engine that ran here is stopped")
        if page:
            say("* the page's server that ran here is stopped")
        if drop("check"):
            say("* the check that ran here is stopped")
    return rc


def _login_hint(url):
    from . import wire
    if not wire.private_forge_transport(url):
        return wire.FORGE_TLS_HINT
    host = urlsplit(url).hostname or url
    return "spark user add NAME on %s, then spark user login NAME here" % host



# --------------------------------------------------------------------- rc
# The rc hook: bootstrap's `rc` row appends one marked line to the login
# shell's rc file -- yours, a file or a symlink alike. Pure functions:
# the callers print the rows.
RC_MARKER = "config/spark/hook."
RC_LINE = {"bash": "[ -r ~/.config/spark/hook.bash ] && . ~/.config/spark/hook.bash   # spark: the AI at the prompt",
           "zsh": "[[ -r ~/.config/spark/hook.zsh ]] && source ~/.config/spark/hook.zsh   # spark: the AI at the prompt"}


def login_shell():
    """The login shell's basename: $SHELL, else the passwd entry."""
    s = os.environ.get("SHELL") or ""
    if not s:
        try:
            s = pwd.getpwuid(os.getuid()).pw_shell
        except KeyError:
            s = ""
    return os.path.basename(s) or "sh"


def rc_file(shell):
    """The rc file the `rc` row hooks for this shell (bash, zsh), else None."""
    name = {"bash": ".bashrc", "zsh": ".zshrc"}.get(shell)
    return os.path.join(HOME, name) if name else None


def _spark_link(path):
    """True when path is a symlink into the repository (spark's own file)."""
    if not os.path.islink(path):
        return False
    try:
        target = os.readlink(path)
    except OSError:
        return False
    return target.startswith(REPO + "/") or os.path.realpath(path).startswith(os.path.realpath(REPO) + "/")


def rc_hook_state(shell):
    """("hook" | "missing", path): the rc file sources the hook (the
    marker line) or lacks it (path None for a shell without an rc file
    to hook)."""
    path = rc_file(shell)
    if not path:
        return ("missing", None)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            if RC_MARKER in f.read():
                return ("hook", path)
    except OSError:
        pass
    return ("missing", path)


def main(sub, args):
    if sub == "headless":
        return cmd_headless(args)
    return cmd_client(args)
