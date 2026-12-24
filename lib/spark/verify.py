# spark.verify -- sha256 verification of downloaded model files, cached so
# `spark check` can afford to run it on every pass. Nothing here deletes a
# file: a mismatch is reported, never removed (spark model rm does that).

import hashlib
import json
import os
import time

from . import STATE_DIR, config, state_dir
from . import bounded, vault

VERIFY_JSON = os.path.join(STATE_DIR, "verify.json")
CHUNK = 2**20        # 1 MiB
MAX_AGE = 86400       # a cached hash is trusted for a day


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _load_cache():
    try:
        with bounded.regular(VERIFY_JSON, nofollow=True) as f:
            raw = f.read(bounded.HISTORY_BYTES + 1)
            if len(raw) > bounded.HISTORY_BYTES:
                return {}
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _save_cache(cache):
    state_dir()
    if os.path.islink(VERIFY_JSON):
        raise OSError("refusing a linked verify cache")
    vault.write_private(VERIFY_JSON, json.dumps(cache).encode())


def inventory(cfg):
    """Catalog pins plus every installed or explicitly selected local weight."""
    known = {}
    for row in config.model_tables():
        known.setdefault(row[1], []).append((row[0], row[4]))
    paths = [os.path.join(cfg.models_dir, name) for name in known]
    try:
        paths += [os.path.join(cfg.models_dir, name) for name in sorted(os.listdir(cfg.models_dir))
                  if name.endswith(".gguf") and name not in known]
    except FileNotFoundError:
        pass
    override = getattr(cfg, "model", "")
    if override:
        paths.append(os.path.join(cfg.models_dir, override))
    for path in dict.fromkeys(paths):
        if os.path.isfile(path):
            fname = os.path.basename(path)
            yield path, known.get(fname, [(fname, "")])


def _identity(path):
    st = os.stat(path)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def verify_all(cfg, force=False, selected=None):
    """Hash only pinned files, using the same inventory at launch and verification."""
    cache, now, changed, out = _load_cache(), time.time(), False, []
    for path, pins in inventory(cfg):
        if selected is not None and path not in selected:
            continue
        key = os.path.abspath(path)
        identity = _identity(path)
        entry = cache.get(key)
        cached = bool(not force and isinstance(entry, dict) and entry.get("identity") == identity
                      and isinstance(entry.get("sha"), str) and type(entry.get("at")) in (float, int)
                      and now - MAX_AGE <= entry["at"] <= now)
        if not cached and pins[0][1]:
            digest = _hash_file(path)
            if _identity(path) != identity:
                raise OSError("model changed during verification")
            cache[key] = entry = {"sha": digest, "identity": identity, "at": now}
            changed = True
        for name, sha in pins:
            status = ("ok" if entry["sha"] == sha else "bad") if sha else "unverified"
            out.append({"name": name, "file": os.path.basename(path), "path": path, "bytes": identity[2],
                        "status": status, "cached": cached, "at": entry["at"] if sha else now})
    if changed:
        _save_cache(cache)
    return out
