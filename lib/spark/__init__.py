# spark -- the package behind bin/spark. Python 3.9+, stdlib only.
#
# This module holds what every other module needs: the mark, the paths,
# say/die, the debug log, and the facts about this machine that the persona
# and the check both read. Nothing here talks to the network.

import os
import platform
import shutil
import subprocess
import sys
import time
import traceback

MARK = "spark"          # the sign every tool carries: plain, so every terminal can draw it
# SPARK_OS (Darwin|Linux) pins the OS the way SPARK_OS_RELEASE pins the
# distro: bootstrap.sh hands its own uname view to lib/spark/facts.py
# with it, so a test's uname stub steers the whole pipeline
IS_MAC = (os.environ.get("SPARK_OS") or sys.platform) in ("Darwin", "darwin")
OS = "macos" if IS_MAC else "linux"

HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "spark")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state"), "spark")
DATA_DIR = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "spark")
BIN_DIR = os.path.join(HOME, ".local", "bin")

SITE_ENV = os.path.join(CONFIG_DIR, "site.env")
SPARK_ENV = os.path.join(CONFIG_DIR, "spark.env")
SOUL_FILE = os.path.join(CONFIG_DIR, "soul")
MEMORY_FILE = os.path.join(CONFIG_DIR, "memory")
TOKEN_FILE = os.path.join(STATE_DIR, "api-token")
# the api-token copy a shared engine's local users read (spark share): a
# group-readable file outside any one $HOME. SPARK_SHARE_TOKEN overrides it.
SHARE_TOKEN = os.environ.get("SPARK_SHARE_TOKEN") or "/etc/spark/token"
# the shared engine's address, published beside the token so a joining OS
# user finds it without reading the owner's $HOME (not secret; 0644).
SHARE_URL = os.environ.get("SPARK_SHARE_URL") or "/etc/spark/url"
SERVE_URL_FILE = os.path.join(STATE_DIR, "serve-url")
PID_FILE = os.path.join(STATE_DIR, "serve.pid")
SERVE_LOG = os.path.join(STATE_DIR, "serve.log")
LOCK_FILE = os.path.join(STATE_DIR, "serve.lock")
FORGE_TOKEN_FILE = os.path.join(STATE_DIR, "forge-token")
EMBER_TOKEN_FILE = os.path.join(STATE_DIR, "ember-token")
FORGE_URL_FILE = os.path.join(STATE_DIR, "forge-url")
FORGE_PID = os.path.join(STATE_DIR, "forge.pid")
FORGE_LOG = os.path.join(STATE_DIR, "forge.log")
FORGE_LOCK = os.path.join(STATE_DIR, "forge.lock")
OFF_FLAG = os.path.join(STATE_DIR, "off")
WIDGETS_DIR = os.path.join(STATE_DIR, "widgets")
TURNS_DIR = os.path.join(STATE_DIR, "turns")
THREADS_DIR = os.path.join(STATE_DIR, "threads")
CHAT_HISTORY_FILE = os.path.join(STATE_DIR, "chat-history")
USERS_DIR = os.path.join(STATE_DIR, "users")
ACCOUNT_FILE = os.path.join(STATE_DIR, "account")
ACCOUNT_KEY_FILE = os.path.join(STATE_DIR, "account-key")
BRAIN_CACHE = os.path.join(STATE_DIR, "brain")
CHECK_JSON = os.path.join(STATE_DIR, "check.json")
CHECK_LOCK = os.path.join(STATE_DIR, "check.lock")              # the flock every snapshot merge holds
CHECK_HISTORY = os.path.join(STATE_DIR, "check-history.jsonl")  # one line a status change: names, statuses, numbers
ALERT_FILE = os.path.join(STATE_DIR, "alert")                   # what turned worse or healed, for the prompt hook
BAR_CACHE = os.path.join(STATE_DIR, "bar")
CACHE_DIR = os.path.join(STATE_DIR, "cache")
DEBUG_LOG = os.path.join(STATE_DIR, "debug.log")
ENGINE_DIR = os.path.join(DATA_DIR, "engine")
MODELS_DIR = os.path.join(DATA_DIR, "models")

DEBUG = bool(os.environ.get("SPARK_DEBUG"))

# The Linux console font is an 8-bit bitmap: no ✓ or ↓ there (the box
# characters survive, being CP437). ASCII on the console -- also inside a
# tmux running on it, where TERM says tmux-256color but the client is the
# console -- or on request.
def _ascii_terminal():
    if os.environ.get("SPARK_ASCII") == "1":
        return True
    if os.environ.get("TERM") == "linux":
        return True
    if os.environ.get("TMUX"):
        try:
            out = subprocess.run(["tmux", "display", "-p", "#{client_termname}"], capture_output=True,
                                 text=True, timeout=2).stdout.strip()
            return out == "linux"
        except (OSError, subprocess.TimeoutExpired):
            return False
    return False


ASCII = _ascii_terminal()
# hammer (the answer mark) and warn are ASCII on every terminal and OS: one
# mark, both OSes. The check-report glyphs (ok/fail/na) and the bar's keep
# their Unicode faces with the console fallback.
_GLYPHS = {"hammer": ("*", "*"), "warn": ("!", "!"), "ok": ("✓", "+"), "fail": ("✗", "x"),
           "na": ("–", "-"), "sep": (" · ", " | "), "down": ("↓", "v"), "up": ("↑", "^"),
           "arrow": ("→", "->"), "cut": ("…", "...")}


def glyph(name):
    return _GLYPHS[name][1 if ASCII else 0]

# The repository this spark was linked from: bin/spark is a symlink into
# it, so its real path tells us. SPARK_REPO overrides (tests, fixtures).
REPO = os.environ.get("SPARK_REPO") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def say(s=""):
    print(s, flush=True)


# Colour at the prompt: three optional environment variables, SGR
# parameter strings (`1;94`); any rc may export them from a palette.
# Unset = plain, today's output. Console-safe only:
# bold, dim, their resets and the sixteen colours (30-37, 90-97), and the
# five slots after them a desktop's terminal may set from the palette
# (`38;5;16` to `38;5;20`, #94) -- any other `38;5;n` or 24-bit
# value is dropped whole, never drawn -- and only at
# a tty: a pipe never sees an escape.
_SGR_VARS = {"accent": "SPARK_ACCENT_SGR", "muted": "SPARK_MUTED_SGR", "warn": "SPARK_WARN_SGR",
             "ok": "SPARK_OK_SGR", "trouble": "SPARK_TROUBLE_SGR", "you": "SPARK_YOU_SGR"}
_SGR_OK = frozenset([0, 1, 2, 22] + list(range(30, 38)) + list(range(90, 98)))
_SGR_SLOTS = frozenset(range(16, 21))   # 38;5;N: the slots a desktop's terminal sets from the palette, its accent and muted in 16 and 17


def sgr(role, fallback=True, stream=None):
    """The SGR parameters for `role` (accent, muted, warn, ok, trouble,
    you), or '' when the variable is unset, empty, or names anything
    outside the console-safe set and the five slots of a desktop's
    terminal (38;5;16 to 38;5;20). Unset, an awakened machine whose colour
    part is active on `stream` (stdout by default) falls back to the
    built-in palette (look.DEFAULT_SGR); an unawakened one stays plain,
    as it always was."""
    v = os.environ.get(_SGR_VARS.get(role, ""), "")
    if not v and fallback:
        from . import look
        v = look.default_sgr(role, stream)
    if not v or not all(c in "0123456789;" for c in v):
        return ""
    parts = v.split(";")
    i = 0
    while i < len(parts):
        if parts[i:i + 2] == ["38", "5"] and i + 2 < len(parts) and parts[i + 2].isdigit() and int(parts[i + 2]) in _SGR_SLOTS:
            i += 3
            continue
        if not parts[i] or int(parts[i]) not in _SGR_OK:
            return ""
        i += 1
    return v


def _gnu_readline():
    """GNU readline is the one line editor that skips \\001..\\002 when it
    measures a prompt; libedit (Apple's python) counts the escape bytes
    as columns and wraps early, so a coloured prompt there is a broken
    prompt. Without readline, input() prints the prompt raw."""
    try:
        import readline
    except ImportError:
        return False
    return "libedit" not in (readline.__doc__ or "")


def paint(s, role, stream=None, readline=False):
    """`s` in the role's colour when `stream` (stdout by default) is a tty
    and the role has a value; plain otherwise. readline=True is for an
    input() prompt (the `chat> ` prompt): each escape is bracketed in
    \\001/\\002 so GNU readline counts the prompt's width right, and any
    other line editor gets the plain text."""
    try:
        tty = (stream or sys.stdout).isatty()
    except (AttributeError, ValueError):
        tty = False
    p = sgr(role, stream=stream) if tty else ""
    if not p or (readline and not _gnu_readline()):
        return s
    a, b = ("\001", "\002") if readline else ("", "")
    return "%s\033[%sm%s%s%s\033[0m%s" % (a, p, b, s, a, b)


def die(s, code=1):
    print("! " + s, file=sys.stderr, flush=True)
    sys.exit(code)


def page(text):
    """say(text), through a pager when stdout is a terminal and the text is
    taller than it: $PAGER, else `less -R -F -X` (-F: a short text prints
    and returns; -X: the screen survives). Piped output never sees a pager
    -- text-first means the pipe contract is untouched. A pager that is
    not installed (less is not guaranteed), fails to start, or quits early
    falls back to plain print; its exit code means nothing."""
    if not sys.stdout.isatty() or text.count("\n") + 1 <= shutil.get_terminal_size((80, 24)).lines:
        say(text)
        return
    import shlex
    cmd = shlex.split(os.environ.get("PAGER") or "") or ["less", "-R", "-F", "-X"]
    if shutil.which(cmd[0]) is None:
        say(text)
        return
    # colour was drawn for the live terminal; inside a pager it is either
    # rendered or garbage, and plain is fine -- strip it, waste nothing
    import re
    text = re.sub("\033\\[[0-9;]*m", "", text)
    try:
        subprocess.run(cmd, input=text.encode())
    except (OSError, BrokenPipeError):
        say(text)


def paged(fn):
    """Run a printer through the pager: at a terminal, capture what fn
    prints and page it; anywhere else call fn unchanged, so piped output
    stays byte-identical. Returns fn's return value."""
    if not sys.stdout.isatty():
        return fn()
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn()
    page(buf.getvalue().rstrip("\n"))
    return rc


def question(label, default, read=None):
    """First run: show the default exactly once. Enter and EOF keep it."""
    prompt = "* %s? [%s]: " % (label, default)
    try:
        return ((read or input)(prompt) or "").strip() or default
    except EOFError:
        say()
        return default


def confirm(question):
    """The one confirm shape (grammar rule 5): `<question>? yes/NO: ` --
    only y or yes proceeds; Enter, anything else, or EOF is no. SPARK_YES=1
    answers yes without asking (a script's form, as uninstall --yes)."""
    if os.environ.get("SPARK_YES") == "1":
        return True
    try:
        return input("%s? yes/NO: " % question).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def wait_ready(label, probe, timeout, interval=1.0):
    """The one dot-spinner (grammar rule 6) for a server coming up: write
    `label`, then call probe() every `interval` seconds until it returns
    something truthy (returned, the line left open for the caller's
    ` ready` tail) or `timeout` seconds pass (the line is closed, None
    returned). An empty label waits silently on the same clock. A probe
    that raises gets the line closed first. Its dots are plain writes on
    purpose: they survive in a log. The other half of rule 6 is
    `text.Busy`, the pulse while a reply is on its way (tty only)."""
    drawn = bool(label)
    if drawn:
        sys.stdout.write(label)
        sys.stdout.flush()
    end = time.time() + timeout
    while True:
        try:
            v = probe()
        except BaseException:
            if drawn:
                sys.stdout.write("\n")
                sys.stdout.flush()
            raise
        if v:
            return v
        if time.time() >= end:
            if drawn:
                sys.stdout.write("\n")
                sys.stdout.flush()
            return None
        time.sleep(interval)
        if drawn:
            sys.stdout.write(".")
            sys.stdout.flush()


def state_dir():
    """The 0700 state directory, created on first use."""
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        os.chmod(STATE_DIR, 0o700)
    except OSError:
        pass
    return STATE_DIR


def forge_url():
    """The URL the FORGE here bound (state/forge-url), or ''."""
    try:
        with open(FORGE_URL_FILE, encoding="utf-8") as f:
            return f.read().strip().rstrip("/")
    except OSError:
        return ""


def log_exc(context):
    """Append the active exception to the debug log. Never raises. Capped at
    1 MB with one rotated generation: a swallowed exception is the canonical
    silent failure, so it always leaves evidence."""
    try:
        state_dir()
        if os.path.exists(DEBUG_LOG) and os.path.getsize(DEBUG_LOG) > 1_000_000:
            os.replace(DEBUG_LOG, DEBUG_LOG + ".1")
        from . import vault
        fd = vault.open_private(DEBUG_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        with os.fdopen(fd, "a") as f:
            f.write("%s %s\n%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), context, traceback.format_exc()))
    except Exception:
        pass


def debug(msg):
    if DEBUG:
        print("spark[debug]: " + msg, file=sys.stderr, flush=True)


def run(cmd, timeout=5, env=None, stdin=None):
    """(rc, stdout) of a command; never raises. rc is -1 on timeout or when
    the program does not exist. A byte that is not UTF-8 reads as U+FFFD:
    `ps` prints every process's argv, and one file name in Latin-1 on the
    machine used to crash `spark serve` with a UnicodeDecodeError."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                           env=env, input=stdin)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


# ------------------------------------------------------------ machine facts
PROC_VERSION = os.environ.get("SPARK_PROC_VERSION", "/proc/version")
WSL = "WSL 2"


def is_wsl():
    """Linux under Windows: the kernel line names microsoft (WSL 2's is
    ...-microsoft-standard-WSL2). Ubuntu there is Linux to spark, minus what
    the VT console and GRUB own. Never on macOS unless SPARK_PROC_VERSION
    points at a file (tests, the way SPARK_SYSFS_DRM does)."""
    if IS_MAC and "SPARK_PROC_VERSION" not in os.environ:
        return False
    try:
        with open(PROC_VERSION, encoding="utf-8") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


OS_RELEASE = os.environ.get("SPARK_OS_RELEASE", "/etc/os-release")
DISTROS = ("debian", "arch", "void", "fedora", "opensuse")      # the package families distro/<id>.env know


def _os_release():
    """{KEY: value} from os-release (quotes stripped); {} when unreadable."""
    out = {}
    try:
        with open(OS_RELEASE, encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.startswith("#"):
                    key, val = line.split("=", 1)
                    out[key.strip()] = val.strip().strip('"')
    except OSError:
        pass
    return out


def distro():
    """The package family this Linux belongs to: "debian", "arch", "void",
    "fedora", "opensuse" or "" -- ID first, then each ID_LIKE word in
    order, the first one a distro/ file knows wins (ubuntu -> debian,
    manjaro -> arch, rocky -> fedora; openSUSE's own ID is
    opensuse-tumbleweed or opensuse-leap, so its ID_LIKE word answers).
    Unknown is "", never a guess. Never on macOS unless SPARK_OS_RELEASE points at a
    file (tests, the way SPARK_PROC_VERSION does). bootstrap.sh eval's this
    through lib/spark/facts.py."""
    if IS_MAC and "SPARK_OS_RELEASE" not in os.environ:
        return ""
    d = _os_release()
    return next((w for w in [d.get("ID", "")] + d.get("ID_LIKE", "").split() if w in DISTROS), "")


def os_pretty():
    if IS_MAC:
        return "macOS " + platform.mac_ver()[0]
    name = _os_release().get("PRETTY_NAME") or "Linux " + platform.release()
    return name + (" on " + WSL if is_wsl() else "")


# the init: systemd is what every Linux got before there was a second
# one; runit (Void) is that second one, told by its directory. Both paths
# are seamed for the tests (SPARK_ETC_RUNIT, SPARK_VAR_SERVICE), the way
# SPARK_OS_RELEASE pins the family; bootstrap.sh eval's them through
# lib/spark/facts.py
RUNIT_DIR = os.environ.get("SPARK_ETC_RUNIT", "/etc/runit")
VAR_SERVICE = os.environ.get("SPARK_VAR_SERVICE", "/var/service")


def init_shape():
    """The service manager this machine boots with: "launchd" on macOS,
    "runit" when /etc/runit is a directory (Void), else "systemd" -- the
    assumption every Linux had before there was a second init. Never on
    macOS unless SPARK_ETC_RUNIT points at a directory (tests, the way
    SPARK_OS_RELEASE does)."""
    if IS_MAC and "SPARK_ETC_RUNIT" not in os.environ:
        return "launchd"
    return "runit" if os.path.isdir(RUNIT_DIR) else "systemd"


def runit_live():
    """A booted runit: /var/service resolves to the running runsvdir's
    directory. A container has /etc/runit and no /var/service, so the
    services there wait for a machine that boots."""
    return os.path.isdir(VAR_SERVICE)


LD_MUSL = os.environ.get("SPARK_LD_MUSL", "/lib/ld-musl-*.so.1")


def is_musl():
    """A musl libc (Void's second flavour): its loader is /lib/ld-musl-*.so.1.
    The pinned llama.cpp tarballs are glibc builds, so nothing is pinned
    there and `get` refuses in one line. SPARK_LD_MUSL pins the pattern
    in tests."""
    import glob
    return bool(glob.glob(LD_MUSL))


FAMILY_PM = {"debian": "apt-get", "arch": "pacman", "void": "xbps-install", "fedora": "dnf", "opensuse": "zypper"}


def package_manager():
    """The package manager the prompt names. The family's own comes first
    when it is on PATH: an openSUSE that also has dnf installed is still
    zypper's machine. Else the first one found, as before."""
    own = FAMILY_PM.get(distro())
    if own and shutil.which(own):
        return own
    for pm in ("apt-get", "dnf", "pacman", "xbps-install", "zypper", "apk", "brew"):
        if shutil.which(pm):
            return pm
    return ""


def mem_total_gb():
    """Memory a model can live in, in GiB: RAM plus the GPU's own memory on
    Linux (an iGPU's VRAM is RAM the BIOS carved out of MemTotal; a discrete
    card's VRAM holds the weights too). macOS: unified memory. 0 if unknown.
    SPARK_MEM_TOTAL_GB overrides it (tests, like SPARK_NO_APPLY)."""
    try:
        if os.environ.get("SPARK_MEM_TOTAL_GB"):
            return float(os.environ["SPARK_MEM_TOTAL_GB"])
        if IS_MAC:
            rc, out = run(["sysctl", "-n", "hw.memsize"])
            return int(out.strip()) / 2**30 if rc == 0 else 0
        total = 0
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) / 2**20
        from . import engine
        total += engine.gpu_info().get("vram_total", 0) / 2**30
        return total
    except (OSError, ValueError):
        pass
    return 0


def lan_ip():
    """The address the default route leaves by, without sending a packet:
    a UDP socket 'connected' to a public address is only routed, never
    used. Empty when there is no route -- and while the only address is
    a link-local one (169.254/16: dhcpcd's IPv4LL on Void, before the
    lease): a server bound there is gone for good once the real address
    comes, so the wait goes on instead."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("9.9.9.9", 53))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return ""
    return "" if ip.startswith("169.254.") else ip


def own_address(host):
    """Whether `host` is an address this machine owns: an IP literal a
    socket here can bind, with no packet sent and no port left open. A
    machine with a wire and a Wi-Fi owns both addresses, whichever one
    its servers hold at the minute. A name is never looked up here:
    that would ask the network."""
    import ipaddress
    import socket
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    try:
        s = socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((host, 0))
        finally:
            s.close()
    except OSError:
        return False
    return True



LAN_WAIT_SECONDS = 5


def wait_lan_ip(foreground, name):
    """The LAN address a server binds. A person gets '' at once, and the
    caller says so. A service waits for as long as it takes: a machine
    whose link comes up late, or never at boot, must not end with its
    servers off for good (an exit 78 is never restarted). It says so
    once, then again when the address comes."""
    ip = lan_ip()
    if ip or not foreground:
        return ip
    say("%s %s -- no LAN address yet: waiting for one (SPARK_%s_HOST names one)" % (MARK, name, name.upper()))
    while not ip:
        time.sleep(LAN_WAIT_SECONDS)
        ip = lan_ip()
    say("%s %s -- the LAN address is %s" % (MARK, name, ip))
    return ip

def bind_check(host):
    """What binding `host` would mean: ("refuse", why) for the unspecified
    address in any spelling, ("warn", why) for an address neither private
    nor loopback, ("", "") otherwise. IPv4 is read the way the socket
    layer reads it -- inet_aton, so "0", "0.0" and "00.0.0.0" are 0.0.0.0
    -- then judged with ipaddress; a name that is no address at all is
    left alone (a hostname resolves elsewhere)."""
    import ipaddress
    import socket
    try:
        ip = ipaddress.ip_address(socket.inet_ntoa(socket.inet_aton(host)))
    except (OSError, ValueError):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return "", ""
    if ip.is_unspecified:
        return "refuse", ("%s is every interface" % host if host == str(ip)
                          else "%s is %s, every interface" % (host, ip))
    if not (ip.is_private or ip.is_loopback):
        return "warn", "%s is not a LAN address: anyone who can route to it can reach spark" % host
    return "", ""


def own_hostnames():
    """Names this machine answers to: hostname, short hostname, and the
    mDNS name (macOS: scutil's LocalHostName). Never getfqdn, which can
    block on DNS."""
    import socket
    names = set()
    h = socket.gethostname()
    if h:
        names.add(h.lower())
        names.add(h.split(".")[0].lower())
        names.add(h.split(".")[0].lower() + ".local")
    if IS_MAC:
        rc, out = run(["scutil", "--get", "LocalHostName"])
        if rc == 0 and out.strip():
            names.add(out.strip().lower())
            names.add(out.strip().lower() + ".local")
    return names
