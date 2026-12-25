"""Ownership checks shared by the installer, the updater and removal."""

import hashlib
import json
import os
import stat
import sys
from pathlib import Path

from . import BIN_DIR, CONFIG_DIR, HOME, IS_MAC, REPO, STATE_DIR, init_shape, say, vault

UNITS = ("spark-serve.service", "spark-forge.service", "spark-check.timer", "spark-check.service")
USER = Path(HOME, ".config/systemd/user")


def linked(path, target):
    return path.is_symlink() and os.readlink(path) == str(target)


def unit_source(name):
    return Path(REPO, "linux/home/.config/systemd/user", name)


def owned(name):
    return linked(USER / name, unit_source(name)) and unit_source(name).is_file()


def conflict(name, *, manager=True):
    """An exact link alone cannot authorize a shadowed or overridden unit."""
    path = USER / name
    if USER.is_symlink() or (os.path.lexists(path) and not owned(name)):
        return True
    if (USER / (name + ".d")).exists():
        return True
    for link in USER.glob("*.*/*"):
        if link.name != name or not link.parent.name.endswith((".wants", ".requires")):
            continue
        if link.parent.is_symlink() or not link.is_symlink() or os.path.realpath(link) != str(unit_source(name)):
            return True
    if manager:
        from .engine import sysctl
        rc, out, _ = sysctl(["show", "-p", "FragmentPath,DropInPaths", name], timeout=5)
        for line in out.splitlines():
            key, _, value = line.partition("=")
            if key == "DropInPaths" and value:
                return True
            if key == "FragmentPath" and value and os.path.realpath(value) != str(unit_source(name)):
                return True
        if rc and sysctl(["show-environment"], timeout=5)[0] == 0:
            # A manager that cannot inspect a named, installed unit is unsafe.
            return (owned(name) or sysctl(["is-enabled", name], timeout=5)[1].strip() in ("enabled", "enabled-runtime")
                    or sysctl(["is-active", name], timeout=5)[1].strip() in ("active", "activating"))
    return False


def check_units():
    if init_shape() == "systemd":
        for name in UNITS:
            if conflict(name):
                raise ValueError("unrecognized user unit %s -- inspect it before continuing" % name)
    elif IS_MAC:
        for unit in ("check", "serve", "forge"):
            name = "spark.%s.plist" % unit
            source = Path(CONFIG_DIR, "launchd", name)
            agent = Path(HOME, "Library/LaunchAgents", name)
            daemon = Path("/Library/LaunchDaemons", name)
            for p in (source, agent, daemon):
                if not os.path.lexists(p):
                    continue
                import plistlib
                try:
                    with p.open("rb") as f:
                        info = plistlib.load(f)
                    args = info.get("ProgramArguments", [])
                    mode = "--porcelain" if unit == "check" else "--foreground"
                    if (not p.parent.is_symlink() and not p.is_symlink() and info.get("Label") == "spark." + unit
                            and args == [str(Path(BIN_DIR, "spark")), unit, mode]
                            and "Program" not in info):
                        continue
                except (OSError, ValueError, plistlib.InvalidFileException):
                    pass
                raise ValueError("unrecognized launchd file %s -- inspect it first" % name)
            from . import run
            for domain, path in (("gui/%d" % os.getuid(), agent), ("system", daemon)):
                rc, out = run(["launchctl", "print", domain + "/spark." + unit], timeout=5)
                if rc == 0 and (not path.is_file() or
                                 not any(line.strip() == "path = " + str(path) for line in out.splitlines())):
                    raise ValueError("unrecognized launchd job -- inspect spark." + unit)
    else:
        root = Path(CONFIG_DIR, "sv")
        for unit in ("spark-check", "spark-serve", "spark-forge"):
            if (root / unit).exists() and not (root / unit / "run").is_file():
                raise ValueError("missing service script -- inspect " + unit)
            for rel in ("run", "finish", "log/run"):
                p = root / unit / rel
                if root.is_symlink() or p.parent.is_symlink() or (root / unit).is_symlink() or p.is_symlink():
                    raise ValueError("unexpected service link -- inspect " + unit)
                if p.exists() and (not p.is_file() or b"rendered by spark install.sh" not in p.read_bytes()[:256]):
                    raise ValueError("unrecognized service script -- inspect " + unit)


def detach(name, dry=False):
    """Stop only an owned unit. Leave its link intact on a manager error."""
    from .engine import sysctl
    link = USER / name
    if not owned(name):
        return False
    if conflict(name):
        raise ValueError("unrecognized unit -- inspect " + name)
    if dry:
        return True
    if sysctl(["show-environment"])[0] == 0:
        enabled = ("enabled", "enabled-runtime")
        running = ("active", "activating", "deactivating", "reloading")
        if sysctl(["is-enabled", name])[1].strip() in enabled or sysctl(["is-active", name])[1].strip() in running:
            if sysctl(["disable", "--now", name], timeout=30)[0]:
                raise ValueError("could not disable " + name)
            if (sysctl(["show-environment"])[0] or sysctl(["is-active", name])[1].strip() in running
                    or sysctl(["is-enabled", name])[1].strip() in enabled):
                raise ValueError("could not confirm shutdown of " + name)
    elif any(USER.glob("*.wants/" + name)):
        raise ValueError("user manager unavailable -- sign in and retry")
    if owned(name):
        link.unlink()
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
    if ours and action == "remove":
        dest.unlink()
    return ours


def main(args):
    try:
        if args[0] == "activation":
            print(activation(args[1] == "apply"))
        elif args[0] == "units":
            check_units()
        else:
            tool(args[1], args[0])
    except (OSError, ValueError) as exc:
        sys.exit("! spark -- %s" % exc)


def remember_activation():
    from . import state_dir
    state_dir()
    vault.write_private(os.path.join(STATE_DIR, "service-policy"), b"local-v1\n", durable=True)


def activation(apply):
    """Never turn the old auto default into new permission to start."""
    from . import config, engine, site, SPARK_ENV, TOKEN_FILE
    cfg = config.load()
    if cfg.client or cfg.base_url:
        return "client"
    check_units()
    if init_shape() == "systemd" and any(
            any(USER.glob("*.wants/" + name)) for name in UNITS[:2]):
        if engine.sysctl(["show-environment"])[0]:
            raise ValueError("cannot confirm enabled servers -- sign in with a user manager and retry")
    policy = Path(STATE_DIR, "service-policy")
    if not policy.is_symlink() and policy.is_file() and policy.stat().st_size == 9 and policy.read_bytes() == b"local-v1\n":
        return "configured"
    prior = (os.path.lexists(SPARK_ENV) or os.path.lexists(TOKEN_FILE)
             or any(owned(name) for name in UNITS) or Path(BIN_DIR, "spark").is_symlink())
    if not prior:
        if apply:
            remember_activation()
        return "fresh"
    changes = {}
    if cfg.service == "auto":
        argv = engine.live_args(cfg)
        if not cfg.own("SPARK_SERVE_HOST") and argv:
            hosts = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "--host"]
            if hosts not in (["127.0.0.1"], ["localhost"]):
                raise ValueError("existing engine address needs a choice -- set SPARK_SERVE_HOST in spark.env "
                                 "to its exact address or 127.0.0.1 before updating")
        active = engine.unit_state(cfg)[0] == "run"
        if active and not cfg.own("SPARK_SERVE_HOST") and not argv:
            raise ValueError("cannot confirm the running engine address -- set SPARK_SERVE_HOST in spark.env")
        if not active:
            changes["SPARK_SERVICE"] = "none"
    if cfg.forge != "off" and (cfg.service != "auto" and cfg.forge == "auto"
                               or engine.unit_state(cfg, "forge")[0] != "run"):
        changes["SPARK_FORGE"] = "off"
    if apply:
        if changes:
            site.set_keys(_file=SPARK_ENV, _quiet=True, **changes)
        remember_activation()
    return "held" if changes else "configured"
