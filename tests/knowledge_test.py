#!/usr/bin/env python3
"""The knowledge intake (lib/spark/intake.py) on a fixture machine, in a
throwaway HOME.

The fixture is a PATH, a MANPATH and an app dir of its own, pointed at
through the seams (SPARK_KNOWLEDGE_PATH, SPARK_KNOWLEDGE_MANPATH,
SPARK_KNOWLEDGE_APPS, SPARK_KNOWLEDGE_DIR, SPARK_KNOWLEDGE_SOURCES), so
nothing of this machine's /usr is read. Proven: a man(7) page tied to its
program and an mdoc page found on the MANPATH, a gzipped page, a `.so`
followed inside its man root and one leaving it refused, an `H-S` page
becoming the entry "H S", a .desktop app (its program's name only, never
its arguments) and a .desktop that folds into a program, a macOS .app's
Info.plist, a manual line holding a secret shape held, a program with no
manual on a machine with no sandbox skipped and counted, a world-writable
dir skipped and counted, a --help run contained and stamped so it never
runs again, the store's modes (dir 0700, files 0600) and shapes (index,
entries named by sha256), a second refresh incremental and fast, a held
lock returning at once, the fingerprint moving when a PATH dir gains a
file, the package databases' parsers, spark's own verbs from the tree,
the bootstrap row's words, a program's commands read from its manual
(sv's COMMANDS section, apt-get's synopsis braces, ip's OBJECT :=, none
for a program whose synopsis takes a file first) and the judge's command
finding on them, every include a page holds (a .so mid-page, .nx, .cf,
.trf, .mso, one hidden by .cc or .rn) kept inside its man root or the
page dropped, xbps-query and xcode-select found on the absolute PATH and
run in the clean environment, each SPARK_KNOWLEDGE_* seam said once on
stderr, the services source (runit, systemd, launchd under the
SPARK_KNOWLEDGE_SERVICES root) and its evidence, and -- where probe()
says this machine has a sandbox -- the real containment of a --help run.
Since v1.81: one question (status()'s stale is `not fresh()` in every
state), the programs waiting their turn (waiting(): 16 a 5-second slice,
ok and never stale), a build with no deadline not capped at 16, a moved
spark tree keeping every program entry while a changed reader reads
again, a spark verb the deadline cut read by the next refresh, and the
app dirs remembered so two XDG_DATA_DIRS give one fingerprint.
Since v1.87: a manual's commands read whole, on two pages shaped by hand
(systemctl's `start PATTERN...`, zypper's `search (se)`): no word of
prose and no bullet in a list, a list that cannot be trusted whole
closing nothing (a hyphen-cut word, a word of prose), `seen` beside the
list, the stored shape's own version (an older one reads as no list),
and the judge refusing no right command on entries built from them.
"""
import fcntl
import gzip
import hashlib
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

# a throwaway HOME before spark is imported: its paths are read at import
T = os.path.realpath(tempfile.mkdtemp(prefix="spark-knowledge-test-"))
HOME = os.path.join(T, "home")
os.makedirs(HOME)
for _k in list(os.environ):
    if _k.startswith(("SPARK_", "XDG_", "SITE_", "MANPATH")):
        del os.environ[_k]
os.environ.update({"HOME": HOME, "XDG_CONFIG_HOME": HOME + "/.config", "XDG_STATE_HOME": HOME + "/.local/state",
                   "XDG_DATA_HOME": HOME + "/.local/share", "SPARK_NO_REFRESH": "1"})
LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")
sys.path.insert(0, LIB)
from spark import IS_MAC, intake, sandbox  # noqa: E402

FAILED = 0
SKIPPED = []
GH = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"   # a GitHub token's shape  spark:allow-secret


def check(name, cond, detail=""):
    global FAILED
    if cond:
        print("ok   %s" % name)
    else:
        FAILED += 1
        print("FAIL %s%s" % (name, ("\n  " + str(detail)[:600]) if detail else ""))


def write(path, body, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = body if isinstance(body, bytes) else body.encode()
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, mode)


def prog(path, body="#!/bin/sh\necho hi\n"):
    write(path, body, 0o755)


def mode_of(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


# ------------------------------------------------------------ the fixture
FX = os.path.join(T, "fx")                 # a prefix: bin/ and share/man/
BIN = os.path.join(FX, "bin")
MAN = os.path.join(T, "man")               # the MANPATH
APPS = os.path.join(T, "apps")
WW = os.path.join(T, "ww")                 # a world-writable dir on the PATH
STORE = os.path.join(T, "store")

MAN7 = """.TH ALPHA 1
.SH NAME
alpha \\- print the \\fBalpha\\fR report
.SH SYNOPSIS
.B alpha
[\\-v] [\\-\\-format=\\fIFMT\\fR] [\\fIfile\\fR]
.SH OPTIONS
.TP
.B \\-v
Say more. It keeps going.
.TP
.B \\-\\-format=FMT
Write the report as FMT.
.SH EXAMPLES
.TP
.B \\-\\-example\\-only
Never an option line.
.SH SEE ALSO
beta(1)
"""
MDOC = """.Dd January 1, 2026
.Dt BETA 1
.Os
.Sh NAME
.Nm beta
.Nd count the beta widgets
.Sh SYNOPSIS
.Nm
.Op Fl ab
.Op Fl -long-one
.Sh DESCRIPTION
.Bl -tag -width Ds
.It Fl a
Count all of them.
.It Fl b
Count the blue ones. Then stop.
.It Fl -long-one
The long one.
.El
"""
GZ = """.TH GAMMA 8
.SH NAME
gamma \\- restart the gamma daemon
.SH SYNOPSIS
.B gamma
[\\-\\-now]
.SH OPTIONS
.TP
.B \\-\\-now
Restart at once.
"""
SUB = """.TH TOOL-SUB 1
.SH NAME
tool-sub \\- the sub command of tool
.SH SYNOPSIS
.B tool sub
[\\-\\-deep]
.SH OPTIONS
.TP
.B \\-\\-deep
Go deep.
"""
SV = """.TH SV 8
.SH NAME
sv \\- control and manage services monitored by runsv
.SH SYNOPSIS
.B sv
[\\-v] [\\-w
.I sec\\fR]
.I command
.I services
.P
.BI /etc/init.d/ service
[\\-w
.I sec\\fR]
.I command
.SH DESCRIPTION
The
.B sv
program can be used to control and manage services.
.SH COMMANDS
.TP
.B status
Report the current status of the service.
.TP
.B up
If the service is not running, start it.
.TP
.B down
If the service is running, send it the TERM signal.
.TP
.B 1
Send the service the USR1 signal.
.TP
.B exit
Do not restart the service.
.P
sv actually looks only at the first character of these
.I command
arguments.
.SS Commands compatible to LSB init script actions
.TP
.B start
Same as up, but wait up to 7 seconds.
.TP
.B force\\-stop
Same as down, but wait, then kill.
.SH OPTIONS
.TP
.B \\-v
Wait up to 7 seconds for the command to take effect.
.TP
.BI \\-w " sec"
Override the default timeout.
"""
APT_GET = """.TH APT-GET 8
.SH NAME
apt-get \\- APT package handling utility
.SH SYNOPSIS
.B apt-get
[\\-sqdyfmubV] [\\-o=\\fIconfig_string\\fR] [\\-t=\\fItarget_release\\fR]
{update | upgrade | install \\fIpkg\\fR... | remove \\fIpkg\\fR... |
purge \\fIpkg\\fR... | source \\fIpkg\\fR... | {\\-v | \\-\\-version} | {\\-h | \\-\\-help}}
.SH DESCRIPTION
.TP
.B update
update is used to resynchronize the package index files.
.SH OPTIONS
.TP
.B \\-y, \\-\\-yes
Automatic yes to prompts.
"""
SECRET = """.TH SECRETIVE 1
.SH NAME
secretive \\- keeps a token in its manual
.SH OPTIONS
.TP
.B \\-\\-token
The token, for example %s here.
""" % GH


def fixture():
    prog(os.path.join(BIN, "alpha"))
    prog(os.path.join(BIN, "beta"))
    prog(os.path.join(BIN, "gamma"))
    prog(os.path.join(BIN, "tool"))
    prog(os.path.join(BIN, "delta"))
    prog(os.path.join(BIN, "evil"))
    prog(os.path.join(BIN, "nomanual"))
    prog(os.path.join(BIN, "secretive"))
    prog(os.path.join(BIN, "sv"))
    prog(os.path.join(BIN, "apt-get"))
    prog(os.path.join(BIN, "-rf"))                   # not a name spark stores
    write(os.path.join(BIN, "notexec"), "plain\n")    # not a program
    write(os.path.join(FX, "share", "man", "man1", "alpha.1"), MAN7)          # tied to the binary
    write(os.path.join(MAN, "man1", "beta.1"), MDOC)                          # on the MANPATH, mdoc
    write(os.path.join(MAN, "man8", "gamma.8.gz"), gzip.compress(GZ.encode()))
    write(os.path.join(MAN, "man1", "tool-sub.1"), SUB)                       # H-S: tool sub
    write(os.path.join(MAN, "man1", "delta.1"), ".\\\" a comment\n.so man1/beta.1\n")   # .so inside the root
    write(os.path.join(MAN, "man1", "evil.1"), ".so ../../../../../etc/passwd\n")         # .so out of it
    prog(os.path.join(BIN, "midso"))
    write(os.path.join(MAN, "man1", "midso.1"), MAN7.replace("alpha", "midso").replace(
        ".SH OPTIONS\n", ".SH OPTIONS\n.so /etc/passwd\n"))                          # a .so mid-page, out of it
    write(os.path.join(MAN, "man1", "secretive.1"), SECRET)
    write(os.path.join(MAN, "man8", "sv.8"), SV)
    write(os.path.join(MAN, "man8", "apt-get.8"), APT_GET)
    os.makedirs(os.path.join(WW, "bin"))
    prog(os.path.join(WW, "bin", "wwprog"))
    os.chmod(os.path.join(WW, "bin"), 0o777)
    write(os.path.join(APPS, "fixture.desktop"),
          "[Desktop Entry]\nType=Application\nName=Fixture Viewer\nComment=Views the fixtures\n"
          "Exec=/opt/fixture/bin/fxview --open %U --token=" + GH + "\n")  # spark:allow-secret
    write(os.path.join(APPS, "alpha.desktop"),
          "[Desktop Entry]\nType=Application\nName=Alpha Reports\nComment=The alpha report, in a window\n"
          "Exec=alpha --gui %f\n")
    write(os.path.join(APPS, "hidden.desktop"), "[Desktop Entry]\nType=Application\nName=Hidden\nExec=hid\nNoDisplay=true\n")
    write(os.path.join(APPS, "gone.desktop"), "[Desktop Entry]\nType=Application\nName=Gone\nExec=gone\nTryExec=gone\n")
    write(os.path.join(APPS, "Fake.app", "Contents", "Info.plist"),
          plistlib.dumps({"CFBundleName": "Fake", "CFBundleExecutable": "FakeExec",
                          "CFBundleIdentifier": "org.example.fake", "NSSecret": GH}))  # spark:allow-secret
    os.environ.update({"SPARK_KNOWLEDGE_PATH": BIN + os.pathsep + os.path.join(WW, "bin"),
                       "SPARK_KNOWLEDGE_MANPATH": MAN, "SPARK_KNOWLEDGE_APPS": APPS,
                       "SPARK_KNOWLEDGE_DIR": STORE, "SPARK_KNOWLEDGE_SOURCES": "programs,apps"})


def renderer():
    ap = intake.abs_path()
    return shutil.which("mandoc", path=ap) or shutil.which("man", path=ap)


# ------------------------------------------------------------ the tests
def test_words():
    check("words: lowercase, stopwords out, crude suffixes off",
          intake.words("Listing the Files in a directory, sorted by size") == ["list", "file", "directory", "sort", "size"],
          intake.words("Listing the Files in a directory, sorted by size"))
    check("words: a flag's words split on the dashes", intake.words("--human-readable") == ["human", "readable"])


def test_parsers():
    what = intake.page_what(MAN7)
    check("page_what: man(7) NAME after `name \\-`, fonts dropped", what == "print the alpha report", what)
    check("page_what: mdoc's .Nd", intake.page_what(MDOC) == "count the beta widgets", intake.page_what(MDOC))
    t0 = time.time()
    m = intake._SO.search("\n" * 60 + ".so man1/ls.1\n")
    check("resolve's .so pattern: 60 blank lines first read in linear time",
          m is not None and m.group(1) == "man1/ls.1" and time.time() - t0 < 0.5, time.time() - t0)
    o = intake.option_set("usage: x [-abc] [--long-one]\n  -name PATTERN\n  -v  verbose\n", "x [-abc] [--long-one]")
    check("option_set: long, short (a synopsis [-abc] gives each letter), words",
          "--long-one" in o.long and {"-a", "-b", "-c", "-v"} <= set(o.short) and "-name" in o.words, o)
    ls = intake.option_lines(["     -v      Say more. It keeps going.", "     --format=FMT", "             Write it. Twice.",
                              "     - a bullet, not a flag"])
    check("option_lines: the flag and its first sentence, from the line or the one under it",
          ls == ["-v  Say more.", "--format=FMT  Write it."], ls)
    check("parse_dpkg_status: package -> its Description's first line",
          intake.parse_dpkg_status("Package: coreutils\nStatus: install ok installed\nDescription: GNU core utilities\n"
                                   " more lines\n\nPackage: jq\nDescription: JSON processor\n")
          == {"coreutils": "GNU core utilities", "jq": "JSON processor"})
    check("parse_pacman_desc and parse_pacman_files",
          intake.parse_pacman_desc("%NAME%\ncoreutils\n\n%VERSION%\n9.5-1\n\n%DESC%\nThe basic tools\n\n")
          == ("coreutils", "The basic tools")
          and intake.parse_pacman_files("%FILES%\nusr/\nusr/bin/\nusr/bin/ls\n\n%BACKUP%\netc/x\n") == ["/usr/bin/ls"])
    check("parse_xbps_list and parse_xbps_owners",
          intake.parse_xbps_list("ii runit-2.1.2_18      A UNIX init scheme\nii xbps-0.60.3_1  The package system\n")
          == {"runit": "A UNIX init scheme", "xbps": "The package system"}
          and intake.parse_xbps_owners("runit-2.1.2_18: /usr/bin/sv (regular file)\n") == {"/usr/bin/sv": "runit"})
    check("parse_rpm_list and parse_rpm_owners",
          intake.parse_rpm_list("curl\tA utility for getting files from remote servers\ngpg-pubkey\t\nnot a row\n")
          == {"curl": "A utility for getting files from remote servers", "gpg-pubkey": ""}
          and intake.parse_rpm_owners("curl\t/usr/bin/curl\ncurl\t/usr/share/man/man1/curl.1.gz\nrpm\t/usr/bin/rpm\n",
                                      {"/usr/bin/curl", "/usr/bin/ls"}) == {"/usr/bin/curl": "curl"})
    check("parse_desktop: the [Desktop Entry] group, unlocalised keys",
          intake.parse_desktop("[Desktop Entry]\nName=A\nName[de]=B\nExec=a %U\n[Desktop Action x]\nExec=evil\n")
          == {"Name": "A", "Exec": "a %U"})
    check("_exec_name: the program's basename only, never its arguments; env and field codes skipped",
          intake._exec_name("env FOO=1 /usr/bin/app --flag %U") == "app" and intake._exec_name("sh -c 'x'") == "sh"
          and intake._exec_name("%U") == "")


IP = """NAME
       ip - show / manipulate routing, network devices and tunnels

SYNOPSIS
       ip [ OPTIONS ] OBJECT { COMMAND | help }

       ip [ -force ] -batch filename

       OBJECT := { address | link | neighbor |
               route | rule }

IP - COMMAND SYNTAX
   OBJECT
       address
              - protocol (IP or IPv6) address on a device.

       The names of all objects may be written in full or abbreviated form,
       for example address can be abbreviated as addr or just a.
"""
# Two pages shaped by hand in their real layout (v1.87). systemctl: an
# argument list that ends in an ellipsis, two commands on one tag, and
# lone words of prose above indented examples. zypper: an alias in
# parentheses, ASCII bullets, and a command only its EXAMPLES show.
SYSTEMCTL = """NAME
       systemctl - Control the systemd system and service manager

SYNOPSIS
       systemctl [OPTIONS...] COMMAND [UNIT...]

DESCRIPTION
       systemctl may be used to introspect and control the state of the
       "systemd" system and service manager.

COMMANDS
       The following commands are understood:

   Unit Commands (Introspection and Modification)
       list-units [PATTERN...]
           List units that systemd currently has in memory.

       is-active PATTERN...
           Check whether any of the specified units are active (i.e.
           running).

       status [PATTERN...|PID...]]
           Show runtime status information about the whole system or about
           one or more units.

       start PATTERN...
           Start (activate) one or more units specified on the command line.

       stop PATTERN...
           Stop (deactivate) one or more units specified on the command line.

       restart PATTERN...
           Stop and then start one or more units specified on the command
           line.

       kill PATTERN...
           Send a UNIX process signal to one or more processes of the unit.

   Unit File Commands
       list-unit-files [PATTERN...]
           List unit files installed on the system.

       enable UNIT..., enable PATH...
           Enable one or more units or unit instances.

       disable UNIT...
           Disables one or more units.

       add-wants TARGET UNIT..., add-requires TARGET UNIT...
           Adds "Wants=" or "Requires=" dependencies, respectively, to the
           specified TARGET for one or more units.

   Manager State Commands
       daemon-reload
           Reload the systemd manager configuration.

   System Commands
       poweroff
           Shut down and power-off the system.

       reboot
           Shut down and reboot the system.

   Parameter Syntax
       Unit commands listed above take either a single unit name (designated
       as UNIT), or multiple unit specifications (designated as PATTERN...).
       If the suffix is not specified, systemctl will append a suitable
       suffix. For example,

           # systemctl start sshd

       and

           # systemctl start sshd.service

       are equivalent, as are

           # systemctl isolate default

       and

           # systemctl isolate default.target

       The following are equivalent to each other:

           # systemctl status /dev/sda
           # systemctl status /home

       or

           # systemctl enable foo.service

OPTIONS
       -t, --type=
           The argument is a comma-separated list of unit types such as
           service and socket.

       --now
           When used with enable, the units will also be started.
"""
ZYPPER = """NAME
       zypper - Command-line interface to ZYpp system management library
       (libzypp)

SYNOPSIS
       zypper [--global-opts] command [--command-opts] [command-arguments]

       zypper subcommand [--command-opts] [command-arguments]

       zypper help command

DESCRIPTION
       zypper is a command-line interface to ZYpp system management library
       (libzypp). It can be used to install, update, remove software, manage
       repositories, perform various queries, and more.

COMMANDS
       zypper provides a number of commands. Each command accepts the options
       listed in the GLOBAL OPTIONS section.

   General Commands
       help [command]
           Displays the help text.

       shell (sh)
           Starts a shell for entering multiple commands in one session.

   Package Management Commands
       The package commands look a name up in this order:

       o   Repository: the enabled repositories, by their priority.

       o   System: the packages already installed.

       info (if) [options] name...
           Displays full information about the specified packages.

       install (in) [options] name|capability|rpm_file_uri...
           Install or update packages.

       remove (rm) [options] name|capability...
           Remove (uninstall) packages.

       verify (ve) [options]
           Check whether dependencies of installed packages are satisfied.

   Update Management Commands
       list-updates (lu) [options]
           List available updates.

       update (up) [options] [packagename]...
           Update installed packages with newer versions, where possible.

       dist-upgrade (dup) [options]
           Perform a distribution upgrade.

   Query Commands
       search (se) [options] [querystring|capability]...
           Search for packages matching any of the given search strings.

   Repository Management
       repos (lr) [options] [alias|name|#|URI]...
           List all defined repositories.

       refresh (ref) [alias|name|#|URI]...
           Refresh repositories specified by their alias, number or URI.

       clean (cc) [options] [alias|name|#|URI]...
           Clean the local caches for all known or specified repositories.

   Other Commands
       ps
           After each upgrade or removal of packages, there may be running
           processes on the system which use files deleted by the upgrade.

   Subcommands
       subcommand
           Lists available subcommands in zypper_execdir and from elsewhere
           on your $PATH.

EXAMPLES
       zypper search --installed-only pdf
           Search the installed packages for pdf.

       zypper lp
           List the needed patches.
"""
# apt: the synopsis braces list its commands, and the item tags of its
# DESCRIPTION name two more (T2 takes them; T3, off, would open the list)
APT = """NAME
       apt - command-line interface

SYNOPSIS
       apt [-h] [-o=config_string] [-t=target_release]
           {list | search | show | update | install pkg... | remove pkg... |
           upgrade | full-upgrade | edit-sources | {-v | --version} |
           {-h | --help}}

DESCRIPTION
       apt provides a high-level commandline interface for the package
       management system.

       update (apt-get(8))
           update is used to download package information from all
           configured sources.

       install, reinstall, remove, purge (apt-get(8))
           Performs the requested action on one or more packages.

       autoremove (apt-get(8))
           autoremove is used to remove packages that were automatically
           installed.

       list
           list is somewhat similar to dpkg-query --list.
"""
# a tag above a blank line, its words under it: a list for the old reader,
# none for this one (every tag alone on its line) -- no list, no finding
BLANK_UNDER = """SYNOPSIS
     wtool [command]

COMMANDS
     The following commands are available:

     info

           Displays all of the content.

     dump

           Dumps the log buffer.
"""


def test_commands():
    cs = intake.command_set(IP, "ip")
    check("command_set: a slot the synopsis defines (OBJECT := {...}); `abbreviated form` allows a prefix",
          cs == intake.CommandSet(("address", "link", "neighbor", "route", "rule"), True), cs)
    none = (
        ("a bare option opens the form: the words are the option's",
         "SYNOPSIS\n     scutil -r [-W] { nodename | address | local-address }\n     scutil --get pref\n"),
        ("a form that takes a file first",
         "SYNOPSIS\n     dnctl [-s] {pipe | queue} {list | show}\n     dnctl [-nq] pathname\n"),
        ("a list cut short",
         "SYNOPSIS\n     apt [-h] {list | search | show | update |\n"),
        ("commands that are options (gpg's --sign)",
         "SYNOPSIS\n       gpg [--homedir dir] [options] command [args]\n\nCOMMANDS\n"
         "       --sign\n              Sign a message.\n\n       --verify\n              Assume a signature.\n"),
        ("a synopsis that takes a file first",
         "SYNOPSIS\n     cat [-belnstuv] [file ...]\n\nCOMMANDS\n     up\n          Not a command of cat.\n"),
    )
    for why, text in none:
        name = text.split()[1]
        got = intake.command_set(text, name)
        check("command_set: none for %s" % why, got == (), got)
    got = intake.command_set("SYNOPSIS\n     tool subcommand [args]\n\nSUBCOMMANDS\n     tool-log(1)\n"
                             "          Show logs.\n\n     enable | disable target\n          Switch it.\n",
                             "tool", ["sub"])
    check("command_set: item tags (H-S(1), a | chain) and the H-S pages", got and got.words == (
        "log", "enable", "disable", "sub"), got)
    # v1.87: a manual's commands read whole
    sc = intake.command_set(SYSTEMCTL, "systemctl")
    shown = set(sc.words) | set(sc.seen) if sc else set()
    check("systemctl: an argument list that ends in an ellipsis is a tag (start PATTERN...), in the manual's order",
          sc and sc.words == ("list-units", "is-active", "status", "start", "stop", "restart", "kill",
                              "list-unit-files", "enable", "disable", "add-wants", "daemon-reload", "poweroff",
                              "reboot") and not sc.prefix, sc)
    check("systemctl: a lone word of prose above an indented example is no command, in the list or in seen",
          sc and not shown & {"and", "are", "or"}, sc)
    check("systemctl: seen holds the second command of a tag (add-requires) and the word an example writes "
          "after the name (isolate)", sc and {"add-requires", "isolate"} <= set(sc.seen)
          and not set(sc.seen) & set(sc.words), sc and sc.seen)
    zc = intake.command_set(ZYPPER, "zypper")
    shown = set(zc.words) | set(zc.seen) if zc else set()
    check("zypper: the alias in parentheses is a command too, beside its command (search se, install in)",
          zc and zc.words == ("help", "shell", "sh", "info", "if", "install", "in", "remove", "rm", "verify", "ve",
                              "list-updates", "lu", "update", "up", "dist-upgrade", "dup", "search", "se", "repos",
                              "lr", "refresh", "ref", "clean", "cc", "ps", "subcommand"), zc)
    check("zypper: an ASCII bullet (o   Repository: ...) is no command, in the list or in seen; its own name "
          "is not one either", zc and not shown & {"o", "zypper"}, zc)
    check("zypper: seen holds a command only the EXAMPLES show (zypper lp)", zc and "lp" in zc.seen, zc and zc.seen)
    for tag, want in (("search (se) [options] [querystring|capability]...", ["search", "se"]),
                      ("shell (sh)", ["shell", "sh"]), ("list, ls [options]", ["list", "ls"]),
                      ("update (apt-get(8))", ["update"]), ("status [PATTERN...|PID...]]", ["status"])):
        got = intake._tag_words(tag, "tool")
        check("_tag_words: %s -> %s" % (tag, " ".join(want)), got == want, got)
    # T1: a list that cannot be trusted whole closes nothing
    got = intake.command_set(IP.replace("neighbor |\n               route", "nex-\n               thop | route"), "ip")
    check("command_set: none for a list a hyphenated line break cut (ip's nex-)", got == (), got)
    got = intake.command_set("SYNOPSIS\n     tool command [args]\n\nCOMMANDS\n     up\n          Start it.\n\n"
                             "     down\n          Stop it.\n\n     and\n          # tool up now\n", "tool")
    check("command_set: none for a list that holds a word of prose (and)", got == (), got)
    check("command_set: the prose words are not the index's stop words -- zypper's in, if and as are commands",
          {"and", "are", "or"} <= intake.PROSE_WORDS and not intake.PROSE_WORDS & {"in", "if", "as", "up"}
          and {"in", "if", "as"} <= intake.STOPWORDS, sorted(intake.PROSE_WORDS))
    saved = intake.COMMANDS_MAX
    intake.COMMANDS_MAX = 5
    try:
        got = intake.command_set(SYSTEMCTL, "systemctl")
    finally:
        intake.COMMANDS_MAX = saved
    check("command_set: none for a list longer than COMMANDS_MAX -- never cut short", got == (), got)
    got = intake.command_set(BLANK_UNDER, "wtool")
    check("command_set: none where every tag stands alone above a blank line (no list, so no finding)", got == (), got)
    # T2 on the apt case, and T3 written and off
    ac = intake.command_set(APT, "apt")
    check("apt: the list is its synopsis braces; seen holds the commands its item tags add (purge, autoremove)",
          ac and ac.words == ("list", "search", "show", "update", "install", "remove", "upgrade", "full-upgrade",
                              "edit-sources") and {"reinstall", "purge", "autoremove"} <= set(ac.seen), ac)
    check("T3 is written and off: apt's tags contradict its list, and the list still stands",
          intake.TAGS_OPEN_A_LIST is False and ac
          and intake.tags_contradict(intake.sections(APT), "apt", ac.words)
          and not intake.tags_contradict(intake.sections(SYSTEMCTL), "systemctl", sc.words)
          and not intake.tags_contradict(intake.sections(ZYPPER), "zypper", zc.words), ac)
    intake.TAGS_OPEN_A_LIST = True
    try:
        got = (intake.command_set(APT, "apt"), bool(intake.command_set(SYSTEMCTL, "systemctl")))
    finally:
        intake.TAGS_OPEN_A_LIST = False
    check("T3 on: a list its page's own tags contradict is no list; one they agree with stays",
          got == ((), True), got)
    # the stored shape: a version of its own, and any other reads as no list
    v2 = {"words": ["up", "down"], "prefix": True, "seen": ["once"], "v": intake.COMMANDS_V}
    check("commands_of: COMMANDS_V is 2 -- {words, prefix, seen, v}", intake.COMMANDS_V == 2
          and intake.commands_of(v2) == intake.CommandSet(("up", "down"), True, ("once",)), intake.commands_of(v2))
    check("commands_of: a list an older reader stored (no v, v 1, a plain list) reads as no list",
          intake.commands_of({"words": ["up", "down"], "prefix": False}) == ()
          and intake.commands_of(dict(v2, v=1)) == () and intake.commands_of(["up", "down"]) == ()
          and intake.commands_of(None) == () and intake.commands_of(dict(v2, words=[])) == ())
    check("CommandSet: seen is its third field, () by default",
          intake.CommandSet(("up",), False) == intake.CommandSet(("up",), False, ())
          and intake.CommandSet._fields == ("words", "prefix", "seen"))
    held = intake._Clean()
    got = held.words(intake.CommandSet(("up", "down"), False, ("once", GH)))
    check("_Clean.words: seen rides through, a word that looks like a secret dropped and counted",
          got == intake.CommandSet(("up", "down"), False, ("once",)) and held.held == 1, (got, held.held))


def test_judged_commands():
    """v1.87: the judge on entries built from the shaped pages -- each
    written by the store's own writer and read back by its own reader. A
    right command is never refused; a wrong word still is where the list
    is trusted; a list that is not trusted, or that an older reader
    stored, says nothing."""
    from spark import judge
    root = os.path.join(T, "store-judged")
    intake._open_store(root)
    b = intake._Build(root, None)
    cut = IP.replace("neighbor |\n               route", "nex-\n               thop | route")
    for name, text in (("systemctl", SYSTEMCTL), ("zypper", ZYPPER), ("apt", APT), ("ip", cut)):
        clean = intake._Clean()
        what, synopsis, lines, opts = clean.parsed(*intake.read_page(text))
        b._save(name, ["test"], "program", "man", what, synopsis, opts, lines, "local", [], clean.held,
                commands=clean.words(intake.command_set(text, name)))
    # a store an older reader built: the same entry, its commands in the
    # old shape (no seen, no v) and cut short the way the old reader cut it
    old = json.load(open(os.path.join(root, "entries", intake.entry_file("systemctl")), encoding="utf-8"))
    raw = dict(old["commands"])
    old.update(name="oldctl", commands={"words": ["list-units", "status", "and", "are", "or"], "prefix": False})
    write(os.path.join(root, "entries", intake.entry_file("oldctl")), json.dumps(old), 0o600)

    class There(intake.LocalStore):
        def has_program(self, head):                # this store speaks for its machine: no PATH is asked
            return True
    s = There(root)
    check("store: an entry's commands are kept as {words, prefix, seen, v}, v COMMANDS_V",
          sorted(raw) == ["prefix", "seen", "v", "words"] and raw["v"] == intake.COMMANDS_V == 2
          and "restart" in raw["words"] and "isolate" in raw["seen"], raw)
    e = s.entry("systemctl")
    check("store: the reader gives the CommandSet back, seen with it",
          e and e.commands == intake.command_set(SYSTEMCTL, "systemctl") and "add-requires" in e.commands.seen,
          e and e.commands)
    check("store: a list in an older shape reads as no list; one T1 refused was never stored",
          s.entry("oldctl") is not None and s.entry("oldctl").commands == ()
          and s.entry("ip") is not None and s.entry("ip").commands == (),
          (s.entry("oldctl"), s.entry("ip")))
    right = ("systemctl restart sshd", "systemctl start sshd.service", "systemctl stop sshd",
             "systemctl enable --now sshd", "systemctl disable sshd", "systemctl is-active sshd",
             "systemctl add-requires multi-user.target sshd.service", "systemctl isolate default.target",
             "zypper search --installed-only pdf", "zypper se pdf", "zypper remove pdf", "zypper rm pdf",
             "zypper clean", "zypper in vim", "zypper up", "zypper lr", "zypper info vim", "zypper lp",
             "apt purge vim", "apt autoremove", "apt install vim",
             "ip nexthop show", "ip frobnicate", "oldctl restart sshd", "oldctl frobnicate sshd")
    wrong = {"systemctl frobnicate sshd": [("command", "systemctl", "frobnicate")],
             "systemctl and sshd": [("command", "systemctl", "and")],
             "zypper frobnicate pdf": [("command", "zypper", "frobnicate")],
             "zypper o": [("command", "zypper", "o")],
             "apt frobnicate vim": [("command", "apt", "frobnicate")]}
    judge._ENTRIES.clear()
    try:
        got = {c: [tuple(f) for f in judge.verdict(c, s).findings if f.kind == "command"]
               for c in right + tuple(wrong)}
    finally:
        judge._ENTRIES.clear()
    bad = {c: f for c, f in got.items() if c in right and f}
    check("judge: no command finding on a right command -- one the list holds, an alias, a word only seen, "
          "a list not trusted (ip), a list an older reader stored (oldctl)", not bad, bad)
    check("judge: a word the manual never shows is still a command finding where the list is trusted",
          {c: got[c] for c in wrong} == wrong, {c: got[c] for c in wrong})


def test_owners():
    pl = os.path.join(T, "pacman-local")
    write(os.path.join(pl, "fxpkg-1.0-1", "desc"), "%NAME%\nfxpkg\n\n%DESC%\nThe fixture package\n")
    write(os.path.join(pl, "fxpkg-1.0-1", "files"), "%FILES%\n" + os.path.join(BIN, "nomanual").lstrip("/") + "\n")
    saved = (intake.DPKG_INFO, intake.PACMAN_LOCAL)
    intake.DPKG_INFO, intake.PACMAN_LOCAL = os.path.join(T, "no-dpkg"), pl
    try:
        o = intake.Owners({os.path.join(BIN, "nomanual")})
        got = o.of(os.path.join(BIN, "nomanual"))
    finally:
        intake.DPKG_INFO, intake.PACMAN_LOCAL = saved
    check("Owners: pacman's local database names the owner and its summary",
          got == ("pacman:fxpkg", "The fixture package"), got)
    check("Owners: a Homebrew Cellar path is brew:<formula>",
          intake.Owners(set()).of("/x", "/opt/homebrew/Cellar/jq/1.8/bin/jq")[0] == "brew:jq")


def build(no_sandbox=True):
    saved = sandbox.probe
    if no_sandbox:
        sandbox.probe = lambda fresh=False, platform=None: (False, "no sandbox (the test)")
    try:
        t0 = time.monotonic()
        st = intake.refresh()
        return st, time.monotonic() - t0
    finally:
        sandbox.probe = saved


def test_build():
    shutil.rmtree(STORE, ignore_errors=True)
    calls = {"render": 0}
    orig = intake.render

    def counted(path, root):
        calls["render"] += 1
        return orig(path, root)
    intake.render = counted
    try:
        (counts, built, stale, skipped), t1 = build()
        first = calls["render"]
        s = intake.LocalStore()
        check("refresh: built, not stale, counts by kind", built and not stale and counts.get("program", 0) >= 8
              and counts.get("app") == 2, (counts, built, stale))
        check("refresh: nomanual and tool (no manual, no sandbox) and the world-writable dir's program are "
              "skipped and counted", skipped == 3 and s.entry("wwprog") is None, skipped)
        check("refresh: `-rf` (no plain name) and a file without x are no entries",
              s.entry("-rf") is None and s.entry("notexec") is None)
        # the store's shape and modes
        check("store: dir and entries/ 0700", mode_of(STORE) == 0o700 and mode_of(os.path.join(STORE, "entries")) == 0o700,
              oct(mode_of(STORE)))
        files = [os.path.join(STORE, f) for f in ("index.json", "meta.json", "docs.json")]
        files += [os.path.join(STORE, "entries", f) for f in os.listdir(os.path.join(STORE, "entries"))]
        check("store: every file 0600", all(mode_of(f) == 0o600 for f in files),
              [(f, oct(mode_of(f))) for f in files if mode_of(f) != 0o600])
        check("store: an entry file is sha256(name)[:32].json",
              os.path.exists(os.path.join(STORE, "entries", hashlib.sha256(b"alpha").hexdigest()[:32] + ".json")))
        idx = s.index()
        check("index: v %d, names, post as `i:tf` strings (tf the BM25F weight, two decimals)" % intake.INDEX_V,
              idx and idx["v"] == intake.INDEX_V and idx["names"] == sorted(idx["names"])
              and all(re.match(r"^(\d+:\d+(\.\d{1,2})? ?)+$", v) for v in idx["post"].values()), idx and list(idx))
        docs = json.load(open(os.path.join(STORE, "docs.json"), encoding="utf-8"))
        check("docs: each entry's words counted per field (%s)" % ", ".join(intake.FIELDS),
              all(isinstance(c, list) and len(c) == len(intake.FIELDS)
                  for d in docs.values() for c in d["tf"].values()))
        check("LocalStore.names: every entry", sorted(s.names()) == sorted(idx["names"]))
        if not renderer():
            SKIPPED.append("no mandoc and no man here: the page contents are not checked")
            return
        a = s.entry("alpha")
        check("alpha: the man(7) page tied to its program (../share/man) -- what, synopsis, option lines",
              a and a.kind == "program" and a.source == "man" and a.what == "print the alpha report"
              and a.synopsis.startswith("alpha") and any(l.startswith("-v") and "Say more." in l for l in a.lines),
              a)
        check("alpha: EXAMPLES and SEE ALSO never become option lines",
              a and not any("example-only" in l or "beta(1)" in l for l in a.lines), a and a.lines)
        check("alpha: the OptionSet read from the whole page",
              a and "-v" in a.options.short and "--format" in a.options.long, a and a.options)
        check("alpha: the .desktop that runs it folds in (its name and comment, its program's name)",
              a and any(l.startswith("app: Alpha Reports -- The alpha report, in a window (alpha)") for l in a.lines),
              a and a.lines[:2])
        b = s.entry("beta")
        check("beta: an mdoc page found on the MANPATH (.Nd, Fl flags)",
              b and b.what == "count the beta widgets" and {"-a", "-b"} <= set(b.options.short)
              and "--long-one" in b.options.long, b)
        g = s.entry("gamma")
        check("gamma: a gzipped section-8 page", g and g.source == "man" and g.what == "restart the gamma daemon"
              and "--now" in g.options.long, g)
        d = s.entry("delta")
        check("delta: a .so inside its man root is followed", d and d.source == "man" and d.what == "count the beta widgets", d)
        e = s.entry("evil")
        check("evil: a .so that leaves its man root is never read", e and e.source != "man", e)
        ms = s.entry("midso")
        check("midso: a page whose .so mid-page leaves its man root is dropped whole, never rendered",
              ms and ms.source != "man" and not any("root:" in l for l in ms.lines), ms)
        ts = s.entry("tool sub")
        check("tool-sub.1 with tool on the PATH is the entry `tool sub`", ts and ts.what == "the sub command of tool"
              and "--deep" in ts.options.long, ts)
        sec = s.entry("secretive")
        raw = json.dumps(sec._asdict()) if sec else ""
        check("secretive: the token in its manual is held, never stored", sec and GH not in raw and "[held]" in raw, raw[:300])
        allraw = "".join(open(f, encoding="utf-8").read() for f in files)
        check("store: no secret shape anywhere (the .desktop's and the plist's never read)", GH not in allraw)
        fx = s.entry("fxview")
        check(".desktop: keyed by its program's name, its display name and comment kept, no argument stored",
              fx and fx.kind == "app" and fx.synopsis == "fxview" and "Fixture Viewer -- Views the fixtures" in fx.what
              and "--open" not in json.dumps(fx._asdict()), fx)
        check(".desktop: NoDisplay and a TryExec not on the PATH are skipped",
              s.entry("hid") is None and s.entry("gone") is None)
        fk = s.entry("FakeExec")
        check(".app: Info.plist's executable is the key, `open -a NAME` its synopsis",
              fk and fk.kind == "app" and fk.synopsis == "open -a Fake" and fk.what.startswith("Fake"), fk)
        n = s.entry("nomanual")
        check("nomanual: no manual, no sandbox -- an entry all the same, source pkg", n and n.source == "pkg", n)
        sv = s.entry("sv")
        check("sv: its commands from its COMMANDS section, the subsection's too, the manual's order",
              sv and sv.commands and sv.commands.words == ("status", "up", "down", "1", "exit", "start", "force-stop")
              and not sv.commands.prefix, sv and sv.commands)
        check("sv: seen holds no word of its list and no word its page never shows (enable)",
              sv and sv.commands and not set(sv.commands.seen) & (set(sv.commands.words) | {"enable"}),
              sv and sv.commands)
        ag = s.entry("apt-get")
        check("apt-get: its commands from its synopsis braces, never an option alternative",
              ag and ag.commands and ag.commands.words == ("update", "upgrade", "install", "remove", "purge", "source"),
              ag and ag.commands)
        check("alpha: a synopsis that takes a file first has no commands", a and a.commands == (), a and a.commands)
        from spark import judge
        saved_path = os.environ.get("PATH", "")
        os.environ["PATH"] = BIN
        judge._WHICH.clear()
        judge._ENTRIES.clear()
        try:
            got = {c: [tuple(f) for f in judge.verdict(c, s).findings]
                   for c in ("sv enable x", "sv status x", "apt-get -y search x", "apt-get install x", "alpha foo")}
        finally:
            os.environ["PATH"] = saved_path
            judge._WHICH.clear()
            judge._ENTRIES.clear()
        check("judge: a command its manual does not list is a command finding; a program with no list, none",
              got == {"sv enable x": [("command", "sv", "enable")], "sv status x": [],
                      "apt-get -y search x": [("command", "apt-get", "search")], "apt-get install x": [],
                      "alpha foo": []}, got)
        # the second refresh: nothing re-read
        calls["render"] = 0
        (counts2, built2, stale2, skipped2), t2 = build()
        check("second refresh: incremental -- no page rendered again, same counts",
              calls["render"] == 0 and counts2 == counts and skipped2 == skipped, (calls, counts2, skipped2))
        check("second refresh: fast (%.2f s, the first %.2f s with %d pages)" % (t2, t1, first), t2 < 1.0 and t2 < t1 + 0.05)
    finally:
        intake.render = orig


def test_fingerprint():
    _c, _b, stale, _s = intake.status()
    check("status: fresh after a refresh", not stale and intake.fresh())
    time.sleep(0.02)
    prog(os.path.join(BIN, "newcomer"))
    _c, _b, stale, _s = intake.status()
    check("fingerprint: a PATH dir that gains a file makes the store stale", stale and not intake.fresh())
    check("fingerprint: the stale store names the dir that moved", BIN in intake.changed(), intake.changed())
    # once a build recorded its dirs, the asker's PATH and MANPATH (their
    # order, an extra dir) never move the stamps: the login and the
    # timer agree
    keep = {k: os.environ.get(k) for k in ("SPARK_KNOWLEDGE_PATH", "SPARK_KNOWLEDGE_MANPATH", "PATH", "MANPATH")}
    try:
        for k in ("SPARK_KNOWLEDGE_PATH", "SPARK_KNOWLEDGE_MANPATH", "MANPATH"):
            os.environ.pop(k, None)
        os.environ["PATH"] = "/usr/bin:/bin"
        one = intake.stamps({"path": [BIN]})
        os.environ["PATH"] = "/bin:/usr/bin:" + os.path.dirname(BIN)
        os.environ["MANPATH"] = os.path.dirname(BIN)
        two = intake.stamps({"path": [BIN]})
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check("fingerprint: the asker's PATH order, an extra dir and MANPATH leave a build's stamps alone",
          one == two and intake.fingerprint(stamped=one) == intake.fingerprint(stamped=dict(reversed(list(one.items())))),
          sorted(set(one) ^ set(two)))
    build()
    s = intake.LocalStore()
    check("the next refresh reads the new program", s.entry("newcomer") is not None and not intake.status()[2])
    # a store an older spark wrote (index v1, flat term counts) is stale,
    # answers no index, and the next refresh reads everything again
    for f in ("meta.json", "index.json"):
        p = os.path.join(STORE, f)
        d = json.load(open(p, encoding="utf-8"))
        d["v"] = 1
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
    check("an older index shape: stale, not fresh, no index read",
          intake.status()[2] and not intake.fresh() and intake.LocalStore().index() is None)
    build()
    idx = intake.LocalStore().index()
    check("the next refresh rebuilds it in this shape",
          idx is not None and idx["v"] == intake.INDEX_V and not intake.status()[2] and intake.fresh())


def test_help_contained():
    """A program with no manual on a machine WITH a sandbox: its --help,
    contained, parsed; stamped, so it never runs again."""
    calls = []

    def fake(argv, **kw):
        calls.append(list(argv))
        return 0, "usage: nomanual [-q] [--dry-run] FILE\n  -q         quiet. Very.\n  --dry-run  show only\n"
    saved = (sandbox.contained, sandbox.probe)
    sandbox.contained = fake
    sandbox.probe = lambda fresh=False, platform=None: (True, "the test")
    try:
        intake.refresh()
        n = intake.LocalStore().entry("nomanual")
        check("--help: run contained, as [real path, --help]",
              [os.path.realpath(os.path.join(BIN, "nomanual")), "--help"] in calls, calls)
        check("--help: its usage and options parsed into the entry", n and n.source == "help"
              and "--dry-run" in n.options.long and "-q" in n.options.short and n.synopsis.startswith("usage"), n)
        runs = len(calls)
        intake.refresh()
        check("--help: stamped -- the next refresh does not run it again", len(calls) == runs, calls)
    finally:
        sandbox.contained, sandbox.probe = saved


class _Env:
    """os.environ with these keys set (None: unset), put back on exit."""

    def __init__(self, **kv):
        self.kv = kv

    def __enter__(self):
        self.keep = {k: os.environ.get(k) for k in self.kv}
        for k, v in self.kv.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _agree():
    """status()'s stale is `not fresh()`: the row and bootstrap ask one question."""
    return intake.status()[2] == (not intake.fresh())


def _asks(env, *words):
    return subprocess.run([sys.executable, "-m", "spark.intake", "fresh"] + list(words),
                          env=dict(env, PYTHONPATH=LIB), capture_output=True, text=True, timeout=60).returncode


def test_waiting():
    """v1.81: programs with no manual wait their turn, and that is not
    stale; the tree moving keeps their entries; the reader moving reads
    them again; a build with no deadline is not capped at 16."""
    tbin, store = os.path.join(T, "turn", "bin"), os.path.join(T, "store-turn")
    empty = os.path.join(T, "turn", "none")
    os.makedirs(empty)
    for i in range(20):
        prog(os.path.join(tbin, "p%02d" % i))
    calls = []

    def fake(argv, **kw):
        calls.append(os.path.basename(argv[0]))
        return 0, "usage: %s [-q]\n  -q  quiet\n" % os.path.basename(argv[0])
    saved = (sandbox.contained, sandbox.probe, intake.tree_stamp, intake.reader_stamp, intake.HELP_BUILD_SECONDS)
    sandbox.contained = fake
    sandbox.probe = lambda fresh=False, platform=None: (True, "the test")
    try:
        with _Env(SPARK_KNOWLEDGE_PATH=tbin, SPARK_KNOWLEDGE_MANPATH=empty, SPARK_KNOWLEDGE_APPS=empty,
                  SPARK_KNOWLEDGE_DIR=store, SPARK_KNOWLEDGE_SOURCES="programs"):
            env = dict(os.environ)
            check("one question: never built is stale, and not fresh",
                  _agree() and intake.status()[2] and intake.waiting() == (0, False))
            intake.refresh(deadline=5)
            meta = intake.summary()
            check("a 5-second slice runs 16 --help, and 4 of 20 programs wait their turn",
                  len(calls) == intake.HELP_PER_SLICE == 16 and intake.waiting() == (4, True)
                  and meta.get("pending") == 4 and meta.get("partial") is True, (len(calls), intake.waiting()))
            check("waiting is not stale: fresh() is true and status() agrees",
                  intake.fresh() and not intake.status()[2] and _agree(), intake.status())
            check("`spark.intake fresh` exits 0 with programs waiting; `fresh whole` exits 1 (a client's question)",
                  _asks(env) == 0 and _asks(env, "whole") == 1)
            check("a waiting program is in the store meanwhile, by its name",
                  all(intake.LocalStore().entry("p%02d" % i) is not None for i in range(20)))
            intake.refresh(deadline=5)
            check("the next slice runs the 4 left, each program once, and nothing waits",
                  len(calls) == 20 and len(set(calls)) == 20 and intake.waiting() == (0, False) and _agree()
                  and intake.fresh(), (len(calls), intake.waiting()))
            check("`fresh whole` exits 0 once nothing waits", _asks(env, "whole") == 0)
            # spark's tree moved (an update), the reader did not: stale, and
            # the build keeps every program entry -- no --help runs again
            intake.tree_stamp = lambda: "a tree that moved"
            check("one question: a moved spark tree is stale, and not fresh", intake.status()[2] and _agree())
            intake.refresh(deadline=5)
            check("a moved tree with the same reader keeps the program entries: zero --help runs",
                  len(calls) == 20 and intake.fresh() and _agree() and intake.waiting() == (0, False)
                  and intake.summary().get("counts", {}).get("program") == 20, len(calls))
            # the reader itself changed: every entry is read again, and a
            # build with no deadline is not capped at 16
            intake.reader_stamp = lambda: "a reader that changed"
            intake.refresh()
            check("a changed reader reads every program again, all 20 in one build with no deadline",
                  len(calls) == 40 and intake.waiting() == (0, False)
                  and intake.summary().get("reader") == "a reader that changed", (len(calls), intake.waiting()))
            intake.refresh()
            check("the reader's stamp is kept: the next build runs nothing", len(calls) == 40, len(calls))
            # a PATH change
            time.sleep(0.02)
            prog(os.path.join(tbin, "p20"))
            check("one question: a PATH dir that gained a program is stale, and not fresh",
                  intake.status()[2] and _agree())
            # the no-deadline build's --help runs are bounded by seconds, not a count
            shutil.rmtree(store)
            intake.HELP_BUILD_SECONDS = 0
            intake.refresh()
            check("a build with no deadline stops its --help runs at HELP_BUILD_SECONDS: all 21 wait, fresh",
                  len(calls) == 40 and intake.waiting() == (21, True) and intake.fresh() and _agree(),
                  (len(calls), intake.waiting()))
            intake.HELP_BUILD_SECONDS = saved[4]
            intake.refresh()
            check("the next build with no deadline runs all 21, past 16", len(calls) == 61
                  and intake.waiting() == (0, False), (len(calls), intake.waiting()))
    finally:
        sandbox.contained, sandbox.probe, intake.tree_stamp, intake.reader_stamp, intake.HELP_BUILD_SECONDS = saved


def test_spark_cut():
    """v1.81: a spark verb whose -h the deadline cut is read by the next
    refresh, and the verbs already read are kept."""
    store = os.path.join(T, "store-cut")
    _subs, verbs = intake.spark_words()
    verbs = [v for v in verbs if intake.NAME_SHAPE.match(v) and v != "help"]
    asked = []
    state = {"cut": 6}

    def fake_help(verb, scratch):
        asked.append(verb)
        return "spark%s -- words for it\n" % ("" if verb is None else " " + verb)
    saved = (intake.spark_help, intake._Build.late)
    intake.spark_help = fake_help
    intake._Build.late = lambda self: len(asked) >= state["cut"]
    try:
        with _Env(SPARK_KNOWLEDGE_DIR=store, SPARK_KNOWLEDGE_SOURCES="spark"):
            intake.refresh(deadline=5)
            got = intake.summary().get("verbs", 0)
            check("a build the deadline cut: some spark verbs read, the rest still to read, fresh",
                  0 < got < len(verbs) and intake.waiting() == (0, True) and intake.fresh() and _agree(),
                  (got, len(verbs), intake.waiting()))
            first = len(asked)
            state["cut"] = 10 ** 9
            intake.refresh(deadline=5)
            check("the next refresh reads the verbs that did not come, and nothing is left",
                  intake.summary().get("verbs") == len(verbs) and intake.waiting() == (0, False) and len(asked) > first,
                  (intake.summary().get("verbs"), len(verbs), intake.waiting()))
            n = len(asked)
            intake.refresh(deadline=5)
            check("whole, the verbs ride the tree's stamp again: no -h runs", len(asked) == n, len(asked) - n)
    finally:
        intake.spark_help, intake._Build.late = saved


def test_spark_top_help_retry():
    """A timed-out or blank top help read stays pending, not cached empty."""
    saved = intake.bounded
    try:
        for rc, body in ((124, "partial output"), (0, " \n")):
            store = os.path.join(T, "store-top-help-%d" % rc)
            tops = []

            def read(argv, cwd, env, seconds, cap):
                if argv[2:] == ["help"]:
                    tops.append(argv)
                    if len(tops) == 1:
                        return rc, body
                    return 0, "spark -- your own AI\n"
                assert len(argv) == 4 and argv[3] == "-h", argv
                return 0, "spark %s -- staged help\n" % argv[2]

            intake.bounded = read
            with _Env(SPARK_KNOWLEDGE_DIR=store, SPARK_KNOWLEDGE_SOURCES="spark"):
                intake.refresh()
                db = intake.LocalStore()
                check("top help rc %d: no blank entry, one retry pending, verb help kept" % rc,
                      db.entry("spark") is None and db.entry("spark model") is not None
                      and intake.waiting() == (0, True) and len(tops) == 1,
                      (db.entry("spark"), intake.waiting(), len(tops)))
                intake.refresh()
                top = intake.LocalStore().entry("spark")
                check("top help rc %d: next refresh fills top help and clears pending" % rc,
                      top and top.what == "your own AI" and intake.waiting() == (0, False) and len(tops) == 2,
                      (top, intake.waiting(), len(tops)))
                intake.refresh()
                check("top help rc %d: complete help is not reread" % rc, len(tops) == 2, len(tops))
    finally:
        intake.bounded = saved


def test_app_dirs():
    """v1.81: the app dirs a build saw are remembered (meta's app_dirs),
    so a timer and a login shell with different XDG_DATA_DIRS stamp the
    same ones."""
    store = os.path.join(T, "store-xdg")
    one, two, three = (os.path.join(T, "xdg", n) for n in ("one", "two", "three"))
    for d in (one, two, three):
        os.makedirs(os.path.join(d, "applications"))
    with _Env(SPARK_KNOWLEDGE_APPS=None, SPARK_KNOWLEDGE_DIR=store, SPARK_KNOWLEDGE_SOURCES="programs",
              XDG_DATA_DIRS=one, XDG_DATA_HOME=os.environ.get("XDG_DATA_HOME")):
        build()
        meta = intake.summary()
        fp = meta.get("fingerprint")
        check("a build remembers its app dirs (meta's app_dirs), beside the count in meta's apps",
              os.path.join(one, "applications") in (meta.get("app_dirs") or []) and meta.get("apps") == 0,
              meta.get("app_dirs"))
        os.environ["XDG_DATA_DIRS"] = two
        os.environ["XDG_DATA_HOME"] = three
        st = intake.stamps(intake.summary())
        check("two different XDG_DATA_DIRS give the same fingerprint after a build",
              intake.fingerprint(intake.summary()) == fp and intake.fresh() and _agree()
              and os.path.join(one, "applications") in st and os.path.join(two, "applications") not in st
              and os.path.join(three, "applications") not in st, intake.changed())
        time.sleep(0.02)
        write(os.path.join(one, "applications", "new.desktop"), "[Desktop Entry]\nName=New\nExec=new\n")
        check("a remembered app dir that gains an app is stale, whatever XDG_DATA_DIRS says now",
              not intake.fresh() and _agree() and os.path.join(one, "applications") in intake.changed(),
              intake.changed())
        build()
        dirs = intake.summary().get("app_dirs") or []
        check("the next build keeps the remembered dir and adds this environment's",
              os.path.join(one, "applications") in dirs and os.path.join(two, "applications") in dirs
              and intake.fresh(), dirs)


def test_lock():
    fd = os.open(os.path.join(STORE, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        before = os.stat(os.path.join(STORE, "meta.json")).st_mtime_ns
        t0 = time.monotonic()
        intake.refresh()
        took = time.monotonic() - t0
        check("a held lock: refresh returns at once and builds nothing",
              took < 0.5 and os.stat(os.path.join(STORE, "meta.json")).st_mtime_ns == before, took)
    finally:
        os.close(fd)


def test_missing_store():
    s = intake.LocalStore(os.path.join(T, "nowhere"))
    check("a missing store: no names, no entry, no index -- never an error",
          s.names() == [] and s.entry("ls") is None and s.index() is None)


def test_spark_and_row():
    """spark's own verbs from the tree, and the bootstrap row's words from
    `python3 -m spark.intake build` in a fixture environment."""
    env = dict(os.environ, SPARK_KNOWLEDGE_SOURCES="spark", SPARK_KNOWLEDGE_DIR=os.path.join(T, "store-spark"),
               PYTHONPATH=LIB)
    p = subprocess.run([sys.executable, "-m", "spark.intake", "fresh"], env=env, capture_output=True, text=True)
    check("`python3 -m spark.intake fresh`: exit 1 before any build", p.returncode == 1, p.stderr)
    p = subprocess.run([sys.executable, "-m", "spark.intake", "build"], env=env, capture_output=True, text=True,
                       timeout=120)
    check("`python3 -m spark.intake build`: the row's words",
          p.returncode == 0 and re.match(r"^0 programs, 0 manuals, 0 apps, 0 services, \d+ spark verbs \(\d+\.\d s\)$", p.stdout.strip()),
          p.stdout + p.stderr)
    p2 = subprocess.run([sys.executable, "-m", "spark.intake", "fresh"], env=env, capture_output=True, text=True)
    check("`python3 -m spark.intake fresh`: exit 0 once built", p2.returncode == 0, p2.stderr)
    s = intake.LocalStore(os.path.join(T, "store-spark"))
    m = s.entry("spark model")
    check("spark model: its -h first line, the USAGE slot, its words (list, auto, none) from completion.bash",
          m and m.kind == "spark" and m.what == "which model this machine serves"
          and "spark model [NAME|auto|none]" in m.synopsis and {"list", "auto", "none"} <= set(m.options.words), m)
    names = intake.tree_names()["_spark_model_names"]
    check("spark model: the models completion fills from models.env ride in its words too",
          m and names and set(names) <= set(m.options.words) and not any(n.endswith("-license") for n in names),
          m and m.options.words)
    # a row's attribute keys are not models: the names are exactly the
    # rows config reads from the same file (it tells the two apart)
    from spark import config
    rows = [r[0] for r in config.model_tables() if r[6] == "repo"]
    check("tree_names: models.env's rows and nothing else -- no _GROUND, _LICENSE, _TESTED or _NOTE key as a model",
          names == rows and not any(n.endswith(("-ground", "-license", "-tested", "-note")) for n in names)
          and not any(w.endswith("-ground") for w in (m.options.words if m else ())),
          sorted(set(names) ^ set(rows)))
    top = s.entry("spark")
    check("spark: the help itself is an entry", top and top.what.startswith("your own AI"), top)
    raw = "".join(open(os.path.join(T, "store-spark", "entries", f), encoding="utf-8").read()
                  for f in os.listdir(os.path.join(T, "store-spark", "entries")))
    check("spark entries: the empty home they ran in is never named", T not in raw and HOME not in raw)


def test_real_contained():
    """Only where probe() says this machine has a sandbox: a --help run
    really contained -- no home, no /tmp, no bus, no network, no write."""
    good, detail = sandbox.probe()
    if not good:
        SKIPPED.append("no sandbox here (%s): the real containment is not run" % detail)
        return
    secret = os.path.join(HOME, "secret.txt")
    write(secret, "the home is readable\n")
    rc, out = sandbox.contained(["/bin/cat", secret])
    check("contained: the home is not readable inside", "the home is readable" not in out, out)
    out_file = os.path.join(T, "written-from-inside")
    rc, out = sandbox.contained(["/bin/sh", "-c", "echo x > %s" % out_file])
    check("contained: nothing outside is writable", not os.path.exists(out_file), out)
    rc, out = sandbox.contained([sys.executable, "-c",
                                 "import socket\ntry:\n socket.create_connection(('192.0.2.1', 9), 2)\n print('NET UP')\n"
                                 "except OSError as e:\n print('down', e)\n"])
    check("contained: no network", "NET UP" not in out and "down" in out, out)
    t0 = time.monotonic()
    rc, out = sandbox.contained(["/bin/sleep", "30"], seconds=1)
    check("contained: killed at its seconds (rc 124)", rc == 124 and time.monotonic() - t0 < 3, (rc, out))
    rc, out = sandbox.contained(["/usr/bin/yes"], cap=4096)
    check("contained: cut at its cap", len(out) <= 4096 and out.startswith("y"), len(out))
    if IS_MAC:
        rc, out = sandbox.contained(["/bin/sh", "-c", "/bin/echo forked; echo after"])
        check("contained (macOS): no child process", "forked" not in out and "fork" in out, out)
    else:
        uid = os.getuid()
        rc, out = sandbox.contained(["/bin/sh", "-c", "test -S /run/user/%d/bus && echo BUS; "
                                     "find /tmp -mindepth 1 -printf 'tmp: %%y %%p\\n'; "
                                     "echo proc: /proc/[0-9]*" % uid])
        # Hiding a HOME beneath /tmp creates empty mount-point ancestors
        # inside the tmpfs. They are not host data. Require the exact empty
        # directory scaffold, not just a permissive list of top-level names.
        expected = {"tmp: d /tmp/h"}
        ancestor = os.path.realpath(HOME)
        while ancestor.startswith("/tmp/"):
            expected.add("tmp: d " + ancestor)
            ancestor = os.path.dirname(ancestor)
        tmp = {l for l in out.splitlines() if l.startswith("tmp:")}
        proc = next((l for l in out.splitlines() if l.startswith("proc:")), "")
        check("contained (Linux): no bus or host temp data, only empty home mount points; private /proc",
              rc == 0 and "BUS" not in out and tmp == expected and 1 < len(proc.split()) <= 6, out)


def test_includes():
    """resolve(): every include in the page it lands on -- a .so mid-page
    (mandoc and groff follow it on their own), groff's .nx, .cf, .trf and
    .mso, one hidden behind .cc or .rn -- stays inside the man root, or
    the page is dropped whole."""
    root = os.path.join(T, "man-inc")
    write(os.path.join(root, "man1", "part.1"), ".SH OPTIONS\n.TP\n.B \\-q\nQuiet.\n")
    write(os.path.join(root, "man1", "far.1"), ".SH MORE\n.so ../../../../etc/passwd\n")
    write(os.path.join(root, "man1", "zipped.1.gz"), gzip.compress(b".SH MORE\nMore words.\n"))
    head = ".TH X 1\n.SH NAME\nx \\- a page\n"
    cases = (
        ("a .so mid-page inside the root is kept", head + ".so man1/part.1\n", True),
        ("a gzipped include named without its .gz is kept", head + ".so man1/zipped.1\n", True),
        ("a .so mid-page to an absolute path drops the page", head + ".so /etc/passwd\n", False),
        ("a .so mid-page out through .. drops the page", head + ".so ../../../../etc/passwd\n", False),
        ("a .so whose file includes one out of the root drops the page", head + ".so man1/far.1\n", False),
        ("a quoted .so target drops the page", head + '.so "/etc/passwd"\n', False),
        ("an escape in a .so target drops the page", head + ".so \\*[f]\n", False),
        ("'so (the other control character) is read too", head + "'so /etc/passwd\n", False),
        (".nx to a file out of the root drops the page", head + ".nx /etc/passwd\n", False),
        (".cf and .trf out of the root drop the page", head + ".cf /etc/passwd\n.trf /etc/hosts\n", False),
        (".mso with a path drops the page", head + ".mso /tmp/evil.tmac\n", False),
        (".mso with a plain macro name is kept", head + ".mso an-ext.tmac\n", True),
        ("a new control character (.cc) drops the page", head + ".cc #\n#so /etc/passwd\n", False),
        ("a renamed .so (.rn) drops the page", head + ".rn so xx\n.xx /etc/passwd\n", False),
        ("a comment naming .so is not a request", head + ".\\\" .so /etc/passwd\n", True),
        ("a .so split by a backslash-newline drops the page", head + ".s\\\no /etc/passwd\n", False),
    )
    for i, (why, body, kept) in enumerate(cases):
        page = os.path.join(root, "man1", "case%d.1" % i)
        write(page, body)
        got = intake.resolve(page, root)
        check("resolve: " + why, (got[0] is not None) == kept, got)
    lead = os.path.join(root, "man1", "lead.1")
    write(lead, ".so man1/case2.1\n")                   # a leading .so to a page with a bad one mid-page
    check("resolve: a leading .so onto a page whose own .so leaves the root drops it",
          intake.resolve(lead, root) == (None, None))


def test_owners_clean():
    """Owners._xbps, Owners._rpm and _Build._xcode find their program on
    the absolute PATH (a relative entry is someone else's directory) and
    run it in the one clean environment, never the caller's."""
    good = os.path.join(T, "own-bin")
    rel = os.path.join(T, "own-rel")
    target = os.path.join(BIN, "nomanual")
    # the machine's xbps-query answers only in the clean environment: a
    # caller's variable reaching it answers nothing
    prog(os.path.join(good, "xbps-query"),
         "#!/bin/sh\n[ -n \"$SPARK_OWNERS_LEAK\" ] && exit 3\n"
         "case \"$1\" in -l) echo 'ii fxpkg-1.0_1  The fixture package' ;;\n"
         "-o) echo 'fxpkg-1.0_1: %s (regular file)' ;; esac\n" % target)
    prog(os.path.join(good, "xcode-select"), "#!/bin/sh\n[ -n \"$SPARK_OWNERS_LEAK\" ] && exit 3\nexit 0\n")
    prog(os.path.join(rel, "xbps-query"), "#!/bin/sh\necho 'ii planted-1_1  planted'\n"
         "echo 'planted-1_1: %s (regular file)'\n" % target)
    prog(os.path.join(rel, "xcode-select"), "#!/bin/sh\nexit 0\n")
    # rpm the same way: -qa's two transcripts, by the query format asked
    prog(os.path.join(good, "rpm"),
         "#!/bin/sh\n[ -n \"$SPARK_OWNERS_LEAK\" ] && exit 3\n"
         "case \"$3\" in '['*) printf 'fxrpm\\t%s\\n' ;; *) printf 'fxrpm\\tThe rpm fixture package\\n' ;; esac\n" % target)
    prog(os.path.join(rel, "rpm"), "#!/bin/sh\nprintf 'planted\\t%s\\n'\n" % target)
    saved = (intake.DPKG_INFO, intake.PACMAN_LOCAL, intake.XBPS_DB, os.environ.get("PATH", ""), os.getcwd())
    saved_rpm = (intake.RPM_DB, intake.RPM_DB_OLD)
    intake.DPKG_INFO, intake.PACMAN_LOCAL, intake.XBPS_DB = (os.path.join(T, "no-dpkg"), os.path.join(T, "no-pacman"),
                                                             os.path.join(T, "own-xbps"))
    os.makedirs(intake.XBPS_DB, exist_ok=True)
    try:
        os.chdir(T)
        os.environ["SPARK_OWNERS_LEAK"] = "1"
        os.environ["PATH"] = "own-rel" + os.pathsep + good
        got = intake.Owners({target}).of(target)
        b = intake._Build(os.path.join(T, "store-own"), 5)
        xc = b._xcode()
        empty = os.path.join(T, "own-empty")
        os.makedirs(empty, exist_ok=True)
        os.environ["PATH"] = "own-rel" + os.pathsep + empty
        got_rel = intake.Owners({target}).of(target)
        xc_rel = intake._Build(os.path.join(T, "store-own"), 5)._xcode()
        # no xbps database, an rpm one: the rpm arm answers, the same two ways
        intake.XBPS_DB = os.path.join(T, "no-xbps")
        intake.RPM_DB, intake.RPM_DB_OLD = os.path.join(T, "own-rpm"), os.path.join(T, "no-rpm")
        os.makedirs(intake.RPM_DB, exist_ok=True)
        os.environ["PATH"] = "own-rel" + os.pathsep + good
        got_rpm = intake.Owners({target}).of(target)
        os.environ["PATH"] = "own-rel" + os.pathsep + empty
        got_rpm_rel = intake.Owners({target}).of(target)
    finally:
        intake.DPKG_INFO, intake.PACMAN_LOCAL, intake.XBPS_DB = saved[:3]
        intake.RPM_DB, intake.RPM_DB_OLD = saved_rpm
        os.environ["PATH"] = saved[3]
        os.environ.pop("SPARK_OWNERS_LEAK", None)
        os.chdir(saved[4])
    check("Owners._xbps: xbps-query from the absolute PATH, in the clean environment (the caller's variable never "
          "reaches it)", got == ("xbps:fxpkg", "The fixture package"), got)
    check("Owners._xbps: an xbps-query on a relative PATH entry is never run", got_rel == ("local", ""), got_rel)
    check("Owners._rpm: rpm from the absolute PATH, in the clean environment, names the owner and its summary",
          got_rpm == ("rpm:fxrpm", "The rpm fixture package"), got_rpm)
    check("Owners._rpm: an rpm on a relative PATH entry is never run", got_rpm_rel == ("local", ""), got_rpm_rel)
    check("_Build._xcode: xcode-select from the absolute PATH, in the clean environment; a relative entry's is not run",
          xc is True and xc_rel is False, (xc, xc_rel))


def test_seam_banner():
    """Every SPARK_KNOWLEDGE_* seam that is set says so once on stderr,
    the way SPARK_KNOWLEDGE_SNAPSHOT does; none set, nothing is said."""
    code = ("from spark import intake\n"
            "intake.program_dirs(); intake.program_dirs(); intake.man_dirs([]); intake.app_dirs()\n"
            "intake._know_dir(); intake._sources(); intake.service_dirs()\n")
    base = {k: v for k, v in os.environ.items() if not k.startswith("SPARK_KNOWLEDGE_")}
    base["PYTHONPATH"] = LIB
    seams = {"SPARK_KNOWLEDGE_PATH": BIN, "SPARK_KNOWLEDGE_MANPATH": MAN, "SPARK_KNOWLEDGE_APPS": APPS,
             "SPARK_KNOWLEDGE_DIR": STORE, "SPARK_KNOWLEDGE_SOURCES": "programs",
             "SPARK_KNOWLEDGE_SERVICES": os.path.join(T, "svc")}
    p = subprocess.run([sys.executable, "-c", code], env=dict(base, **seams), capture_output=True, text=True, timeout=60)
    lines = p.stderr.splitlines()
    check("seams: each one set is said once on stderr, named, as a test seam",
          p.returncode == 0 and len(lines) == len(seams)
          and all(sum(1 for l in lines if l.startswith("spark: %s=" % k)) == 1 for k in seams)
          and all(l.endswith("-- a test seam: the knowledge index follows it instead of this machine") for l in lines),
          p.stderr)
    p = subprocess.run([sys.executable, "-c", code], env=base, capture_output=True, text=True, timeout=60)
    check("seams: none set, nothing is said", p.returncode == 0 and "SPARK_KNOWLEDGE" not in p.stderr, p.stderr)
    b = subprocess.run([sys.executable, "-c", "from spark import intake\n"
                        "b = intake._Build(%r, 5); b._sandbox_state(); b._sandbox_state()\n" % os.path.join(T, "sb")],
                       env=dict(base, SPARK_KNOWLEDGE_SANDBOX="none"), capture_output=True, text=True, timeout=60)
    check("seams: SPARK_KNOWLEDGE_SANDBOX is said once too", b.stderr.count("SPARK_KNOWLEDGE_SANDBOX=none") == 1
          or os.geteuid() == 0, b.stderr)


def test_services():
    """The services source: runit's /etc/sv and /var/service, systemd's
    unit dirs (an alias, a mask, a template, the *.wants links) and
    launchd's plists, read under SPARK_KNOWLEDGE_SERVICES's root -- one
    entry "service NAME" each, the manager, the state and the program it
    starts in its words, nothing asked of a daemon; a service enabled
    later makes the store stale; the evidence names sshd when a question
    about the ssh service asks on a machine that calls it sshd."""
    svc = os.path.join(T, "svc")
    j = os.path.join
    write(j(svc, "etc", "sv", "sshd", "run"), "#!/bin/sh\nssh-keygen -A >/dev/null 2>&1\nexec /usr/bin/sshd -D $OPTS\n", 0o755)
    write(j(svc, "etc", "sv", "dhcpcd", "run"), "#!/bin/sh\nexec 2>&1\nexec chpst -u fx dhcpcd -B\n", 0o755)
    write(j(svc, "etc", "sv", "norun", "conf"), "OPTS=\n")               # no run script: not a service
    os.makedirs(j(svc, "var", "service"))
    os.symlink(j(svc, "etc", "sv", "sshd"), j(svc, "var", "service", "sshd"))
    units = j(svc, "usr", "lib", "systemd", "system")
    write(j(units, "ssh.service"), "[Unit]\nDescription=OpenBSD Secure Shell server\n\n[Service]\n"
          "ExecStart=/usr/sbin/sshd -D $SSHD_OPTS\n")
    write(j(units, "cron.service"), "[Unit]\nDescription=Regular background program processing daemon %s\n"
          "[Service]\nExecStart=-/usr/sbin/cron -f\n" % GH)                   # spark:allow-secret
    write(j(units, "getty@.service"), "[Service]\nExecStart=-/sbin/agetty %I\n")
    write(j(units, "bluetooth.service"), "[Service]\nExecStart=/usr/libexec/bluetooth/bluetoothd\n")
    etc = j(svc, "etc", "systemd", "system")
    os.makedirs(j(etc, "multi-user.target.wants"))
    os.symlink(j(units, "ssh.service"), j(etc, "sshd.service"))            # an alias
    os.symlink("/dev/null", j(etc, "bluetooth.service"))                   # masked
    os.symlink(j(units, "ssh.service"), j(etc, "multi-user.target.wants", "ssh.service"))
    write(j(svc, "Library", "LaunchDaemons", "org.example.fixd.plist"),
          plistlib.dumps({"Label": "org.example.fixd", "ProgramArguments": ["/usr/local/libexec/fixd", "--fg"],
                          "Disabled": True}))
    write(j(svc, "home", "Library", "LaunchAgents", "homebrew.mxcl.fixdb-14.plist"),
          plistlib.dumps({"Label": "homebrew.mxcl.fixdb-14", "Program": "/opt/homebrew/opt/fixdb-14/bin/fixdb"}))
    store = j(T, "store-svc")
    keep = {k: os.environ.get(k) for k in ("SPARK_KNOWLEDGE_SOURCES", "SPARK_KNOWLEDGE_DIR", "SPARK_KNOWLEDGE_SERVICES")}
    os.environ.update(SPARK_KNOWLEDGE_SOURCES="services", SPARK_KNOWLEDGE_DIR=store, SPARK_KNOWLEDGE_SERVICES=svc)
    try:
        t0 = time.monotonic()
        (counts, built, stale, _sk), _t = build()
        s = intake.LocalStore()
        names = sorted(n for n in s.names())
        check("services: one entry each, `service NAME`, a template and a dir with no run script left out",
              names == ["service bluetooth", "service cron", "service dhcpcd", "service homebrew.mxcl.fixdb-14",
                        "service org.example.fixd", "service ssh", "service sshd"]
              and counts.get("service") == 7 and not stale, (names, counts))
        what = {n[len("service "):]: (s.entry(n).what if s.entry(n) else "") for n in names}
        check("services: runit -- enabled where /var/service links it, and the program it starts",
              what["sshd"] == "a runit service, enabled at boot, which starts sshd"
              and what["dhcpcd"] == "a runit service, not enabled, which starts dhcpcd",
              (what["sshd"], what["dhcpcd"]))
        check("services: systemd -- the unit's name, enabled by a *.wants link, its alias, its ExecStart, "
              "its Description", what["ssh"] == "a systemd service (ssh.service), enabled at boot, "
              "also named sshd, which starts sshd -- OpenBSD Secure Shell server", what["ssh"])
        check("services: systemd -- a link to /dev/null is masked; ExecStart's - prefix is not the program",
              what["bluetooth"] == "a systemd service (bluetooth.service), masked"
              and "which starts cron" in what["cron"] and "not enabled at boot" in what["cron"],
              (what["bluetooth"], what["cron"]))
        check("services: a secret shape in a unit's Description is held, never stored",
              GH not in what["cron"] and "[held]" in what["cron"], what["cron"])
        check("services: launchd -- a daemon and an agent by their plist, Disabled said, the program it starts",
              what["org.example.fixd"] == "a launchd daemon, disabled by default, which starts fixd"
              and what["homebrew.mxcl.fixdb-14"] == "a launchd agent, which starts fixdb",
              (what["org.example.fixd"], what["homebrew.mxcl.fixdb-14"]))
        raw = "".join(open(j(store, "entries", f), encoding="utf-8").read() for f in os.listdir(j(store, "entries")))
        check("services: no path of the machine's (the fixture root, the home) in an entry", svc not in raw
              and T not in raw, raw[:200])
        # the evidence: a question that names a service the way a habit
        # does (dhcp) finds the name this machine's init knows (dhcpcd);
        # "service" is what opens the bridge
        from spark import grounding
        ev = grounding.evidence("restart the dhcp service", (), s)
        check("services: `restart the dhcp service` -- the Reference names dhcpcd, a runit service",
              ev.names[:1] == ("service dhcpcd",) and "| dhcpcd -- a runit service, not enabled" in ev.text, ev.text)
        ev = grounding.evidence("restart the ssh service", (), s)
        check("services: `restart the ssh service` -- the unit named ssh, which says it is also sshd",
              "| ssh -- a systemd service (ssh.service), enabled at boot, also named sshd" in ev.text,
              ev.text)
        idx = grounding._index(s)
        check("services: the bridge opens only for a question that says service, a letter or two short of a name",
              grounding._bridged(idx, grounding.words("restart the ssh service")) == ["sshd"]
              and grounding._bridged(idx, grounding.words("restart ssh")) == []
              and grounding._bridged(idx, grounding.words("restart the s service")) == [], idx and idx.names)
        # enabling a service moves the stamp: the store is stale until the
        # next refresh, which reads it enabled
        check("services: fresh after the build", intake.fresh())
        time.sleep(0.02)
        os.symlink(j(svc, "etc", "sv", "dhcpcd"), j(svc, "var", "service", "dhcpcd"))
        stale_after = not intake.fresh()
        build()
        d = intake.LocalStore().entry("service dhcpcd")
        check("services: a service enabled later makes the store stale; the next refresh reads it enabled",
              stale_after and d and "enabled at boot" in d.what, (stale_after, d))
        check("services: the scan reads the dirs in a blink (%.2f s)" % (time.monotonic() - t0),
              time.monotonic() - t0 < 5)
    finally:
        for k, v in keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check("services: _started -- the service's own name first, else an absolute path, never an option or "
          "an assignment", intake._started(["chpst", "-u", "x", "dhcpcd", "-B"], "dhcpcd") == "dhcpcd"
          and intake._started(["-/usr/sbin/cron", "-f"], "cron") == "cron"
          and intake._started(["FOO=1", "/usr/bin/tool", "--x"], "other") == "tool"
          and intake._started(["2>&1"], "x") == "")


def main():
    fixture()
    for t in (test_words, test_parsers, test_commands, test_judged_commands, test_owners, test_build, test_fingerprint,
              test_help_contained, test_waiting,
              test_spark_cut, test_spark_top_help_retry, test_app_dirs, test_lock,
              test_missing_store, test_spark_and_row, test_real_contained, test_includes, test_owners_clean,
              test_seam_banner, test_services):
        try:
            t()
        except Exception as e:
            global FAILED
            FAILED += 1
            import traceback
            traceback.print_exc()
            print("FAIL %s crashed: %s" % (t.__name__, e))
    if SKIPPED:
        print("%d skipped: %s" % (len(SKIPPED), "; ".join(SKIPPED)))
    if FAILED:
        print("%d failed" % FAILED)
        return 1
    print("all ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(T, ignore_errors=True)
