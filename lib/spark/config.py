# spark.config -- the KEY=value reader, and the merged view of site.env +
# spark.env + environment + defaults (contract 3). Must agree with
# lib/env.sh about what a valid line is.

import os
import re
import shutil
import socket
import subprocess

from . import (CONFIG_DIR, ENGINE_DIR, FORGE_TOKEN_FILE, HOME, IS_MAC, MODELS_DIR, REPO, SITE_ENV,
               SPARK_ENV, TOKEN_FILE, die)

LINE = re.compile(r"^[A-Z_][A-Z_0-9]*=[^;`$()|&<>]*$")
PLACEHOLDERS = {}

# Contract 3: every key a config file may carry, in the documented order.
# A key not here (an older release's, say SITE_THEME, SITE_QUIET_START or
# SPARK_LOOK_MOTION) still loads: the reader refuses a line's shape, never
# its name, and nothing reads it.
SITE_KEYS = ("SITE_NAME", "SITE_USER", "SITE_SET_HOSTNAME",
             "SITE_PEER_AI_URL", "SITE_PEER_SSH",
             "SITE_AI_MODEL", "SITE_EMBER_MODEL", "SITE_AI_BUDGET", "SITE_AI_BUILD",
             "SITE_NVIDIA_MIB", "SITE_HEADLESS", "SITE_SHARE")
SPARK_KEYS = ("SPARK_PORT", "SPARK_BASE_URL", "SPARK_PREFER_URL", "SPARK_SERVE_HOST", "SPARK_ENGINE_DIR",
              "SPARK_MODELS_DIR", "SPARK_MODEL", "SPARK_NGL", "SPARK_CTX", "SPARK_FLASH_ATTN", "SPARK_KV",
              "SPARK_THREADS", "SPARK_EXTRA_ARGS", "SPARK_MEM_NEEDED_GB", "SPARK_API_KEY_FILE", "SPARK_API_KEY_ORIGIN",
              "SPARK_TIMEOUT", "SPARK_MAX_TOKENS", "SPARK_REVEAL", "SPARK_LOOK", "SPARK_HEIGHT",
              "SPARK_VOICE", "SPARK_VOICE_RATE", "SPARK_VOICE_DEVICE", "SPARK_HISTORY", "SPARK_MEMORY", "SPARK_KNOWLEDGE", "SPARK_PERSONA_EXTRA", "SPARK_SERVICE",
              "SPARK_FORGE", "SPARK_FORGE_HOST", "SPARK_FORGE_PORT", "SPARK_FORGE_TOKEN_FILE",
              "SPARK_FORGE_CERT", "SPARK_FORGE_KEY", "SPARK_FORGE_NAME", "SPARK_FORGE_NETWORKS", "SPARK_CA_FILE", "SPARK_SOURCE_URL")
KEYS = SITE_KEYS + SPARK_KEYS


def parse_env(path):
    """dict of KEY -> value from a KEY=value file. Blank and # lines are
    skipped. Any other line that is not KEY=value refuses the file: config
    is data, never code. Empty values are absent; the first non-empty value
    of a key wins. A leading ~ is expanded after stripping surrounding
    double quotes. Other quotes, backslashes and inline # are literal."""
    out = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
    except OSError:
        return out
    for n, line in enumerate(lines, 1):
        # Like POSIX read: LF separates lines, one trailing CR allows CRLF.
        # str.splitlines() would also split literal value characters.
        if line.endswith("\r"):
            line = line[:-1]
        if not line.strip(" \t\r\v\f") or line.lstrip(" \t\r\v\f").startswith("#"):
            continue
        if not LINE.fullmatch(line):
            die("%s:%d: not KEY=value: %s" % (path, n, line.strip()), 2)
        key, val = line.split("=", 1)
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = val[1:-1]
        if val == "~" or val.startswith("~/"):
            val = HOME + val[1:]
        if val != "":
            out.setdefault(key, val)
    return out


_HOST = []


def _short_host():
    """This machine's own short name, the one safe to bake into a rendered
    file. On macOS `hostname` is whatever the network last told configd while
    `scutil --get HostName` is unset, so it moves from network to network;
    LocalHostName is the name the owner set and does not move. lib/env.sh
    short_host() is the twin."""
    if not _HOST:
        name = ""
        if IS_MAC:
            try:
                name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True,
                                      text=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                name = ""
        _HOST.append(name or socket.gethostname().split(".")[0] or "spark")
    return _HOST[0]


class Config:
    """Lookup order: environment, then the file, then the default."""

    def __init__(self):
        self.site_file = parse_env(SITE_ENV)
        self.spark_file = parse_env(SPARK_ENV)
        self._file = {}
        self._file.update(self.site_file)
        self._file.update(self.spark_file)
        # placeholders shipped in site.env.example count as unset
        for k, v in PLACEHOLDERS.items():
            if self._file.get(k) == v:
                del self._file[k]

    def get(self, key, default=""):
        v = os.environ.get(key)
        if v:
            if v == "~" or v.startswith("~/"):
                v = HOME + v[1:]
            return v
        v = self._file.get(key)
        if v and v != PLACEHOLDERS.get(key):
            return v
        return default

    def own(self, key, default=""):
        """The files' value alone, the environment ignored: what a
        rendered file may bake in (look.content)."""
        return self._file.get(key) or default

    def has(self, key):
        return bool(os.environ.get(key) or self._file.get(key))

    def placeholder_left(self):
        """Names of site.env keys still holding the example placeholder."""
        return [k for k, v in PLACEHOLDERS.items() if self.site_file.get(k) == v]

    # ---- site: identity and choices ----
    @property
    def name(self):
        return self.get("SITE_NAME", _short_host())

    @property
    def user(self):
        return self.get("SITE_USER", os.environ.get("USER") or "user")

    @property
    def model_choice(self):
        return self.get("SITE_AI_MODEL", "auto")

    @property
    def ember_model(self):
        """none | auto | a name from models.env: the second, larger model
        for conversations; spark stays the small one at the prompt. The
        default is none: one model does both until `spark model --chat` adds one."""
        return self.get("SITE_EMBER_MODEL", "none")

    @property
    def ai_budget(self):
        """10..95: percent of RAM+GPU memory `auto` may use (default 60).
        spark model budget N sets it."""
        v = self.get("SITE_AI_BUDGET", "60")
        try:
            n = int(v)
        except ValueError:
            die("SITE_AI_BUDGET is not a number", 2)
        if not 10 <= n <= 95:
            die("SITE_AI_BUDGET must be 10..95", 2)
        return n

    @property
    def ai_build(self):
        """auto | cpu | vulkan: the Linux engine build as chosen (macOS
        ignores it: Metal). engine.backend() resolves auto by the GPU probe,
        as engine.backend answers."""
        return self.get("SITE_AI_BUILD", "auto")

    @property
    def nvidia_mib(self):
        """The memory of the NVIDIA card the model runs on, in MiB, or 0.
        Setup and `sk model auto` read the card once and keep it here, so
        an installation without the key stays as it was."""
        v = self.get("SITE_NVIDIA_MIB", "0")
        return int(v) if re.fullmatch(r"[0-9]{1,7}", v) and not IS_MAC and self.ai_build != "cpu" else 0

    @property
    def headless(self):
        """yes: a box that is the brain -- the FORGE up from boot, never asleep."""
        return self.get("SITE_HEADLESS", "no") == "yes"

    @property
    def share(self):
        """yes: this box's engine is shared with its other OS users -- a
        `spark` group may read the api-token (spark serve share on)."""
        return self.get("SITE_SHARE", "no") == "yes"

    @property
    def peer_ai_url(self):
        return self.get("SITE_PEER_AI_URL", "")

    @property
    def client(self):
        """a client: no model of its own (SITE_AI_MODEL=none) and another
        machine's FORGE or server (SITE_PEER_AI_URL) answering. Nothing runs
        here: no engine, no units; the prompt, chat and explain still do.
        spark client URL sets it, spark client off serves here again."""
        return self.model_choice.strip().lower() == "none" and bool(self.peer_ai_url)

    @property
    def peer_ssh(self):
        return self.get("SITE_PEER_SSH", "")

    # ---- spark: runtime ----
    @property
    def port(self):
        try:
            return int(self.get("SPARK_PORT", "8080"))
        except ValueError:
            die("SPARK_PORT is not a number", 2)

    @property
    def base_url(self):
        return self.get("SPARK_BASE_URL", "").rstrip("/")

    @property
    def prefer_url(self):
        return (self.get("SPARK_PREFER_URL", "") or self.peer_ai_url).rstrip("/")

    @property
    def serve_host(self):
        return self.get("SPARK_SERVE_HOST", "127.0.0.1")

    @property
    def engine_dir(self):
        return self.get("SPARK_ENGINE_DIR", "")

    @property
    def models_dir(self):
        return self.get("SPARK_MODELS_DIR", MODELS_DIR)

    @property
    def model(self):
        return self.get("SPARK_MODEL", "")

    @property
    def ngl(self):
        return self.get("SPARK_NGL", "999")

    @property
    def ctx(self):
        return self.get("SPARK_CTX", "8192")

    @property
    def flash_attn(self):
        v = self.get("SPARK_FLASH_ATTN", "auto")
        if v not in ("auto", "on", "off"):
            die("SPARK_FLASH_ATTN must be auto, on or off", 2)
        return v

    @property
    def kv(self):
        v = self.get("SPARK_KV", "f16")
        if v not in ("f16", "q8_0", "q4_0", "bf16"):
            die("SPARK_KV must be f16, bf16, q8_0 or q4_0", 2)
        return v

    @property
    def threads(self):
        v = self.get("SPARK_THREADS", "")
        if v and not v.isdigit():
            die("SPARK_THREADS must be a number", 2)
        return v

    @property
    def extra_args(self):
        return self.get("SPARK_EXTRA_ARGS", "").split()

    @property
    def mem_needed_gb(self):
        v = self.get("SPARK_MEM_NEEDED_GB", "")
        try:
            return float(v) if v else 0.0
        except ValueError:
            die("SPARK_MEM_NEEDED_GB is not a number", 2)

    @property
    def token_file(self):
        # SPARK_API_KEY_FILE if set (spark client points a shared-engine user
        # here); else the per-$HOME token; else, for a user who has none of
        # their own, a readable shared-engine token (spark share). The
        # engine they answer from is still their explicit choice.
        from . import SHARE_TOKEN
        chosen = self.get("SPARK_API_KEY_FILE", "")
        if chosen:
            return chosen
        if os.path.exists(TOKEN_FILE) or not os.access(SHARE_TOKEN, os.R_OK):
            return TOKEN_FILE
        return SHARE_TOKEN

    def engine_key_binding(self):
        """Read a file and its authorized origin from the SAME source. An
        environment origin alone must never retarget a key saved on disk."""
        if os.environ.get("SPARK_API_KEY_FILE"):
            return self.get("SPARK_API_KEY_FILE"), os.environ.get("SPARK_API_KEY_ORIGIN", "")
        for source in (self.spark_file, self.site_file):
            if source.get("SPARK_API_KEY_FILE"):
                return source["SPARK_API_KEY_FILE"], source.get("SPARK_API_KEY_ORIGIN", "")
        return self.token_file, ""

    @property
    def local_token_file(self):
        """A peer's key and another OS user's shared copy are never ours
        to mint or configure on the local server. Mirrors bootstrap's token row."""
        from . import SHARE_TOKEN
        path, bound = self.engine_key_binding()
        return TOKEN_FILE if bound or self.client or path == SHARE_TOKEN else path

    @property
    def timeout(self):
        try:
            return float(self.get("SPARK_TIMEOUT", "20"))
        except ValueError:
            die("SPARK_TIMEOUT is not a number", 2)

    @property
    def reveal(self):
        """The standing pace of a reply at a terminal (chat, explain, a
        bare question): 0 for off (the default: as the chunks come),
        "auto" (the measured threshold, reveal.auto_cps) or N characters
        a second. SPARK_REVEAL in spark.env; --reveal on the verb wins."""
        from . import reveal
        word = self.get("SPARK_REVEAL", "off").strip() or "off"
        if word == "auto":
            return "auto"
        if word == "off":
            return 0
        try:
            n = int(word)
        except ValueError:
            n = -1
        if not reveal.CPS_MIN <= n <= reveal.CPS_MAX:
            die("SPARK_REVEAL is auto, off, or a number %d..%d" % (reveal.CPS_MIN, reveal.CPS_MAX), 2)
        return n

    @property
    def max_tokens(self):
        """The reply cap of the streaming verbs (chat, explain, bare words):
        a valve against a reply that runs on, and the room a reply keeps
        beside the thread in the context. 1200 unless SPARK_MAX_TOKENS."""
        try:
            n = int(self.get("SPARK_MAX_TOKENS", "1200"))
        except ValueError:
            die("SPARK_MAX_TOKENS is not a number", 2)
        if not 50 <= n <= 32000:
            die("SPARK_MAX_TOKENS is 50..32000", 2)
        return n

    @property
    def history(self):
        """days of turns to keep; 0 means keep none."""
        v = self.get("SPARK_HISTORY", "30")
        if v.lower() in ("off", "none", "0"):
            return 0
        try:
            return int(v)
        except ValueError:
            die("SPARK_HISTORY must be a number of days or off", 2)

    @property
    def memory(self):
        """whether the remembered facts go into every request."""
        v = self.get("SPARK_MEMORY", "on")
        if v not in ("on", "off"):
            die("SPARK_MEMORY must be on or off", 2)
        return v == "on"

    @property
    def knowledge(self):
        """whether the prompt line reads this machine's own manuals, apps
        and spark verbs (the index the check timer keeps fresh)."""
        v = self.get("SPARK_KNOWLEDGE", "on")
        if v not in ("on", "off"):
            die("SPARK_KNOWLEDGE must be on or off", 2)
        return v == "on"

    @property
    def persona_extra(self):
        """deprecated: read only as the soul fallback (soul.read)."""
        return self.get("SPARK_PERSONA_EXTRA", "")[:1500]

    @property
    def service(self):
        return self.get("SPARK_SERVICE", "auto")

    # ---- the FORGE: the served agent ----
    @property
    def forge(self):
        """auto (wherever a model is served), on, or off."""
        v = self.get("SPARK_FORGE", "auto")
        if v not in ("auto", "on", "off"):
            die("SPARK_FORGE must be auto, on or off", 2)
        return v

    @property
    def forge_host(self):
        return self.get("SPARK_FORGE_HOST", "")

    @property
    def forge_port(self):
        try:
            return int(self.get("SPARK_FORGE_PORT", "8081"))
        except ValueError:
            die("SPARK_FORGE_PORT is not a number", 2)

    @property
    def forge_token_file(self):
        return self.get("SPARK_FORGE_TOKEN_FILE", FORGE_TOKEN_FILE)

    @property
    def forge_cert(self):
        """The page's certificate (PEM, the chain), '' for plain HTTP."""
        return self.get("SPARK_FORGE_CERT", "")

    @property
    def forge_key(self):
        return self.get("SPARK_FORGE_KEY", "")

    @property
    def forge_name(self):
        """The name in the page's links, '' for the bind address."""
        return self.get("SPARK_FORGE_NAME", "").strip().lower()

    @property
    def ca_file(self):
        """A PEM bundle trusted beside the system store, for every TLS
        connection spark makes."""
        return self.get("SPARK_CA_FILE", "")

    @property
    def forge_scheme(self):
        """https once a certificate pair is named, both keys or neither."""
        cert, key = self.forge_cert, self.forge_key
        if bool(cert) != bool(key):
            die("SPARK_FORGE_CERT and SPARK_FORGE_KEY go together: set both, or neither", 2)
        return "https" if cert else "http"

    def loopback_url(self):
        return "http://127.0.0.1:%d" % self.port


def load():
    return Config()


OPEN_LICENSES = ("Apache-2.0", "MIT")     # the first word of a MODEL_*_LICENSE that auto may take (the one home)


# These exact GGUF files have a base license but no quantizer
# declaration. Keep this small lookup off the full SBOM read path.
# docs_test matches it to the reviewed downloads by digest.
UNVERIFIED_GGUF = {
    "2fde00ce69dd4899c70d020845e2638353015bba0fdf161b3eb965f2bca4464e": "qwen3-4b",
    "915913e22399475dbe6c968ac014d9f1fbe08975e489279aede9d5c7b2c98eb6": "qwen3-14b",
    "382b4f5a164d200f93790ee0e339fae12852896d23485cfb203ce868fea33a95": "qwen3-30b-a3b",
}


def unverified_builtin(row):
    """A local alias can share the file without sharing our declaration."""
    return row[6] == "repo" and UNVERIFIED_GGUF.get(row[4]) == row[0]


def is_open(license_):
    """True when the license's first word is one of OPEN_LICENSES: the
    rows `auto` may pick and that download without a question."""
    return bool(license_) and license_.split()[0] in OPEN_LICENSES


def _parse_model_file(path, source):
    """[(name, file, url, bytes, sha256, ram_gb, source, tested, license,
    note, ground)] from one KEY=value model file. Every MODEL_<NAME> row
    is exactly 5 fields (file url bytes sha256 ram_gb), the sha256 64
    lowercase hex digits; anything else dies, naming the file (config
    is data, wrong data is refused). The side-keys are not rows: MODEL_<NAME>_LICENSE ("<name> <url>",
    required for every row), MODEL_<NAME>_TESTED ("line": the row was
    proven on the line, so auto may pick it; absent otherwise),
    MODEL_<NAME>_NOTE (one line, optional) and MODEL_<NAME>_GROUND
    ("<kept>/<run> <YYYY-MM-DD>", optional: the grounding audition's
    score, written by hand from a --json run the way _TESTED carries
    the line proof). `source` is "repo" (models.env) or "user"
    (~/.config/spark/models.env). Missing file -> []."""
    kv = parse_env(path)
    base = os.path.basename(path)
    rows = []
    for k, v in kv.items():
        if not k.startswith("MODEL_") or k.endswith(("_LICENSE", "_NOTE", "_TESTED", "_GROUND")):
            continue
        parts = v.split()
        if len(parts) != 5:
            die("%s: %s needs 5 fields: file url bytes sha256 ram_gb" % (base, k), 2)
        # the pin is what a download is checked against: anything but 64
        # lowercase hex digits would make that check a pattern or a no-op
        if not re.match(r"^[0-9a-f]{64}$", parts[3]):
            die("%s: %s's sha256 is not 64 lowercase hex digits" % (base, k), 2)
        stem = k[6:]
        name = stem.lower().replace("_", "-")
        license_ = kv.get(k + "_LICENSE", "")
        note = kv.get(k + "_NOTE", "")
        tested = kv.get(k + "_TESTED", "") == "line"
        ground = kv.get(k + "_GROUND", "")
        if ground and not re.match(r"^\d+/\d+ \d{4}-\d{2}-\d{2}$", ground):
            die('%s: %s_GROUND is "<kept>/<run> <YYYY-MM-DD>" (a --json audition run)' % (base, k), 2)
        if not license_:
            die("%s: %s has no %s_LICENSE" % (base, k, k), 2)
        rows.append((name, parts[0], parts[1], int(parts[2]), parts[3], float(parts[4]),
                     source, tested, license_, note, ground))
    return rows


def auto_rows(rows):
    """The rows `auto` may pick: tested on the line, open license (the
    only filter; bootstrap.sh model_rows is the twin)."""
    return [r for r in rows if r[7] and is_open(r[8])]


def models_table(repo=REPO):
    """[(name, file, url, bytes, sha256, ram_gb)] -- the rows auto reads
    (tested, open license), in file order, from models.env only."""
    return [row[:6] for row in auto_rows(_parse_model_file(os.path.join(repo, "models.env"), "repo"))]


def model_tables(repo=REPO):
    """The one list plus yours: [(name, file, url, bytes, sha256, ram_gb,
    source, tested, license, note, ground)] from models.env ("repo") then
    ~/.config/spark/models.env ("user", when present -- yours, never in
    the repo). A name that appears in both is refused, naming both."""
    seen = {}
    out = []
    for path, source in ((os.path.join(repo, "models.env"), "repo"),
                          (os.path.join(CONFIG_DIR, "models.env"), "user")):
        for row in _parse_model_file(path, source):
            name = row[0]
            if name in seen:
                die("model %s is in both %s and %s" % (name, seen[name], path), 2)
            seen[name] = path
            out.append(row)
    return out


def model_name(stem):
    """The name a person chose a model by (its row in the list), for a
    file stem or a path: gemma4-26b-a4b, not google_gemma-4-26B-A4B-it-
    Q4_K_M. A file no row names keeps its stem."""
    stem = os.path.basename(stem or "")
    if stem.endswith(".gguf"):
        stem = stem[:-5]
    try:
        tables = model_tables()
    except SystemExit:
        return stem
    for row in tables:
        if row[1] == stem + ".gguf" or row[1] == stem:
            return row[0]
    return stem


_PINS = []


def engine_pins():
    """engine.env (the llama.cpp pin: version + one sha per flavour),
    parsed once per process -- repo data, stable while spark runs."""
    if not _PINS:
        _PINS.append(parse_env(os.path.join(REPO, "engine.env")))
    return _PINS[0]


def pinned_engine_name():
    """The pinned engine directory's basename, llama.cpp-<version> --
    the one place the name is spelled ('' without a pin)."""
    pin = engine_pins().get("LLAMA_VERSION", "")
    return "llama.cpp-" + pin if pin else ""


def engine_dir_key(name):
    """Numeric build order for engine/<name> dirs: llama.cpp-b10689 beats
    llama.cpp-b9999, which a plain string sort got backwards."""
    m = re.search(r"-b(\d+)$", name)
    return (int(m.group(1)) if m else -1, name)


def default_engine_dir():
    """Where llama-server lives when SPARK_ENGINE_DIR is unset (the one
    home: bootstrap.sh asks it through lib/spark/facts.py): the newest
    engine/<name> directory holding one -- the pin is the promise, a
    system build never shadows spark's own -- then a llama-server this
    machine already has (Homebrew's bin on macOS; on Linux $PATH plus
    /usr/local/bin and /usr/bin, the dirs a unit sees without a login
    PATH), else the pinned directory bootstrap fills, so the error names
    where it would be."""
    try:
        names = sorted((d for d in os.listdir(ENGINE_DIR) if os.path.isdir(os.path.join(ENGINE_DIR, d))),
                       key=engine_dir_key)
    except OSError:
        names = []
    for n in reversed(names):
        if os.access(os.path.join(ENGINE_DIR, n, "llama-server"), os.X_OK):
            return os.path.join(ENGINE_DIR, n)
    if IS_MAC:
        yours = ["/opt/homebrew/bin", "/usr/local/bin"]
    else:
        found = shutil.which("llama-server")
        yours = ([os.path.dirname(found)] if found else []) + ["/usr/local/bin", "/usr/bin"]
    for p in yours:
        if os.access(os.path.join(p, "llama-server"), os.X_OK):
            return p
    name = pinned_engine_name()
    return os.path.join(ENGINE_DIR, name) if name else ENGINE_DIR
