# spark.sandbox -- spark do --sandbox: every step runs in a copy it cannot leave.
#
# The OS is the harness: the kernel's containment replaces the per-step
# Enter, and the person's Enter moves to the apply, after a review of what
# changed. Nothing here talks to a model or a terminal: values in, values
# out; spark do (lib/spark/do.py) drives it.
#
#   Linux      one bwrap per step: the whole machine read-only, the homes,
#              /run, /tmp, /var/tmp and spark's own token hidden under
#              empty tmpfs, the project an overlay whose upper dir
#              (STATE/runs/<id>/up) catches every write, no network, no new
#              privileges (bwrap sets no_new_privs always: sudo and setuid
#              do not elevate).
#   macOS      an APFS clone of the project (cp -c) and sandbox-exec with
#              a profile that denies the network, reads under /Users,
#              /Volumes, the temp dirs and the keychains (the clone and the
#              git config files excepted), every write outside the clone and
#              the run's own home, and the services that run work outside
#              any sandbox (Launch Services, Apple events, Shortcuts, login
#              items, preferences).
#   review     changes(): what the steps left, as entries -- added, changed,
#              deleted, mode, link, binary, and the two that never apply:
#              held (inside a git directory, everything but its objects,
#              refs, logs, index and HEAD files; a `.git` file) and refused
#              (a link out, a device, a fifo, a socket, an overlay mark).
#              diff_text() shows every control character as an escape, so
#              a review cannot be redrawn by the text it reviews.
#   apply      apply(run, reviewed): what the person reviewed, or nothing
#              (a fingerprint of the entries, every file's sha256 checked
#              again as it is copied); all or nothing on a lock or a
#              conflict; deletes first, then creates top-down, every write
#              walked fd-relative with O_NOFOLLOW per component, so a
#              symlink in the project cannot carry a write outside it.
#              An I/O error stops the apply and keeps the copy. A retry
#              reviews the remaining differences with the same start time.
#   runs       running -> waiting -> applied | discarded. The process that
#              drives a run holds its flock (runs/<id>/lock); apply, discard
#              and claim refuse while another process holds it, and a run
#              whose driver died waits. Applied or discarded, the run's dir
#              goes whole.
#   records    meta.json holds numbers and names -- id, thread id, cwd,
#              start, os, state -- never the goal's words (those live in
#              the sealed thread); run dirs 0700, files 0600.
#
# Every list below that decides something is a named line with its reason,
# so any one of them can be argued with; tests/sandbox_test.py names each.

import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import shutil
import signal
import stat
import subprocess
import tempfile
import time

from . import CONFIG_DIR, HOME, OS, STATE_DIR, state_dir
from . import vault

RUNS_DIR = os.path.join(STATE_DIR, "runs")
RUNS_LOCK = os.path.join(RUNS_DIR, ".lock")     # new_run's count and mkdir, one process at a time
DETACH_LOCK = "detach.lock"                     # in RUNS_DIR: one detached run at a time
RUN_LOCK = "lock"                               # in a run's dir: held by the process driving it
PROBE_DIR = os.path.join(STATE_DIR, "sandbox")
PROBE_FILE = os.path.join(PROBE_DIR, "probe.json")

SANDBOX_MAX_ENTRIES = 50000     # a macOS clone copies at most this many entries...
SANDBOX_LIST_SECONDS = 10.0     # ...listed within this long (the persona.blast pattern)
SANDBOX_MAX_BYTES = 1 << 30     # what one run may write: RLIMIT_FSIZE a file, the upper dir in all
SANDBOX_MAX_WAITING = 5         # runs running or waiting for review; a sixth is refused
BWRAP_MIN = (0, 11)             # --overlay arrived in bubblewrap 0.11; an older bwrap runs the copy mode
# Ubuntu 24.04 keeps a plain user from a new user namespace through
# AppArmor (kernel.apparmor_restrict_unprivileged_userns=1): bwrap cannot
# start. The probe's refusal names the switch and the two ways round it
APPARMOR_REMEDY = ("Ubuntu's AppArmor keeps a plain user from a new namespace: "
                   "echo 0 | sudo tee /proc/sys/kernel/apparmor_restrict_unprivileged_userns for this boot, "
                   "or kernel.apparmor_restrict_unprivileged_userns=0 in /etc/sysctl.d/60-apparmor-namespace.conf")
APPARMOR_SIGNS = ("namespace", "uid map", "Permission denied", "Operation not permitted")

# The seccomp filter a Linux step runs under (#156): what a step inside
# its namespaces could still call, and what no build, test or git step
# needs. A named line each, with its reason. A classic BPF program built
# as bytes (seccomp_filter) and handed to bwrap --seccomp FD: another
# architecture's syscall kills the process, a denied number is EPERM,
# the rest is allowed, so a new syscall costs nothing until it is named.
# The numbers come from the kernel's own tables, one per architecture
# spark's engine runs on; aarch64 has no ioperm, iopl or mknod. The spike
# (#156) measured git, gcc, make, pip, npm and cargo unchanged under it
# on Debian 12, Ubuntu 24.04 and arm64, ptrace and unshare refused.
SECCOMP = (
    ("ptrace", "trace or alter another process of the step"),
    ("process_vm_readv", "read another process's memory"),
    ("process_vm_writev", "write another process's memory"),
    ("keyctl", "the kernel keyring"),
    ("add_key", "the kernel keyring"),
    ("request_key", "the kernel keyring"),
    ("bpf", "load a BPF program"),
    ("perf_event_open", "profile the kernel and other processes"),
    ("userfaultfd", "page faults handled in user space, an exploit's primitive"),
    ("kexec_load", "load a kernel"),
    ("kexec_file_load", "load a kernel"),
    ("init_module", "load a kernel module"),
    ("finit_module", "load a kernel module"),
    ("delete_module", "unload a kernel module"),
    ("mount", "mount a filesystem"),
    ("umount2", "unmount a filesystem"),
    ("pivot_root", "change the root"),
    ("swapon", "swap"),
    ("swapoff", "swap"),
    ("reboot", "reboot"),
    ("settimeofday", "set the clock"),
    ("clock_settime", "set the clock"),
    ("clock_adjtime", "set the clock"),
    ("adjtimex", "set the clock"),
    ("acct", "process accounting"),
    ("ioperm", "raw port I/O"),
    ("iopl", "raw port I/O"),
    ("open_by_handle_at", "open a file by its handle, past a bind mount"),
    ("name_to_handle_at", "a file handle for the above"),
    ("setns", "join another namespace"),
    ("unshare", "a new namespace inside the step (a step that sandboxes itself fails with EPERM)"),
    ("mknod", "a device node"),
    ("mknodat", "a device node"),
    ("fanotify_init", "watch the whole filesystem"),
    ("quotactl", "disk quotas"),
    ("vhangup", "hang up the terminal"),
    ("personality", "change the execution domain"),
)
# the numbers, from arch/x86/entry/syscalls/syscall_64.tbl and
# include/uapi/asm-generic/unistd.h of the kernel (2026-10-30)
SYSCALLS = {
    "x86_64": {"ptrace": 101, "process_vm_readv": 310, "process_vm_writev": 311, "keyctl": 250, "add_key": 248,
               "request_key": 249, "bpf": 321, "perf_event_open": 298, "userfaultfd": 323, "kexec_load": 246,
               "kexec_file_load": 320, "init_module": 175, "finit_module": 313, "delete_module": 176, "mount": 165,
               "umount2": 166, "pivot_root": 155, "swapon": 167, "swapoff": 168, "reboot": 169, "settimeofday": 164,
               "clock_settime": 227, "clock_adjtime": 305, "adjtimex": 159, "acct": 163, "ioperm": 173, "iopl": 172,
               "open_by_handle_at": 304, "name_to_handle_at": 303, "setns": 308, "unshare": 272, "mknod": 133,
               "mknodat": 259, "fanotify_init": 300, "quotactl": 179, "vhangup": 153, "personality": 135},
    "aarch64": {"ptrace": 117, "process_vm_readv": 270, "process_vm_writev": 271, "keyctl": 219, "add_key": 217,
                "request_key": 218, "bpf": 280, "perf_event_open": 241, "userfaultfd": 282, "kexec_load": 104,
                "kexec_file_load": 294, "init_module": 105, "finit_module": 273, "delete_module": 106, "mount": 40,
                "umount2": 39, "pivot_root": 41, "swapon": 224, "swapoff": 225, "reboot": 142, "settimeofday": 170,
                "clock_settime": 112, "clock_adjtime": 266, "adjtimex": 171, "acct": 89, "open_by_handle_at": 265,
                "name_to_handle_at": 264, "setns": 268, "unshare": 97, "mknodat": 33, "fanotify_init": 262,
                "quotactl": 60, "vhangup": 58, "personality": 92},
}
AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}   # linux/audit.h
_BPF_LD_W_ABS, _BPF_JEQ_K, _BPF_RET_K = 0x20, 0x15, 0x06
_SECCOMP_RET_ALLOW, _SECCOMP_RET_KILL_PROCESS, _SECCOMP_RET_ERRNO = 0x7FFF0000, 0x80000000, 0x00050000
SECCOMP_FILE = "seccomp.bpf"       # in a run's dir, written by new_run on Linux


def seccomp_filter(machine=None):
    """The BPF program for this machine's architecture, as bytes; b'' for
    one SYSCALLS does not know (then no filter rides, and the probe's
    detail says so)."""
    import platform
    import struct
    machine = machine or platform.machine()
    table = SYSCALLS.get(machine)
    if not table:
        return b""
    def insn(code, jt, jf, k):
        return struct.pack("HBBI", code, jt, jf, k)
    prog = [insn(_BPF_LD_W_ABS, 0, 0, 4),                                      # the arch
            insn(_BPF_JEQ_K, 1, 0, AUDIT_ARCH[machine]), insn(_BPF_RET_K, 0, 0, _SECCOMP_RET_KILL_PROCESS),
            insn(_BPF_LD_W_ABS, 0, 0, 0)]                                      # the syscall number
    for name, _why in SECCOMP:
        if name in table:
            prog.append(insn(_BPF_JEQ_K, 0, 1, table[name]))
            prog.append(insn(_BPF_RET_K, 0, 0, _SECCOMP_RET_ERRNO | 1))         # EPERM
    prog.append(insn(_BPF_RET_K, 0, 0, _SECCOMP_RET_ALLOW))
    return b"".join(prog)


def seccomp_path(run):
    """The run's filter file, or '' when the run carries none."""
    p = os.path.join(run["dir"], SECCOMP_FILE)
    return p if os.path.isfile(p) else ""


def popen_fds(run):
    """The fds a step's Popen passes on (pass_fds): the filter, opened
    here, read by bwrap --seccomp. close_spawn_fds closes them after."""
    p = seccomp_path(run)
    if not p:
        run["fds"] = ()
        return ()
    run["fds"] = (os.open(p, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)),)
    return run["fds"]


def close_spawn_fds(run):
    for fd in run.pop("fds", ()):
        try:
            os.close(fd)
        except OSError:
            pass
DIFF_MAX = 256 * 1024           # a text larger than this is one line in the review, not a diff
REVIEW_MAX = 2 * 1024 * 1024    # old + new text one review shows; past it, headings only
STATE_MAX = 2000                # raw changes a step's own changes are read from (state); past it, untold
PROBE_TIMEOUT = 20

# a run's id: the time it began and six hex digits -- load() refuses any
# other shape before it touches the filesystem, so an id is never a path
ID_SHAPE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
# what meta.json may hold: numbers and names, never the goal's words.
# `keep`: the goal asked for no deletion, so what the copy lost is
# refused in the review (lost, KEPT)
META_FIELDS = ("id", "thread", "cwd", "start", "os", "state", "keep", "project")
# A run that keeps (its goal asked for no deletion): what the copy lost
# against the project never applies, however the run is applied (the
# review, --accept, a program's accept). Lost is a file, a link or a
# directory gone, or a file emptied, whose bytes are nowhere the copy
# added or changed (a rename keeps them). Read from what the copy holds,
# never from the commands that made it.
KEPT = "the goal asked for no deletion -- refused"
EMPTY_SHA = hashlib.sha256(b"").hexdigest()
LOST_WALK = 2000            # a deleted directory's files weighed for a rename at most; past it, lost
# a run's life: its driver holds the lock while it runs; it waits for a
# review; applied or discarded, its dir is removed
STATES = ("running", "waiting", "applied", "discarded")

NEEDS_PROJECT = "the sandbox needs a project directory, not ~ or /"
OTHER_VOLUME = "the project and spark's state must be on the same disk"
CHANGED = "the copy changed after the review -- nothing applied"
RUNNING = "run %s is still running"
NO_RUN = "no sandboxed run %s -- spark do --review lists them"
DETACHED = "a detached run is already running"
TOO_LARGE = "too large to show"

# ------------------------------------------------------------------ Linux
# What a step never sees: an empty tmpfs over each that exists, parents
# first (the project and the git config files are mounted back after).
HIDDEN = (
    "/home",        # every user's home: keys, tokens, shell history, other projects
    "$HOME",        # this user's home when it is not under /home (/var/home, /root, a test's)
    "/root",        # root's home
    "/run",         # the runtime dirs: the session bus, ssh-agent, gpg-agent, the system bus
    "/tmp",         # other programs' temp files and sockets (X11, tmux); the step gets its own
    "/var/tmp",     # the temp files that outlive a reboot, other programs' too
    "/media",       # removable drives
    "/mnt",         # mounted drives
    "/etc/spark",   # the shared engine's token (spark share)
)
# The git config a commit inside needs, read-only -- file by file, never
# the directory: git's credential store can live beside them.
GIT_FILES = (
    ".gitconfig",               # the name a commit carries, the aliases
    ".config/git/config",       # the same, in its XDG place
    ".config/git/ignore",       # the global excludes
    ".config/git/attributes",   # the global attributes
)
BWRAP_FLAGS = (
    "--unshare-user",           # its own user namespace: root inside is nobody outside
    "--unshare-ipc",            # no shared memory with the desktop
    "--unshare-pid",            # sees only its own processes (a fresh /proc)
    "--unshare-net",            # no network at all: a loopback that goes nowhere
    "--unshare-uts",            # its own hostname
    "--unshare-cgroup-try",     # its own cgroup view, where the kernel has one
    "--disable-userns",         # and no second user namespace to climb out of this one
    "--die-with-parent",        # spark's leash kills bwrap, and everything inside dies
    "--new-session",            # no controlling terminal: no TIOCSTI into the caller's
)
# the environment a step gets, besides PATH, HOME and LANG -- nothing else
# of the caller's crosses (bwrap --clearenv; a clean env on macOS): a
# token in an exported variable stays outside
STEP_ENV = (
    ("TERM", "dumb"),                   # no pager, no colour, no cursor games
    ("GIT_CONFIG_COUNT", "1"),          # git inside never repacks on its own:
    ("GIT_CONFIG_KEY_0", "gc.auto"),    # an auto gc would rewrite .git/objects
    ("GIT_CONFIG_VALUE_0", "0"),        # wholesale and swamp the review
)

# the overlay's own marks in the upper dir
OPAQUE_XATTR = "user.overlay.opaque"      # b"y" = the step replaced this directory whole
WHITEOUT_XATTR = "user.overlay.whiteout"  # an xattr whiteout (kernel 6.7+), defensive
# Only b"y" is opaque. b"x" marks a directory that CONTAINS xattr
# whiteouts and is not opaque; read as opaque it would delete every
# lower file the step never touched.
OPAQUE_VALUE = b"y"
# an upper entry carrying either names data or a place that is not in the
# upper dir itself: never applied (bwrap's userxattr overlay makes neither;
# defensive)
OVERLAY_REFUSED = (
    ("user.overlay.metacopy", "an overlay metacopy: the data it names lives elsewhere"),
    ("user.overlay.redirect", "an overlay redirect: the directory it names lives elsewhere"),
)

# ------------------------------------------------------------------ macOS
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/"
              "LaunchServices.framework/Versions/A/Support/lsregister")
QLMANAGE = ("/System/Library/Frameworks/QuickLook.framework/Versions/A/Resources/qlmanage.app/Contents/"
            "MacOS/qlmanage")    # /usr/bin/qlmanage is a link: exec matches the real path
# The profile, a named line each; paths only ever arrive as -D parameters
# (realpath'd), never pasted into the text. Later rules win. The default
# stays allow: a deny-default profile breaks dyld and every tool, so the
# reads below are the places that hold what is the user's, and the
# services below the ones that run work outside any sandbox.
PROFILE = (
    ("(version 1)", ""),
    ("(allow default)", "what is not denied below runs as the user"),
    ("(deny network*)", "no network: no socket out, no unix socket in or out"),
    ('(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/etc/spark")'
     ' (subpath (param "HOME")) (subpath (param "STATE")) (subpath (param "CONFIG")))',
     "no home, no other volume, no spark token or state"),
    ('(deny file-read* (subpath "/private/var/folders") (subpath "/private/tmp")'
     ' (subpath "/private/var/tmp"))',
     "no user's temp and cache dirs, no other program's temp files"),
    ('(deny file-read* (subpath "/Library/Keychains") (subpath "/private/var/root"))',
     "no system keychain, no root's home"),
    ('(deny file-read* (subpath "/opt/homebrew/etc") (subpath "/usr/local/etc"))',
     "no package manager's service config (a database's password, a registry token)..."),
    ('(allow file-read* (regex #"^/(opt/homebrew|usr/local)/etc/(gitconfig|paths|nanorc)$")'
     ' (regex #"^/(opt/homebrew|usr/local)/etc/(openssl[^/]*|ca-certificates|gnutls|clang|fonts'
     '|bash_completion\\.d)(/|$)"))',
     "...but the public files git, openssl, node and clang read as they start"),
    ('(allow file-read* (require-all (subpath (param "UVAR")) (regex #"/xcrun_db$")))',
     "xcrun's cache, read-only, so python3, cc and make stay quiet (never written: an entry names a tool to run)"),
    ("@ANC", "the way down to the clone may be looked up, never listed"),
    ('(allow file-read* (subpath (param "CLONE")) (subpath (param "RHOME")) (subpath (param "TMP"))@GIT)',
     "the clone, the run's own home and temp, and the git config files"),
    ("(deny file-write*)", "nothing is written anywhere..."),
    ('(allow file-write* (subpath (param "CLONE")) (subpath (param "RHOME")) (subpath (param "TMP"))'
     ' (literal "/dev/null") (literal "/dev/zero") (regex #"^/dev/fd/"))',
     "...but the clone, the run's home and temp, and the null devices"),
    ('(deny file-read* file-write* (literal "/dev/tty") (regex #"^/dev/ttys[0-9]+$"))',
     "no terminal: nothing typed into the caller's shell"),
    ("(deny appleevent-send)", "no scripting other apps"),
    ("(deny signal (target others))", "no signal to a process in another process group..."),
    ("(allow signal (target same-sandbox))", "...but the step's own, a child in its own session included"),
    ("(deny lsopen)", "no opening apps or URLs"),
    ('(deny mach-lookup (global-name "com.apple.pasteboard.1") (global-name "com.apple.SecurityServer")'
     ' (global-name "com.apple.securityd.xpc"))', "no clipboard, no keychain"),
    ('(deny mach-lookup (global-name "com.apple.coreservices.launchservicesd") (global-name-regex #"^com\\.apple\\.lsd\\.")'
     ' (global-name "com.apple.coreservices.appleevents"))',
     "no Launch Services and no Apple events: nothing opened, registered or scripted through them"),
    ('(deny mach-lookup (global-name "com.apple.siriactionsd.xpc") (global-name "com.apple.siri.VoiceShortcuts.xpc")'
     ' (global-name "com.apple.synapse.DocumentWorkflowsService"))',
     "no Shortcuts and no workflow runner: they run what they are handed outside any sandbox"),
    ('(deny mach-lookup (global-name-regex #"^com\\.apple\\.backgroundtaskmanagement")'
     ' (global-name-regex #"^com\\.apple\\.xpc\\.launchd\\.domain\\."))',
     "no login item, no launchd job registered"),
    ('(deny mach-lookup (global-name "com.apple.cfprefsd.daemon") (global-name "com.apple.cfprefsd.agent"))',
     "no preferences written through the daemons that write them"),
    ('(deny mach-lookup (global-name "com.apple.coreservices.sharedfilelistd.xpc") (global-name "com.apple.pluginkit.pkd")'
     ' (global-name "com.apple.DiskArbitration.diskarbitrationd") (global-name "com.apple.FileProvider")'
     ' (global-name "com.apple.bird") (global-name "com.apple.tccd") (global-name "com.apple.tccd.system"))',
     "no recent items, no plugin registry, no mounts, no iCloud or file providers, no privacy consent"),
    ('(deny process-exec (literal "/usr/bin/osascript") (literal "/usr/bin/osacompile") (literal "/usr/bin/open")'
     ' (literal "/bin/launchctl") (literal "/usr/bin/sudo") (literal "/usr/bin/security") (literal "/usr/bin/pbpaste")'
     ' (literal "/usr/bin/pbcopy"))',
     "no scripting, no opening, no services, no root, no keychain, no clipboard"),
    ('(deny process-exec (literal "/usr/bin/shortcuts") (literal "/usr/bin/automator") (literal "/usr/bin/defaults")'
     ' (literal "/usr/bin/sfltool") (literal "/usr/sbin/screencapture") (literal (param "LSREGISTER"))'
     ' (literal "/usr/bin/lsappinfo") (literal "/usr/bin/pluginkit") (literal (param "QLMANAGE"))'
     ' (literal "/usr/bin/tccutil") (literal "/usr/bin/hdiutil") (literal "/usr/sbin/diskutil")'
     ' (literal "/usr/bin/tmutil") (literal "/usr/bin/crontab") (literal "/usr/bin/at")'
     ' (literal "/usr/bin/fileproviderctl") (literal "/usr/bin/brctl"))',
     "no tool that hands work to a daemon outside: shortcuts, workflows, preferences, recent items, the screen,"
     " app registration, plugins, previews, consent, disk images, mounts, backups, cron and at, iCloud"),
)
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
_CS_DARWIN_USER_TEMP_DIR = 65537     # confstr: /var/folders/xx/yyyy/T/

# ------------------------------------------------------------------ review
# What a review shows as an escape, never as itself: every C0 control but
# TAB (a newline too: in a path or a link it is not a line break), DEL,
# the C1 controls, the bidi controls (U+061C, U+200E-200F, U+202A-202E,
# U+2066-2069: text that reads in another order than it runs) and a lone
# surrogate (a name that was not UTF-8). ESC[2K and a cursor move would
# otherwise erase the lines above them -- the review itself.
VISIBLE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
# in a text, the newline is the line break, not a character to show
_VISIBLE_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")

# GITDIR: a directory is a git directory, whatever its name, when it is
# named `.git` (case folded, and with the characters HFS+ and git's own
# check ignore taken out: `.GIT` is `.git` on a Mac), or when it holds a
# HEAD file and an objects/ directory -- in the project or in the copy.
GIT_NAME_IGNORED = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u206a-\u206f\ufeff]")
# GIT_KEEP: all that applies from inside a git directory -- git's own
# bookkeeping, none of which names a program to run. Everything else there
# (config, hooks/**, commondir, gitdir, worktrees/**, modules/**,
# info/attributes, ...) is held back.
GIT_KEEP = (
    (re.compile(r"objects(?:/.+)?"), "the object store: content, named by its own hash"),
    (re.compile(r"refs(?:/.+)?"), "the branches and tags"),
    (re.compile(r"logs(?:/.+)?"), "the reflogs"),
    (re.compile(r"index"), "the staging area"),
    (re.compile(r"HEAD|ORIG_HEAD|FETCH_HEAD|MERGE_HEAD|packed-refs"), "where the branches point"),
    (re.compile(r"MERGE_MSG|COMMIT_EDITMSG|description"), "messages, plain text"),
    (re.compile(r"info(?:/exclude)?"), "the repository's own ignore list (and the directory that holds it)"),
)
# ...but inside objects/, the one file that points the store elsewhere
GIT_KEEP_NOT = re.compile(r"objects/info/(?:http-)?alternates")
# why a held item is held, by its first part inside the git directory
GIT_WHY = (
    (re.compile(r"hooks(?:/|$)"), "a git hook would run outside the sandbox on the next git command"),
    (re.compile(r"config(?:\.worktree)?$"), "git config can name a hooks path, a pager, an editor or an ssh command"),
    (re.compile(r"(?:commondir|gitdir)$"), "it points git at another directory's config and hooks"),
    (re.compile(r"(?:modules|worktrees)(?:/|$)"), "a submodule's or a worktree's own repository: its hooks and config"),
    (re.compile(r""), "inside a git directory only objects, refs, logs, the index and HEAD files apply"),
)
# GITFILE: a `.git` that is not a directory -- `gitdir: <path>` sends git
# to another directory, with that directory's hooks
GITFILE = "a .git file points git at another directory, with its own hooks"
# git was mid-command in the copy: its files are half-written -- the
# whole apply is refused, never a part of it
LOCK = re.compile(r"(?:^|/)\.git/(?:.+/)?[^/]+\.lock$")
# refused, listed with the reason
LINK_OUT = "the link leads out of the project"
SPECIAL = "a device, fifo or socket is never applied"
# noted: apply writes mode & 0o777 only
SETID = "the setuid/setgid bit is dropped"
# the statuses an entry can carry (the porcelain's review event names them)
STATUSES = ("added", "changed", "deleted", "mode", "link", "held", "refused", "binary")


class SandboxError(Exception):
    """A refusal: the text is the signed line after `spark do -- `;
    `paths` names what it is about (the conflicts, the locks)."""

    def __init__(self, text, paths=()):
        Exception.__init__(self, text)
        self.paths = list(paths)


class ApplyError(SandboxError):
    """An operational failure: completed changes are not rolled back.
    The failing operation may itself be partial (a directory deletion).
    `problems` are intentional exclusions, never the operational error."""

    def __init__(self, action, path, err, applied, problems, remaining=None):
        count = "%d change%s completed" % (applied, "" if applied == 1 else "s")
        if remaining is not None:
            count += ", %d remaining" % remaining
        if action == "delete":
            count += " (deletion may be partial)"
        super().__init__("could not %s %s (%s) -- %s" % (action, visible(path), err.strerror or err, count), [path])
        self.remaining = remaining
        self.applied = applied
        self.problems = list(problems)


# ------------------------------------------------------------------ small parts
def visible(s):
    """s with every character VISIBLE names shown as an escape (`\\x1b`,
    `\\u202e`, `\\udcff`), never interpreted by a terminal."""
    return VISIBLE.sub(lambda m: ("\\x%02x" if ord(m.group()) < 0x100 else "\\u%04x") % ord(m.group()), s)


def _control(e):
    """The entry's name, link target or text holds a VISIBLE character."""
    if VISIBLE.search(e["path"]):
        return True
    for t in (e.get("old"), e.get("new")):
        if isinstance(t, str) and (VISIBLE if e.get("kind") == "link" else _VISIBLE_TEXT).search(t):
            return True
    return False


def mkdirs(path):
    """path and every level under STATE_DIR, each 0700 (os.makedirs
    applies its mode only to the leaf; the users.make_dirs pattern)."""
    state_dir()
    levels = []
    p = path
    while p and p != STATE_DIR and p.startswith(STATE_DIR + os.sep):
        levels.append(p)
        p = os.path.dirname(p)
    for p in reversed(levels):
        os.makedirs(p, mode=0o700, exist_ok=True)
        os.chmod(p, 0o700)
    return path


def _write_private(path, data):
    from . import vault
    vault.write_private(path, data)


def _inside(path, root):
    """path is root or under it (both realpath'd)."""
    root = root.rstrip("/") or "/"
    return path == root or path.startswith(root if root == "/" else root + "/")


def _lstat(path):
    try:
        return os.lstat(path)
    except OSError:
        return None


def _lower(low, rel):
    """lstat of the project's rel, or None -- None too when a directory on
    the way is a link or not a directory: a lower path is never read
    through a link (it would be some other place's file)."""
    parts = rel.split("/")
    p = low
    try:
        for part in parts[:-1]:
            p = os.path.join(p, part)
            if not stat.S_ISDIR(os.lstat(p).st_mode):
                return None
        return os.lstat(os.path.join(low, rel))
    except (FileNotFoundError, NotADirectoryError):
        return None


def _kind(st):
    if st is None:
        return ""
    m = st.st_mode
    return "dir" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m) else "link" if stat.S_ISLNK(m) else "other"


def _xattr(path, name):
    if not hasattr(os, "getxattr"):
        return None
    try:
        return os.getxattr(path, name, follow_symlinks=False)
    except OSError:
        return None


def _rmtree(path):
    """Remove a run's data even where the kernel or the step left a
    directory without permissions (overlay's work dir is mode 000)."""
    if not os.path.lexists(path):
        return
    if not os.path.isdir(path) or os.path.islink(path):
        os.remove(path)
        return
    # every directory 0700 first, top-down, so each can be listed and
    # emptied; a link is never chmodded (that would follow it)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    for root, dirs, _files in os.walk(path):
        for d in dirs:
            p = os.path.join(root, d)
            if not os.path.islink(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)


def _walk(root, cap=None, seconds=None, *, strict=False):
    """{rel: lstat} of everything under root, never following a link.
    Over `cap` entries or `seconds` it refuses (the persona.blast bound)."""
    out = {}
    deadline = time.time() + seconds if seconds else None
    stack = [""]
    while stack:
        rel = stack.pop()
        try:
            it = os.scandir(os.path.join(root, rel) if rel else root)
        except OSError:
            if strict:
                raise
            continue
        with it:
            for e in it:
                r = rel + "/" + e.name if rel else e.name
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    if strict:
                        raise
                    continue
                out[r] = st
                if stat.S_ISDIR(st.st_mode):
                    stack.append(r)
                if cap and len(out) > cap:
                    raise SandboxError("more than %d files here -- use a smaller directory" % cap)
        if deadline and time.time() > deadline:
            raise SandboxError("this directory took over %d s to list -- use a smaller one" % seconds)
    return out


def _meta(st):
    """What the manifest keeps of an entry: type, size, mtime_ns, mode --
    and ctime_ns, which no step can set back."""
    return [_kind(st), st.st_size, st.st_mtime_ns, stat.S_IMODE(st.st_mode), st.st_ctime_ns]


def _sha(path):
    """sha256 hex of the file's bytes (never through a link), None when it
    does not open."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    h = hashlib.sha256()
    with os.fdopen(fd, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ locks
_LOCK_FLAGS = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _open_lock(path):
    """A lock file's fd: created 0600, never through a link, never
    inherited by a step."""
    return os.open(path, _LOCK_FLAGS, 0o600)


def detach_lock():
    """The one detached run: an flock on runs/detach.lock, held until the
    fd is closed or the process ends (the kernel lets go when it dies, so
    no stale lock outlives a killed run). SandboxError(DETACHED) while
    another process holds it."""
    mkdirs(RUNS_DIR)
    fd = _open_lock(os.path.join(RUNS_DIR, DETACH_LOCK))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise SandboxError(DETACHED)
    return fd


def _take(run):
    """Take the run's lock for this call (non-blocking): True when taken
    here, False when the run already carries this process's lock. Refuses
    while another process holds it, and when the run is gone."""
    if run.get("lock") is not None:
        return False
    try:
        fd = _open_lock(os.path.join(run["dir"], RUN_LOCK))
    except FileNotFoundError:
        raise SandboxError(NO_RUN % run["id"])
    except OSError as e:
        raise SandboxError("run %s's lock does not open (%s)" % (run["id"], e.strerror or e))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise SandboxError(RUNNING % run["id"])
    if not os.path.isfile(os.path.join(run["dir"], "meta.json")):     # removed before we had it
        os.close(fd)
        raise SandboxError(NO_RUN % run["id"])
    run["lock"] = fd
    return True


def release(run):
    """Let go of the run's lock, when this process holds it."""
    fd = run.pop("lock", None)
    if fd is not None:
        os.close(fd)


def _busy(run):
    """Another process (or another fd of this one) holds the run's lock."""
    try:
        fd = os.open(os.path.join(run["dir"], RUN_LOCK), os.O_RDWR | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


# ------------------------------------------------------------------ runs
def _run_dir(rid):
    return os.path.join(RUNS_DIR, rid)


def _save(run):
    meta = {k: run.get(k) for k in META_FIELDS}
    meta["keep"] = meta["keep"] is True
    _write_private(os.path.join(run["dir"], "meta.json"), json.dumps(meta, sort_keys=True).encode())


def _record(path):
    """Only read a private regular file inside the run, never a link or a pipe."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
            raise ValueError
        return json.load(f)


def _directory(path):
    st = _lstat(path)
    return st is not None and stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()


def load(rid):
    """The run with this id, its lock not taken -- the id's shape is
    checked before any path is built from it."""
    if not isinstance(rid, str) or not ID_SHAPE.fullmatch(rid):
        raise SandboxError("that is not a sandboxed run's id -- spark do --review lists them")
    d = _run_dir(rid)
    if not os.path.lexists(d):
        raise SandboxError(NO_RUN % rid)
    try:
        if not _directory(RUNS_DIR) or not _directory(d) or os.lstat(d).st_mode & 0o077:
            raise ValueError
        meta = _record(os.path.join(d, "meta.json"))
        if not isinstance(meta, dict):
            raise ValueError
        cwd, start, platform = meta.get("cwd"), meta.get("start"), meta.get("os")
        if (meta.get("id") != rid or meta.get("state") not in STATES or platform not in ("linux", "macos", "copy")
                or not isinstance(meta.get("thread"), str) or type(start) is not int or not 0 < start < 1 << 63
                or not isinstance(cwd, str) or not os.path.isabs(cwd) or os.path.realpath(cwd) != cwd
                or _inside(os.path.realpath(d), cwd) or type(meta.get("keep", False)) is not bool):
            raise ValueError
        project = meta.get("project")
        if project is not None and (not isinstance(project, list) or len(project) != 2
                                    or not all(type(i) is int for i in project)):
            raise ValueError
        if platform == "copy":
            # Copy mode arrived after keep. A missing guard is not consent.
            if ("keep" not in meta or os.path.lexists(os.path.join(d, "up"))
                    or os.path.lexists(os.path.join(d, "clone"))
                    or (meta["state"] != "running" and not _directory(os.path.join(d, "copy")))):
                raise ValueError
        elif os.path.lexists(os.path.join(d, "copy")):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise SandboxError("run %s's record does not read" % rid) from None
    run = {k: meta.get(k) for k in META_FIELDS}
    run["keep"] = meta.get("keep") is True        # a record from before v1.101 has none
    run["dir"] = d
    return run


def claim(rid):
    """The run with this id, its lock held by this process (release()
    lets go; apply and discard end it): what --review, --accept and
    --discard act on. Refuses while another process holds the lock (RUNNING)
    and when the run is gone; a run whose driver died waits."""
    run = load(rid)
    _take(run)
    try:
        fresh = load(rid)       # re-read under the lock: it may have ended meanwhile
    except SandboxError:
        release(run)
        raise
    run.update({k: fresh[k] for k in META_FIELDS})
    if run["state"] == "running":       # the lock was free: its driver died
        run["state"] = "waiting"
        _save(run)
    if run["state"] != "waiting":
        release(run)
        raise SandboxError("run %s is %s already" % (rid, run["state"]))
    return run


def runs():
    """The runs not yet ended, oldest first, each with `running`: True
    while a process holds its lock (a driver, a review), False when it
    waits. A run recorded as running whose lock is free lost its driver:
    its state reads waiting."""
    try:
        names = sorted(os.listdir(RUNS_DIR))
    except OSError:
        return []
    out = []
    for n in names:
        if not ID_SHAPE.match(n):
            continue
        try:
            r = load(n)
        except SandboxError:
            continue
        if r["state"] not in ("running", "waiting"):
            continue
        r["running"] = _busy(r)
        if r["state"] == "running" and not r["running"]:
            r["state"] = "waiting"
        out.append(r)
    return out


def mark(run, state):
    """Record a run's state (one of STATES)."""
    if state not in STATES:
        raise ValueError(state)
    run["state"] = state
    _save(run)


def linux_mode(v):
    """The Linux mode for a bwrap version string: "linux", the project an
    overlay (bwrap BWRAP_MIN or newer), else "copy", the project copied
    into the run and bound over itself (Ubuntu 24.04's 0.9, an older
    Debian 12's 0.8; an updated one has 0.12, the overlay)."""
    try:
        have = tuple(int(x) for x in (v or "0").split(".")[:2])
    except ValueError:
        have = (0, 0)
    return "linux" if have >= BWRAP_MIN else "copy"


def mode(platform=None):
    """The os a new run on this machine takes: macos, linux or copy."""
    plat = platform or OS
    return plat if plat == "macos" else linux_mode(_bwrap_version())


def _copy_dir(run):
    """The run's own copy of the project (macOS's clone, the copy mode's
    copy), or None on the overlay."""
    sub = {"macos": "clone", "copy": "copy"}.get(run["os"])
    return os.path.join(run["dir"], sub) if sub else None


def new_run(cwd, thread, platform=None, keep=False):
    """A new run of the project at cwd, for the sealed thread `thread`,
    state running, its lock held by this process (run["lock"]; release()
    lets go). Refuses (SandboxError) when the run dir would be inside
    cwd -- that covers ~ and / -- and when SANDBOX_MAX_WAITING runs are
    already running or waiting: the count and the mkdir hold runs/.lock,
    so two processes cannot both take the last place."""
    plat = platform or mode()
    cwd = os.path.realpath(cwd)
    runs_real = os.path.realpath(mkdirs(RUNS_DIR))
    if _inside(runs_real, cwd):
        raise SandboxError(NEEDS_PROJECT)
    if not os.path.isdir(cwd):
        raise SandboxError("%s is not a directory" % cwd)
    cap = _open_lock(RUNS_LOCK)
    try:
        fcntl.flock(cap, fcntl.LOCK_EX)
        if len(runs()) >= SANDBOX_MAX_WAITING:
            raise SandboxError("%d sandboxed runs wait for review -- spark do --review" % SANDBOX_MAX_WAITING)
        while True:
            rid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
            d = _run_dir(rid)
            try:
                os.mkdir(d, 0o700)
                break
            except FileExistsError:
                continue
        os.chmod(d, 0o700)
        project = os.stat(cwd)
        run = {"id": rid, "thread": thread or "", "cwd": cwd, "start": 0, "os": plat, "state": "running", "dir": d,
               "keep": bool(keep), "project": [project.st_dev, project.st_ino]}
        try:
            fd = _open_lock(os.path.join(d, RUN_LOCK))
            run["lock"] = fd
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # the start stamp on the filesystem's own clock, before the copy
            # exists: a project file newer than it changed during the run
            stamp = os.path.join(d, ".start")
            os.close(vault.open_private(stamp, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            run["start"] = os.lstat(stamp).st_mtime_ns
            os.remove(stamp)
            _save(run)
        except BaseException:
            _remove(run)
            raise
    finally:
        os.close(cap)
    try:
        if plat == "macos":
            _clone(run)
        elif plat == "copy":
            _copy(run)
        else:
            for sub in ("up", "wk"):
                os.mkdir(os.path.join(d, sub), 0o700)
        if plat != "macos":
            prog = seccomp_filter()
            if prog:
                _write_private(os.path.join(d, SECCOMP_FILE), prog)
    except BaseException:
        _remove(run)
        raise
    return run


def _copy(run):
    """The copy mode: cp -a of the project into the run, bounded as the
    clone is; then the manifest of the copy as it began. The step binds
    it over the project, so every path a step names is the project's."""
    d, cwd = run["dir"], run["cwd"]
    _walk(cwd, SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS)
    copy = os.path.join(d, "copy")
    try:
        p = subprocess.run(["cp", "-a", cwd, copy], capture_output=True, text=True, timeout=120)
        rc, err = p.returncode, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        rc, err = 1, str(e)
    if rc != 0:
        raise SandboxError("the copy failed: %s" % ((err or "").strip().splitlines() or ["cp -a"])[0])
    manifest = {r: _meta(st) for r, st in _walk(copy, SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS).items()}
    _write_private(os.path.join(d, "manifest.json"), json.dumps(manifest).encode())


def _clone(run):
    """macOS: cp -c (APFS clonefile) of the project into the run, on the
    same volume, bounded; then the manifest of the clone as it began."""
    d, cwd = run["dir"], run["cwd"]
    if os.stat(cwd).st_dev != os.stat(d).st_dev:
        raise SandboxError(OTHER_VOLUME)
    _walk(cwd, SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS)
    clone = os.path.join(d, "clone")
    try:
        p = subprocess.run(["/bin/cp", "-c", "-R", "-p", cwd, clone], capture_output=True, text=True,
                           timeout=120)
        rc, err = p.returncode, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        rc, err = 1, str(e)
    if rc != 0:
        raise SandboxError("the copy failed: %s" % ((err or "").strip().splitlines() or ["cp -c"])[0])
    manifest = {r: _meta(st) for r, st in _walk(clone, SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS).items()}
    _write_private(os.path.join(d, "manifest.json"), json.dumps(manifest).encode())
    for sub in ("home", "tmp"):
        os.mkdir(os.path.join(d, sub), 0o700)
    _link_git_files(os.path.join(d, "home"))


def _link_git_files(rhome):
    """The run's own home points at the git config files (read-only by the
    profile), so a commit inside still carries the user's name."""
    for g in GIT_FILES:
        src = os.path.join(HOME, g)
        if os.path.isfile(src):
            dst = os.path.join(rhome, g)
            os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
            os.symlink(os.path.realpath(src), dst)


def _remove(run):
    """The run ends: its whole dir goes (the kernel leaves overlay's work
    dir mode 000; _rmtree opens it), then its lock."""
    _rmtree(run["dir"])
    release(run)


# ------------------------------------------------------------------ steps
def _hidden(home):
    """HIDDEN as real paths (a /home that is a link to /var/home hides
    /var/home), those that exist, parents first."""
    out = []
    for h in HIDDEN:
        if h == "$HOME":
            if _inside(home, os.path.realpath("/home")):
                continue
            h = home
        if os.path.lexists(h):
            h = os.path.realpath(h)
            if h not in out:
                out.append(h)
    return sorted(out, key=lambda p: (p.count("/"), p))


def _step_env(home, tmp):
    # zsh writes a here-document's body under TMPPREFIX (/tmp/zsh), never
    # TMPDIR: on macOS the profile denies /private/tmp, so it points into
    # the run's own temp folder too (on Linux /tmp is the step's tmpfs)
    env = {"PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
           "HOME": home, "LANG": os.environ.get("LANG") or "C.UTF-8", "TMPDIR": tmp,
           "TMPPREFIX": os.path.join(tmp, "zsh")}
    env.update(STEP_ENV)
    return env


def shell_argv(shell, cmd):
    """`shell -c cmd`, the argv every step of spark do runs through. A
    model writes its steps for bash, so under zsh an unmatched glob stays
    a word as it does in bash (`+o nomatch`): `mv *.jpg *.jpeg dir/`
    moves the pictures that exist, never stops whole (#109). Nothing
    else of the user's shell changes."""
    if os.path.basename(shell) == "zsh":
        return [shell, "+o", "nomatch", "-c", cmd]
    return [shell, "-c", cmd]


def step_cwd(run, platform=None):
    """The directory a step runs in: the clone on macOS (the `[cwd]` a
    sandboxed goal names), the project itself on Linux (the overlay, or
    the copy bound over it)."""
    if (platform or run.get("os") or OS) == "macos":
        return os.path.realpath(os.path.join(run["dir"], "clone"))
    return run["cwd"]


def step(run, shell, cmd, platform=None):
    """(argv, cwd, env) for one step of `cmd` through `shell -c`, contained.
    Run it on do.run's leash (its own session, killpg on the timeout),
    stdin from /dev/null, with preexec_fn=preexec."""
    plat = platform or run.get("os") or OS
    if plat == "macos":
        return _mac_step(run, shell, cmd)
    cwd, d = run["cwd"], run["dir"]
    home = os.path.realpath(HOME)
    argv = [shutil.which("bwrap") or "bwrap", "--ro-bind", "/", "/"]
    for h in _hidden(home):
        argv += ["--tmpfs", h]
    for g in GIT_FILES:
        p = os.path.join(home, g)
        argv += ["--ro-bind-try", p, p]
    argv += ["--dev", "/dev", "--proc", "/proc"]
    if plat == "copy":
        # the copy bound over the project: a step writes the copy, at the
        # project's own paths; the review reads the copy against the project
        argv += ["--bind", os.path.join(d, "copy"), cwd]
    else:
        argv += ["--overlay-src", cwd, "--overlay", os.path.join(d, "up"), os.path.join(d, "wk"), cwd]
    argv += ["--chdir", cwd]
    argv += list(BWRAP_FLAGS)
    fds = run.get("fds") or (popen_fds(run) if seccomp_path(run) else ())
    if fds:
        argv += ["--seccomp", str(fds[0])]      # the filter: the caller's Popen passes the fd on (popen_fds)
    argv.append("--clearenv")
    for k, v in sorted(_step_env(home, "/tmp").items()):
        argv += ["--setenv", k, v]
    argv += shell_argv(shell, cmd)
    return argv, step_cwd(run, plat), {"PATH": os.environ.get("PATH") or "/usr/bin:/bin"}


def _uvar():
    """The per-user temp and cache root (/private/var/folders/xx/yyyy)."""
    try:
        t = os.confstr(_CS_DARWIN_USER_TEMP_DIR)
    except (OSError, ValueError):
        t = ""
    if t:
        return os.path.realpath(os.path.dirname(t.rstrip("/")))
    return "/private/var/empty/spark-none"


def _mac_step(run, shell, cmd):
    d = run["dir"]
    clone, rhome, tmp = (os.path.realpath(os.path.join(d, s)) for s in ("clone", "home", "tmp"))
    argv = _mac_profile(clone, rhome, tmp, os.path.join(d, "profile.sb")) + shell_argv(shell, cmd)
    return argv, clone, _step_env(rhome, tmp)


def _mac_profile(clone, rhome, tmp, profile, git=True, extra=()):
    """sandbox-exec's argv up to the program: PROFILE rendered into the
    file `profile` (0600), the paths as -D parameters -- `clone` the one
    place a step reads and writes, `rhome` and `tmp` its own home and
    temp. `git` False reads no git config file; `extra` is more (line,
    why) pairs, appended (later rules win: contained() tightens with it)."""
    params = [("HOME", os.path.realpath(HOME)), ("STATE", os.path.realpath(STATE_DIR)),
              ("CONFIG", os.path.realpath(CONFIG_DIR)), ("UVAR", _uvar()),
              ("CLONE", clone), ("RHOME", rhome), ("TMP", tmp),
              ("LSREGISTER", LSREGISTER), ("QLMANAGE", QLMANAGE)]
    anc, p = [], os.path.dirname(clone)
    while p and p != "/":
        anc.append(p)
        p = os.path.dirname(p)
    git = [os.path.realpath(os.path.join(HOME, g)) for g in GIT_FILES
           if git and os.path.isfile(os.path.join(HOME, g))]
    params += [("ANC_%d" % i, a) for i, a in enumerate(anc)]
    params += [("GIT_%d" % i, g) for i, g in enumerate(git)]
    lines = []
    for line, why in PROFILE + tuple(extra):
        if line == "@ANC":
            if not anc:        # an empty filter would allow every path
                continue
            line = "(allow file-read-metadata %s)" % " ".join('(literal (param "ANC_%d"))' % i
                                                            for i in range(len(anc)))
        line = line.replace("@GIT", "".join(' (literal (param "GIT_%d"))' % i for i in range(len(git))))
        lines.append(line + ("   ; " + why if why else ""))
    _write_private(profile, ("\n".join(lines) + "\n").encode())
    argv = [SANDBOX_EXEC]
    for k, v in params:
        argv += ["-D", "%s=%s" % (k, v)]
    return argv + ["-f", profile]


def preexec():
    """preexec_fn for a step: no file it writes grows past SANDBOX_MAX_BYTES."""
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = SANDBOX_MAX_BYTES
    if hard == resource.RLIM_INFINITY or hard > cap:
        hard = cap
    if soft == resource.RLIM_INFINITY or soft > hard:
        soft = hard
    resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


def used_bytes(run, seconds=SANDBOX_LIST_SECONDS):
    """What the run has written so far: the upper dir (Linux), the clone's
    new and changed files (macOS)."""
    d = run["dir"]
    try:
        copy = _copy_dir(run)
        if copy:
            man = _manifest(run)
            return sum(st.st_size for r, st in _walk(copy, None, seconds).items() if man.get(r) != _meta(st))
        return sum(st.st_size for st in _walk(os.path.join(d, "up"), None, seconds).values())
    except SandboxError:
        return SANDBOX_MAX_BYTES + 1     # too big to list in time is too big


def over_cap(run):
    """The run wrote more than SANDBOX_MAX_BYTES: the caller stops it."""
    return used_bytes(run) > SANDBOX_MAX_BYTES


# ------------------------------------------------------------------ probe
def _bwrap_version():
    exe = shutil.which("bwrap")
    if not exe:
        return ""
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", out or "")
    return m.group(0) if m else "?"


def _probe_key(plat):
    key = {"os": plat, "kernel": os.uname().release}
    if plat == "macos":
        key["tool"] = SANDBOX_EXEC if os.access(SANDBOX_EXEC, os.X_OK) else ""
        return key
    key["bwrap"] = _bwrap_version()
    try:
        with open("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", encoding="utf-8") as f:
            key["userns"] = f.read().strip()
    except OSError:
        key["userns"] = ""
    return key


def install_hint():
    """The line that installs bubblewrap here, when that is what the probe
    lacks (Linux, no bwrap at all: an old one runs the copy mode); else ''."""
    if OS == "macos":
        return ""
    if _bwrap_version():
        return ""
    from . import packages
    return packages.install_line(["bubblewrap"])


def probe(fresh=False, platform=None):
    """(ok, detail): can this machine run a sandboxed step? One real run,
    cached in STATE/sandbox/probe.json until the bwrap version, the kernel
    or the AppArmor userns switch changes (fresh=True asks again)."""
    plat = platform or OS
    key = _probe_key(plat)
    if not fresh:
        try:
            with open(PROBE_FILE, encoding="utf-8") as f:
                c = json.load(f)
            if c.get("key") == key:
                return bool(c.get("ok")), str(c.get("detail") or "")
        except (OSError, ValueError, AttributeError):
            pass
    try:
        mkdirs(PROBE_DIR)
        good, detail = _probe_mac(key) if plat == "macos" else _probe_linux(key)
    except (OSError, SandboxError) as e:
        good, detail = False, "the probe could not run: %s" % e
    try:
        _write_private(PROBE_FILE, json.dumps({"key": key, "ok": good, "detail": detail}).encode())
    except OSError:
        pass
    return good, detail


# ------------------------------------------------------------------ contained
# One program, run only to read what it prints about itself (knowledge
# intake: `NAME --help` for a program with no manual). step()'s parts
# without the overlay: nothing of the machine writable, the homes, /run,
# /tmp and spark's token hidden, no network, its own pid namespace and
# session, a clean environment, rlimits, CONTAINED_SECONDS and
# CONTAINED_CAP, then its whole process group killed. Never as root, and
# never where probe() says this machine has no sandbox: None, nothing runs.
CONTAINED_SECONDS = 3
CONTAINED_CAP = 65536
CONTAINED_HOME = "/tmp/h"          # Linux: inside the empty /tmp tmpfs
# the environment a contained program gets, besides PATH and HOME -- nothing
# else of the caller's crosses
CONTAINED_ENV = (
    ("LC_ALL", "C"),        # plain ASCII messages, the C locale's
    ("NO_COLOR", "1"),      # the programs that honour it print no escapes
    ("TERM", "dumb"),       # no colour, no cursor games, no pager
)
# macOS: PROFILE (CLONE, RHOME and TMP one scratch dir), then these
CONTAINED_PROFILE = (
    ("(deny process-fork)", "one program, no child: nothing outlives it or runs beside it"),
    ("(deny mach-lookup (global-name \"com.apple.windowserver.active\")"
     " (global-name \"com.apple.dt.CommandLineTools.installondemand\"))",
     "no window on the screen, no offer to install the developer tools"),
)
# the rlimits a contained program runs under: set by /bin/sh's ulimit inside
# the containment, then exec -- no preexec_fn, so contained() may run from
# several threads at once. Inside bwrap's user namespace the process count
# is the sandbox's own (Linux 5.14 and later), so NPROC bounds a fork bomb
# without refusing bwrap's own clone outside.
CONTAINED_LIMITS = (
    ("-c", 0),           # no core file
    ("-t", 3),           # seconds of CPU
    ("-f", 2048),        # no file it writes past 1 MB (512-byte blocks; 2 MB where sh counts kB)
    ("-u", 64),          # 64 processes
)


def _limited(argv):
    """`argv` behind /bin/sh's ulimit (CONTAINED_LIMITS), then exec'd: the
    program keeps its own argv[0] and arguments."""
    sets = "".join("ulimit %s %d 2>/dev/null; " % (flag, n) for flag, n in CONTAINED_LIMITS)
    return ["/bin/sh", "-c", sets + 'exec "$0" "$@"'] + list(argv)


def _contained_argv(argv, scratch, plat, bind=()):
    """(full argv, cwd, env) for `argv` contained on `plat`; `bind` is the
    files (Linux) mounted back read-only at their own path, one by one --
    the program itself when it lives under a hidden home."""
    argv = _limited(argv)
    if plat == "macos":
        cwd = os.path.join(scratch, "c")
        os.mkdir(cwd, 0o700)
        prefix = _mac_profile(cwd, cwd, cwd, os.path.join(scratch, "profile.sb"), git=False,
                              extra=CONTAINED_PROFILE)
        env = {"PATH": _abs_path(), "HOME": cwd}
        env.update(CONTAINED_ENV)
        return prefix + list(argv), cwd, env
    full = [shutil.which("bwrap", path=_abs_path()) or "bwrap", "--ro-bind", "/", "/"]
    for h in _hidden(os.path.realpath(HOME)):
        full += ["--tmpfs", h]
    for b in bind:
        full += ["--ro-bind", b, b]
    full += ["--dev", "/dev", "--proc", "/proc", "--dir", CONTAINED_HOME, "--chdir", "/tmp"]
    full += list(BWRAP_FLAGS)
    full.append("--clearenv")
    env = dict(CONTAINED_ENV, PATH=_abs_path(), HOME=CONTAINED_HOME)
    for k, v in sorted(env.items()):
        full += ["--setenv", k, v]
    return full + list(argv), "/", {"PATH": _abs_path()}


def _abs_path():
    return os.pathsep.join(d for d in (os.environ.get("PATH") or "/usr/bin:/bin").split(os.pathsep)
                           if os.path.isabs(d))


def contained(argv, seconds=CONTAINED_SECONDS, cap=CONTAINED_CAP, platform=None, bind=()):
    """(rc, text) of `argv` run contained -- bwrap on Linux, sandbox-exec
    on macOS -- stdout and stderr folded, `cap` bytes at most, `seconds`
    at most (then rc 124), its whole process group killed either way.
    None when nothing may run: as root, or where probe() says this machine
    has no sandbox. Safe from several threads (no preexec_fn)."""
    if os.geteuid() == 0:
        return None
    plat = platform or OS
    good, _detail = probe(platform=plat)
    if not good:
        return None
    scratch = tempfile.mkdtemp(prefix="spark-contained.", dir=os.path.realpath(tempfile.gettempdir()))
    try:
        full, cwd, env = _contained_argv(argv, scratch, plat, bind)
        try:
            p = subprocess.Popen(full, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            return 127, "%s: %s" % (argv[0] if argv else "", e.strerror or e)
        buf, fd, end, timed = b"", p.stdout.fileno(), time.monotonic() + seconds, False
        try:
            while len(buf) < cap:
                left = end - time.monotonic()
                if left <= 0:
                    timed = True
                    break
                if not select.select([fd], [], [], min(left, 0.1))[0]:
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
            if not timed and len(buf) < cap:      # at the cap it is killed, never waited for
                try:
                    p.wait(timeout=max(0.05, end - time.monotonic()))
                except subprocess.TimeoutExpired:
                    timed = True
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)     # whatever it left running goes too
            except OSError:
                pass
            p.stdout.close()
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
        return (124 if timed else p.returncode), buf[:cap].decode("utf-8", "replace")
    finally:
        _rmtree(scratch)


def _first_line(s, default):
    for line in (s or "").splitlines():
        if line.strip():
            return line.strip()[:160]
    return default


def _probe_run(run, script, plat):
    argv, cwd, env = step(run, "/bin/sh", script, platform=plat)
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=PROBE_TIMEOUT, start_new_session=True, pass_fds=run.get("fds") or ())
        return p.returncode, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "the probe step did not finish in %d s" % PROBE_TIMEOUT
    except OSError as e:
        return 127, str(e)
    finally:
        close_spawn_fds(run)


def _probe_linux(key):
    v = key["bwrap"]
    if not v:
        return False, "no bwrap on PATH (the bubblewrap package)"
    try:
        have = tuple(int(x) for x in v.split(".")[:2])
    except ValueError:
        have = (0, 0)
    copy = have < BWRAP_MIN          # the copy mode: no overlay before 0.11
    d = tempfile.mkdtemp(prefix="probe.", dir=PROBE_DIR)
    try:
        lower = os.path.join(d, "lower")
        for sub in ("lower", "up", "wk"):
            os.mkdir(os.path.join(d, sub), 0o700)
        for name, body in (("keep", "a\n"), ("gone", "b\n")):
            with open(os.path.join(lower, name), "w") as f:
                f.write(body)
        if copy:
            shutil.copytree(lower, os.path.join(d, "copy"), symlinks=True)
        marker = os.path.join(d, "marker")
        with open(marker, "w") as f:
            f.write("m\n")
        from shlex import quote
        script = "\n".join((
            'fail() { echo "$1" >&2; exit 3; }',
            "echo c >new || fail 'the copy is not writable'",
            "rm gone || fail 'a file in the copy would not go'",
            "if (: >/etc/.spark-probe) 2>/dev/null; then fail '/etc is writable inside'; fi",
            "if test -e %s; then fail 'spark state is visible inside'; fi" % quote(marker),
            "if [ \"$(grep -c : /proc/net/dev)\" != 1 ]; then fail 'the network is up inside'; fi",
            "if [ -n \"$(ls -A /etc/spark 2>/dev/null)\" ]; then fail '/etc/spark is visible inside'; fi",
        ))
        plat = "copy" if copy else "linux"
        run = {"id": "probe", "cwd": lower, "dir": d, "os": plat}
        prog = seccomp_filter()
        if prog:
            _write_private(os.path.join(d, SECCOMP_FILE), prog)
        rc, err = _probe_run(run, script, plat)
        if rc != 0:
            why = _first_line(err, "the probe step exited %d" % rc)
            if key.get("userns") == "1" and any(s in (err or "") for s in APPARMOR_SIGNS):
                why += " -- " + APPARMOR_REMEDY
            return False, why
        if copy:
            new, gone = _lstat(os.path.join(d, "copy", "new")), _lstat(os.path.join(d, "copy", "gone"))
            kept = _lstat(os.path.join(lower, "gone"))
            if not (new and stat.S_ISREG(new.st_mode) and gone is None and kept):
                return False, "the copy did not record the probe's changes"
            return True, "bwrap %s copy (no overlay before %d.%d)%s" % ((v,) + BWRAP_MIN + (_seccomp_word(prog),))
        new, gone = _lstat(os.path.join(d, "up", "new")), _lstat(os.path.join(d, "up", "gone"))
        if not (new and stat.S_ISREG(new.st_mode) and gone and stat.S_ISCHR(gone.st_mode) and gone.st_rdev == 0):
            return False, "the overlay did not record the probe's changes"
        return True, "bwrap %s overlay%s" % (v, _seccomp_word(prog))
    finally:
        _rmtree(d)


def _seccomp_word(prog):
    """What the probe's detail says of the filter: ', seccomp' when one
    rides, ', no seccomp table for this architecture' when none can."""
    return ", seccomp" if prog else ", no seccomp table for this architecture"


def _probe_mac(key):
    if not key.get("tool"):
        return False, "no %s" % SANDBOX_EXEC
    d = tempfile.mkdtemp(prefix="probe.", dir=PROBE_DIR)
    try:
        src, clone = os.path.join(d, "src"), os.path.join(d, "clone")
        for sub in ("src", "clone", "home", "tmp"):
            os.mkdir(os.path.join(d, sub), 0o700)
        with open(os.path.join(src, "keep"), "w") as f:
            f.write("a\n")
        p = subprocess.run(["/bin/cp", "-c", "-p", os.path.join(src, "keep"), os.path.join(clone, "keep")],
                           capture_output=True, text=True, timeout=10)
        if p.returncode != 0:
            return False, _first_line(p.stderr, "cp -c failed")
        marker, outside = os.path.join(d, "marker"), os.path.join(d, "outside")
        with open(marker, "w") as f:
            f.write("m\n")
        from shlex import quote
        # the network: a connect to TEST-NET-1 is refused at once, never a
        # timeout (an unsandboxed one would hang past PROBE_TIMEOUT)
        script = "\n".join((
            'fail() { echo "$1" >&2; exit 3; }',
            "echo c >new || fail 'the copy is not writable'",
            "if (: >%s) 2>/dev/null; then fail 'a write outside the copy went through'; fi" % quote(outside),
            "if cat %s >/dev/null 2>&1; then fail 'the home directory is readable inside'; fi" % quote(marker),
            "net=$(/bin/bash -c ': </dev/tcp/192.0.2.1/9' 2>&1) && fail 'the network is up inside'",
            'case $net in *"not permitted"*) ;; *) fail "the network is not denied inside" ;; esac',
        ))
        run = {"id": "probe", "cwd": src, "dir": d, "os": "macos"}
        rc, err = _probe_run(run, script, "macos")
        if rc != 0:
            return False, _first_line(err, "the probe step exited %d" % rc)
        if not os.path.isfile(os.path.join(clone, "new")) or os.path.lexists(outside):
            return False, "the sandbox did not hold the probe's writes"
        return True, "sandbox-exec"
    finally:
        _rmtree(d)


# ------------------------------------------------------------------ changes
def _manifest(run):
    try:
        man = _record(os.path.join(run["dir"], "manifest.json"))
        if not isinstance(man, dict) or len(man) > SANDBOX_MAX_ENTRIES:
            raise ValueError
        for path, row in man.items():
            if (any(p in ("", ".", "..") or "\0" in p for p in path.split("/"))
                    or not isinstance(row, list) or len(row) != 5 or row[0] not in ("dir", "file", "link", "other")
                    or not all(type(n) is int for n in row[1:]) or row[1] < 0 or not 0 <= row[3] <= 0o7777):
                raise ValueError
        for path in man:
            parent = os.path.dirname(path)
            if parent and (parent not in man or man[parent][0] != "dir"):
                raise ValueError
        return man
    except (OSError, ValueError, RecursionError):
        raise SandboxError("run %s's manifest does not read" % run["id"]) from None


def _src_root(run):
    return _copy_dir(run) or os.path.join(run["dir"], "up")


def _is_whiteout(path, st):
    if stat.S_ISCHR(st.st_mode) and st.st_rdev == 0:
        return True     # the overlay's own: a char device 0/0
    return stat.S_ISREG(st.st_mode) and st.st_size == 0 and _xattr(path, WHITEOUT_XATTR) is not None


def _upper_raw(up, low):
    """Linux: (rel, new lstat or None, lower lstat or None) from the upper
    dir. A whiteout is a delete; an opaque dir deletes every lower child
    it does not carry."""
    raw = []
    stack = [""]
    while stack:
        rel = stack.pop()
        udir = os.path.join(up, rel) if rel else up
        names = os.listdir(udir)
        for n in names:
            r = rel + "/" + n if rel else n
            p = os.path.join(up, r)
            st = os.lstat(p)
            old = _lower(low, r)
            if _is_whiteout(p, st):
                if old is not None:
                    raw.append((r, None, old))
                continue
            raw.append((r, st, old))
            if stat.S_ISDIR(st.st_mode):
                stack.append(r)
        if rel and _xattr(udir, OPAQUE_XATTR) == OPAQUE_VALUE:
            ldir = os.path.join(low, rel)
            lst = _lower(low, rel)
            if lst is not None and stat.S_ISDIR(lst.st_mode):
                for n in os.listdir(ldir):
                    if n not in names:
                        r = rel + "/" + n
                        raw.append((r, None, _lower(low, r)))
    return raw


def _clone_raw(run):
    """macOS's clone, or the copy mode's copy, against its manifest; the
    lower as it is now."""
    man = _manifest(run)
    clone, low = _copy_dir(run), run["cwd"]
    # An unreadable subtree must never turn into a list of deletions.
    try:
        if not _directory(clone):
            raise OSError
        now = _walk(clone, SANDBOX_MAX_ENTRIES * 2, SANDBOX_LIST_SECONDS * 3, strict=True)
    except OSError:
        raise SandboxError("the run's copy does not open -- nothing applied") from None
    raw = []
    for r, st in now.items():
        m = man.get(r)
        if m is not None and m == _meta(st):
            continue
        raw.append((r, st, _lower(low, r)))
    for r in man:
        if r in now:
            continue
        parent = os.path.dirname(r)
        if parent and parent in man and parent not in now:
            continue            # the parent's delete covers it
        old = _lower(low, r)
        if old is not None:
            raw.append((r, None, old))
    return raw


def _read(path, limit):
    """The file's bytes, or None when larger than limit or unreadable."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        data = f.read(limit + 1)
    return None if len(data) > limit else data


def _text(data):
    if data is None or b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _same(a, b):
    """Two regular files with the same bytes."""
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                x, y = fa.read(65536), fb.read(65536)
                if x != y:
                    return False
                if not x:
                    return True
    except OSError:
        return False


def _escapes(cwd, rel, target):
    """A link at rel whose target resolves outside cwd -- lexically, and
    through whatever the project's own links are."""
    base = os.path.dirname(os.path.join(cwd, rel))
    t = os.path.normpath(target if os.path.isabs(target) else os.path.join(base, target))
    if not _inside(t, cwd):
        return True
    return not _inside(os.path.realpath(t), os.path.realpath(cwd))


def _overlay_mark(run, src):
    """The reason an upper entry is refused for an overlay mark, or ''."""
    if run["os"] != "linux":
        return ""
    for name, why in OVERLAY_REFUSED:
        if _xattr(src, name) is not None:
            return why
    return ""


def _classify(run, r, st, old, texts=True):
    """The review entries for one raw change (none when nothing changed,
    two when the type changed: the old one goes, the new one comes).
    texts=False reads no old or new text: the statuses and shas alone
    (state, a step's before and after)."""
    if st is not None and old is not None and _kind(st) != _kind(old):
        return _classify(run, r, None, old, texts) + _classify(run, r, st, None, texts)
    src, low = os.path.join(_src_root(run), r), os.path.join(run["cwd"], r)
    e = {"path": r, "before": _stamp(old), "status": "", "kind": _kind(st if st is not None else old), "old": None, "new": None,
         "mode_old": stat.S_IMODE(old.st_mode) if old is not None else None,
         "mode_new": stat.S_IMODE(st.st_mode) if st is not None else None,
         "exec_added": False, "reason": "", "sha": None, "control": False, "git": ""}
    k = e["kind"]
    mark = _overlay_mark(run, src) if st is not None else ""
    if st is None:
        e["status"] = "deleted"
        if k == "file" and texts:
            e["old"] = _text(_read(low, DIFF_MAX))
        elif k == "link":
            e["old"] = os.readlink(low)
    elif mark:
        e["status"], e["reason"] = "refused", mark
    elif k == "dir":
        if old is None:
            e["status"] = "added"
        elif e["mode_old"] != e["mode_new"]:
            e["status"] = "mode"
        else:
            return []
    elif k == "link":
        target = os.readlink(src)
        e["new"] = e["sha"] = target
        if old is not None:
            e["old"] = os.readlink(low)
            if e["old"] == target:
                return []
        e["status"] = "link"
        if _escapes(run["cwd"], r, target):
            e["status"], e["reason"] = "refused", LINK_OUT
    elif k == "file":
        e["exec_added"] = bool(st.st_mode & 0o111) and not (old is not None and old.st_mode & 0o111)
        if st.st_mode & (stat.S_ISUID | stat.S_ISGID):
            e["reason"] = SETID
        e["sha"] = _sha(src)
        if old is not None and st.st_size == old.st_size and _same(src, low):
            if (e["mode_old"] & 0o777) == (e["mode_new"] & 0o777):
                return []
            e["status"] = "mode"
        elif not texts:
            e["status"] = "added" if old is None else "changed"
        else:
            new = _read(src, DIFF_MAX)
            e["status"] = "added" if old is None else "changed"
            e["new"] = _text(new)
            if new is not None and e["new"] is None:
                e["status"] = "binary"
                e["reason"] = e["reason"] or ("%s, %d bytes" % ("added" if old is None else "changed", st.st_size))
            elif new is None:
                e["reason"] = e["reason"] or "%d bytes: %s" % (st.st_size, TOO_LARGE)
            elif old is not None:
                e["old"] = _text(_read(low, DIFF_MAX))
    else:
        e["status"], e["reason"] = "refused", SPECIAL
    return [e]


def _git_name(name):
    """The name is `.git` to git on some filesystem (GITDIR's first half)."""
    return GIT_NAME_IGNORED.sub("", name).casefold() == ".git"


def _bare_shape(*dirs):
    """GITDIR's second half: a HEAD file and an objects/ directory, across
    the given views of one directory (the project's, the copy's)."""
    head = objects = False
    for d in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            f = n.casefold()
            if f == "head":
                head = True
            elif f == "objects":
                st = _lstat(os.path.join(d, n))
                objects = objects or bool(st and stat.S_ISDIR(st.st_mode))
    return head and objects


def _cwd_git(cwd):
    """Where the project itself sits inside a git directory: its path from
    the outermost one ('' when it is one), or None."""
    parts = [p for p in cwd.split("/") if p]
    for i in range(len(parts) + 1):
        d = "/" + "/".join(parts[:i])
        if (i and _git_name(parts[i - 1])) or _bare_shape(d):
            return "/".join(parts[i:])
    return None


def _git_keep(inner):
    """GIT_KEEP: inner (a path inside a git directory) applies."""
    if not inner:
        return True         # the git directory itself
    if GIT_KEEP_NOT.fullmatch(inner):
        return False
    return any(p.fullmatch(inner) for p, _why in GIT_KEEP)


def _git_why(inner):
    for p, why in GIT_WHY:
        if p.match(inner):
            return why
    return GIT_WHY[-1][1]


def _mark_git(run, entries):
    """GITDIR, GIT_KEEP and GITFILE over the entries: each git item stays
    its own entry, `git` naming its git directory ('.' when the project is
    inside one), and everything GIT_KEEP does not name is held."""
    low, src = run["cwd"], _src_root(run)
    base = _cwd_git(low)
    seen = {}

    def gitdir(d):
        if d not in seen:
            seen[d] = _git_name(d.rsplit("/", 1)[-1]) or _bare_shape(os.path.join(low, d), os.path.join(src, d))
        return seen[d]

    for e in entries:
        parts = e["path"].split("/")
        git, inner = None, ""
        if base is not None:
            git, inner = ".", "/".join(p for p in (base, e["path"]) if p)
        else:
            for i in range(1, len(parts)):
                d = "/".join(parts[:i])
                if gitdir(d):
                    git, inner = d, "/".join(parts[i:])
                    break
            if git is None and e["kind"] == "dir" and gitdir(e["path"]):
                git = e["path"]         # the git directory itself: shown with its items
        held = ""
        if _git_name(parts[-1]) and e["kind"] != "dir":
            held = GITFILE
        elif git is not None and not _git_keep(inner):
            held = _git_why(inner)
        if git is not None:
            e["git"] = git
        if held and e["status"] != "refused":
            e["status"], e["reason"] = "held", held


def _budget(entries):
    """REVIEW_MAX: the texts one review carries; past it, every later
    entry is a heading, its reason TOO_LARGE."""
    total, over = 0, False
    for e in entries:
        if e["kind"] != "file" or (e["old"] is None and e["new"] is None):
            continue
        total += len(e["old"] or "") + len(e["new"] or "")
        over = over or total > REVIEW_MAX
        if over:
            e["old"] = e["new"] = None
            e["reason"] = e["reason"] + "; " + TOO_LARGE if e["reason"] else TOO_LARGE


def _check_project(run, st):
    if (st is None or not stat.S_ISDIR(st.st_mode) or os.path.realpath(run["cwd"]) != run["cwd"]
            or (run.get("project") and run["project"] != [st.st_dev, st.st_ino])):
        raise SandboxError("the project directory changed -- nothing applied")


def changes(run):
    """The review: entries sorted by path, each {path, status, kind, old,
    new, mode_old, mode_new, exec_added, reason, sha, control, git};
    old/new are the texts (a link's targets), None where there is none to
    show; sha is the sha256 hex of a file's new bytes (a link's target,
    None for a delete or a directory); control says the name or the text
    holds a VISIBLE character; git names the git directory an item is in.
    Every git item is its own entry."""
    _check_project(run, _lstat(run["cwd"]))
    if not _directory(_src_root(run)):
        raise SandboxError("the run's copy does not open -- nothing applied")
    try:
        raw = _clone_raw(run) if _copy_dir(run) else _upper_raw(os.path.join(run["dir"], "up"), run["cwd"])
        raw.sort(key=lambda t: t[0].split("/"))
        entries = []
        for r, st, old in raw:
            entries.extend(_classify(run, r, st, old))
    except OSError as err:
        raise SandboxError("cannot read all changes (%s) -- nothing applied" % err.strerror) from err
    # a deleted directory speaks for everything under it (an opaque one's
    # children, a type change's)
    gone = [e["path"] for e in entries if e["status"] == "deleted" and e["kind"] == "dir"]
    entries = [e for e in entries if not (e["status"] == "deleted" and
                                          any(e["path"].startswith(g + "/") for g in gone))]
    _mark_git(run, entries)
    if run.get("keep"):
        gone = set(lost(run, {e["path"]: (e["status"], e["sha"]) for e in entries}))
        for e in entries:
            if e["path"] in gone and e["status"] not in ("held", "refused"):
                e["status"], e["reason"] = "refused", KEPT
    for e in entries:
        e["control"] = _control(e)
    _budget(entries)
    return entries


def lost(run, now, before=None):
    """The paths the copy lost against the project, read from `now` (the
    shape state() answers, {path: (status, sha)}): deleted, or a file
    emptied, with its bytes nowhere the copy added or changed. With
    `before`, a state from earlier, only what moved since it."""
    moved = {sha for st, sha in now.values() if st != "deleted" and sha}
    out = []
    for p in sorted(now):
        st, sha = now[p]
        if before is not None and before.get(p) == (st, sha):
            continue
        if st == "deleted" and not _moved(run, p, moved):
            out.append(p)
        elif st in ("changed", "binary") and sha == EMPTY_SHA:
            out.append(p)
    return out


def _moved(run, r, moved):
    """Are the bytes of the project's `r` -- a file, a link, or every file
    under a directory -- somewhere in `moved`, the shas the copy added or
    changed? An empty file loses nothing."""
    low = os.path.join(run["cwd"], r)
    try:
        st = os.lstat(low)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return os.readlink(low) in moved
    if stat.S_ISREG(st.st_mode):
        return st.st_size == 0 or _sha(low) in moved
    if not stat.S_ISDIR(st.st_mode):
        return False
    n = 0
    for root, _dirs, files in os.walk(low):
        for f in files:
            n += 1
            if n > LOST_WALK:
                return False
            if not _moved(run, os.path.relpath(os.path.join(root, f), run["cwd"]), moved):
                return False
    return True


def state(run):
    """What the copy holds changed against the project, for a step's
    before and after: {path: (status, sha)}, the review's own reading
    (_classify: a file written again with the same bytes is no change),
    with no text read. None past STATE_MAX raw changes, or when the copy
    does not read: then a step's changes go untold."""
    try:
        raw = _clone_raw(run) if _copy_dir(run) else _upper_raw(os.path.join(run["dir"], "up"), run["cwd"])
        if len(raw) > STATE_MAX:
            return None
        out = {}
        for r, st, old in raw:
            for e in _classify(run, r, st, old, texts=False):
                out[e["path"]] = (e["status"], e["sha"])
        return out
    except (OSError, ValueError, SandboxError):
        return None


def _flatten(entries):
    out = []
    for e in entries:
        out.extend(e["items"] if "items" in e else [e])
    return out


def count(entries):
    """How many changes the review names (git's items counted each)."""
    return len(_flatten(entries))


def group(run, entries, path):
    """One reviewed write and its structural dependencies. An added
    parent, or one whose mode changes, needs all its children. Deletions
    can be part of moves, and links and Git metadata can refer across
    subtrees. Leave those for a whole review."""
    paths = {e["path"] for e in entries}
    if path not in paths:
        raise SandboxError("no pending change at that path")
    root = path
    while "/" in path:
        path = os.path.dirname(path)
        if path in paths:
            root = path
    selected = [e for e in entries if e["path"] == root or e["path"].startswith(root + "/")]
    if (any(e["git"] or e["kind"] == "link" or e["status"] in ("deleted", "held", "refused") for e in selected)
            or (run.get("keep") and any(e["status"] == "deleted" for e in entries))):
        raise SandboxError("review these changes together")
    return selected


def fingerprint(entries):
    """What a review showed, as one sha256 hex: every entry's path, status,
    kind, modes and sha -- apply(run, reviewed) applies only a copy that
    still has it."""
    rows = sorted([e["path"], e["status"], e["kind"], e.get("mode_old"), e.get("mode_new"), e.get("sha"), e.get("before")]
                  for e in _flatten(entries))
    return hashlib.sha256(json.dumps(rows, ensure_ascii=True).encode()).hexdigest()


def _lines(t):
    """A text's lines, split at the newline alone (str.splitlines would
    break at a form feed or a U+2028 as well, and hide it)."""
    if not t:
        return []
    out = t.split("\n")
    return out[:-1] if out[-1] == "" else out


def diff_text(entries):
    """The review as text: one heading line an entry, a unified diff under
    a text that changed, `(+x)` where a file became executable, `(control
    characters)` where a name or a text held one; every git directory a
    count line, then each of its items on a line of its own, the held with
    their reason. Every line passes visible()."""
    import difflib
    gits = {}
    for e in entries:
        if e.get("git"):
            n, held = gits.get(e["git"], (0, 0))
            gits[e["git"]] = (n + 1, held + (e["status"] == "held"))
    out, shown = [], set()
    for e in entries:
        p, st, g = e["path"], e["status"], e.get("git")
        if g and g not in shown:
            shown.add(g)
            n, held = gits[g]
            out.append("git        %s/ -- %d item%s, %d held back"
                       % (g, n, "" if n == 1 else "s", held))
        x = " (+x)" if e.get("exec_added") else ""
        c = " (control characters)" if e.get("control") or _control(e) else ""
        why = (" -- " + e["reason"]) if e.get("reason") else ""
        if st == "held":
            out.append("held back  %s%s%s" % (p, c, why))
        elif st == "refused":
            out.append("refused    %s%s%s" % (p, c, why))
        elif st == "mode":
            out.append("mode       %s  %o -> %o%s%s%s" % (p, (e["mode_old"] or 0) & 0o7777,
                                                          (e["mode_new"] or 0) & 0o7777, x, c, why))
        elif st == "link":
            out.append("link       %s -> %s%s" % (p, e["new"], c))
        elif e["kind"] == "dir":
            out.append("%-10s %s/%s" % (st, p, c))
        elif e["kind"] == "link":
            out.append("%-10s %s -> %s%s" % (st, p, e["old"], c))
        elif g or st == "binary" or (e["old"] is None and e["new"] is None):
            out.append("%-10s %s%s%s%s" % (st, p, x, c, why))
        else:
            out.append("%-10s %s%s%s%s" % (st, p, x, c, why))
            out.extend(difflib.unified_diff(_lines(e["old"]), _lines(e["new"]),
                                            "/dev/null" if e["old"] is None else "a/" + p,
                                            "/dev/null" if e["new"] is None else "b/" + p, lineterm=""))
    return "".join(visible(line) + "\n" for line in out)


# ------------------------------------------------------------------ apply
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW


def _walk_to(root_fd, rel, create):
    """(parent dir fd, last name) of rel under root_fd: every component
    opened fd-relative with O_NOFOLLOW, so a symlink on the way refuses
    (ELOOP) instead of carrying the write elsewhere."""
    parts = rel.split("/")
    if any(p in ("", ".", "..") or "\0" in p for p in parts):
        raise OSError(errno.EINVAL, "not a relative path", rel)
    fd = os.dup(root_fd)
    try:
        for p in parts[:-1]:
            try:
                nfd = os.open(p, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(p, 0o700, dir_fd=fd)
                nfd = os.open(p, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def _stamp(st):
    """File identity and metadata. Only directory contents can account
    for the last three fields changing during a recursive delete."""
    return [st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns] if st is not None else None


def _at(fd, name):
    try:
        return _stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))
    except FileNotFoundError:
        return None


def _unchanged(actual, expected):
    if actual != expected:
        raise OSError(errno.EBUSY, "changed during apply")


def _journal(run, rel):
    return os.path.join(run["dir"], "delete-" + hashlib.sha256(os.fsencode(rel)).hexdigest())


def _resume(run, rel, current):
    """Replay only under the run lock. One intent precedes each removal,
    then its parent's resulting stamp. No paths from the log are opened.
    A killed process can leave just the last unlink unacknowledged."""
    try:
        fd = os.open(_journal(run, rel), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as log:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
                return False
            header, tree = json.loads(log.readline())
            if header != [run["id"], run["start"], rel] or not isinstance(tree, dict):
                return False
            for line in log:
                child = json.loads(line)
                parent = os.path.dirname(child)
                receipt = log.readline()
                if not receipt:
                    if child not in current:
                        # Death between unlink and receipt. Exactly the
                        # named child is absent, its parent is the same
                        # directory and every survivor must match below.
                        del tree[child]
                        if current[parent][:5] != tree[parent][:5] or current[parent][-1] != current[parent][-2]:
                            return False
                        tree[parent] = current[parent]
                    break
                after = json.loads(receipt)
                if after is None:       # syscall failed, no removal
                    break
                del tree[child]
                if after[:5] != tree[parent][:5]:
                    return False
                tree[parent] = after
            return tree == current
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _rm(pfd, name, tree=None, log=None, rel=""):
    """Remove only the inventory checked before staging. A newly added
    child never joins the work, even if it appears after listdir."""
    before = _at(pfd, name)
    if tree is not None:
        _unchanged(before, tree.get(rel))
    if before is None:
        raise OSError(errno.ENOENT, "missing during apply")
    directory = stat.S_ISDIR(before[2])
    if directory:
        if tree is None:
            raise OSError(errno.EBUSY, "directory was not reviewed")
        fd = os.open(name, _DIR_FLAGS, dir_fd=pfd)
        try:
            _unchanged(_stamp(os.fstat(fd)), before)
            for child in sorted(os.listdir(fd)):
                _rm(fd, child, tree, log, os.path.join(rel, child))
            before = _stamp(os.fstat(fd))
        finally:
            os.close(fd)
    if tree is not None:
        _unchanged(before, tree.get(rel))
    if rel:
        parent = os.path.dirname(rel)
        _unchanged(_stamp(os.fstat(pfd)), tree[parent])
        log.write(json.dumps(rel) + "\n")
    try:
        _unchanged(_at(pfd, name), before)
        (os.rmdir if directory else os.unlink)(name, dir_fd=pfd)
    except OSError:
        if rel:
            log.write("null\n")
        raise
    if rel:
        after = _stamp(os.fstat(pfd))
        _unchanged(after[:5], tree[parent][:5])
        tree[parent] = after
        log.write(json.dumps(after) + "\n")


def _unstage(fd, name, stamp):
    """A name alone never authorizes cleanup, even in this process."""
    try:
        if stamp and _at(fd, name) == stamp:
            os.unlink(name, dir_fd=fd)
    except OSError:
        pass


def _clean_staged(run):
    """After interruption, reclaim only temps from this run and project.
    Called with the run lock, before a new attempt or explicit discard."""
    path = os.path.join(run["dir"], "staged.json")
    if not os.path.lexists(path):
        return
    try:
        rid, start, project, temps = _record(path)
        if rid != run["id"] or start != run["start"] or not isinstance(temps, dict):
            return
        fd = os.open(run["cwd"], _DIR_FLAGS)
        try:
            if _stamp(os.fstat(fd))[:2] == project:
                for name, stamp in temps.items():
                    if re.fullmatch(r"\.spark-apply-[0-9a-f]{12}\.tmp", name):
                        _unstage(fd, name, stamp)
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError, RecursionError):
        pass                    # no proof, no cleanup


def _stage(root_fd, src_fd, rel, mode, sha=None):
    """rel's bytes from the source tree into a private temp in the
    project's top directory, hashed as they are copied: the temp's name and stamp.
    A hash that is not `sha` (what the review saw): the temp goes, and
    SandboxError(CHANGED) -- the copy changed after the review."""
    spfd, sname = _walk_to(src_fd, rel, False)
    try:
        sfd = os.open(sname, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=spfd)
    finally:
        os.close(spfd)
    tmp = ".spark-apply-%s.tmp" % secrets.token_hex(6)
    try:
        # the copy keeps the project's own modes, so not open_private: a new
        # file under the run's root fd, never through a link
        wfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root_fd)
    except BaseException:
        os.close(sfd)
        raise
    kept = False
    try:
        h = hashlib.sha256()
        try:
            while True:
                chunk = os.read(sfd, 1 << 20)
                if not chunk:
                    break
                h.update(chunk)
                view = memoryview(chunk)
                while view:
                    view = view[os.write(wfd, view):]
            os.fchmod(wfd, mode & 0o777)
        finally:
            stamp = _stamp(os.fstat(wfd))
            os.close(wfd)
            os.close(sfd)
        if sha is not None and h.hexdigest() != sha:
            raise SandboxError(CHANGED, [rel])
        kept = True
        return tmp, stamp
    finally:
        if not kept:
            _unstage(root_fd, tmp, stamp)


def _place(root_fd, staged, rel):
    """A staged temp renamed onto rel (never written through it)."""
    pfd, name = _walk_to(root_fd, rel, True)
    try:
        tmp, stamp, target = staged
        _unchanged(_at(root_fd, tmp), stamp)
        _unchanged(_at(pfd, name), target)
        os.rename(tmp, name, src_dir_fd=root_fd, dst_dir_fd=pfd)
    finally:
        os.close(pfd)


def _write_file(root_fd, src_fd, rel, mode, sha=None):
    """rel's bytes from the source tree into the project: staged and
    hashed, then renamed over the old name (never through it)."""
    tmp, stamp = _stage(root_fd, src_fd, rel, mode, sha)
    try:
        _place(root_fd, (tmp, stamp, None), rel)
    except BaseException:
        _unstage(root_fd, tmp, stamp)
        raise


def _write_link(root_fd, rel, target, before=None):
    pfd, name = _walk_to(root_fd, rel, True)
    try:
        tmp = ".spark-apply-%s.tmp" % secrets.token_hex(6)
        os.symlink(target, tmp, dir_fd=pfd)
        stamp = _at(pfd, tmp)
        try:
            _unchanged(_at(pfd, name), before)
            os.rename(tmp, name, src_dir_fd=pfd, dst_dir_fd=pfd)
        except OSError:
            _unstage(pfd, tmp, stamp)
            raise
    finally:
        os.close(pfd)


def _make_dir(root_fd, rel):
    pfd, name = _walk_to(root_fd, rel, True)
    try:
        os.mkdir(name, 0o700, dir_fd=pfd)
        return _at(pfd, name)
    finally:
        os.close(pfd)


def _chmod(root_fd, rel, mode, before):
    pfd, name = _walk_to(root_fd, rel, False)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=pfd)
        try:
            st = os.fstat(fd)
            actual = _stamp(st)
            if stat.S_ISDIR(st.st_mode):
                # Placing a child moves the parent's times, never its identity.
                _unchanged(actual[:5], before[:5])
            else:
                _unchanged(actual, before)
            os.fchmod(fd, mode & 0o777)
        finally:
            os.close(fd)
    finally:
        os.close(pfd)


def _delete(root_fd, rel, run=None, tree=None):
    pfd, name = _walk_to(root_fd, rel, False)
    try:
        if tree is None:
            _rm(pfd, name)
            return
        path = _journal(run, rel)
        header = json.dumps([[run["id"], run["start"], rel], tree]) + "\n"
        vault.write_private(path, header.encode(), durable=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW), "a",
                       encoding="utf-8", buffering=1) as log:
            _rm(pfd, name, tree, log)
    finally:
        os.close(pfd)


def _newer(st, start):
    """Changed after the run began: its mtime -- or its ctime, which a
    step or a person cannot set back the way `touch -d` sets back mtime."""
    return st.st_mtime_ns > start or st.st_ctime_ns > start


def _conflicts(run, flat, trees):
    """The project paths the run touches that changed after it began."""
    out = []
    for e in flat:
        if e["status"] in ("held", "refused"):
            continue
        # A type change has two entries. The deletion already checked
        # the entire old tree, and placement requires an absent target.
        if e["before"] is None and e["path"] in trees:
            continue
        low = os.path.join(run["cwd"], e["path"])
        try:
            st = _lower(run["cwd"], e["path"])
        except OSError as err:
            raise SandboxError("cannot inspect %s -- nothing applied" % visible(e["path"])) from err
        if st is None:
            continue
        if e["kind"] == "dir" and e["status"] != "deleted":
            continue     # a directory's times move whenever anything in it does
        if stat.S_ISDIR(st.st_mode) and e["status"] == "deleted":
            try:
                tree = _walk(low, SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS, strict=True)
            except OSError as err:
                raise SandboxError("cannot inspect %s -- nothing applied" % visible(e["path"])) from err
            tree[""] = st
            stamps = {p: _stamp(item) for p, item in tree.items()}
            if (any(_newer(item, run["start"]) for item in tree.values())
                    and not _resume(run, e["path"], stamps)):
                out.append(e["path"])
            trees[e["path"]] = stamps
            continue
        if _newer(st, run["start"]):
            out.append(e["path"])
    return out


def apply(run, reviewed=None, *, only=None):
    """Apply the run's changes to its project: (applied, problems); the
    run's dir goes only on success. An I/O error raises ApplyError with
    the completed count, stops further operations and keeps the run.
    A retry recomputes differences: matching completed work is skipped,
    the original start/conflict boundary stays, and a fresh review is
    needed after a partial apply. Only a matching deletion journal can
    explain a directory's changed times. A path selection always requires
    a fresh review and leaves the other changes waiting.
    `reviewed` is the entries the person was shown: a copy
    whose changes() no longer has their fingerprint is refused whole
    (CHANGED), and every file's bytes are hashed against it as they are
    copied, before anything is written; None (a non-interactive accept)
    applies what the copy holds now. Refuses whole (SandboxError, nothing
    applied, the run waits) while another process holds the run, on a git
    lock in the change set, on a conflict. Held and refused entries are
    skipped and reported."""
    acquired = _take(run)
    try:
        _clean_staged(run)
        applied, problems, left = _apply(run, reviewed, only)
        if left:
            mark(run, "waiting")
            if acquired:
                release(run)
            return applied, problems
    except BaseException:
        try:
            mark(run, "waiting")
        except OSError:
            pass             # disk full too: the free lock still makes a running record wait
        finally:
            if acquired:
                release(run)
        raise
    run["state"] = "applied"
    _remove(run)
    return applied, problems


def _apply(run, reviewed, only):
    if run["state"] not in ("running", "waiting"):
        raise SandboxError("run %s is %s already" % (run["id"], run["state"]))
    entries = changes(run)
    if reviewed is not None and fingerprint(reviewed) != fingerprint(entries):
        raise SandboxError(CHANGED)
    flat = _flatten(entries)
    locks = [e["path"] for e in flat if LOCK.search(e["path"])]
    if locks:
        raise SandboxError("git was mid-command in the copy (%s) -- nothing applied; spark do --discard %s"
                           % (visible(locks[0]), run["id"]), locks)
    trees = {}
    conflicts = _conflicts(run, flat, trees)
    if conflicts:
        n = len(conflicts)
        named = ", ".join(visible(c) for c in conflicts[:3]) + (", ..." if n > 3 else "")
        raise SandboxError("%d file%s changed here since the run began (%s) -- nothing applied"
                           % (n, "" if n == 1 else "s", named), conflicts)
    total = sum(e["status"] not in ("held", "refused") for e in flat)
    left = 0
    if only is not None:
        if reviewed is None:
            raise SandboxError("review a selection before applying it")
        selected = group(run, flat, only)
        left = len(flat) - len(selected)
        flat = selected
    problems = ["%s %s -- %s" % ("held back" if e["status"] == "held" else "refused", visible(e["path"]),
                                 e["reason"]) for e in flat if e["status"] in ("held", "refused")]
    todo = [e for e in flat if e["status"] not in ("held", "refused")]
    depth = lambda e: e["path"].count("/")      # noqa: E731
    applied = 0
    try:
        root_fd = os.open(run["cwd"], _DIR_FLAGS)
    except OSError as err:
        raise SandboxError("%s does not open (%s) -- nothing applied" % (run["cwd"], err.strerror or err))
    src_fd = None
    staged = {}
    created = {}

    def attempt(action, fn, e, *args):
        try:
            if fn is not _chmod:
                _unchanged(_stamp(_lower(run["cwd"], e["path"])), e["before"])
            result = fn(*args)
            if fn is _make_dir:
                created[e["path"]] = result
        except OSError as err:
            raise ApplyError(action, e["path"], err, applied, problems, total - applied) from err
        return 1

    try:
        _check_project(run, os.fstat(root_fd))
        try:
            src_fd = os.open(_src_root(run), _DIR_FLAGS)
        except OSError as err:
            # spark's own words: Python's would name the runs dir under the home
            raise SandboxError("the run's copy does not open (%s) -- nothing applied"
                               % (err.strerror or err)) from err
        # every file's bytes first, hashed against the review: a copy that
        # changed since refuses here, before the project is touched
        files = [e for e in todo if e["status"] in ("added", "changed", "binary") and e["kind"] == "file"]
        for e in files:
            try:
                staged[e["path"]] = _stage(root_fd, src_fd, e["path"], e["mode_new"], e["sha"])
            except OSError as err:
                raise ApplyError("stage", e["path"], err, applied, problems, total - applied) from err
        # Persist identities before any destructive operation. Recheck
        # the project after potentially slow staging and at each write.
        try:
            if staged:
                record = [run["id"], run["start"], _stamp(os.fstat(root_fd))[:2], dict(staged.values())]
                vault.write_private(os.path.join(run["dir"], "staged.json"), json.dumps(record).encode(), durable=True)
            for tmp, stamp in staged.values():
                _unchanged(_at(root_fd, tmp), stamp)
            _check_project(run, _lstat(run["cwd"]))
            deleting = {e["path"] for e in todo if e["status"] == "deleted"}
            for e in todo:
                if e["before"] is not None or e["path"] not in deleting:
                    _unchanged(_stamp(_lower(run["cwd"], e["path"])), e["before"])
            for path, tree in trees.items():
                now = _walk(os.path.join(run["cwd"], path), SANDBOX_MAX_ENTRIES, SANDBOX_LIST_SECONDS, strict=True)
                _unchanged({"": tree[""], **{k: _stamp(v) for k, v in now.items()}}, tree)
        except OSError as err:
            raise SandboxError("could not verify staged changes (%s) -- nothing applied" % err.strerror) from err
        # deletes, deepest first
        for e in sorted((e for e in todo if e["status"] == "deleted"), key=depth, reverse=True):
            extra = (run, trees[e["path"]]) if e["path"] in trees else ()
            applied += attempt("delete", _delete, e, root_fd, e["path"], *extra)
        # then creates, top-down
        for e in sorted((e for e in todo if e["status"] in ("added", "changed", "binary", "link")),
                        key=lambda e: (depth(e), e["path"])):
            if e["kind"] == "dir":
                attempt("create", _make_dir, e, root_fd, e["path"])
            elif e["kind"] == "link":
                applied += attempt("link", _write_link, e, root_fd, e["path"], e["new"], e["before"])
            elif e["path"] in staged:
                applied += attempt("place", _place, e, root_fd, (*staged[e["path"]], e["before"]), e["path"])
                del staged[e["path"]]
        # then modes, deepest first (a directory's last, so its own mode
        # never locks the walk to its children)
        for e in sorted((e for e in todo if e["status"] == "mode" or (e["status"] == "added" and e["kind"] == "dir")),
                        key=depth, reverse=True):
            # A new directory is complete only once its final mode lands.
            before = created.get(e["path"], e["before"])
            applied += attempt("set mode on", _chmod, e, root_fd, e["path"], e["mode_new"], before)
    finally:
        for tmp, stamp in staged.values():
            _unstage(root_fd, tmp, stamp)
        os.close(root_fd)
        if src_fd is not None:
            os.close(src_fd)
    return applied, problems, left


def discard(run):
    """Drop the run: its whole dir goes. Refuses while another process
    holds it."""
    _take(run)
    _clean_staged(run)
    run["state"] = "discarded"
    _remove(run)
