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
    if os.path.lexists(path) and not owned(name):
        return True
    if (USER / (name + ".d")).exists():
        return True
    for link in USER.glob("*.wants/" + name):
        if not link.is_symlink() or link.resolve() != unit_source(name).resolve():
            return True
    if manager:
        from .engine import sysctl
        rc, out, _ = sysctl(["show", "-p", "FragmentPath,DropInPaths", name], timeout=5)
        for line in out.splitlines():
            key, _, value = line.partition("=")
            if key == "DropInPaths" and value:
                return True
            if key == "FragmentPath" and value and Path(value).resolve() != unit_source(name).resolve():
                return True
        if rc and sysctl(["show-environment"], timeout=5)[0] == 0:
            # A manager that cannot inspect a named, installed unit is unsafe.
            return bool(sysctl(["is-enabled", name], timeout=5)[1].strip() in ("enabled", "enabled-runtime"))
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
            for p in (source, Path(HOME, "Library/LaunchAgents", name), Path("/Library/LaunchDaemons", name)):
                if not os.path.lexists(p):
                    continue
                import plistlib
                try:
                    with p.open("rb") as f:
                        info = plistlib.load(f)
                    args = info.get("ProgramArguments", [])
                    if (not p.is_symlink() and info.get("Label") == "spark." + unit
                            and args[:2] == [str(Path(BIN_DIR, "spark")), unit]
                            and "Program" not in info):
                        continue
                except (OSError, ValueError, plistlib.InvalidFileException):
                    pass
                raise ValueError("unrecognized launchd file %s -- inspect it first" % name)
    else:
        root = Path(CONFIG_DIR, "sv")
        for unit in ("spark-check", "spark-serve", "spark-forge"):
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
        if sysctl(["disable", "--now", name], timeout=30)[0]:
            raise ValueError("could not disable " + name)
        if sysctl(["is-active", name])[1].strip() in ("active", "activating", "deactivating"):
            raise ValueError(name + " is still running")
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
        if args[0] == "units":
            check_units()
        else:
            tool(args[1], args[0])
    except (OSError, ValueError) as exc:
        sys.exit("! spark -- %s" % exc)
