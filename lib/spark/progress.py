"""First-run downloads. Observe byte counts only. The installers still
own the transfers, verification, atomic moves and failure cleanup."""

import contextlib
import math
import os
import re
import stat
import threading
import time

from . import config, say

# Release asset sizes in bytes, keyed by the flavours in engine.FLAVOURS.
# The suite requires a new set when the engine pin moves.
RELEASE = "b11960"
ENGINE_BYTES = {
    "macos-arm64": 16465074, "macos-x64": 12205764,
    "ubuntu-arm64": 18411465, "ubuntu-x64": 22686210,
    "ubuntu-vulkan-arm64": 28828107, "ubuntu-vulkan-x64": 35474467,
}


def size(path):
    try:
        st = os.lstat(path)
        return st.st_size if stat.S_ISREG(st.st_mode) else 0
    except OSError:
        return 0


def _engine_size(tmp):
    # Only bootstrap's mktemp directory inside this run's private TMPDIR.
    try:
        with os.scandir(tmp) as entries:
            for d in entries:
                if d.is_dir(follow_symlinks=False):
                    n = size(os.path.join(d.path, "llama.tgz"))
                    if n:
                        return n
    except OSError:
        pass
    return 0


def _amount(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return "%s %s" % (format(n, ".1f").removesuffix(".0"), unit)
        n /= 1024


class Download:
    def __init__(self, name, total, measure, out=say):
        self.name, self.total, self.measure, self.out = name, total, measure, out
        self.last = 0
        self.started = None

    def announce(self):
        self.out("* downloading %s (%s)" % (self.name, _amount(self.total)))
        self.started = time.monotonic()

    def sample(self, now):
        done = self.measure()
        if not done:
            # Packages and earlier files do not count toward this transfer.
            self.started, self.last = now, 0
            return
        if done >= self.total or done == self.last:
            return
        if done < self.last:
            self.started, self.last = now, done
            return
        self.last = done
        left = (self.total - done) * (now - self.started) / done
        self._line(done, max(1, math.ceil(left)))

    def _line(self, done, seconds):
        self.out("* %s -- %s of %s done, %d s left" %
                 (self.name, _amount(done), _amount(self.total), seconds))

    def finish(self):
        # Only the caller knows whether the installer verified the file.
        self._line(self.total, 0)


@contextlib.contextmanager
def watch(items):
    if not items:
        yield
        return
    for item in items:
        item.announce()
    stop = threading.Event()

    def monitor():
        while not stop.wait(1):
            for item in items:
                item.sample(time.monotonic())

    worker = threading.Thread(target=monitor)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()


def planned(cfg, plan, tmp):
    """Read the dry run. Only a known asset or a model table row can
    supply a name, size and path. Never follow a path from the report."""
    models = {r[0]: r for r in config.model_tables()}
    result, seen = [], set()
    for line in plan:
        fields = line.split()
        if fields[:4] == ["would", "engine", "install", "llama.cpp"]:
            if len(fields) < 6 or fields[4] != RELEASE or fields[5] not in ENGINE_BYTES:
                raise ValueError("unknown engine size -- spark check engine")
            result.append(Download("engine", ENGINE_BYTES[fields[5]], lambda: _engine_size(tmp)))
        elif len(fields) >= 4 and fields[0] == "would" and fields[1] in ("model", "ember") and fields[2] == "download":
            row = models.get(fields[3])
            if (not row or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,127}", row[0])
                    or os.path.basename(row[1]) != row[1] or row[1] in ("", ".", "..") or not 0 < row[3] < 2**63):
                raise ValueError("invalid model download -- spark check models")
            partial = os.path.join(cfg.models_dir, row[1] + ".part")
            if os.path.islink(partial):
                raise ValueError("the partial model is a link -- spark check models")
            if partial not in seen:
                seen.add(partial)
                result.append(Download(row[0], row[3], lambda path=partial: size(path)))
    return result
