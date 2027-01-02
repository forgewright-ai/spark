# spark.engine -- the model server on this machine: where the engine and
# the model are, how to start llama-server and find it again, and what the
# service manager (systemd, runit or launchd) thinks of it.

import errno
import fcntl
import os
import re
import signal
import subprocess
import time
from contextlib import contextmanager, nullcontext

from . import (CONFIG_DIR, HOME, IS_MAC, LOCK_FILE, PID_FILE, REPO, SERVE_LOG, SERVE_URL_FILE, STATE_DIR, TOKEN_FILE, config,
               init_shape, is_musl, hinted, run, state_dir)
from . import vault

EX_CONFIG = 78          # sysexits: a missing engine, model or token -- not a crash

# The two roles a served model plays (the plan's naming): `spark` is the
# small model at the prompt line, `ember` the larger one for conversations.
# The line never needs more context than this; the ember uses SPARK_CTX.
ROLES = ("spark", "ember")
SPARK_LINE_CTX = 4096
ROUTER_DIR = os.path.join(STATE_DIR, "router")      # spark.gguf, ember.gguf, presets.ini
WARM_TIMEOUT = 30


class EngineError(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


# --------------------------------------------------------------- locations
def engine_dir(cfg):
    return cfg.engine_dir or config.default_engine_dir()


def engine_bin(cfg):
    p = os.path.join(engine_dir(cfg), "llama-server")
    return p if os.access(p, os.X_OK) else ""


def bench_bin(cfg):
    """llama-bench sits beside llama-server in the engine dir, or ''."""
    p = os.path.join(engine_dir(cfg), "llama-bench")
    return p if os.access(p, os.X_OK) else ""


def pinned_version():
    """LLAMA_VERSION out of engine.env -- one cached file read, no
    network: the login greeting (spark ver) must stay fast."""
    return config.engine_pins().get("LLAMA_VERSION", "?")


# The release asset per OS/arch/build (the engine step's tarball name
# and its sha key in engine.env); check.py's ENGINE_FLAVOURS lists the
# same six names for the row's display.
FLAVOURS = {
    ("Darwin", "arm64", "metal"): ("macos-arm64", "LLAMA_SHA_MACOS_ARM64"),
    ("Darwin", "x86_64", "metal"): ("macos-x64", "LLAMA_SHA_MACOS_X64"),
    ("Linux", "x86_64", "vulkan"): ("ubuntu-vulkan-x64", "LLAMA_SHA_LINUX_VULKAN_X64"),
    ("Linux", "x86_64", "cpu"): ("ubuntu-x64", "LLAMA_SHA_LINUX_X64"),
    ("Linux", "aarch64", "vulkan"): ("ubuntu-vulkan-arm64", "LLAMA_SHA_LINUX_VULKAN_ARM64"),
    ("Linux", "aarch64", "cpu"): ("ubuntu-arm64", "LLAMA_SHA_LINUX_ARM64"),
}


def flavour(sysname, machine, build):
    """(asset name, sha) for this OS/arch/build, ('', '') when there is
    no pin -- the engine step then leverages a build the machine has. A
    musl libc (Void's second flavour) has no pin either: the tarballs are
    glibc builds, and `get` says so before anything is cloned."""
    if is_musl():
        return "", ""
    name, key = FLAVOURS.get((sysname, machine, build), ("", ""))
    return name, (config.engine_pins().get(key, "") if key else "")


SPEED_CAP_GB = {"cpu": 3, "vulkan": 6, "metal": 20}     # the largest file auto takes, per backend (the one home)


def speed_cap_gb(cfg):
    """The largest model file (GB) an auto choice takes on this backend:
    the size classes SPEED_TABLE keeps at about 8 tok/s or better -- cpu
    up to 3 GB (~10), vulkan up to 6 GB (~9), metal anything that fits."""
    return SPEED_CAP_GB.get(backend(cfg, card=False), SPEED_CAP_GB["cpu"])


# the billions that work per token, from a row's name: a MoE's active
# experts (qwen3-30b-a3b, gemma4-26b-a4b) or a Gemma edge model's
# effective size (gemma4-e4b: per-layer embeddings fill its file, and
# they are looked up, not computed, for each token)
WORKING = re.compile(r"-[ae](\d+)b(?:-|$)")


def working_b(name):
    """A row's working parameters in billions, from its name, or None.
    Such a row runs at a small model's speed whatever its file weighs."""
    m = WORKING.search(name.lower())
    return int(m.group(1)) if m else None


def _usable(row, cap_gb):
    """The file is at or under the cap; a row of 4B working parameters
    or less counts as the small class, as speed_estimate does (measured
    on the box: 26B-A4B 24.5 tok/s on its Vulkan iGPU, E4B 16.8 tok/s on
    its CPU alone). No cap: everything is."""
    work = working_b(row[0])
    return cap_gb is None or (work is not None and work <= 4) or row[3] <= cap_gb * 2**30


def _pick(auto, all_rows, choice, budget, beside=0.0, cap_gb=None, ranked=None):
    """One row (sorted by ram_gb) for a choice: none -> None; a name ->
    that row from the list or yours (or None when there is no such row),
    never second-guessed; auto -> a row of `auto` (the tested,
    open-license rows: config.auto_rows) whose ram_gb fits the budget
    beside `beside` GB and whose file is under the speed cap. With
    `ranked` (the same rows in the list's order, its priority) the first
    of them that fits; without, the largest. Nothing under the cap fits:
    the smallest row that fits (never nothing while something fits). An
    untested row, or one under another license, is by-name only."""
    if choice == "none":
        return None
    if choice == "auto":
        fits = [r for r in auto if beside + r[5] <= budget]
        usable = [r for r in fits if _usable(r, cap_gb)]
        first = [r for r in (ranked or ()) if r in usable]
        if first:
            return first[0]
        return usable[-1] if usable else (fits[0] if fits else None)
    for r in all_rows:
        if r[0] == choice:
            return r
    return None


def _card_share(row):
    """GiB of a row's file that go to the card: of a Gemma edge model only
    half does, its per-layer embeddings stay in RAM (E4B: 2.4 of 5.0)."""
    return row[3] / 2**30 * (0.5 if re.search(r"-e\d+b(?:-|$)", row[0].lower()) else 1)


def on_card(row, mib):
    """The whole model fits an NVIDIA card of `mib`, with 5% to spare."""
    return _card_share(row) * 1.1 + 1.5 <= mib / 1024 * 0.95


def _kept(row):
    """A row's grounding score, 0 to 1."""
    kept, _, run_ = ((row[10] if row else "") or "0/1").split()[0].partition("/")
    return int(kept) / int(run_)


def _card_pick(cfg, row, ranked, mib):
    """The first model in the list that fits the card, when it scores at
    least as well as `row`, the pick without the card, or when `row` cannot
    start: a graphics build puts it on the card, and it is larger than
    that. Else None, and the card changes nothing."""
    best = next((r for r in ranked if on_card(r, mib)), None) if mib else None
    stuck = row and backend(cfg, card=False) == "vulkan" and _card_share(row) > mib / 1024
    return best if best and (stuck or _kept(best) >= _kept(row)) else None


def _choose(cfg, cap_gb):
    from . import mem_total_gb
    try:
        # the list is ranked: its order is the priority, so auto takes
        # the first tested row that fits, for the prompt line and for the
        # chat model beside it. `rows` (by RAM) keeps the smallest first,
        # the line's model beside an auto chat model
        table = config.model_tables()
        rows = sorted(enumerate(table), key=lambda ir: (ir[1][5], bool(ir[1][10]), -ir[0]))
        rows = [r for _i, r in rows]
    except SystemExit:
        table = rows = []
    auto = config.auto_rows(rows)
    ranked = config.auto_rows(table)
    budget = mem_total_gb() * cfg.ai_budget / 100.0
    sc, ec = cfg.model_choice, cfg.ember_model
    spark = ember = None
    if sc == "auto":
        if ec != "none" and auto:
            ember = _pick(auto, rows, ec, budget, auto[0][5], cap_gb,
                          [r for r in ranked if r[1] != auto[0][1]])
            if ember:
                spark = auto[0]
        if not spark:
            spark = _pick(auto, rows, "auto", budget, 0.0, cap_gb, ranked)
            spark = _card_pick(cfg, spark, ranked, cfg.card_mib) or spark
            ember = None
    else:
        spark = _pick(auto, rows, sc, budget)
        ember = _pick(auto, rows, ec, budget, spark[5], cap_gb,
                      [r for r in ranked if r[1] != spark[1]]) if spark else None
    if ember and spark and ember[1] == spark[1]:
        ember = None
    return {"spark": spark, "ember": ember}


def chosen_rows(cfg):
    """{"spark": row|None, "ember": row|None} from models.env (and yours),
    the rule in its one place (bootstrap.sh eval's the picks through lib/spark/facts.py):
    ember none (the default) -> no ember; ember NAME -> that row; ember
    auto -> the first usable row, in the list's order, that fits the
    SITE_AI_BUDGET percent (default 60) of RAM+GPU beside the spark row. spark none -> no spark;
    spark NAME -> that row; spark auto -> the smallest row when an ember
    then fits beside it, else the first usable row in the list's order
    that fits alone (the default, with the ember none), with no ember. auto reads only the tested, open-license rows (config.auto_rows).
    Usable = the file is under this backend's speed cap
    (speed_cap_gb); nothing usable fits -> the smallest row that fits. A
    name is never second-guessed. The same file in both roles is one model
    doing both: no ember. No spark row (none, or a name that is not there)
    means nothing is served here: no ember either."""
    return _choose(cfg, speed_cap_gb(cfg))


def card_choice(cfg, mib):
    """The row auto takes because of an NVIDIA card of `mib`, or None when
    the card changes nothing. A chat model beside it: as without a card."""
    if IS_MAC or mib <= 0 or cfg.ember_model != "none" or cfg.ai_build == "cpu":
        return None
    table = config.model_tables()
    rows = sorted(table, key=lambda r: r[5])
    ranked = config.auto_rows(table)
    from . import mem_total_gb
    row = _pick(config.auto_rows(rows), rows, "auto", mem_total_gb() * cfg.ai_budget / 100.0, 0.0, speed_cap_gb(cfg), ranked)
    return _card_pick(cfg, row, ranked, mib)


def cap_note(cfg):
    """One line for the table's header when the speed cap held a bigger
    auto pick back (facts.py hands it to bootstrap), else ""."""
    if _choose(cfg, None) == chosen_rows(cfg):
        return ""
    return "auto picks files under %d GB on %s: bigger ones are slow" % (speed_cap_gb(cfg), backend(cfg))


def chosen_model_name(cfg, role="spark"):
    """The file a role's choice names in models.env, or "" (none, nothing
    fits, no such row). Empty for none."""
    r = chosen_rows(cfg).get(role)
    return r[1] if r else ""


def model_file(cfg, role="spark"):
    """The .gguf a role serves. spark: SPARK_MODEL (name in the models dir,
    or a path); else the file SITE_AI_MODEL chose, when it is there.
    Only auto may fall back to the newest .gguf in the models dir.
    ember: the file SITE_EMBER_MODEL chose, when it is there and is not
    the spark file. Empty when there is none."""
    if role == "ember":
        chosen = chosen_model_name(cfg, "ember")
        p = os.path.join(cfg.models_dir, chosen) if chosen else ""
        return p if p and os.path.isfile(p) and p != model_file(cfg) else ""
    m = cfg.model
    if m:
        p = m if os.path.isabs(m) else os.path.join(cfg.models_dir, m)
        return p if os.path.isfile(p) else ""
    choice = cfg.model_choice
    if choice.strip().lower() == "none":
        return ""    # the user chose none; a stray .gguf on disk is not a choice
    chosen = chosen_model_name(cfg)
    if chosen and os.path.isfile(os.path.join(cfg.models_dir, chosen)):
        return os.path.join(cfg.models_dir, chosen)
    if choice != "auto":
        return ""    # a named choice is not permission to serve a different file
    from . import verify
    files = [path for path, pins in verify.inventory(cfg) if pins[0][1]]
    return max(files, key=os.path.getmtime) if files else ""


def roles(cfg):
    """{"spark": file|"", "ember": file|""}: the model each role serves."""
    return {r: model_file(cfg, r) for r in ROLES}


def unavailable_model_hint(cfg):
    """A specific hint after an explicit primary choice could not be resolved."""
    if cfg.model:
        return "model from SPARK_MODEL is unavailable -- check its file path"
    choice = cfg.model_choice
    if choice != "auto" and choice.strip().lower() != "none":
        return hinted("selected model %s is unavailable -- sk model list or sk update") % choice
    return ""


def resolve_for_spawn(cfg):
    """(engine binary, the spark role's model path), or EngineError(78)
    naming the remedy. A named ember without a catalog row or a downloaded
    file cannot silently become the prompt line's model."""
    b = engine_bin(cfg)
    if not b:
        raise EngineError(hinted("the engine is missing -- sk update"), EX_CONFIG)
    m = model_file(cfg)
    if not m:
        raise EngineError(unavailable_model_hint(cfg) or hinted("no model downloaded -- sk update"), EX_CONFIG)
    _check_files(cfg, roles(cfg))
    ec = cfg.ember_model
    if ec not in ("auto", "none"):
        chosen = chosen_model_name(cfg, "ember")
        if not chosen:
            # The picker omits a second role for the same catalog file.
            # Accept that intentional one-model launch, not an unknown name.
            try:
                shared = any(r[0] == ec and os.path.join(cfg.models_dir, r[1]) == m
                             for r in config.model_tables())
            except SystemExit:
                shared = False
            if shared:
                return b, m
            raise EngineError(hinted("no chat model named %s -- sk model --chat list") % ec, EX_CONFIG)
        if not os.path.isfile(os.path.join(cfg.models_dir, chosen)):
            raise EngineError(hinted("selected chat model %s is unavailable -- sk update") % ec, EX_CONFIG)
    return b, m


def _check_files(cfg, files):
    from . import verify
    paths = set(filter(None, files.values()))
    try:
        rows = verify.verify_all(cfg, selected=paths)
    except OSError as exc:
        raise EngineError(hinted("cannot verify the selected model -- sk model verify"), EX_CONFIG) from exc
    if (not files.get("spark") or paths != {r["path"] for r in rows} or any(
            r["status"] == "bad" or (r["status"] == "unverified" and not cfg.model) for r in rows)):
        raise EngineError(hinted("selected model damaged or unavailable -- sk model verify"), EX_CONFIG)


CPU_ROOT = "/sys/devices/system/cpu"
CGROUP_ROOT = "/sys/fs/cgroup"
PROC_CGROUP = "/proc/self/cgroup"


def _cpu_limit(count):
    """Whole workers within the tightest visible quota, including parents."""
    from pathlib import Path
    root = Path(CGROUP_ROOT)
    try:
        groups = Path(PROC_CGROUP).read_text().splitlines()
    except (OSError, UnicodeError):
        groups = []
    for group in groups or ["0::/"]:
        fields = group.split(":", 2)
        if len(fields) != 3:
            continue
        controllers = fields[1]
        if controllers and "cpu" not in controllers.split(","):
            continue
        base = root
        if controllers:
            base = next((root / d for d in ("cpu", "cpu,cpuacct", "cpuacct,cpu")
                         if (root / d).is_dir()), root)
        path = base if ".." in fields[2].split("/") else base / fields[2].lstrip("/")
        while True:
            try:
                if controllers:
                    quota = (path / "cpu.cfs_quota_us").read_text()
                    period = (path / "cpu.cfs_period_us").read_text()
                else:
                    quota, period = (path / "cpu.max").read_text().split()
                if int(quota) > 0 and int(period) > 0:
                    count = min(count, max(1, int(quota) // int(period)))
            except (OSError, ValueError):
                pass
            if path == base:
                break
            path = path.parent
    return count


def cpu_workers():
    """b11960 skips efficiency cores and assumes a second thread per
    performance core. Count the actual sibling sets in our affinity mask.
    The batch pool inherits -t unless explicitly set."""
    if IS_MAC:
        return ""
    try:
        allowed = os.sched_getaffinity(0)
    except (AttributeError, OSError):
        allowed = range(os.cpu_count() or 0)
    if not allowed:
        return ""
    limit = _cpu_limit(len(allowed))
    cores = set()
    for cpu in allowed:
        try:
            with open(os.path.join(CPU_ROOT, "cpu%d/topology/thread_siblings_list" % cpu)) as f:
                siblings = f.read().strip()
        except (OSError, UnicodeError):
            siblings = ""
        cores.add(siblings or cpu)
        if len(cores) >= limit:
            break
    return str(len(cores))


def tuning_args(cfg, layers=None):
    """The performance knobs, as llama-server and llama-bench both take them."""
    args = ["-ngl", layers or cfg.ngl, "-fa", cfg.flash_attn, "-ctk", cfg.kv, "-ctv", cfg.kv]
    threads = cfg.threads or cpu_workers()
    if threads:
        args += ["-t", threads]
    return args


def settings_key(cfg):
    """One string naming the settings a measurement was taken with."""
    return "ngl=%s fa=%s kv=%s t=%s" % (cfg.ngl, cfg.flash_attn, cfg.kv, cfg.threads or "auto")


def _preset(name, path, ctx, cfg, reasoning, layers=None):
    """One [name] section of presets.ini: the long option names llama-server
    takes, without dashes. reasoning = off makes a thinking model answer
    the prompt line plainly, and a budget of 0 holds a model that thinks
    with the switch off; the ember keeps the model's own default."""
    lines = ["[%s]" % name, "model = %s" % path, "ctx-size = %s" % ctx, "n-gpu-layers = %s" % (layers or cfg.ngl)]
    if reasoning:
        lines.append("reasoning = %s" % reasoning)
    if reasoning == "off":
        lines.append("reasoning-budget = 0")
    lines += ["webui = 0", "cache-ram = 0", "parallel = 1", "flash-attn = %s" % cfg.flash_attn,
              "cache-type-k = %s" % cfg.kv, "cache-type-v = %s" % cfg.kv]
    threads = cfg.threads or cpu_workers()
    if threads:
        lines.append("threads = %s" % threads)
    return "\n".join(lines) + "\n"


def _link(path, target):
    """A symlink at path to target (replaced when it points elsewhere), or
    none when target is empty."""
    try:
        if os.readlink(path) == target:
            return
    except OSError:
        pass
    try:
        os.remove(path)
    except OSError:
        pass
    if target:
        os.symlink(target, path)


def write_router(cfg, layers=None):
    """The router's directory: spark.gguf and ember.gguf (symlinks to the
    two roles' files; a stale ember link goes when there is none) and
    presets.ini rendered from the config. Returns (dir, presets path)."""
    state_dir()
    os.makedirs(ROUTER_DIR, exist_ok=True)
    os.chmod(ROUTER_DIR, 0o700)
    files = roles(cfg)
    for role in ROLES:
        _link(os.path.join(ROUTER_DIR, role + ".gguf"), files[role])
    ini = _preset("spark", files["spark"], SPARK_LINE_CTX, cfg, "off", layers)
    if files["ember"]:
        ini += "\n" + _preset("ember", files["ember"], cfg.ctx, cfg, "", layers)
    path = os.path.join(ROUTER_DIR, "presets.ini")
    fd = vault.open_private(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(ini)
    return ROUTER_DIR, path


def model_stem(path):
    return os.path.basename(path).replace(".gguf", "")


# the prompt cache in host RAM (#166). The line's prompt carries the
# machine, about 7,000 tokens, and one slot means any other prompt (the
# launcher's steps, a chat) replaces it: a 26B read it again whole in
# 17 s. With memory to spare llama-server keeps the replaced prompts in
# host RAM up to a budget and brings one back by its prefix; --swa-full
# makes a sliding-window model's cache whole, without which the kept
# prompt cannot be cut back to its prefix and is read again anyway.
# Measured on a 32 GB box (16 of them the iGPU's): 1.8 GB for the whole
# window, 0.6 GB for three kept prompts, and the line's reply after a
# steps call in 2.1 s. Below CACHE_RAM_MIN_GB nothing is kept, as v1.7
# decided (a 12B on a 16 GB box climbed to 90 % RAM in a day), nor with
# an ember: the memory is the second model's.
CACHE_RAM_MIB = 2048
CACHE_RAM_MIN_GB = 24


def host_cache_budget(cfg):
    """The prompt cache in host RAM spark gives llama-server, in MiB as
    llama-server takes it: CACHE_RAM_MIB on a machine of CACHE_RAM_MIN_GB
    or more serving one model, "0" (off) otherwise."""
    from . import mem_total_gb
    if roles(cfg)["ember"] or mem_total_gb() < CACHE_RAM_MIN_GB:
        return "0"
    return str(CACHE_RAM_MIB)


def server_cmd(cfg, host, *, launch=False):
    """The llama-server argv. With an ember: the router (one process, one
    port; a child per model on demand, presets.ini giving each its args;
    the request's `model` field picks spark or ember). Without: the single
    server as v0.3, aliased spark and by its file stem, so `model: spark`
    (or anything) is accepted and /v1/models still names the file."""
    files = roles(cfg)
    if launch:
        _check_files(cfg, files)
    # the prompt cache in RAM is host_cache_budget's: off unless the
    # machine has the memory (llama-server's own default, 8 GiB, is more
    # than a small box has). SPARK_EXTRA_ARGS comes last and may set a
    # budget of its own (--cache-ram N, MiB).
    # --offline: no fetch of anything, whatever a flag or a variable
    # says (the pinned build knows it; nothing spark serves is remote).
    # -np 1: one slot, the whole context one request's. Left to itself
    # llama-server opens four and shares one cache of SPARK_CTX among
    # them, so two 4k prompts fill it and a third purges a slot's warm
    # prefix (#157); the page runs one generation at a time anyway. The
    # room itself is SPARK_CTX, set by hand
    cache = host_cache_budget(cfg)
    common = (["--host", host, "--port", str(cfg.port), "--cache-ram", cache]
              + (["--swa-full"] if cache != "0" else [])
              + ["--offline", "-np", "1", "--sse-ping-interval", "10"])
    layers = card_layers(cfg) if launch else cfg.ngl
    if files["ember"]:
        d, ini = write_router(cfg, layers)
        return ([engine_bin(cfg), "--models-dir", d, "--models-preset", ini, "--models-max", "2"] + common
                + ["--api-key-file", cfg.local_token_file, "--no-webui", "--no-slots"] + cfg.extra_args)
    write_router(cfg, layers)              # keeps the dir honest: drops a stale ember link
    m = files["spark"]
    # one model in both roles answers the prompt line: no thinking, as the
    # router's [spark] preset says (a thinking model's reasoning is not
    # JSON, and it is slow), the budget 0 for a model that thinks with the
    # switch off; SPARK_EXTRA_ARGS comes last and may say otherwise
    return ([engine_bin(cfg), "-m", m, "--alias", "spark," + model_stem(m)] + common
            + ["-c", cfg.ctx, "--reasoning", "off", "--reasoning-budget", "0",
               "--api-key-file", cfg.local_token_file, "--no-webui", "--no-slots"]
            + tuning_args(cfg, layers) + cfg.extra_args)


def live_args(cfg):
    """The argv of spark's engine on the configured port, or None.
    Another user's engine, or one on a different port, says nothing
    about this instance's settings. A process can exit between reads."""
    for pid in own_pids(cfg):
        line = pid_cmdline(pid)
        if line and pids_in_ps("%d %s" % (pid, line), cfg.port):
            return line.split()
    return None


def host_cache(argv):
    """The prompt cache budget in MiB the running server was given (the
    last --cache-ram wins): "0" is off, "" when the flag is absent."""
    val = ""
    for i, a in enumerate(argv):
        if a in ("--cache-ram", "-cram") and i + 1 < len(argv):
            val = argv[i + 1]
        elif a.startswith("--cache-ram="):
            val = a.split("=", 1)[1]
    return val


# ------------------------------------------------------------------- warm
def models_status(cfg, url, timeout=5.0):
    """{alias: "loaded"|"unloaded"|...} from /v1/models: the router reports
    each model's state; a single server lists its one model, loaded. {}
    when nothing answers."""
    from . import wire
    try:
        return {alias: ("loaded" if loaded else "unloaded") for alias, _stem, loaded in wire.models(cfg, url, timeout)}
    except wire.BrainError:
        return {}


def warm(cfg, url):
    """One 1-token request per served role, so the children are loaded
    before anyone asks (the router loads on first use, which would make
    the first `?` wait). Errors are ignored; returns the roles that
    answered, in ROLES order."""
    import json
    import urllib.request
    from . import wire
    listed = models_status(cfg, url)
    files = roles(cfg)
    done = []
    for role in ROLES:
        if role not in listed:
            continue
        body = json.dumps({"model": role, "messages": [{"role": "user", "content": "hi"}],
                           "max_tokens": 1, "stream": False}).encode()
        req = urllib.request.Request(url + "/v1/chat/completions", data=body, headers=wire.request_headers(cfg, url))
        t0 = time.monotonic()
        try:
            with wire.open_request(req, WARM_TIMEOUT) as r:
                reply = json.loads(wire.read_body(r, 65536, WARM_TIMEOUT))
            wire.check_envelope(reply)
            choices = reply.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                continue
            wire.check_finish(choices[0])
            msg = choices[0].get("message")
            if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
                continue
            done.append(role)
        except (OSError, ValueError, RecursionError, wire.BrainError):
            continue
        # the router loads a model on its first request: that request's
        # time is the load (a model already loaded measures nothing)
        if listed[role] != "loaded" and files.get(role):
            record_load(files[role], time.monotonic() - t0)
    return done


def _loads_path():
    from . import look
    return look.LOADS_FILE


def record_load(model_file, seconds):
    """Keep how long `model_file` took to load (a basename -> seconds
    map in loads.json), so the next wait for it can show an estimate.
    Recorded on every machine, awake or not: a state write, no output."""
    import json
    path = _loads_path()
    try:
        with open(path, encoding="utf-8") as f:
            loads = json.load(f)
        if not isinstance(loads, dict):
            loads = {}
    except (OSError, ValueError):
        loads = {}
    loads[os.path.basename(model_file)] = round(float(seconds), 1)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with os.fdopen(vault.open_private(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), "w", encoding="utf-8") as f:
            json.dump(loads, f, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass


def last_load(model_file):
    """Seconds the last load of `model_file` took, or None when never measured."""
    import json
    try:
        with open(_loads_path(), encoding="utf-8") as f:
            v = json.load(f).get(os.path.basename(model_file or ""))
        return float(v) if v and float(v) > 0 else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def measured_file(cfg):
    """The model file a wait for /health measures, or "": a single server
    answers only once its model is loaded; the router answers at once and
    loads each model on its first request (warm measures those)."""
    files = roles(cfg)
    return files["spark"] if files["spark"] and not files["ember"] else ""


def waking_bar(expected):
    """The waking bar (text.Estimate) where the living layer draws it:
    awakened, the motion part active on stderr, and stdout a terminal
    too (wait_ready's dots go there, and a unit's log keeps them). None
    anywhere else, so every other wait prints today's bytes."""
    import sys
    try:
        from . import look
        if not (look.active("motion", sys.stderr) and sys.stdout.isatty()):
            return None
        from . import text
        return text.Estimate("waking", expected, sys.stderr)
    except Exception:       # noqa: BLE001 -- the bar is never a reason to fail
        return None


def wait_load(cfg, label, probe, timeout, interval=1.0):
    """wait_ready for the engine coming up (grammar rule 6), measured: the
    seconds to ready go to record_load for the model a single server
    loads (only when it had to wait: an engine already up measures
    nothing). Awakened at a terminal the waking bar replaces the dots,
    and `label` follows it so the caller's ` ready` tail still reads;
    everywhere else it is wait_ready, byte for byte."""
    import sys
    from . import wait_ready
    model = measured_file(cfg)
    waited = []

    def counted():
        v = probe()
        if not v:
            waited.append(1)
        return v

    t0 = time.monotonic()
    bar = waking_bar(last_load(model) if model else None)
    if bar is None:
        up = wait_ready(label, counted, timeout, interval)
    else:
        up = None
        bar.start()
        try:
            up = wait_ready("", counted, timeout, interval)
        finally:
            bar.stop()
            if label:
                sys.stdout.write(label if up else label + "\n")
                sys.stdout.flush()
    if up and model and waited:
        record_load(model, time.monotonic() - t0)
    return up


SYSFS_DRM = os.environ.get("SPARK_SYSFS_DRM", "/sys/class/drm")


def gpu_info():
    """Linux amdgpu/i915 counters readable without root, or {} (macOS has
    none without sudo): of two cards, the one with more memory. Keys:
    busy (percent), vram_used, vram_total, gtt_used, gtt_total (bytes),
    name."""
    if IS_MAC and "SPARK_SYSFS_DRM" not in os.environ:
        return {}
    try:
        cards = sorted(c for c in os.listdir(SYSFS_DRM) if re.match(r"^card\d+$", c))
    except OSError:
        return {}
    best = {}
    for c in cards:
        d = os.path.join(SYSFS_DRM, c, "device")
        info = {}
        for key, name in (("busy", "gpu_busy_percent"), ("vram_used", "mem_info_vram_used"),
                          ("vram_total", "mem_info_vram_total"), ("gtt_used", "mem_info_gtt_used"),
                          ("gtt_total", "mem_info_gtt_total")):
            try:
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    info[key] = int(f.read().strip())
            except (OSError, ValueError):
                pass
        if info.get("vram_total", 0) > best.get("vram_total", 0):
            info["name"] = c
            best = info
    return best


def nvidia_card(drivers=("nvidia", "nouveau")):
    """An NVIDIA card with its driver loaded. It has no counter here, so a
    built-in card's numbers beside it say nothing about the model."""
    from pathlib import Path
    return any(os.path.basename(os.path.realpath(d)) in drivers
               for d in Path(SYSFS_DRM).glob("card*/device/driver"))


def _run_apart(cmd, timeout, env=None):
    """run(), for a program that asks a card's driver: a driver that hangs
    leaves it where no signal reaches, so past the limit it is killed and
    never waited for."""
    import tempfile
    try:
        with tempfile.TemporaryFile() as f:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.DEVNULL, env=env,
                                 start_new_session=True)
            end = time.monotonic() + timeout
            while p.poll() is None:
                if time.monotonic() > end:
                    p.kill()
                    return -1, ""
                time.sleep(0.05)
            f.seek(0)
            return p.returncode, f.read(65536).decode("utf-8", "replace")
    except OSError:
        return -1, ""


def nvidia_mib():
    """The largest NVIDIA card's memory in MiB, from the driver's own
    nvidia-smi: 0 with no such card, driver or memory of its own, -1 when
    the driver is there and gives no answer in 5 s.
    Cards are never added up."""
    if IS_MAC or not nvidia_card(("nvidia",)):
        return 0
    rc, out = _run_apart(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], 5)
    return max([int(x) for x in out.split("\n") if re.fullmatch(r"\s*[0-9]{1,7}\s*", x)], default=0) if rc == 0 else -1


def intel_render():
    """An Intel DRM render node can use shared RAM without a VRAM counter.
    This selects the installer packages only. It proves no Vulkan support."""
    if IS_MAC:
        return ""
    from pathlib import Path
    for card in sorted(Path(SYSFS_DRM).glob("card[0-9]*")):
        device = card / "device"
        try:
            if (card.name[4:].isdigit() and (device / "vendor").read_text().strip().lower() == "0x8086"
                    and os.path.basename(os.readlink(device / "driver")) in ("i915", "xe")):
                for p in sorted((device / "drm").iterdir()):
                    if re.fullmatch(r"renderD[0-9]+", p.name):
                        return "/dev/dri/" + p.name
        except (OSError, UnicodeError):
            continue
    return ""


def render_node():
    """Use the same Intel node for setup, discovery and the actual run."""
    return (not gpu_info() and intel_render()) or "/dev/dri/renderD128"


def layer_policy(cfg):
    """The requested server setting, without starting a device probe."""
    if IS_MAC or cfg.get("SPARK_NGL") or cfg.ai_build == "vulkan":
        return cfg.ngl
    if any(
            arg.split("=")[0] in ("-dev", "--device", "-ngl", "--gpu-layers", "--n-gpu-layers")
            for arg in cfg.extra_args):
        return cfg.ngl
    if cfg.ai_build == "cpu":
        return "0"
    if cfg.card_mib:
        return "auto"                      # the engine itself keeps what the card cannot hold in RAM
    return "auto" if not gpu_info() and intel_render() else cfg.ngl


def launch_layers(cfg):
    """Probe once per automatic Intel launch or benchmark, with the same
    render group and driver environment. Discovery alone proves no offload."""
    layers = layer_policy(cfg)
    if layers != "auto" or cfg.get("SPARK_NGL"):
        return layers
    if cfg.card_mib:
        rc, out = _run_apart(render_wrap([engine_bin(cfg), "--list-devices"]), 10, server_env(cfg))
        if rc == 0 and re.search(r"^\s*Vulkan[0-9]+: .*NVIDIA", out, re.M):
            return "auto"
        if rc == 0 and gpu_info():
            return cfg.ngl                 # the card is off: the built-in one, as without it
        _card_off()
        return "0"
    rc, out = run(render_wrap([engine_bin(cfg), "--list-devices"]), timeout=5, env=server_env(cfg), stdin="")
    if rc == 0:
        for line in out.splitlines():
            if re.fullmatch(r"Vulkan[0-9]+: Intel.* \([1-9][0-9]* MiB, [1-9][0-9]* MiB free\)", line.strip(), re.I):
                return "auto"
    return "0"


# the engine's environment, a named line each. llama-server reads every
# LLAMA_ARG_* variable as a flag, and the newer builds know --rpc, a
# p2p --connect and remote backends: a stray variable in a shell could
# open a path off this machine. So the engine gets what it needs and
# nothing it reads as a flag (the principle "Privacy by design")
ENV_KEEP = (
    "PATH", "HOME", "USER", "LOGNAME",       # the process's own
    "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",  # its files and its locale
)
ENV_PREFIXES = (
    "CUDA_",                   # NVIDIA: the devices and their order
    "HIP_", "ROCR_", "HSA_",   # AMD: the devices, a gfx override for an APU
    "GGML_",                   # ggml's own switches (GGML_VK_VISIBLE_DEVICES ...)
    "VK_",                     # the Vulkan loader: VK_ICD_FILENAMES, VK_DRIVER_FILES
    "MESA_",                   # Mesa's drivers (radv, lavapipe)
)


CARD_TRY = os.path.join(STATE_DIR, "card-start")     # starts on the NVIDIA card since it last answered
NO_CARD = "the graphics card did not answer: sk runs on the processor"
SILENT_CARD = "the graphics card did not answer: sk model auto tries again"
_drivers = True


def _card_off():
    """This start leaves the graphics drivers alone, and says so."""
    global _drivers
    from . import say
    _drivers = False
    say("! " + NO_CARD)


def card_layers(cfg):
    """launch_layers for the server. Two starts on the NVIDIA card that never
    answered are followed by one on the processor: a single one may be a
    stop or a restart while the model loaded."""
    if not cfg.card_mib or layer_policy(cfg) != "auto":
        return launch_layers(cfg)
    try:
        tries = os.path.getsize(CARD_TRY)
    except OSError:
        tries = 0
    if tries > 1:
        card_answered()
        _card_off()
        return "0"
    layers = launch_layers(cfg)
    if layers == "auto":
        vault.write_private(CARD_TRY, b"." * (tries + 1))
    return layers


def card_failed():
    """The start on the card hung or stopped: the next is on the processor."""
    if os.path.exists(CARD_TRY):
        vault.write_private(CARD_TRY, b"..")


def card_answered():
    try:
        os.remove(CARD_TRY)
    except OSError:
        pass


def card_is_off(cfg):
    """The running engine left the NVIDIA card out because it did not answer."""
    args = live_args(cfg) or []
    return bool(cfg.card_mib and "-ngl" in args and args[args.index("-ngl") + 1:][:1] == ["0"] and layer_policy(cfg) != "0")


def server_env(cfg):
    """The engine's environment: ENV_KEEP and the ENV_PREFIXES names from
    this process's, nothing else, and the tarball's libraries beside
    the binary first on the library path (the shell's own after)."""
    env = {k: v for k, v in os.environ.items() if k in ENV_KEEP or k.startswith(ENV_PREFIXES)}
    d = engine_dir(cfg)
    key = "DYLD_LIBRARY_PATH" if IS_MAC else "LD_LIBRARY_PATH"
    env[key] = d + (":" + os.environ[key] if os.environ.get(key) else "")
    if not _drivers:
        env["VK_DRIVER_FILES"] = env["VK_ICD_FILENAMES"] = os.devnull
    return env


def _hex_addr(field):
    """A /proc/net/tcp remote end, "HEX:PORT", as "ip:port"."""
    import socket
    import struct
    raw, port = field.split(":")
    if len(raw) == 8:
        ip = socket.inet_ntop(socket.AF_INET, struct.pack("<I", int(raw, 16)))
    else:
        ip = "[%s]" % socket.inet_ntop(socket.AF_INET6, b"".join(struct.pack("<I", int(raw[i:i + 8], 16)) for i in range(0, 32, 8)))
    return "%s:%d" % (ip, int(port, 16))


def _loopback(addr):
    return addr.startswith(("127.", "[::1]", "[::ffff:127."))


def _sockets(pids):
    inodes = set()
    for pid in pids:
        try:
            fds = os.listdir("/proc/%d/fd" % pid)
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink("/proc/%d/fd/%s" % (pid, fd))
            except OSError:
                continue
            if link.startswith("socket:[") and link.endswith("]"):
                inodes.add(link[8:-1])
    return inodes


def listening(pid, host, port):
    """Verify the kernel listener before using the owner's local key.
    A second bind on this port could be the displaced listener. Never
    connect back to a formerly local address to find out."""
    want = "%s:%d" % ("127.0.0.1" if host == "localhost" else host, port)
    if IS_MAC:
        rc, out = run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-Fpn"])
        # Older lsof also emits the file descriptor even with -Fpn.
        fields = [line for line in out.splitlines() if line.startswith(("p", "n"))]
        return rc == 0 and fields == ["p%d" % pid, "n" + want]
    inodes = _sockets([pid])
    found = False
    for table in ("tcp", "tcp6"):
        try:
            with open("/proc/net/" + table, encoding="ascii") as f:
                for line in f:
                    fields = line.split()
                    if len(fields) < 10 or fields[3] != "0A" or int(fields[1].split(":")[1], 16) != port:
                        continue
                    if fields[9] not in inodes or _hex_addr(fields[1]) != want:
                        return False
                    found = True
        except FileNotFoundError:
            if table == "tcp":
                return False
        except (OSError, ValueError, IndexError):
            return False
    return found


def bound_host(cfg):
    """Only an unambiguous, locally owned live bind can be kept."""
    from . import bind_check, own_address
    argv = live_args(cfg) or []
    if " --api-key-file %s " % cfg.local_token_file not in " " + " ".join(argv) + " ":
        return ""
    hosts = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--host"]
    if len(hosts) != 1 or any(a.startswith("--host=") for a in argv):
        return ""
    host = hosts[0]
    if host != "localhost" and (not own_address(host) or bind_check(host)[0] == "refuse"):
        return ""
    mine = own_pids(cfg)
    return host if len(mine) == 1 and listening(mine[0], host, cfg.port) else ""


def outbound(pids, loopback=False):
    """The established TCP connections those processes hold, the other
    end as "ip:port" each, loopback left out unless asked (a test's own
    stub lives there). Linux reads /proc, macOS asks lsof. A read that
    fails is an empty list, never a crash: the row says what it saw."""
    pids = [int(p) for p in pids]
    if not pids:
        return []
    found = set()
    if IS_MAC:
        rc, out = run(["lsof", "-nP", "-a", "-p", ",".join(str(p) for p in pids), "-iTCP", "-sTCP:ESTABLISHED", "-Fn"])
        for line in out.splitlines():
            if line.startswith("n") and "->" in line:
                found.add(line[1:].split("->", 1)[1])
    else:
        inodes = _sockets(pids)
        for name in ("tcp", "tcp6"):
            try:
                with open("/proc/net/" + name, encoding="ascii", errors="replace") as f:
                    lines = f.read().splitlines()[1:]
            except OSError:
                continue
            for line in lines:
                p = line.split()
                if len(p) > 9 and p[3] == "01" and p[9] in inodes:
                    try:
                        found.add(_hex_addr(p[2]))
                    except (ValueError, OSError):
                        continue
    return sorted(a for a in found if loopback or not _loopback(a))


# ------------------------------------------------------------------ memory
def mem_available_gb():
    try:
        if IS_MAC:
            rc, out = run(["vm_stat"])
            page, free = 4096, 0
            for line in out.splitlines():
                if "page size of" in line:
                    page = int(line.split("page size of")[1].split()[0])
                for k in ("Pages free", "Pages inactive", "Pages speculative"):
                    if line.startswith(k + ":"):
                        free += int(line.split(":")[1].strip().rstrip("."))
            return free * page / 2**30
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 2**20
    except (OSError, ValueError):
        pass
    return -1


def top_consumers(n=3):
    rc, out = run(["ps", "-axmww", "-o", "rss=,comm="] if IS_MAC else ["ps", "-axww", "-o", "rss=,comm=", "--sort=-rss"])
    rows = []
    for line in out.splitlines()[:n]:
        p = line.split(None, 1)
        if len(p) == 2:
            try:
                rows.append("%s %.1fG" % (os.path.basename(p[1]), int(p[0]) / 2**20))
            except ValueError:
                pass
    return ", ".join(rows)


def mem_needed_gb(cfg, model):
    """GB the server needs for one model path, or for a list of them (the
    router's roles together). SPARK_MEM_NEEDED_GB overrides the whole."""
    if cfg.mem_needed_gb:
        return cfg.mem_needed_gb
    files = model if isinstance(model, (list, tuple)) else [model]
    try:
        return sum(os.path.getsize(f) / 2**30 * 1.1 + 1.5 for f in files if f)
    except OSError:
        return 0


# --------------------------------------------------------------- processes
def server_pids(port):
    """pids of every llama-server bound to this port, ours or not"""
    rc, out = run(["ps", "-axww", "-o", "pid=,command="])
    return pids_in_ps(out, port)


def own_pids(cfg):
    """The pids on SPARK_PORT that are spark's own engine: the one
    serve.pid names (a server spark spawned, or the unit's), and any
    whose command line carries what only spark passes, `--api-key-file`
    with this user's token file (server_cmd; under `sg render` the child
    is the one counted, pids_in_ps takes no wrapper). A client's key file
    is another server's key, so there only the token spark mints counts.
    Any other llama-server is the user's own, wherever its binary lives:
    spark never signals it."""
    rc, out = run(["ps", "-axww", "-o", "pid=,command="])
    mine = pidfile_pid()
    files = {TOKEN_FILE} if cfg.client else {TOKEN_FILE, cfg.local_token_file}
    marks = [" --api-key-file %s " % f for f in files if f]
    lines = {}
    for line in out.splitlines():
        p = line.split(None, 1)
        if len(p) == 2:
            lines[p[0]] = " ".join(p[1].split()) + " "
    return [pid for pid in pids_in_ps(out, cfg.port)
            if pid == mine or any(m in lines.get(str(pid), "") for m in marks)]


def pids_in_ps(out, port):
    """The pids in `ps -o pid=,command=` output whose program IS
    llama-server (the first word's basename, or the second's after an
    interpreter) with --port PORT: a shell or an editor whose command
    line merely mentions both is not one."""
    pat = re.compile(r"(?:^|\s)--port\s+%d(?:\s|$)" % port)
    pids = []
    for line in out.splitlines():
        p = line.split(None, 1)
        if len(p) == 2 and "llama-server" in [os.path.basename(w) for w in p[1].split()[:2]] and pat.search(p[1]):
            try:
                pids.append(int(p[0]))
            except ValueError:
                pass
    return pids


def pid_cmdline(pid):
    """The command line of a live pid, words joined by spaces, or '': Linux
    reads /proc/PID/cmdline, macOS (no /proc) asks ps."""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        pass
    rc, out = run(["ps", "-ww", "-o", "command=", "-p", str(pid)])
    return out.strip() if rc == 0 else ""


# what spark's own processes look like: a pid file names one of these or
# nothing -- a recycled pid (the server long gone, the number reused by
# some other program) is never signalled
SERVER_MARKS = ("llama-server", "serve --foreground")
FORGE_MARKS = ("forge --foreground",)


def pid_of(path, marks):
    """The live pid a pid file names when its command line carries one of
    `marks`, else 0."""
    try:
        with open(path, encoding="utf-8") as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
    except (OSError, ValueError):
        return 0
    line = pid_cmdline(pid)
    return pid if any(m in line for m in marks) else 0


def pidfile_pid():
    return pid_of(PID_FILE, SERVER_MARKS)


def write_pid(path, pid):
    """A pid file, 0600 like every other file of spark's state."""
    state_dir()
    fd = vault.open_private(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w") as f:
        f.write("%d\n" % pid)
    try:
        os.chmod(path, 0o600)            # one an older spark wrote 0644
    except OSError:
        pass


def write_pidfile(pid):
    write_pid(PID_FILE, pid)


def write_serve_url(url):
    state_dir()
    fd = vault.open_private(SERVE_URL_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    with os.fdopen(fd, "w") as f:
        f.write(url + "\n")


def forget():
    for p in (SERVE_URL_FILE, PID_FILE):
        try:
            os.remove(p)
        except OSError:
            pass


def _pid_running(pid, end):
    """Only proven exit is gone. Reap this child, never a process group."""
    if pid <= 0:
        return True
    try:
        # A running child stays pending until waitpid itself reaps it;
        # it could exit between this call and a separate state probe.
        return os.waitpid(pid, os.WNOHANG)[0] != pid
    except ChildProcessError:          # not our child
        pass
    except OSError:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    if IS_MAC:
        left = end - time.monotonic()
        if left <= 0:
            return True
        rc, out = run(["ps", "-o", "stat=", "-p", str(pid)], timeout=min(1, left))
        return not (rc == 0 and out.strip().startswith("Z"))
    try:
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            # comm is parenthesized and may itself contain spaces or ')'.
            state = f.read().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        return True


def wait_gone(pids, timeout):
    """Return pids not proven exited, within one monotonic wait budget.
    Callers still select/authorize every pid; this sends no stop signal."""
    end = time.monotonic() + max(0, timeout)
    alive = list(pids)
    while True:
        alive = [pid for pid in alive if _pid_running(pid, end)]
        left = end - time.monotonic()
        if not alive or left <= 0:
            return alive
        time.sleep(min(0.3, left))


def terminate(pids, force=False):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        except OSError:
            pass


def clear_port(cfg, timeout=30):
    """With the unit stopped: TERM a server spark started by hand that
    still holds the port (serve.pid, its command line checked), then wait
    for the port's servers to go. Returns the pids still there -- a
    server spark did not start. A unit restarted beside a leftover stood
    down (78) and the old model answered "ready"."""
    mine = pidfile_pid()
    if mine and mine in server_pids(cfg.port):
        terminate([mine])
        if wait_gone([mine], 20):
            terminate([mine], force=True)
            wait_gone([mine], 5)
        forget()
    return wait_gone(server_pids(cfg.port), timeout)


def _rotate_log():
    try:
        if os.path.getsize(SERVE_LOG) > 1_000_000:
            os.replace(SERVE_LOG, SERVE_LOG + ".1")
    except OSError:
        pass


def render_wrap(argv):
    """Linux: a user just added to the render group has the GPU on the
    next login, not in this session (the user manager keeps its groups),
    so a server started now would fall back to the CPU. `sg render`
    reads the group file afresh; `exec` inside it keeps the pid. Only
    when the node is there, not open to us, and the group lists us."""
    node = render_node()
    if IS_MAC or not os.path.exists(node) or os.access(node, os.R_OK | os.W_OK):
        return argv
    try:
        import grp
        import pwd
        import shlex
        import shutil
        me = pwd.getpwuid(os.getuid()).pw_name
        if me not in grp.getgrnam("render").gr_mem or not shutil.which("sg"):
            return argv
    except (KeyError, OSError):
        return argv
    return ["sg", "render", "-c", "exec " + " ".join(shlex.quote(a) for a in argv)]


@contextmanager
def launch_lock(suffix=""):
    """Serialize starts and model removal in this spark state directory."""
    try:
        state_dir()
        lock = vault.open_private(LOCK_FILE + suffix, os.O_WRONLY | os.O_CREAT)
    except OSError as exc:
        raise EngineError("cannot lock engine startup or model removal: %s" % exc.strerror) from exc
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                raise EngineError("another sk start or model removal holds the lock -- try again", 2) from exc
            raise EngineError("cannot lock engine startup or model removal: %s" % exc.strerror) from exc
        yield
    finally:
        os.close(lock)


def spawn(cfg, host):
    """Start llama-server detached, log to serve.log. Returns the pid."""
    with launch_lock():
        return spawn_locked(cfg, host).pid


def spawn_locked(cfg, host):
    """The caller owns launch_lock through readiness and reaps a failed start."""
    _rotate_log()
    log = vault.open_private(SERVE_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    try:
        p = subprocess.Popen(render_wrap(server_cmd(cfg, host, launch=True)), env=server_env(cfg), stdin=subprocess.DEVNULL,
                             stdout=log, stderr=log, start_new_session=True)
    finally:
        os.close(log)
    try:
        write_pidfile(p.pid)
    except OSError:
        abandon_start(p)
        raise
    return p


def abandon_start(child):
    """Reap our direct child if publishing the launch failed."""
    child.terminate()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def exec_foreground(cfg, host):
    """Become llama-server: the unit's pid is the server's."""
    # The private lock descriptor closes on exec, after the PID is recorded.
    with launch_lock():
        exec_locked(cfg, host)


def exec_locked(cfg, host, url=None, warmer=None):
    """Publish only after preparing the command, while still owning the lock."""
    argv = render_wrap(server_cmd(cfg, host, launch=True))
    env = server_env(cfg)
    write_pidfile(os.getpid())
    if url:
        write_serve_url(url)
    if warmer:
        warmer()
    if argv[0] == "sg":
        os.execvpe("sg", argv, env)
    else:
        os.execve(engine_bin(cfg), argv, env)


def log_tail(n=8):
    try:
        with open(SERVE_LOG, encoding="utf-8", errors="replace") as f:
            return "\n".join(f.read().splitlines()[-n:])
    except OSError:
        return ""


# ------------------------------------------------------- service managers
# systemd user units, launchd agents or daemons, or runit service dirs
# (Void: ~/.config/spark/sv/spark-<unit>, supervised from boot by the
# user's runsvdir; a `down` file in a dir is the disable). init_shape()
# says which, and every verb below switches on it once.
def _runit():
    return not IS_MAC and init_shape() == "runit"


def _tilde(path):
    return "~" + path[len(HOME):] if path.startswith(HOME + "/") else path


def unit_name(unit="serve"):
    """The service manager's name for a spark unit: launchd label, runit
    service dir or systemd unit (serve -> spark.serve / spark-serve /
    spark-serve.service)."""
    if IS_MAC:
        return "spark." + unit
    return "spark-" + unit if _runit() else "spark-" + unit + ".service"


def service_dir(unit="serve"):
    """The runit service directory of a spark unit (install.sh renders
    it; bootstrap.sh takes its `down` file away)."""
    return os.path.join(CONFIG_DIR, "sv", "spark-" + unit)


def parse_sv_status(out):
    """"run" | "finish" | "down" | "absent" from an `sv status DIR`
    transcript: the first word (`run:`, `down:`; `finish:` means the run
    script exited and runsv restarts it once finish is done -- enabled,
    not running; `fail:` means no runsv watches the dir). Pure, so a
    pasted transcript proves it."""
    word = (out.split() or [""])[0].rstrip(":")
    return word if word in ("run", "finish", "down") else "absent"


def parse_unit_state(kind, out):
    """(word, pid) from the service manager's own transcript. word: "run"
    (the unit's process is up), "finish" (it exited and the manager brings
    it back), "down" (stopped, and it stays stopped), "" (nobody answers
    for it). pid: the unit's main process when it runs, else 0. kind is
    "runit" (`sv status DIR`), "systemd" (`systemctl --user show -p
    ActiveState,SubState,MainPID`) or "launchd" (`launchctl print
    TARGET`, "" when it is not loaded). Pure."""
    pid = 0
    if kind == "runit":
        word = parse_sv_status(out)
        word = "" if word == "absent" else word
        m = re.match(r"run: [^\n]*?\(pid (\d+)\)", out)
        pid = int(m.group(1)) if m and word == "run" else 0
        return word, pid
    if kind == "systemd":
        kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        state = kv.get("ActiveState", "")
        word = {"active": "run", "reloading": "run", "deactivating": "run", "activating": "finish",
                "inactive": "down", "failed": "down"}.get(state, "")
        try:
            pid = int(kv.get("MainPID", "0"))
        except ValueError:
            pid = 0
        return word, (pid if word == "run" else 0)
    if not out.strip():
        return "down", 0                 # booted out: launchd holds nothing to restart
    m = re.search(r"^\s*pid = (\d+)", out, re.M)
    running = re.search(r"^\s*state = running\b", out, re.M)
    return ("run" if running else "finish"), (int(m.group(1)) if m and running else 0)


def unit_state(cfg, unit="serve"):
    """(word, pid) for a spark unit, as parse_unit_state reads it from
    this machine's manager."""
    name = unit_name(unit)
    if IS_MAC:
        rc, out = run(["launchctl", "print", service_target(cfg, unit)], timeout=10)
        return parse_unit_state("launchd", out if rc == 0 else "")
    if _runit():
        d = service_dir(unit)
        if not os.path.isdir(d):
            return "", 0
        _rc, out, _err = svctl(["status", d], timeout=10)
        return parse_unit_state("runit", out)
    rc, out, _err = sysctl(["show", "-p", "ActiveState,SubState,MainPID", name], timeout=10)
    return parse_unit_state("systemd", out) if rc == 0 else ("", 0)


# sv's verbs that wait for the service to change (runit's sv waits 7 s
# by default, then says timeout): a big model takes longer than that to
# unload, so spark's own units get SV_WAIT seconds (`sv -w`)
SV_WAIT = 60
SV_WAITING = ("restart", "stop", "start", "shutdown", "try-restart", "reload",
              "force-stop", "force-reload", "force-restart", "force-shutdown")


def svctl(args, timeout=20):
    """(rc, stdout, stderr) of `sv ARGS`; never raises (rc -1 when sv is
    missing or hangs). A verb that waits (SV_WAITING) carries `-w
    SV_WAIT`, and the call is allowed that long and more."""
    args = list(args)
    if args and args[0] in SV_WAITING:
        args = ["-w", str(SV_WAIT)] + args
        timeout = max(timeout, SV_WAIT + 15)
    try:
        p = subprocess.run(["sv"] + args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""


def sv_status(unit="serve"):
    """(state, detail) of a runit service: state as parse_sv_status says
    it (a missing dir is absent), detail the transcript's first line."""
    d = service_dir(unit)
    if not os.path.isdir(d):
        return "absent", ""
    _rc, out, _err = svctl(["status", d], timeout=10)
    return parse_sv_status(out), (out.strip().splitlines() or [""])[0]


def restart_line(unit="serve"):
    """The line a human runs to bounce a spark unit and read why it fell,
    per init: `systemctl --user restart` and the journal, `sv restart` and
    the svlogd tail, `launchctl kickstart -k`. The services row's
    remedies, the no-brain hint and the serve and forge verbs all say it."""
    if IS_MAC:
        return "launchctl kickstart -k " + service_target(None, unit)
    if _runit():
        return "sv restart %s; tail %s" % (_tilde(service_dir(unit)),
                                          _tilde(os.path.join(STATE_DIR, "log", "spark-" + unit, "current")))
    return "systemctl --user restart spark-%s; journalctl --user -u spark-%s" % (unit, unit)


def service_domain(cfg, unit="serve"):
    """Where the service manager keeps a spark unit: "system" (a LaunchDaemon
    -- SITE_HEADLESS=yes on macOS, root's domain, runs as the user from boot),
    "gui" (a LaunchAgent under this login) or "user" (systemd --user, or the
    user's runsvdir on runit)."""
    if not IS_MAC:
        return "user"
    rc, _ = run(["launchctl", "print", "system/" + unit_name(unit)])
    return "system" if rc == 0 else "gui"


def service_target(cfg, unit="serve"):
    """The launchctl service-target (system/spark.serve or gui/UID/spark.serve)
    or the systemd unit name, for a command line."""
    name = unit_name(unit)
    if not IS_MAC:
        return name
    dom = service_domain(cfg, unit)
    return ("system/" if dom == "system" else "gui/%d/" % os.getuid()) + name


def daemon_note(cfg, unit="serve", verb="kickstart -k"):
    """The one honest line when a unit is a LaunchDaemon: the user must sudo."""
    return "todo   %-12s it runs from boot: sudo launchctl %s %s" % (unit, verb, service_target(cfg, unit))


def user_bus_env():
    """The environment a `systemctl --user` call needs: XDG_RUNTIME_DIR and
    the session bus address, defaulted to /run/user/UID when the shell
    did not bring them -- a plain `ssh box spark model NAME` has neither,
    and without them systemctl answers "Failed to connect to user scope
    bus" while the user manager runs on. None on macOS."""
    if IS_MAC:
        return None
    env = dict(os.environ)
    rt = env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    env.setdefault("XDG_RUNTIME_DIR", rt)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=%s/bus" % rt)
    return env


# systemctl's verbs that wait for a unit to stop. An engine in the middle
# of an answer goes on until systemd ends it, 90 s by default: a shorter
# wait calls a restart that is under way a failure
SYSTEMD_WAIT = 120
SYSTEMD_WAITING = ("stop", "restart", "try-restart", "start", "enable", "disable")


def sysctl(args, timeout=20):
    """(rc, stdout, stderr) of `systemctl --user ARGS`, with the bus env;
    never raises (rc -1 when systemctl is missing or hangs). A verb that
    waits (SYSTEMD_WAITING) is allowed SYSTEMD_WAIT, under the pulse."""
    from . import text
    args = list(args)
    waits = bool(args) and args[0] in SYSTEMD_WAITING
    words = "stopping" if "spark-serve.service" in args else ""
    try:
        with text.pulse(words=words) if waits else nullcontext():
            p = subprocess.run(["systemctl", "--user"] + args, capture_output=True, text=True,
                               timeout=SYSTEMD_WAIT if waits else timeout, env=user_bus_env())
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""


def service_state(cfg, unit="serve"):
    """'loaded' | 'disabled' | 'absent' for an always-on unit here (serve
    by default; forge is the other). loaded = the service manager owns it
    (on macOS in gui/UID, or in system/ as a daemon when the box is headless);
    disabled = disabled on purpose; absent = on demand only. Always asks
    the manager: SPARK_SERVICE=none only stops bootstrap from enabling a
    unit, it does not make one that exists invisible.
    SPARK_SERVICE_STATE pins the answer -- a test seam (chaos rehearses
    `spark serve on` against a unit that is loading)."""
    pin = os.environ.get("SPARK_SERVICE_STATE")
    if pin:
        return pin
    name = unit_name(unit)
    if IS_MAC:
        if service_domain(cfg, unit) == "system":
            return "loaded"
        dom = "gui/%d" % os.getuid()
        rc, out = run(["launchctl", "print-disabled", dom])
        if '"%s" => disabled' % name in out or '"%s" => true' % name in out:
            return "disabled"
        rc, _ = run(["launchctl", "print", dom + "/" + name])
        return "loaded" if rc == 0 else "absent"
    if _runit():
        # the dir is the unit (install.sh rendered it), its `down` file the
        # disable -- and only while a runsv answers for it: a dir nobody
        # supervises (a container, a runsvdir not linked yet) is no unit,
        # and `spark serve on` there starts the server by hand
        d = service_dir(unit)
        if not os.path.isdir(d) or sv_status(unit)[0] == "absent":
            return "absent"
        return "disabled" if os.path.exists(os.path.join(d, "down")) else "loaded"
    from . import lifecycle
    if not lifecycle.owned(name) or lifecycle.conflict(name):
        return "absent"
    rc, out, _err = sysctl(["is-enabled", name], timeout=5)
    st = out.strip()
    if st in ("enabled", "enabled-runtime"):
        return "loaded"
    if st == "disabled":
        return "disabled"
    return "absent"


def forge_service_state(cfg):
    return service_state(cfg, "forge")


def service_stop(noreload, unit="serve"):
    """Stop the managed unit; with noreload also disable it. Returns the
    line that undoes the disable. A LaunchDaemon (system/) is root's: the
    caller checks service_domain first and tells the user the sudo line."""
    name = unit_name(unit)
    if IS_MAC:
        from . import lifecycle
        domain, path = lifecycle.jobs(name)[0]
        target = domain + "/" + name
        undo = "launchctl enable %s && launchctl kickstart -k %s" % (target, target)
        if not lifecycle.job_loaded(name, domain, path, strict=True):
            raise ValueError("agent no longer loaded -- inspect " + target)
        lifecycle.unload_job(name, domain, path, [], disable=noreload)
        return undo if noreload else "launchctl kickstart -k " + target
    if _runit():
        d = service_dir(unit)
        undo = "rm %s/down; sv up %s" % (_tilde(d), _tilde(d))
        if noreload:
            try:
                os.close(vault.open_private(os.path.join(d, "down"), os.O_WRONLY | os.O_CREAT | os.O_APPEND))
            except OSError:
                pass
        svctl(["down", d], timeout=20)
        return undo if noreload else "sv up " + _tilde(d)
    from . import lifecycle
    if not lifecycle.owned(name) or lifecycle.conflict(name):
        return ""
    short = name[:-8]
    undo = "systemctl --user enable --now " + short
    if noreload:
        lifecycle.disable(name)
        return undo
    sysctl(["stop", name])
    return "systemctl --user start " + short


def _launchd_plist(unit):
    return os.path.join(HOME, "Library", "LaunchAgents", unit_name(unit) + ".plist")


def _launchd_load(unit):
    """A login agent booted out (service_stop's bootout) is bootstrapped
    again from its plist before a kickstart: a kickstart of a label
    launchd no longer holds does nothing. False when there is no plist."""
    target = "gui/%d/%s" % (os.getuid(), unit_name(unit))
    if run(["launchctl", "print", target], timeout=10)[0] == 0:
        return True
    plist = _launchd_plist(unit)
    if not os.path.isfile(plist):
        return False
    run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), plist], timeout=20)
    return run(["launchctl", "print", target], timeout=10)[0] == 0


def service_start(cfg, unit="serve"):
    """Enable a unit and start it through its manager: what `spark serve
    on` does whenever a unit is there, loaded or disabled, so a server is
    never started beside one. runit: the `down` file goes, sv up; systemd:
    enable --now; launchd: enable, bootstrap when booted out, kickstart.
    True when the manager took it, False when it refused (a todo line
    said why), None when there is no unit to start after all (a launchd
    label disabled whose plist is gone: the caller starts by hand)."""
    from . import say
    if IS_MAC and service_domain(cfg, unit) == "system":
        say(daemon_note(cfg, unit))
        return False
    name = unit_name(unit)
    if IS_MAC:
        target = "gui/%d/%s" % (os.getuid(), name)
        run(["launchctl", "enable", target], timeout=20)
        if not _launchd_load(unit):
            return None
        run(["launchctl", "kickstart", target], timeout=20)
        return True
    if _runit():
        d = service_dir(unit)
        try:
            os.remove(os.path.join(d, "down"))
        except OSError:
            pass
        rc, out, err = svctl(["up", d], timeout=30)
        if rc == 0:
            return True
        why = ((err or out).strip().splitlines() or ["sv exited %d" % rc])[0]
        say("todo   %-12s sv up %s failed: %s" % (unit, name, why))
        return False
    from . import lifecycle
    if not lifecycle.owned(unit_name(unit)) or lifecycle.conflict(unit_name(unit)):
        return False
    rc, out, err = sysctl(["enable", "--now", name])
    if rc == 0:
        return True
    why = ((err or out).strip().splitlines() or ["systemctl exited %d" % rc])[0]
    say("todo   %-12s systemctl --user enable --now %s failed: %s" % (unit, name[:-8], why))
    return False


def kickstart(cfg, unit="serve", restart=False, *, only_running=False):
    """(Re)start a loaded unit the way its manager does. A LaunchDaemon needs
    sudo, which no page or script can give: say so (a todo line) and return
    False instead of failing quietly. `restart=True` bounces a RUNNING
    unit (systemctl restart; launchctl kickstart -k already does): what
    `spark update` needs after the tree moved under it."""
    if IS_MAC and service_domain(cfg, unit) == "system":
        from . import say
        say(daemon_note(cfg, unit))
        return False
    if IS_MAC:
        if only_running:
            if unit_state(cfg, unit)[0] != "run":
                return False
        else:
            _launchd_load(unit)
        return run(["launchctl", "kickstart", "-k", service_target(cfg, unit)], timeout=30)[0] == 0
    if _runit():
        verb = "try-restart" if only_running else "restart" if restart else "up"
        rc, out, err = svctl([verb, service_dir(unit)], timeout=30)
        if rc == 0:
            return True
        from . import say
        why = ((err or out).strip().splitlines() or ["sv exited %d" % rc])[0]
        say("todo   %-12s sv %s %s failed: %s" % (unit, verb, unit_name(unit), why))
        return False
    from . import lifecycle
    if not lifecycle.owned(unit_name(unit)) or lifecycle.conflict(unit_name(unit)):
        return False
    verb = "try-restart" if only_running else "restart" if restart else "start"
    rc, out, err = sysctl([verb, unit_name(unit)])
    if rc == 0:
        return True
    # a start that did not happen is not a start: the unit keeps serving
    # what it served (or nothing), and a caller that waits on /health
    # would wait 180 s on a server nobody asked for
    from . import say
    why = ((err or out).strip().splitlines() or ["systemctl exited %d" % rc])[0]
    say("todo   %-12s systemctl --user %s %s failed: %s" % (unit, verb, unit_name(unit)[:-8], why))
    return False


# ------------------------------------------------------------------ speed
SPEED_CLASSES_GB = (1.5, 3, 6, 8)         # file-size classes: <=1.5 <=3 <=6 <=8 larger
SPEED_TABLE = {                           # generation tok/s per class, per backend
    "vulkan": (35, 16, 9, 6, 4),          # measured: a Debian box, AMD iGPU (1.7B 35, 4B 16, 8B 9)
    "cpu": (20, 10, 5, 3, 2),             # rounded guesses
    "metal": (80, 45, 25, 16, 10),        # rounded guesses: Apple silicon
}


def backend(cfg, card=True):
    """The engine build this machine gets, the one home (bootstrap.sh
    eval's it through lib/spark/facts.py): metal on macOS (SITE_AI_BUILD is ignored there); on Linux
    cpu or vulkan as SITE_AI_BUILD says, and auto (the default) = vulkan
    for reported VRAM, an Intel render node or an NVIDIA card sk was set up
    on, else cpu. card=False leaves the NVIDIA card out."""
    if IS_MAC:
        return "metal"
    if cfg.ai_build in ("cpu", "vulkan"):
        return cfg.ai_build
    try:
        return "vulkan" if card and cfg.card_mib or gpu_info() or intel_render() else "cpu"
    except OSError:
        return "cpu"


def speed_estimate(nbytes, backend, name=""):
    """Generation speed in tok/s, an int, from SPEED_TABLE by the file's
    size class and the backend. These are estimates -- one box measured
    under vulkan, the other two columns rounded guesses -- and stand only
    until `spark bench` (or a real turn) measures the model here; the
    table prints them with a `~`. A row of 4B working parameters or
    less (`-a4b`, `-e4b` in its name: working_b) is treated as the <=3 GB
    class for speed; its RAM row is unchanged."""
    gb = nbytes / 2**30
    work = working_b(name)
    if work is not None and work <= 4:
        cls = 1
    else:
        cls = len(SPEED_CLASSES_GB)
        for i, limit in enumerate(SPEED_CLASSES_GB):
            if gb <= limit:
                cls = i
                break
    return SPEED_TABLE.get(backend, SPEED_TABLE["cpu"])[cls]


def speed_of(cfg, row):
    """(tok/s, kind) for one models.env row (name, file, url, bytes, sha,
    ram_gb): kind "measured" from the bench baseline of that file, else
    the best tg_tps of the last 30 days of turns that model answered from
    a server on this machine (a turn a peer or the FORGE elsewhere
    answered measures that box, not this one); else the estimate, kind
    "estimate". Never raises."""
    name, fname, nbytes = row[0], row[1], row[3]
    stem = model_stem(fname)
    try:
        from . import bench, forge_url, stats, wire
        base = bench.baseline_stem(stem)
        if base and base.get("tg"):
            return int(round(float(base["tg"]))), "measured"
        here = {u for u in (cfg.loopback_url(), wire.serve_url(), forge_url()) if u}
        best = 0.0
        for t in stats.turns(30):
            b = str(t.get("backend") or "").rstrip("/")
            local = not b or b == "local" or b in here or b.startswith(("http://127.", "http://localhost"))
            if local and t.get("model") == stem and isinstance(t.get("tg_tps"), (int, float)):
                best = max(best, float(t["tg_tps"]))
        if best > 0:
            return int(round(best)), "measured"
    except Exception:
        pass
    try:
        return speed_estimate(nbytes, backend(cfg), name), "estimate"
    except Exception:
        return speed_estimate(nbytes, "cpu", name), "estimate"
