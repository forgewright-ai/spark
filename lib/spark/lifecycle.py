"""Ownership checks shared by the installer, the updater and removal."""

import hashlib
import json
import os
import plistlib
import pwd
import stat
import sys
from pathlib import Path

from . import BIN_DIR, CONFIG_DIR, HOME, REPO, STATE_DIR, init_shape, run, say, vault

POLICY = b"local-v1\n"
UNITS = ("spark-serve.service", "spark-forge.service", "spark-check.timer", "spark-check.service")
USER = Path(HOME, ".config/systemd/user")


def linked(path, target):
    return path.is_symlink() and os.readlink(path) == str(target)


def unit_source(name):
    return Path(REPO, "linux/home/.config/systemd/user", name)


def owned(name):
    return linked(USER / name, unit_source(name)) and unit_source(name).is_file()


def unit_trees():
    runtime = Path("/run/user/%d" % os.getuid())
    return {USER, Path(os.environ.get("XDG_CONFIG_HOME") or Path(HOME, ".config"), "systemd/user"),
            runtime / "systemd/user", Path(os.environ.get("XDG_RUNTIME_DIR") or runtime, "systemd/user")}


def scheduled(name):
    # disable can remove a primary link before the manager stops the
    # service. Even a dangling enablement link must survive for recovery.
    return any((root != USER and os.path.lexists(root / name)) or any(root.glob("*.wants/" + name))
               for root in unit_trees())


def conflict(name, *, manager=True):
    """An exact link alone cannot authorize a shadowed or overridden unit."""
    path = USER / name
    if USER.is_symlink() or (os.path.lexists(path) and not owned(name)):
        return True
    # disable removes aliases too, including links created by hand. Only
    # the unit itself and the target specified by its Install section belong here.
    target = {"spark-serve.service": "default.target", "spark-forge.service": "default.target",
              "spark-check.timer": "timers.target"}.get(name)
    for root in unit_trees():
        if root.is_symlink() or os.path.lexists(root / (name + ".d")):
            return True
        if not root.is_dir():
            continue
        wanted = root / (target + ".wants") / name if target else None
        for link in root.rglob("*"):
            # enable --runtime also creates a direct link in the runtime
            # tree to the same installed fragment (not an arbitrary alias).
            if link == path or (link == root / name and linked(link, unit_source(name))):
                continue
            # systemctl disable also follows the basename of the immediate
            # target, even when that target is an unrelated ordinary file.
            if link.name == name or (link.is_symlink() and (
                    Path(os.readlink(link)).name == name or os.path.realpath(link) == str(unit_source(name)))):
                if link != wanted or not link.is_symlink() or os.path.realpath(link) != str(unit_source(name)):
                    return True
            if link.is_symlink() and link.name.endswith((".wants", ".requires")) and (link / name).exists():
                return True
    if manager:
        from .engine import sysctl
        rc, out, _ = sysctl(["show", "-p", "FragmentPath,DropInPaths", name], timeout=5)
        for line in out.splitlines():
            key, _, value = line.partition("=")
            if key == "DropInPaths" and value:
                return True
            if key == "FragmentPath" and value and os.path.realpath(value) != str(unit_source(name)):
                # systemd caches the old link path even after unlink. Only
                # a validated second link can authorize its reconstruction.
                if value != str(path) or os.path.lexists(path) or not unit_source(name).is_file():
                    return True
                if not scheduled(name):
                    # Its companion can be cached too. Never target a
                    # missing service that is still running.
                    if name != "spark-check.service" or not scheduled("spark-check.timer"):
                        return True
                    en, state = unit_state(name)
                    if en != "not-found" or state not in ("inactive", "failed"):
                        return True
        if rc and sysctl(["show-environment"], timeout=5)[0] == 0:
            # A manager that cannot inspect a named, installed unit is unsafe.
            return (owned(name) or scheduled(name) or sysctl(["is-enabled", name], timeout=5)[1].strip() in ("enabled", "enabled-runtime")
                    or sysctl(["is-active", name], timeout=5)[1].strip() in ("active", "activating"))
    return False


MANAGER_LOST = "user manager unavailable -- sign in and retry"


def offline(witness=None):
    if init_shape() == "launchd":
        pending = any(os.path.lexists(Path(HOME, "Library/LaunchAgents", name + ".plist"))
                      for name in ("spark.serve", "spark.forge"))
    else:
        pending = any(scheduled(name) for name in UNITS)
    if (witness and Path(witness).exists()) or pending:
        raise ValueError(MANAGER_LOST)


def check_units(witness=None, *, applying=False):
    states = {}
    shape = init_shape()
    if shape == "systemd":
        from .engine import sysctl
        managed = False
        for name in UNITS:
            if conflict(name):
                raise ValueError("unrecognized user unit %s -- inspect it before continuing" % name)
            if owned(name) or scheduled(name):
                if sysctl(["show-environment"], timeout=5)[0] == 0:
                    states[name] = unit_state(name)
                    managed = True
                else:
                    # systemctl start works on a linked unit without
                    # enabling it. On a booted host we need the manager
                    # before applying over an existing server link.
                    if managed or (applying and name in UNITS[:2] and os.path.isdir("/run/systemd/system")):
                        raise ValueError(MANAGER_LOST)
                    offline()
        # Keep this fact for this bootstrap invocation only. A later bus
        # failure must not turn a required stop into a managerless skip.
        if managed and witness:
            Path(witness).touch(exist_ok=False)
    elif shape == "launchd":
        for name in ("spark.check", "spark.serve", "spark.forge"):
            for domain, path in jobs(name):
                loaded = job_loaded(name, domain, path)
                # A missing GUI cannot clear an observed login server.
                # Track system jobs separately for independent removal.
                if witness and loaded and name != "spark.check":
                    suffix = ".system." + name if domain == "system" else ""
                    Path(str(witness) + suffix).touch()
    else:
        user = pwd.getpwuid(os.getuid()).pw_name
        check_supervisor(Path(os.environ.get("SPARK_ETC_SV") or "/etc/sv", "runsvdir-" + user))
        for base in {Path(CONFIG_DIR), Path(HOME, ".config/spark")}:
            check_runit(base / "sv")
    return states


DAEMONS = Path("/Library/LaunchDaemons")


def jobs(name):
    if name not in ("spark.check", "spark.serve", "spark.forge"):
        raise ValueError("unknown launchd job")
    plist = name + ".plist"
    template = Path(REPO, "templates/.config/spark/launchd", plist)
    prefix = os.environ.get("HOMEBREW_PREFIX") or run(["brew", "--prefix"])[1].strip() or "/usr/local"
    expected = render(template).replace(b"@BREW_PREFIX@", os.fsencode(prefix))
    agent = Path(HOME, "Library/LaunchAgents", plist)
    daemon = DAEMONS / plist
    for path in (Path(CONFIG_DIR, "launchd", plist), agent, daemon):
        if not os.path.lexists(path):
            continue
        if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
            if path != daemon:
                if path.read_bytes() == expected:
                    continue
            else:
                # plutil reserializes the template when adding UserName.
                try:
                    want = plistlib.loads(expected)
                    want["UserName"] = pwd.getpwuid(os.getuid()).pw_name
                    if plistlib.dumps(plistlib.loads(path.read_bytes())) == plistlib.dumps(want):
                        continue
                except (ValueError, TypeError, plistlib.InvalidFileException):
                    pass
        raise ValueError("unrecognized launchd file -- inspect " + str(path))
    return (("gui/%d" % os.getuid(), agent), ("system", daemon))


def job_loaded(name, domain, path, *, strict=False):
    target = domain + "/" + name
    rc, out = run(["launchctl", "print", target])
    if rc == 0:
        if path.is_file() and any(line.strip() == "path = " + str(path) for line in out.splitlines()):
            return True
        raise ValueError("unrecognized launchd job -- inspect " + target)
    # launchctl's service-not-found status. No GUI session on a new
    # headless install is harmless, but not evidence of a successful stop.
    if rc != 113 and (strict or path.exists() or os.path.lexists(Path(STATE_DIR, "spark.backup.json"))):
        raise ValueError("cannot confirm launchd state -- inspect " + target)
    return False


def unload_job(name, domain, path, root, *, disable=False):
    target = domain + "/" + name
    if disable and run(root + ["launchctl", "disable", target], timeout=20)[0]:
        raise ValueError("cannot disable " + target)
    if run(root + ["launchctl", "bootout", target], timeout=30)[0] or job_loaded(
            name, domain, path, strict=True):
        raise ValueError("cannot confirm unload -- inspect " + target)


def detach_jobs(name, dry=False, scope="both"):
    found = False
    for domain, path in jobs(name):
        system = domain == "system"
        if scope != "both" and system != (scope == "system"):
            continue
        loaded = job_loaded(name, domain, path, strict=scope == "system")
        if not path.exists():
            continue
        found = True
        if dry:
            continue
        root = ["sudo"] if system and os.getuid() else []
        if loaded:
            unload_job(name, domain, path, root)
        jobs(name)  # recheck the render before removal
        if root:
            if run(root + ["rm", "-f", str(path)], timeout=30)[0] or os.path.lexists(path):
                raise ValueError("cannot remove " + str(path))
        else:
            path.unlink()
    return found


def render(template):
    return template.read_bytes().replace(b"@HOME@", os.fsencode(HOME)).replace(
        b"@USER@", os.fsencode(pwd.getpwuid(os.getuid()).pw_name))


def check_supervisor(root):
    run = root / "run"
    if root.is_symlink() or run.is_symlink():
        raise ValueError("unexpected supervisor link -- inspect " + str(root))
    if not root.exists():
        return
    if not os.path.lexists(run) and not os.path.lexists(root / "control/t"):
        return  # only non-script files left after a previous removal
    if not run.is_file():
        raise ValueError("missing supervisor script -- inspect " + str(root))
    if b"rendered by spark bootstrap.sh" not in run.read_bytes():
        return  # independently managed runsvdir
    for path, name in ((run, "run"), (root / "control/t", "term")):
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or path.read_bytes() != render(Path(REPO, "linux/runit", name))):
            raise ValueError("unrecognized supervisor script -- inspect " + str(path))


def check_runit(root):
    for unit in ("spark-check", "spark-serve", "spark-forge"):
        d = root / unit
        if (root.is_symlink() or d.is_symlink() or (d / "log").is_symlink()
                or (d / "supervise").is_symlink() or (d / "log/supervise").is_symlink()):
            raise ValueError("unexpected service link -- inspect " + unit)
        if not d.exists():
            continue
        if not os.path.lexists(d / "run") and not any(
                os.path.lexists(d / r) for r in ("finish", "log/run", "down")):
            continue  # only unrelated files left after a previous removal
        for rel in ("run", "finish", "log/run", "down"):
            p = d / rel
            if rel != "run" and not os.path.lexists(p):
                continue
            template = Path(REPO, "templates/.config/spark/sv", unit, rel)
            expected = b"" if rel == "down" else render(template)
            if (p.is_symlink() or not p.is_file() or p.stat().st_uid != os.getuid()
                    or p.stat().st_size != len(expected) or p.read_bytes() != expected):
                raise ValueError("unrecognized service file -- inspect " + str(p))


def stop_runit(unit):
    from . import engine
    d = Path(engine.service_dir(unit))
    if not (d / "run").is_file() and not (d / "supervise").is_dir():
        return
    os.close(vault.open_private(str(d / "down"), os.O_WRONLY | os.O_CREAT | os.O_APPEND))
    if os.path.lexists(d / "supervise"):
        rc, _, _ = engine.svctl(["stop", str(d)])
        status, out, _ = engine.svctl(["status", str(d)])
        if rc or status or engine.parse_sv_status(out) != "down":
            raise ValueError("cannot confirm service stop -- inspect " + str(d))


def unit_state(name):
    """Negative answers have defined output and status. A bus error has neither."""
    from .engine import sysctl
    rc, out, _ = sysctl(["is-enabled", name], timeout=5)
    enabled = out.strip()
    codes = {"enabled": 0, "enabled-runtime": 0, "static": 0, "linked": 1, "linked-runtime": 1,
             "disabled": 1, "not-found": 4}
    if codes.get(enabled) != rc or (enabled == "not-found" and owned(name)):
        raise ValueError("cannot confirm enablement of " + name)
    rc, out, _ = sysctl(["is-active", name], timeout=5)
    active = out.strip()
    if active in ("active", "reloading", "refreshing") and rc == 0:
        return enabled, active
    if active in ("inactive", "failed", "activating", "deactivating") and rc == 3:
        return enabled, active
    # After disable --now removes the linked fragment, systemd can
    # report failed/4 for the stopped timer, inactive/4 for a service.
    if active in ("inactive", "failed") and rc == 4 and enabled == "not-found":
        return enabled, active
    raise ValueError("cannot confirm activity of " + name)


def disable(name):
    from .engine import sysctl
    if not owned(name) or conflict(name):
        raise ValueError("unrecognized unit -- inspect " + name)
    en, active = unit_state(name)
    if en in ("enabled", "enabled-runtime"):
        cmd = ["disable"] + (["--runtime"] if en == "enabled-runtime" else []) + ["--now", name]
    elif active not in ("inactive", "failed"):
        cmd = ["stop", name]
    else:
        return
    try:
        if sysctl(cmd, timeout=60)[0] or sysctl(["show-environment"])[0]:
            raise ValueError("could not confirm shutdown of " + name)
        verify_stopped(name)
    except (ValueError, OSError):
        restore_unit_link(name)
        raise


def verify_stopped(name):
    en, active = unit_state(name)
    if active not in ("inactive", "failed"):
        raise ValueError("still running -- inspect " + name)
    if en in ("enabled", "enabled-runtime") or scheduled(name):
        raise ValueError("stopped but still enabled -- inspect " + name)


def restore_unit_link(name):
    # disable --now can unlink the fragment before the stop fails. Keep
    # this ownership evidence for a retry, without enabling or replacing.
    link = USER / name
    if not os.path.lexists(link):
        link.symlink_to(unit_source(name))


def detach(name, dry=False):
    """Stop only an owned unit. Leave its link intact on a manager error."""
    from .engine import sysctl
    link = USER / name
    if not owned(name) and not scheduled(name):
        # A loaded timer can outlive even the last link. Never give its
        # command path back to another tool until absence is established.
        if not os.path.lexists(Path(STATE_DIR, "spark.backup.json")):
            return False
        if sysctl(["show-environment"])[0]:
            if os.path.isdir("/run/systemd/system"):
                raise ValueError(MANAGER_LOST)
            return False
        en, active = unit_state(name)
        if active in ("inactive", "failed") and en not in ("enabled", "enabled-runtime"):
            return False
        raise ValueError("missing unit link -- inspect %s and run install.sh before retrying" % name)
    if conflict(name):
        raise ValueError("unrecognized unit -- inspect " + name)
    if dry:
        return True
    if sysctl(["show-environment"])[0]:
        if (scheduled(name) or os.path.isdir("/run/systemd/system")
                or os.path.lexists(Path(STATE_DIR, "spark.backup.json"))):
            raise ValueError(MANAGER_LOST)
        # A container without a booted manager or an enabled unit.
        link.unlink()
        return True
    if not owned(name):
        # A validated secondary link points straight into this installation.
        restore_unit_link(name)
        if sysctl(["daemon-reload"], timeout=30)[0]:
            raise ValueError("cannot reload user manager for " + name)
    disable(name)
    if owned(name):
        link.unlink()
    try:
        if sysctl(["daemon-reload"], timeout=30)[0]:
            raise ValueError("cannot reload user manager after removing " + name)
        verify_stopped(name)
    except (ValueError, OSError):
        restore_unit_link(name)
        raise
    return True


def _identity(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        raise ValueError("foreign tool -- move it aside before installing: " + str(path))
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            digest.update(block)
    return [st.st_dev, st.st_ino, st.st_mode, st.st_mtime_ns, digest.hexdigest()]


def tool(name, action):
    if name not in ("spark", "explain"):
        raise ValueError("unknown tool")
    dest, src = Path(BIN_DIR, name), Path(REPO, "bin", name)
    backup = dest.with_name(name + ".before-spark")
    receipt = Path(STATE_DIR, name + ".backup.json")
    ours = linked(dest, src)
    if action == "install":
        if ours:
            return
        if os.path.lexists(dest):
            identity = _identity(dest)
            if os.path.lexists(receipt) or os.path.lexists(backup):
                raise ValueError("backup already exists -- inspect " + str(backup))
            os.link(dest, backup, follow_symlinks=False)
            vault.write_private(str(receipt), json.dumps(identity).encode(), durable=True)
            if _identity(backup) != identity or _identity(dest) != identity:
                raise ValueError("tool changed during install -- inspect " + str(backup))
            dest.unlink()
            say("back up " + str(backup))
        try:
            dest.symlink_to(src)
        except OSError:
            if not os.path.lexists(dest) and receipt.exists():
                tool(name, "remove")
            raise
        return
    if os.path.lexists(receipt):
        if (receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 512
                or json.loads(receipt.read_bytes()) != _identity(backup)
                or (not ours and os.path.lexists(dest))):
            raise ValueError("backup or destination changed -- inspect " + str(backup))
        if action == "remove":
            if ours:
                dest.unlink()
            os.link(backup, dest)
            receipt.unlink()
            backup.unlink()
            say("restored " + str(dest))
        return True
    if action == "remove" and os.path.lexists(backup):
        say("! no backup receipt -- kept " + str(backup) + " for manual recovery")
    if ours and action == "remove":
        dest.unlink()
    return ours


def main(args):
    try:
        if args[0] == "activation":
            print(activation(args[1] == "apply", args[2] if len(args) > 2 else None))
        elif args[0] == "supervisor":
            sys.stdout.buffer.write(render(Path(REPO, "linux/runit", args[1])))
        elif args[0] == "state":
            print(*unit_state(args[1]))
        elif args[0] == "disable":
            disable(args[1])
        elif args[0] == "unload":
            detach_jobs(args[1], scope=args[2])
        elif args[0] == "offline":
            offline(args[1])
        elif args[0] == "units":
            check_units()
        else:
            tool(args[1], args[0])
    except (OSError, ValueError) as exc:
        sys.exit("! spark -- %s" % exc)


def remember_activation():
    from . import state_dir
    state_dir()
    vault.write_private(os.path.join(STATE_DIR, "service-policy"), POLICY, durable=True)


class AddressChoice(ValueError):
    """An old implicit bind is neither permission to share nor to disconnect."""

    def __init__(self, host=""):
        self.host = host
        super().__init__("choose engine access -- run spark update at a terminal "
                         "or set SPARK_SERVE_HOST in spark.env")


def activation(apply, witness=None, *, updating=False):
    """Never turn the old auto default into new permission to start."""
    from . import config, engine, site, SPARK_ENV, TOKEN_FILE
    cfg = config.load()
    if cfg.client or cfg.base_url:
        return "client"
    states = check_units(witness, applying=apply)
    policy = Path(STATE_DIR, "service-policy")
    if not policy.is_symlink() and policy.is_file() and policy.stat().st_size == len(POLICY) and policy.read_bytes() == POLICY:
        return "configured"
    prior = (os.path.lexists(SPARK_ENV) or os.path.lexists(TOKEN_FILE)
             or any(owned(name) for name in UNITS) or Path(BIN_DIR, "spark").is_symlink())
    if not prior:
        if apply:
            remember_activation()
        return "fresh"
    changes = {}
    # An invocation can restrict this run. It cannot establish what future
    # invocations without that environment are authorized to start.
    if cfg.own("SPARK_SERVICE", "auto") == "auto":
        argv = engine.live_args(cfg)
        if not cfg.own("SPARK_SERVE_HOST") and argv:
            hosts = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "--host"]
            if hosts not in (["127.0.0.1"], ["localhost"]):
                raise AddressChoice(hosts[0] if len(hosts) == 1 else "")
        active = engine.unit_state(cfg)[0] == "run"
        if active and not cfg.own("SPARK_SERVE_HOST") and not argv:
            raise AddressChoice()
        if not active:
            changes["SPARK_SERVICE"] = "none"
    if cfg.own("SPARK_FORGE", "auto") != "off" and engine.unit_state(cfg, "forge")[0] != "run":
        changes["SPARK_FORGE"] = "off"
    if updating or os.environ.get("SPARK_UPDATING") == "1":
        # A stopped, scheduled legacy service is ambiguous. Do not turn
        # an observation into a permanent opt-out or an implicit start.
        for key, name in (("SPARK_SERVICE", UNITS[0]), ("SPARK_FORGE", UNITS[1])):
            if key in changes and name in states:
                enabled, active = states[name]
                if active != "inactive" or enabled in ("enabled", "enabled-runtime"):
                    raise ValueError("%s is %s -- start or disable it before updating" % (name, active))
    if apply:
        if changes:
            site.set_keys(_file=SPARK_ENV, _quiet=True, **changes)
        remember_activation()
    return "held" if changes else "configured"
