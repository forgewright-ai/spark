#!/bin/sh
# spark bootstrap.sh -- set this machine up for spark. Safe to run again:
# an apply run prints only what it changed and what needs you.
#
#   ./bootstrap.sh                 apply (sudo only when a step needs root)
#   ./bootstrap.sh --dry-run       show what would change; never sudo
#   ./bootstrap.sh --verbose       every row, not only what changed
#   ./bootstrap.sh --list-packages the packages this machine needs
#   ./bootstrap.sh --list-tools    path<TAB>name of each tool on PATH
#   ./bootstrap.sh --list-models   the models, and which ones fit
#   ./bootstrap.sh --fetch U D S   download U to D, check its sha256 S
#
# Rows (contract 1):  ok | would | skip | todo   <what>   <why>
#   ok     done                     would  a dry run: would do it
#   skip   not for this machine     todo   needs you
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
. "$REPO/lib/env.sh"
OS=$(uname -s)
ARCH=$(uname -m)
MODE=apply
VERBOSE=0
usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
case ${1:-} in
    --dry-run) MODE=dry ;;
    --verbose|-v) VERBOSE=1 ;;
    --list-tools) printf 'bin/spark\tspark\nbin/explain\texplain\nbin/spark\tsk\nbin/spark\tfsk\n'; exit 0 ;;
    --list-packages|--list-models) MODE=${1#--list-} ;;
    # the download primitive on its own, so a failed download can be
    # rehearsed (spark check --chaos) without a machine to bootstrap
    --fetch) [ $# -eq 4 ] || usage 2; MODE=fetch; FETCH_ARGS_URL=$2; FETCH_ARGS_DEST=$3; FETCH_ARGS_SHA=$4 ;;
    -h|--help) usage ;;
    '') ;;
    *) usage 2 ;;
esac

# ---------------------------------------------------------------- packages
# Linux: the names live in distro/<id>.env (PKG_CORE PKG_ENGINE PKG_AI,
# plus PM PM_INSTALL PM_TARGET), one file per package family, loaded
# after site_load once distro() has said which. macOS needs nothing
# installed. The verbs that ask a package manager are pkg_installed,
# pkg_available and pkg_install below -- the one place that switches on PM.

# ------------------------------------------------------------ pinned bits
# Everything not packaged is pinned by version and sha256. An empty sha
# means "not pinned yet": the block skips with a notice, never guesses.
# Preserve credential source precedence for the decisions facts reads.
key_file_env=${SPARK_API_KEY_FILE:-}
key_origin_env=${SPARK_API_KEY_ORIGIN:-}
site_load
# Every decision is python's: lib/spark/facts.py answers from the same
# code the verbs use (distro, the build, WSL, memory, the engine home
# and flavour off engine.env, the model picks), printed as KEY=value
# and eval'd here -- one home, no sh twin. This file orchestrates: rows,
# package installs, downloads, file placement. python3 >= 3.9 is a
# prerequisite of the public path (get refuses without it; spark setup
# is python itself), so asking python is not a new requirement.
facts=$(SPARK_API_KEY_FILE="$key_file_env" SPARK_API_KEY_ORIGIN="$key_origin_env" \
    SPARK_OS=$OS SPARK_ARCH=$ARCH python3 "$REPO/lib/spark/facts.py") || {
    echo "! sk needs python3 3.9 or newer" >&2; exit 1; }
eval "$facts"
ENGINE_DIR="$SPARK_DATA_DIR/engine/$ENGINE_PIN_NAME"
# thin adapters over the facts: the names the rows below already speak
is_wsl() { [ "$IS_WSL" = 1 ]; }
# model_pick spark|ember: that role's row (name file url bytes sha256
# ram_gb), or nothing -- engine.chosen_rows decided it
model_pick() {
    if [ "${1:-spark}" = ember ]; then _row=$EMBER_PICK; else _row=$SPARK_PICK; fi
    [ -z "$_row" ] || printf '%s\n' "$_row"
}
# every model row (the list, then yours), trailing mark: - the list, u yours
model_rows_all() { [ -z "$MODEL_ROWS" ] || printf '%s\n' "$MODEL_ROWS"; }
# the package family and its names: brew on macOS; on Linux the distro's
# file (load_env sets only what the environment lacks, so a test may pin
# a group); an unknown Linux keeps PM empty and the packages row says so
PM=
[ -z "$DISTRO" ] || load_env "$REPO/distro/$DISTRO.env" || exit 1
: "${PM_INSTALL:=}" "${PM_TARGET:=}" "${PKG_CORE:=}" "${PKG_ENGINE:=}" "${PKG_AI:=}"
MODELS_DIR=${SPARK_MODELS_DIR:-$SPARK_DATA_DIR/models}
# one layer: the AI. The rc files stay yours (the rc row adds one line);
# an editor is an app's plugin (spark-micro). spark ships no tool of its
# own beyond the engine.
# a client: no model of its own and a peer answering (SITE_AI_MODEL=none +
# SITE_PEER_AI_URL; spark client URL). No engine and no units here -- the
# widget, the hook and the tokens are all a client needs
client=0; [ "$SITE_AI_MODEL" = none ] && [ -n "$SITE_PEER_AI_URL" ] && client=1
# The name a hint gives: sk, or where sk is another program, fsk or spark
SK=''
for name in sk fsk; do
    at=$(command -v "$name" 2>/dev/null) || at=''
    case $(readlink "$at" 2>/dev/null) in */bin/spark) at='' ;; esac
    [ -n "$at" ] || { SK=$name; break; }
done
SK=${SK:-spark}
CLIENT_OF="a client of $SITE_PEER_AI_URL ($SK client off ends it)"

# ------------------------------------------------------------- the lists
list_packages() {
    [ "$OS" != Darwin ] || return 0     # the mac core needs nothing installed
    [ -n "$DISTRO" ] || return 0        # an unknown family: no list (the packages row says so)
    set -- $PKG_CORE $PKG_ENGINE
    [ "$AI_BUILD" = vulkan ] && set -- "$@" $PKG_AI
    printf '%s\n' "$@"
}

list_models() {
    if [ "$client" = 1 ]; then
        # a client: never this machine's RAM as a budget; the rows alone
        # (spark model asks the peer's FORGE for its table)
        printf 'this machine is %s\n' "$CLIENT_OF"
        echo "nothing runs here (sk model on that machine)"
        model_rows_all | while read -r name file _url _bytes _sha ram src; do
            [ "$src" = - ] && src=' '
            printf ' %s %-20s %6s GB  %s\n' "$src" "$name" "$ram" "$file"
        done
        echo "u = yours"
        echo "? = GGUF terms unverified (Apache-2.0 base only)"
        return
    fi
    total=$MEM_GB; budget=$(( total * ${SITE_AI_BUDGET:-60} / 100 ))
    spick=$(model_pick spark | awk '{ print $1 }')
    epick=$(model_pick ember | awk '{ print $1 }')
    printf 'this machine: %s GB for models, budget %s GB (%s%%), %s\n' "$total" "$budget" "${SITE_AI_BUDGET:-60}" "$AI_BUILD"
    printf 'SITE_AI_MODEL=%s, SITE_EMBER_MODEL=%s\n' "$SITE_AI_MODEL" "$SITE_EMBER_MODEL"
    [ -z "$CAP_NOTE" ] || printf '%s\n' "$CAP_NOTE"
    model_rows_all | while read -r name file _url _bytes _sha ram src; do
        if [ "$ram" -le "$budget" ] || [ "$name" = "$spick" ]; then v=fits; else v="needs $ram GB"; fi
        mark=' '; [ "$name" = "$spick" ] && mark='*'; [ "$name" = "$epick" ] && mark='+'
        [ "$src" = - ] && src=' '
        printf '%s%s %-20s %6s GB  %s  %s\n' "$mark" "$src" "$name" "$ram" "$v" "$file"
    done
    echo "? = GGUF terms unverified (Apache-2.0 base only)"
    printf 'spark: %s\n' "${spick:-none}"
    printf 'ember: %s\n' "${epick:-none}"
    if [ -n "$spick" ]; then
        echo "* the prompt line, + the chat, u = yours"
    else
        echo "no model chosen (none, or nothing fits)"
        echo "u = yours"
    fi
}

case $MODE in
    packages) list_packages; exit 0 ;;
    models) list_models; exit 0 ;;
esac

# ------------------------------------------------------------------ rows
todo=0          # a dry run: what would change; an apply run: what it changed
needs=0         # the todo rows, what needs the user: an apply run counts them apart
acting=0        # the row about to print is a change, not a state already true
row() { [ "$1" != todo ] || needs=$((needs + 1)); printf '%-6s %-12s %s\n' "$1" "$2" "${3:-}"; }
# An apply run says what it CHANGED. A machine already converged has
# nothing to say, so it says nothing; --verbose (and --dry-run, which is
# the report `spark check` and install_test.sh read) print every row.
loud() { [ "$MODE" = dry ] || [ "$VERBOSE" = 1 ]; }
ok() {
    if loud || [ "$acting" = 1 ]; then row ok "$1" "${2:-}"; fi
    acting=0
}
skip() { if loud; then row skip "$1" "${2:-}"; fi; acting=0; }
need() {   # need WHAT WHY -- something must change; in apply mode the caller does it
    todo=$((todo + 1))
    if [ "$MODE" = dry ]; then row would "$1" "${2:-}"; return 1; fi
    acting=1
    return 0
}
as_root() {
    if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo "$@"; fi
}
made() {   # made STEP -- record a root-side change THIS bootstrap made, so
    # spark uninstall undoes only what spark did (state/made, one word a line)
    [ "$MODE" = dry ] && return 0
    mkdir -p "$SPARK_STATE_DIR" 2>/dev/null || true
    grep -qx "$1" "$SPARK_STATE_DIR/made" 2>/dev/null || echo "$1" >> "$SPARK_STATE_DIR/made"
}
# Record only the persistent masks and lid file we actually created.
# A replacement at the same path is someone else's setting.
power_mark() {
    TZ=UTC0 LC_ALL=C stat -c '%i-%z' "$1" 2>/dev/null | tr ' ' '_'
}
power_ours() {
    pm_stamp=$(power_mark "$1")
    [ -n "$pm_stamp" ] && grep -Fxq "power-$2-$pm_stamp" "$SPARK_STATE_DIR/made" 2>/dev/null
}
power_record() {
    pm_stamp=$(power_mark "$1")
    if [ -n "$pm_stamp" ]; then made "power-$2-$pm_stamp"
    else row todo "$2" "could not record this change; check the power settings"; fi
}
power_rows() {
    targets="sleep.target suspend.target hibernate.target hybrid-sleep.target"
    dropin=/etc/systemd/logind.conf.d/spark.conf
    lid=$(printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\n')
    if [ "$headless" = 1 ] && is_wsl; then row todo headless "WSL 2 stops with its last window -- use a Linux machine"; return; fi
    if [ "$headless" = 0 ] && [ "${SPARK_HEADLESS_UNDO:-}" != 1 ]; then
        skip sleep "a workstation"; return
    fi
    for target in $targets; do
        mask=/etc/systemd/system/$target
        current=$(systemctl is-enabled "$target" 2>/dev/null || true)
        if [ "$headless" = 1 ]; then
            if [ "$current" = masked ]; then ok sleep "$target masked"
            elif [ -e "$mask" ] || [ -L "$mask" ]; then row todo sleep "$target has a local setting; left in place"
            elif need sleep "systemctl mask $target (sudo)"; then
                as_root systemctl mask "$target" >/dev/null 2>&1
                if [ "$(readlink "$mask" 2>/dev/null)" = /dev/null ]; then
                    power_record "$mask" "$target"; ok sleep "$target masked"
                else row todo sleep "could not confirm the mask on $target"; fi
            fi
        elif [ "$(readlink "$mask" 2>/dev/null)" = /dev/null ] && power_ours "$mask" "$target"; then
            if need sleep "systemctl unmask $target (sudo)"; then
                as_root systemctl unmask "$target" >/dev/null 2>&1
                if [ -L "$mask" ]; then row todo sleep "could not confirm removal of the mask on $target"
                else ok sleep "$target unmasked"; fi
            fi
        elif [ "$current" = masked ]; then row skip sleep "$target still masked; no matching record"; fi
    done
    if [ -L "$dropin" ] || { [ -e "$dropin" ] && { [ ! -f "$dropin" ] || [ "$(cat "$dropin" 2>/dev/null)" != "$lid" ]; }; }; then
        row skip lid "other lid settings left in place"
        if [ "$headless" = 1 ]; then row todo lid "check $dropin"; fi
    elif [ "$headless" = 1 ]; then
        if [ -f "$dropin" ]; then ok lid "lid settings in place"
        elif need lid "write $dropin and reload logind (sudo)"; then
            as_root mkdir -p "$(dirname "$dropin")"
            printf '%s\n' "$lid" | as_root tee "$dropin" >/dev/null
            power_record "$dropin" lid
            if as_root systemctl kill -s HUP systemd-logind.service 2>/dev/null; then ok lid "lid settings written"
            else row todo lid "check logind or restart the computer"; fi
        fi
    elif [ -f "$dropin" ]; then
        if ! power_ours "$dropin" lid; then row skip lid "lid settings still in place; no matching record"
        elif need lid "remove $dropin and reload logind (sudo)"; then
            as_root rm -f "$dropin"
            if as_root systemctl kill -s HUP systemd-logind.service 2>/dev/null; then ok lid "sk lid settings removed"
            else row todo lid "check logind or restart the computer"; fi
        fi
    fi
}
root_pending() {
    # The root steps this apply would take, named as the dry run's rows
    # name them. A failed plan needs attention before any password.
    dry=$(sh "$REPO/bootstrap.sh" --dry-run) || return 1
    printf '%s\n' "$dry" | tail -1 | grep -qE '^(Nothing to do|[0-9]+ to do)$' || {
        echo "! setup plan incomplete -- run bootstrap.sh --dry-run" >&2
        return 1
    }
    printf '%s\n' "$dry" | awk '$1 == "would" && /[(]sudo/ && !seen[$2]++ { n[++k] = $2 }
        END { for (i = 1; i <= k; i++) printf "%s%s", n[i], (i == k ? "\n" : (i == k - 1 ? " and " : ", ")) }'
}
sudo_upfront() {
    # Ask once, here, before anything is touched. A run that stops at the
    # first root step has already changed things and springs a password
    # prompt on someone who thought the install was under way.
    #
    # Only where a prompt can be answered: at a terminal. Piped or over
    # ssh there is nobody to type, and demanding sudo there would break
    # every run that needed no root at all -- `spark update` on a
    # converged machine is exactly that.
    #
    # And only when a step needs root (#121): the dry run says which, and
    # the ask names them. With none, a user who has no sudo (a standard
    # account on a shared Mac) sets up all the same.
    [ "$MODE" = apply ] || return 0
    [ "$(id -u)" -ne 0 ] || return 0
    [ "$client" = 1 ] && return 0               # a client of a shared engine needs no root
    if command -v sudo >/dev/null 2>&1; then
        sudo -n true 2>/dev/null && return 0    # passwordless, or already cached
        [ -t 0 ] || return 0                    # nobody to ask: let the root step speak
    fi
    steps=$(root_pending) || exit 1
    [ -n "$steps" ] || return 0                 # no step needs root: nothing to ask
    if ! command -v sudo >/dev/null 2>&1; then
        echo "! sudo is needed for $steps, and there is none here -- setup stopped" >&2
        exit 1
    fi
    printf 'sk needs sudo once, now, for %s.\n' "$steps"
    if ! sudo -v; then
        if [ "${SPARK_UPDATING:-}" = 1 ]; then echo "! sudo denied -- setup stopped" >&2
        else echo "! no sudo -- nothing changed" >&2; fi
        exit 1
    fi
}
section() { if loud; then printf '\n== %s\n' "$1"; fi; }
stage() { [ "${SPARK_STAGES:-}" != 1 ] || echo "stage $1"; }   # setup draws a line for each
sha_ok() {   # sha_ok FILE SHA
    if [ "$OS" = Darwin ]; then shasum -a 256 "$1" | awk '{print $1}' | grep -qxF "$2"
    else sha256sum "$1" | awk '{print $1}' | grep -qxF "$2"; fi
}
fetch() {   # fetch URL DEST SHA  -- download, verify, or die
    # at a terminal: curl draws its progress bar
    # (a model is gigabytes -- minutes, not seconds); captured output
    # (spark model/ember filtering, CI) stays quiet as before.
    # PARTIAL is what the EXIT trap removes: a download that dies -- a
    # full disk, a cut LAN, a Ctrl-C, a bad sha -- leaves nothing behind,
    # least of all on the disk that was already full.
    # https only, redirects included: a pinned download never drops to http.
    PARTIAL=$2
    if [ -t 2 ]; then
        curl -fL --proto '=https' --proto-redir '=https' --retry 3 --progress-bar -o "$2" "$1" || fetch_died "$1"
    else
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "$2" "$1" || fetch_died "$1"
    fi
    sha_ok "$2" "$3" || { echo "! the download was damaged -- run it again" >&2; exit 1; }
    PARTIAL=
}
fetch_died() {
    echo "! could not download $1" >&2
    exit 1
}
login_shell() {   # the login shell, as a path: $SHELL, else the passwd entry
    s=${SHELL:-}
    if [ -z "$s" ]; then
        if [ "$OS" = Darwin ]; then s=$(dscl . -read "/Users/$(id -un)" UserShell 2>/dev/null | awk '{ print $2 }')
        else s=$(getent passwd "$(id -un)" 2>/dev/null | cut -d: -f7); fi
    fi
    printf '%s\n' "${s:-sh}"
}

TMP=$(mktemp -d)
PARTIAL=
trap 'rm -rf "$TMP"; [ -z "$PARTIAL" ] || rm -f "$PARTIAL"' EXIT
if [ "$MODE" = fetch ]; then
    fetch "$FETCH_ARGS_URL" "$FETCH_ARGS_DEST" "$FETCH_ARGS_SHA"
    exit 0
fi
sudo_upfront
lifecycle() {
    SPARK_OS=$OS python3 -I -B -c '
import sys
sys.path.insert(0, sys.argv.pop(1))
from spark.lifecycle import main
main(sys.argv[1:])
' "$REPO/lib" "$@"
}
policy=$(lifecycle activation "$MODE" "$TMP/user-manager")
if [ "$policy" = held ]; then
    row skip migration "inactive servers stay off -- $SK serve on to start; check SPARK_SERVE_HOST first"
    if [ "$MODE" = apply ]; then
        [ "${SPARK_SERVICE:-auto}" != auto ] || unset SPARK_SERVICE
        [ "${SPARK_FORGE:-auto}" = off ] || unset SPARK_FORGE
        site_load
    else
        SPARK_SERVICE=none; SPARK_FORGE=off
    fi
fi
if loud; then printf 'sk bootstrap | %s %s | %s\n' "$OS" "$ARCH" "$MODE"; fi

# =============================================================== 1. site
section site
seed_env() {  # row target template: no lock or permission change on a dry run
    if [ "$MODE" = dry ]; then
        if [ ! -e "$2" ] && [ ! -L "$2" ]; then
            need "$1" "create $2 from ${3##*/}" || true
        elif [ ! -f "$2" ] || [ -L "$2" ]; then
            row todo "$1" "$2 is not a regular settings file"
        elif [ "$1" = site ]; then
            ok "$1" "$2"
        fi
        return 0
    fi
    # The caller's cwd and Python environment are not part of this checkout.
    seeded=$(python3 -I -B -c '
import sys
sys.path.insert(0, sys.argv[1])
from spark.site import set_keys
if set_keys(_file=sys.argv[2], _seed=sys.argv[3], _quiet=True):
    print("created")
' "$REPO/lib" "$2" "$3")
    if [ "$seeded" = created ]; then
        need "$1" "create $2 from ${3##*/}"
        ok "$1" "created"
    elif [ "$1" = site ]; then
        ok "$1" "$2"
    fi
}
seed_env site "$SPARK_CONFIG_DIR/site.env" "$REPO/site.env.example"
# spark.env: optional, every key a default -- but a documented file beats an empty one
seed_env spark.env "$SPARK_CONFIG_DIR/spark.env" "$REPO/home/.config/spark/spark.env.example"
ok name "$SITE_NAME  (user $SITE_USER)"
pick=$(model_pick spark | awk '{ print $1 " (" $6 " GB)" }')
case $SITE_AI_MODEL in
    none) ok model "none ($SK model NAME picks one)" ;;
    *) [ -n "$pick" ] && ok model "$SITE_AI_MODEL -> $pick" || row todo model "no model $SITE_AI_MODEL that fits $MEM_GB GB -- spark model list" ;;
esac
epick=$(model_pick ember | awk '{ print $1 " (" $6 " GB)" }')
if [ -z "$pick" ] && [ "$SITE_EMBER_MODEL" != none ]; then ok ember "no chat model without a model"
else case $SITE_EMBER_MODEL in
    none) ok ember "none" ;;
    auto) [ -n "$epick" ] && ok ember "auto -> $epick" || ok ember "auto: none fits beside the model" ;;
    *) [ -n "$epick" ] && ok ember "$SITE_EMBER_MODEL -> $epick" || row todo ember "no chat model $SITE_EMBER_MODEL -- spark model --chat list" ;;
esac; fi

# ============================================================ 2. identity
section identity
if [ "$client" = 1 ] && [ "$SITE_SET_HOSTNAME" = yes ]; then
    skip hostname "a client: the name stays"
elif [ "$SITE_SET_HOSTNAME" = yes ]; then
    # read and set by what is present, never by family: hostname is not in
    # every base (uname -n is POSIX), hostnamectl is systemd's -- without it
    # the name is /etc/hostname's at boot and the kernel's now
    if [ "$(hostname -s 2>/dev/null || hostname 2>/dev/null || uname -n)" = "$SITE_NAME" ]; then
        ok hostname "$SITE_NAME"
    elif need hostname "set to $SITE_NAME (sudo)"; then
        if [ "$OS" = Darwin ]; then
            for k in LocalHostName ComputerName HostName; do as_root scutil --set $k "$SITE_NAME"; done
        elif command -v hostnamectl >/dev/null 2>&1; then
            as_root hostnamectl set-hostname "$SITE_NAME"
        else
            printf '%s\n' "$SITE_NAME" | as_root tee /etc/hostname >/dev/null
            as_root sysctl -qw kernel.hostname="$SITE_NAME" 2>/dev/null || true
        fi
        ok hostname "$SITE_NAME"
    fi
else
    skip hostname "SITE_SET_HOSTNAME=no"
fi

# ============================================================ 3. packages
# the three questions a package manager is asked, switched once on PM
# (lib/spark packages.py is the python twin: the packages check row and
# spark uninstall ask the same way). A new family is one arm in each.
pkg_installed() {
    case $PM in
        apt) dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'install ok installed' ;;
        pacman) pacman -Qq "$1" >/dev/null 2>&1 ;;
        xbps) xbps-query -p pkgver "$1" >/dev/null 2>&1 ;;
        # rpm counts a provider: python3 is python313's capability on
        # Tumbleweed, curl another package's on some Fedora images
        dnf|zypper) rpm -q --whatprovides "$1" >/dev/null 2>&1 ;;
        *) return 1 ;;
    esac
}
pkg_available() {
    case $PM in
        apt) LC_ALL=C apt-cache policy "$1" 2>/dev/null | grep -q 'Candidate: [^(]' ;;
        pacman) pacman -Sp "$1" >/dev/null 2>&1 ;;
        xbps) xbps-query -R -p pkgver "$1" >/dev/null 2>&1 ;;
        dnf) dnf -q repoquery --whatprovides "$1" 2>/dev/null | grep -q . ;;
        zypper) zypper --non-interactive --no-refresh search --match-exact --provides "$1" >/dev/null 2>&1 ;;
        *) return 1 ;;
    esac
}
pkg_install() {   # pkg_install NAME... -- as root, the manager's own way
    case $PM in
        apt) as_root apt-get update -qq && as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@" ;;
        pacman) as_root pacman -S --needed --noconfirm "$@" ;;      # never -Sy alone: a rolling distro forbids the partial upgrade
        xbps) as_root xbps-install -Sy "$@" ;;                     # -S syncs the index; a stale xbps refuses (the todo below)
        dnf) as_root dnf install -y "$@" ;;                        # dnf refreshes its own index when it is old
        zypper) as_root zypper --non-interactive install "$@" ;;   # the same: zypper refreshes first
        *) return 1 ;;
    esac
}
section packages
stage packages
if [ "$client" = 1 ]; then
    skip packages "a client: nothing to install"
elif [ "$OS" = Darwin ]; then
    ok packages "nothing to install"
elif [ -z "$PM" ]; then
    row todo packages "no package list for $(sed -n 's/^PRETTY_NAME=//p' "${SPARK_OS_RELEASE:-/etc/os-release}" 2>/dev/null | tr -d '"') -- install git curl python3 and libgomp by hand"
else
    missing=''; absent=''; installed=0
    for p in $(list_packages); do
        if pkg_installed "$p"; then installed=$((installed + 1)); continue; fi
        if pkg_available "$p"; then missing="$missing $p"; else absent="$absent $p"; fi
    done
    if [ -n "$absent" ]; then
        if [ "$PM" = apt ]; then
            row todo packages "$installed installed; no apt candidate:$absent -- check sources and run sudo apt-get update"
            if [ "$MODE" = apply ]; then echo "! packages unavailable:$absent" >&2; exit 1; fi
        else
            skip packages "not in this $PM:$absent (sk targets $PM_TARGET)"
        fi
    fi
    if [ -z "$missing" ]; then
        [ -n "$absent" ] || ok packages "$installed packages installed"
    elif need packages "install:$missing (sudo)"; then
        # shellcheck disable=SC2086
        if pkg_install $missing > "$TMP/pkg.log" 2>&1; then
            if [ "$PM" = apt ]; then
                for p in $missing; do
                    if ! pkg_installed "$p"; then
                        echo "! $p still missing after apt install -- check dpkg" >&2; exit 1
                    fi
                done
            fi
            ok packages "installed:$missing"
        elif [ "$PM" = pacman ]; then
            # the sync database is stale, most often: the fix is the full
            # upgrade, the user's to run (spark never -Sy's alone)
            row todo packages "pacman could not install:$missing -- sudo pacman -Syu, then $SK update"
        elif [ "$PM" = xbps ]; then
            # xbps itself is behind, most often (a rolling distro refuses
            # every install until it is current): the full upgrade is the fix
            row todo packages "xbps could not install:$missing -- sudo xbps-install -Su, then $SK update"
        elif [ "$PM" = dnf ]; then
            # a mirror's index moved under the cached one, most often: the
            # refreshed upgrade is the fix, the user's to run
            row todo packages "dnf could not install:$missing -- sudo dnf upgrade --refresh, then $SK update"
        elif [ "$PM" = zypper ]; then
            # a rolling distro: the repositories moved past this machine,
            # most often, and the full upgrade (dup, never up) is the fix
            row todo packages "zypper could not install:$missing -- sudo zypper dup, then $SK update"
        else
            tail -20 "$TMP/pkg.log"; echo "! $PM install failed:$missing" >&2; exit 1
        fi
    fi
fi

# ============================================================== 4. pinned
section pinned
stage model
# llama.cpp engine: the pinned release tarball on both OSes (the AI layer,
# always). A build of your own in SPARK_ENGINE_DIR wins; the tarball is
# never fetched over it. The extracted dir carries a one-line `flavour`
# file so `spark check`'s engine row can name it.
have=$(cat "$ENGINE_DIR/flavour" 2>/dev/null || true)
if [ -z "$have" ] && [ -x "$ENGINE_DIR/llama-server" ] && [ -n "$ENGINE_FLAVOUR" ]; then
    # a dir from before the flavour file existed: name it now by what is in
    # it -- the Linux vulkan build ships libggml-vulkan.so (dry-run too: a
    # one-line note beside a binary that is already there is not a change)
    have=$ENGINE_FLAVOUR
    if [ "$OS" = Linux ]; then
        if ls "$ENGINE_DIR"/libggml-vulkan.so* >/dev/null 2>&1; then have="ubuntu-vulkan-${ENGINE_FLAVOUR##*-}"; else have="ubuntu-${ENGINE_FLAVOUR##*-}"; fi
    fi
    # named in memory either way; the note lands on disk only in an apply
    # run -- a dry run changes nothing, one-line note or not
    [ "$MODE" = dry ] || echo "$have" > "$ENGINE_DIR/flavour"
fi
if [ "$client" = 1 ]; then
    skip engine "$CLIENT_OF"
elif [ "$SITE_AI_MODEL" = none ]; then
    # no model chosen, no peer either: nothing to run the engine for --
    # spark model NAME brings it (a client never gets one, see above)
    skip engine "no model chosen -- $SK model NAME"
elif [ -n "${SPARK_ENGINE_DIR:-}" ] && [ -x "$SPARK_ENGINE_DIR/llama-server" ]; then
    ok engine "your build in $SPARK_ENGINE_DIR"
elif [ -x "$ENGINE_DIR/llama-server" ] && { [ -z "$ENGINE_SHA" ] || [ "$have" = "$ENGINE_FLAVOUR" ]; }; then
    ok engine "llama.cpp $LLAMA_VERSION $have"
elif [ -z "$ENGINE_SHA" ]; then
    # no pin for this OS/arch/build: a llama-server this machine already
    # has (facts: ENGINE_HOME probed PATH and the system dirs) is used
    # rather than refused; where a pin exists it is still installed and
    # still wins, so an existing build is never a silent unpin
    if [ -x "$ENGINE_HOME/llama-server" ]; then
        ok engine "your llama-server ($ENGINE_HOME)"
    else
        skip engine "no engine download for $OS/$ARCH ($AI_BUILD) -- SPARK_ENGINE_DIR names your own"
    fi
elif need engine "install llama.cpp $LLAMA_VERSION $ENGINE_FLAVOUR$([ -z "$have" ] || echo " (replaces $have)")"; then
    fetch "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA_VERSION/llama-$LLAMA_VERSION-bin-$ENGINE_FLAVOUR.tar.gz" "$TMP/llama.tgz" "$ENGINE_SHA"
    rm -rf "$ENGINE_DIR"
    mkdir -p "$ENGINE_DIR"
    tar -xzf "$TMP/llama.tgz" -C "$ENGINE_DIR" --strip-components=1
    echo "$ENGINE_FLAVOUR" > "$ENGINE_DIR/flavour"
    # macOS Gatekeeper: a curl download carries no quarantine flag, but if
    # one is there the unsigned binaries would be refused; clear it, no sudo
    if [ "$OS" = Darwin ]; then xattr -dr com.apple.quarantine "$ENGINE_DIR" 2>/dev/null || true; fi
    ok engine "llama.cpp $LLAMA_VERSION $ENGINE_FLAVOUR"
fi
# older pins beside the current one: each is ~1 GB nobody runs any more
case $ENGINE_DIR in
    */llama.cpp-b*)
        old_pins=''
        for d in "$(dirname "$ENGINE_DIR")"/llama.cpp-b*; do
            [ -d "$d" ] && [ "$d" != "$ENGINE_DIR" ] && old_pins="$old_pins $d"
        done
        if [ -n "$old_pins" ]; then
            if need engine-old "remove older engine pins:$old_pins"; then
                # shellcheck disable=SC2086
                rm -rf $old_pins
                ok engine-old "older pins removed:$old_pins"
            fi
        fi ;;
esac
# the models, one per role (both OSes): each pick's six fields become $1..$6
for role in spark ember; do
    if [ "$role" = spark ]; then rname=model; choice=$SITE_AI_MODEL; else rname=ember; choice=$SITE_EMBER_MODEL; fi
    # shellcheck disable=SC2046
    set -- $(model_pick "$role")
    if [ "$choice" = none ]; then
        [ "$role" = spark ] && skip model "SITE_AI_MODEL=none" || skip ember "SITE_EMBER_MODEL=none"
    elif [ "$role" = ember ] && [ -z "$(model_pick spark)" ]; then
        skip ember "no chat model without a model"
    elif [ $# -lt 6 ]; then
        skip "$rname" "nothing chosen"
    elif [ -f "$MODELS_DIR/$2" ]; then
        ok "$rname" "$1"
    elif need "$rname" "download $1 ($(( $4 / 1048576 )) MB)"; then
        mkdir -p "$MODELS_DIR"
        fetch "$3" "$MODELS_DIR/$2.part" "$5"
        mv "$MODELS_DIR/$2.part" "$MODELS_DIR/$2"
        ok "$rname" "$1"
    fi
done

# =============================================================== 5. token
section token
stage settings
tok=$LOCAL_TOKEN_FILE
if [ -s "$tok" ]; then
    ok token "$tok"
elif [ "$client" = 1 ]; then
    # a client serves nothing, so it has no key to mint: a random one
    # would only ride to a server that never issued it
    skip token "a client needs no key of its own"
elif need token "create $tok"; then
    mkdir -p "$(dirname "$tok")"; chmod 0700 "$SPARK_STATE_DIR" 2>/dev/null || true
    umask 077
    python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$tok"
    umask 022
    ok token "created"
fi

# ================================================================ 6. dirs
section dirs
# a new user's machine gets no folder it did not ask for: the models,
# the bin and the state dirs are spark's own (no projects folder)
for d in "$MODELS_DIR" "$HOME/.local/bin" "$SPARK_STATE_DIR"; do
    if [ -d "$d" ]; then ok dir "$d"
    elif need dir "mkdir $d"; then mkdir -p "$d"; ok dir "$d"; fi
done
[ ! -d "$SPARK_STATE_DIR" ] || chmod 0700 "$SPARK_STATE_DIR"

# ============================================================= 7. configs
section configs
if [ "$MODE" = dry ]; then out=$(sh "$REPO/install.sh" --dry-run); else out=$(sh "$REPO/install.sh"); fi
printf '%s\n' "$out" | grep -v '^ok ' | grep -vE '^(Nothing to do|[0-9]+ to do)$' | sed 's/^/       /' || true
if [ "$MODE" = dry ]; then n=$(printf '%s\n' "$out" | grep -c '^would' || true)
else n=$(printf '%s\n' "$out" | grep -cE '^(link|render|back up) ' || true); fi
todo=$((todo + n))
ok configs "$(printf '%s\n' "$out" | tail -1)"
# micro's plugin left this repository in v1.10 (github.com/forgewright-ai/
# spark-micro): the links an older install.sh made under ~/.config/micro
# now dangle into this tree. Hand them back once (bindings.json from its
# .bak, or gone); a machine without them has nothing to do here.
mplug="$HOME/.config/micro/plug/spark"
old_plug=0
if [ -L "$mplug/spark.lua" ]; then case $(readlink "$mplug/spark.lua") in "$REPO"/*) old_plug=1 ;; esac; fi
if [ "$old_plug" = 1 ] && need micro "the plugin moved to github.com/forgewright-ai/spark-micro: remove sk's links"; then
    for f in "$mplug/spark.lua" "$mplug/repo.json" "$mplug/help/spark.md"; do
        [ ! -L "$f" ] || rm -f "$f"
    done
    rmdir "$mplug/help" "$mplug" 2>/dev/null || true
    mb="$HOME/.config/micro/bindings.json"
    if [ -L "$mb" ]; then rm -f "$mb"; [ ! -f "$mb.bak" ] || mv "$mb.bak" "$mb"; fi
    ok micro "sk's links removed -- git clone https://github.com/forgewright-ai/spark-micro $mplug"
fi
# the Pi runtime v1.104 to v1.105.1 put under the data dir (a Node and an
# npm tree, about 370 MB a release, two after an update): v1.106 took Pi
# out of spark. Hand the space back once; a machine that never turned it
# on has nothing to do here. A later release drops this row.
adir="$SPARK_DATA_DIR/agent"
if [ -d "$adir" ] && need agent "the Pi runtime of v1.104 to v1.105.1 is still here: remove it"; then
    case $adir in */spark/agent) rm -rf "$adir" ;; esac
    ok agent "the Pi runtime is off this machine now"
fi
# the rc hook: one marked line at the end of the login shell's rc file
# (after fzf: the widget wraps Enter, so it loads last). The marker is
# `config/spark/hook.`, so the line lands once -- in a file or through a
# symlink of yours alike.
rc_bin=$(login_shell); rc_shell=${rc_bin##*/}; rc_major=
case $rc_shell in
    bash) rc="$HOME/.bashrc"; rc_line='[ -r ~/.config/spark/hook.bash ] && . ~/.config/spark/hook.bash   # spark: the AI at the prompt'
          rc_major=$("$(command -v "$rc_bin" || echo bash)" -c 'echo "${BASH_VERSINFO[0]}"' 2>/dev/null || true) ;;
    zsh)  rc="$HOME/.zshrc";  rc_line='[[ -r ~/.config/spark/hook.zsh ]] && source ~/.config/spark/hook.zsh   # spark: the AI at the prompt' ;;
    *)    rc=; rc_line= ;;
esac
if [ -z "$rc" ]; then
    row todo rc "shell $rc_shell has no prompt line -- chsh -s /bin/zsh"
elif [ "$rc_shell" = bash ] && [ "${rc_major:-0}" -lt 4 ]; then
    row todo rc "bash ${rc_major:-3} is too old for the prompt line -- chsh -s /bin/zsh"
elif grep -qF 'config/spark/hook.' "$rc" 2>/dev/null; then
    ok rc "~${rc#"$HOME"} sources the hook"
elif need rc "add one line to ~${rc#"$HOME"}"; then
    printf '\n%s\n' "$rc_line" >> "$rc"      # appended, never truncated; created if absent
    ok rc "~${rc#"$HOME"} sources the hook"
fi

# a ~/.bash_profile that never reaches ~/.bashrc shadows the hook on a
# console login (bash reads only it, and stops); give it the same marked
# line so spark survives every login shape. zsh has no shadow: a login
# zsh reads .zprofile and .zshrc both.
rc_prof="$HOME/.bash_profile"
if [ "$rc_shell" = bash ] && [ "${rc_major:-0}" -ge 4 ] && [ -f "$rc_prof" ] && [ ! -L "$rc_prof" ] \
   && ! grep -qF 'config/spark/hook.' "$rc_prof" 2>/dev/null \
   && ! grep -qE '\.bashrc|\.profile' "$rc_prof" 2>/dev/null; then
    if need rc-login "add one line to ~${rc_prof#"$HOME"}"; then
        printf '\n%s\n' "$rc_line" >> "$rc_prof"
        ok rc-login "~${rc_prof#"$HOME"} sources the hook"
    fi
fi

# =============================================================== 8. tools
section tools
sh "$REPO/bootstrap.sh" --list-tools | while IFS='	' read -r rel name; do
    link="$HOME/.local/bin/$name"
    if [ -L "$link" ] && [ "$(readlink "$link")" = "$REPO/$rel" ]; then ok "$name" "$link"; continue; fi
    # sk and fsk are more names for spark. Another program may own one
    # (skim installs an sk): leave it, and say which name works
    case $name in sk|fsk)
        other=$(command -v "$name" 2>/dev/null || true)
        [ -n "$other" ] || { [ ! -e "$link" ] && [ ! -L "$link" ]; } || other=$link
        if [ -n "$other" ]; then
            case $name in sk) use=fsk ;; *) use=spark ;; esac
            row skip "$name" "another $name is here: $other -- use $use"
            continue
        fi ;;
    esac
    if need "$name" "link $link -> $REPO/$rel"; then lifecycle install "$name"; ok "$name" "$link"; fi
done
found=$(command -v spark 2>/dev/null || true)
[ -z "$found" ] || [ "$found" = "$HOME/.local/bin/spark" ] || skip PATH "another sk comes first on PATH: $found"

# =============================================================== 9. hooks
section hooks
if [ "$(git -C "$REPO" config core.hooksPath 2>/dev/null)" = .githooks ]; then
    ok hooks ".githooks"
elif need hooks "git config core.hooksPath .githooks"; then
    git -C "$REPO" config core.hooksPath .githooks; ok hooks ".githooks"
fi

# ============================================================ 10. services
section services
have_model=0; ls "$MODELS_DIR"/*.gguf >/dev/null 2>&1 && have_model=1
engine_bin=$ENGINE_HOME
serve_ready=0
[ "$SITE_AI_MODEL" != none ] && [ -x "$engine_bin/llama-server" ] && [ "$have_model" = 1 ] && [ -s "$tok" ] && [ "${SPARK_SERVICE:-auto}" = auto ] && serve_ready=1
# why the engine's unit is not wanted, in a few words: what is missing
serve_why=
[ -x "$engine_bin/llama-server" ] || serve_why="$serve_why, no engine"
[ "$have_model" = 1 ] || serve_why="$serve_why, no model"
[ -s "$tok" ] || serve_why="$serve_why, no token"
[ "${SPARK_SERVICE:-auto}" = auto ] || serve_why="$serve_why, SPARK_SERVICE=${SPARK_SERVICE}"
serve_why=${serve_why#, }; [ -n "$serve_why" ] || serve_why=ready
# the FORGE (the served agent): on, or auto = wherever the model server is
forge_ready=0
case ${SPARK_FORGE:-auto} in on) forge_ready=1 ;; auto) forge_ready=$serve_ready ;; esac
case ${SPARK_FORGE:-auto} in off) forge_why="SPARK_FORGE=off" ;; *) forge_why="the engine is off" ;; esac
# a box that is the brain: the units run from boot with nobody logged in
# and the box never sleeps (SITE_HEADLESS=yes; `spark serve boot on`)
if [ "$SITE_AI_MODEL" = none ] || [ "$policy" = client ]; then
    serve_ready=0; forge_ready=0
    serve_why="no local model"; forge_why="$serve_why"
fi
headless=0; [ "$SITE_HEADLESS" = yes ] && headless=1
if [ "$policy" = client ]; then
    skip services "$CLIENT_OF"
elif [ "$OS" = Darwin ]; then
    dom="gui/$(id -u)"; agents="$HOME/Library/LaunchAgents"; src="$SPARK_CONFIG_DIR/launchd"
    daemons=/Library/LaunchDaemons; me=$(id -un)
    agent() {   # agent LABEL WANTED(0|1) [WHY]
        plist="$agents/$1.plist"; why=${3:-$serve_why}
        loaded=0; launchctl print "$dom/$1" >/dev/null 2>&1 && loaded=1
        if [ "$2" = 1 ]; then
            if [ -f "$src/$1.plist" ] && cmp -s "$src/$1.plist" "$plist" && [ "$loaded" = 1 ]; then ok "$1" "loaded"
            elif [ ! -f "$src/$1.plist" ]; then skip "$1" "not rendered yet (install.sh runs first)"
            elif need "$1" "install and load"; then
                mkdir -p "$agents"
                lifecycle unload "$1" gui
                cp "$src/$1.plist" "$plist"
                launchctl bootstrap "$dom" "$plist" 2>/dev/null || launchctl kickstart -k "$dom/$1"
                launchctl print "$dom/$1" >/dev/null
                ok "$1" "loaded"
            fi
        else
            if [ "$loaded" = 0 ] && [ ! -f "$plist" ]; then skip "$1" "not installed ($why)"
            elif need "$1" "unload and remove ($why)"; then
                lifecycle unload "$1" gui; ok "$1" "removed"
            fi
        fi
    }
    # a LaunchDaemon: the same rendered plist plus a UserName key, in root's
    # system/ domain, so it runs as $me from boot with nobody logged in and
    # leaves FileVault's login screen alone. Never beside a login agent.
    daemon() {   # daemon LABEL WANTED(0|1) [WHY]
        dplist="$daemons/$1.plist"; why=${3:-$serve_why}
        dloaded=0; launchctl print "system/$1" >/dev/null 2>&1 && dloaded=1
        gone=1; { launchctl print "$dom/$1" >/dev/null 2>&1 || [ -f "$agents/$1.plist" ]; } && gone=0
        if [ "$2" = 1 ]; then
            if [ ! -f "$src/$1.plist" ]; then skip daemons "$1 not rendered yet (install.sh runs first)"; return 0; fi
            cp "$src/$1.plist" "$TMP/$1.plist"
            plutil -insert UserName -string "$me" "$TMP/$1.plist"
            if [ "$dloaded" = 1 ] && [ "$gone" = 1 ] && cmp -s "$TMP/$1.plist" "$dplist"; then ok daemons "$1 runs from boot"
            elif need daemons "run $1 from boot (sudo)"; then
                lifecycle unload "$1" both
                as_root install -o root -g wheel -m 0644 "$TMP/$1.plist" "$dplist"
                as_root launchctl bootstrap system "$dplist"
                ok daemons "$1 runs from boot"
            fi
        elif [ "$dloaded" = 0 ] && [ ! -f "$dplist" ] && [ "$gone" = 1 ]; then skip daemons "$1 not installed ($why)"
        elif need daemons "remove $1 ($why) (sudo)"; then
            lifecycle unload "$1" both; ok daemons "$1 removed"
        fi
    }
    remove_daemon() {
        if [ -f "$TMP/user-manager.system.$1" ] || [ -f "$daemons/$1.plist" ] ||
           launchctl print "system/$1" >/dev/null 2>&1; then
            if need daemons "unload and remove $1 (sudo)"; then
                lifecycle unload "$1" system; ok daemons "$1 removed"
            fi
        fi
    }
    unit() {   # unit LABEL WANTED [WHY] -- a daemon when headless, else a login agent; never both
        if [ "${SPARK_UPDATING:-}" = 1 ] && [ "$1" != spark.check ] && [ "$2" = 1 ]; then
            ok "$1" "startup unchanged"
            return 0
        fi
        if [ "$headless" = 1 ]; then daemon "$@"; return 0; fi
        remove_daemon "$1"
        agent "$@"
    }
    # An ssh session can have no GUI. A requested stop still applies
    # to system daemons, and losing sight of an agent is not a stop.
    if [ "$headless" = 0 ] && ! launchctl print "$dom" >/dev/null 2>&1; then
        [ "$serve_ready" = 1 ] || remove_daemon spark.serve
        [ "$forge_ready" = 1 ] || remove_daemon spark.forge
        lifecycle offline "$TMP/user-manager"
        skip launchd "no login session here (ssh or CI)"
    else
        unit spark.check 1
        if [ "$serve_ready" = 1 ] && ! launchctl print "$dom/spark.serve" >/dev/null 2>&1 && ! launchctl print system/spark.serve >/dev/null 2>&1 \
           && curl -fs -m 2 "http://127.0.0.1:${SPARK_PORT:-8080}/health" >/dev/null 2>&1; then
            skip spark.serve "port ${SPARK_PORT:-8080} already answers: another server"
        else
            unit spark.serve "$serve_ready"
        fi
        unit spark.forge "$forge_ready" "$forge_why"
    fi
    # sleep: a brain never sleeps, wakes on LAN, comes back after a power cut.
    # Only the keys this hardware lists are set (a laptop has no autorestart);
    # SITE_HEADLESS=no sets nothing -- a workstation's defaults are its own.
    pm=$(pmset -g 2>/dev/null || true); pm_set=''; pm_now=''
    for kv in sleep=0 disksleep=0 womp=1 autorestart=1; do
        k=${kv%=*}; v=${kv#*=}
        cur=$(printf '%s\n' "$pm" | awk -v k="$k" '$1 == k { print $2; exit }')
        [ -z "$cur" ] || [ "$cur" = "$v" ] || { pm_set="$pm_set $k $v"; pm_now="$pm_now $k=$cur"; }
    done
    if [ "$headless" = 0 ]; then skip sleep "left as it is"
    elif [ -z "$pm_set" ]; then ok sleep "never sleeps, wake on LAN (pmset)"
    elif need sleep "pmset -a$pm_set (now:$pm_now) (sudo)"; then
        # shellcheck disable=SC2086
        as_root pmset -a $pm_set; ok sleep "never sleeps, wake on LAN (pmset)"
    fi
else
    # the render group is core on a vulkan build too, and on either init: an
    # ssh login has no seat, so no ACL, and llama-server would fall back to
    # the CPU; headless, the group is durable where a logind seat ACL
    # vanishes with the console session. A workstation on a cpu build sets
    # nothing here.
    if [ -e "$RENDER_NODE" ] && getent group render >/dev/null 2>&1 && { [ "$headless" = 1 ] || [ "$AI_BUILD" = vulkan ]; }; then
        # runit: the services take their groups from runsvdir-USER when it
        # starts, never from a login (until then the servers use sg render)
        if [ "$INIT" = runit ]; then again="sudo sv restart runsvdir-$(id -un)"; seen="after $again"
        else again="log in again"; seen="once you log in again"; fi
        if id -nG | tr " " "\n" | grep -qx render; then ok render "in the render group"
        elif need render "usermod -aG render $(id -un) (sudo; then $again)"; then
            as_root usermod -aG render "$(id -un)"; made render; ok render "added to the render group -- takes effect $seen"; fi
    fi
    if [ "$INIT" = runit ]; then
        # runit (Void): no user manager and no timer, so the user's services
        # are one root service, /etc/sv/runsvdir-USER, whose run script drops
        # to the user (chpst) and runs runsvdir over ~/.config/spark/sv -- the
        # three dirs install.sh rendered (spark-check loops in place of a
        # timer). Linked into /var/service it runs from boot, login or not;
        # a `down` file in a service dir is the disable. A runsvdir-USER of
        # your own (no spark marker in its run) is kept: spark links its dirs
        # into the directory that one supervises. Seamed for the tests
        # (SPARK_ETC_SV here; RUNIT_LIVE and VAR_SERVICE come from facts).
        me=$(id -un); svdir="$SPARK_CONFIG_DIR/sv"; logs="$SPARK_STATE_DIR/log"
        etc_sv=${SPARK_ETC_SV:-/etc/sv}; root_sv="$etc_sv/runsvdir-$me"; root_run="$root_sv/run"
        sv_link="$VAR_SERVICE/runsvdir-$me"; sv_mark='rendered by spark bootstrap.sh'
        sv_units="spark-check spark-serve spark-forge"
        sv_show() { printf '~%s' "${1#"$HOME"}"; }
        sv_first() { sv status "$1" 2>/dev/null | awk '{ print $1; exit }'; }
        skip linger "runit: runs from boot"
        if [ "$RUNIT_LIVE" != 1 ]; then
            skip runit "runit is not running here (a container)"
        else
            # the svlogd dirs first: a log service starts with its runsv,
            # `down` file or not, and dies without its directory
            if [ "$MODE" != dry ]; then for s in $sv_units; do mkdir -p "$logs/$s"; chmod 0700 "$logs/$s"; done; fi
            if [ -f "$root_run" ] && ! grep -qsF "$sv_mark" "$root_run"; then
                # yours: the directory its runsvdir line names -- the last
                # word, quotes off, $HOME spelled out; a space or a quote
                # left in it is not a path spark will guess at
                your_svdir=$(grep runsvdir "$root_run" 2>/dev/null | tail -1 | awk '{ print $NF }' | tr -d "\"'" | sed "s|\$HOME|$HOME|g")
                linked=1
                for s in $sv_units; do
                    link="$your_svdir/$s"
                    [ "$(readlink "$link" 2>/dev/null)" != "$svdir/$s" ] || continue
                    if [ -n "$your_svdir" ] && { [ -e "$link" ] || [ -L "$link" ]; }; then
                        echo "! unrecognized service in your runsvdir: $s" >&2; exit 1
                    fi
                    linked=0
                done
                case $your_svdir in
                    ''|*[" \"'"]*) row todo supervisor "your runsvdir-$me's directory could not be read: link ~/.config/spark/sv/spark-* into it by hand" ;;
                    *)  if [ "$linked" = 1 ]; then ok supervisor "your runsvdir-$me supervises $your_svdir; spark's services are linked there"
                        elif [ ! -d "$your_svdir" ]; then row todo supervisor "your runsvdir-$me's directory could not be read: link ~/.config/spark/sv/spark-* into it by hand"
                        elif need supervisor "link spark-check, spark-serve, spark-forge into $your_svdir (your runsvdir-$me)"; then
                            for s in $sv_units; do [ -L "$your_svdir/$s" ] || ln -s "$svdir/$s" "$your_svdir/$s"; done
                            # runsvdir scans every 5 s: give runsv time to take spark-check
                            i=0; while [ "$i" -lt 10 ] && [ ! -e "$svdir/spark-check/supervise/ok" ]; do sleep 1; i=$((i + 1)); done
                            ok supervisor "your runsvdir-$me supervises $your_svdir; sk's services are linked there"
                        fi ;;
                esac
            else
                # spark's root service, one fixed shape (lib/spark/uninstall.py
                # verifies both rendered files); the two values baked in are validated
                # first, since they land in a root-owned script: a plain user
                # name, and a HOME contract 3 takes with no space or quote in it
                root_want=$(lifecycle supervisor run)
                # control/t: runsv's TERM makes runsvdir exit at once and leave
                # the services running, so Void's shutdown signalled each one
                # twice (runsv and pkill) and llama-server skipped its clean
                # exit. Stop them first, one TERM each (KILL after 15 s), then
                # HUP ends runsvdir; exit 0 = runsv sends no TERM of its own.
                # sv runs as the user (chpst), on the three names run's own
                # directory holds: the supervise files there are the user's,
                # and root never writes through them
                root_t="$root_sv/control/t"
                t_want=$(lifecycle supervisor term)
                sv_inputs_ok() {
                    printf '%s' "$me" | grep -qE '^[a-z_][a-z0-9_-]*$' || return 1
                    case $HOME in *[';`$()|&<>"'"'"' ']*) return 1 ;; esac
                }
                if [ "$(cat "$root_run" 2>/dev/null)" = "$root_want" ] && [ "$(cat "$root_t" 2>/dev/null)" = "$t_want" ] \
                    && [ "$(readlink "$sv_link" 2>/dev/null)" = "$root_sv" ]; then
                    ok supervisor "runsvdir-$me supervises ~/.config/spark/sv from boot"
                elif [ -L "$root_sv" ] || [ -L "$root_run" ] || [ -L "$root_sv/control" ] || [ -L "$root_t" ] ||
                     { { [ -L "$sv_link" ] || [ -e "$sv_link" ]; } && [ "$(readlink "$sv_link" 2>/dev/null)" != "$root_sv" ]; }; then
                    echo "! unrecognized runsvdir path -- inspect $root_sv and $sv_link" >&2; exit 1
                elif ! sv_inputs_ok; then
                    row todo supervisor "$root_run: the user name $me or the home $HOME cannot ride in a root script -- write it by hand: exec chpst -u $me runsvdir ~/.config/spark/sv"
                elif need supervisor "write $root_sv, link it into $VAR_SERVICE (sudo)"; then
                    as_root mkdir -p "$root_sv"
                    printf '%s\n' "$root_want" | as_root tee "$root_run" >/dev/null
                    as_root chmod 0755 "$root_run"
                    as_root mkdir -p "${root_t%/*}"
                    printf '%s\n' "$t_want" | as_root tee "$root_t" >/dev/null
                    as_root chmod 0755 "$root_t"
                    as_root ln -sfn "$root_sv" "$sv_link"
                    made runsvdir
                    # runsvdir scans every 5 s: give runsv time to take spark-check
                    i=0; while [ "$i" -lt 10 ] && [ ! -e "$svdir/spark-check/supervise/ok" ]; do sleep 1; i=$((i + 1)); done
                    ok supervisor "runsvdir-$me supervises ~/.config/spark/sv from boot"
                fi
            fi
            # sv_row NAME WANTED WHY IDLE: ok when supervised and running;
            # else up (the `down` file goes), or disable (it comes back);
            # IDLE is the skip word when it is down on purpose
            sv_row() {
                d="$svdir/$1"
                if [ "$2" = 1 ]; then
                    if [ "${SPARK_UPDATING:-}" = 1 ] && [ "$1" != spark-check ]; then
                        ok "$1" "startup unchanged"
                        return 0
                    fi
                    first=$(sv_first "$d")
                    if [ ! -f "$d/down" ] && [ "$first" = run: ]; then ok "$1" "supervised (run)"
                    elif [ ! -f "$d/down" ] && [ "$first" = finish: ]; then
                        row todo "$1" "enabled, not running: its run exited and runsv restarts it -- tail $(sv_show "$logs/$1/current")"
                    elif need "$1" "sv up $(sv_show "$d")"; then
                        rm -f "$d/down"; sv up "$d" >/dev/null 2>&1 || true
                        i=0; while [ "$i" -lt 5 ] && [ "$(sv_first "$d")" != run: ]; do sleep 1; i=$((i + 1)); done
                        case $(sv_first "$d") in
                            run:) ok "$1" "supervised (run)" ;;
                            # finish: its run exited and runsv brings it back --
                            # enabled, not running; the svlogd tail says why
                            finish:) row todo "$1" "enabled, not running: its run exited and runsv restarts it -- tail $(sv_show "$logs/$1/current")" ;;
                            *) row todo "$1" "sv up $(sv_show "$d"): not supervised yet -- spark update in a minute" ;;
                        esac
                    fi
                elif [ ! -f "$d/down" ] || { [ -e "$d/supervise" ] && [ "$(sv_first "$d")" != down: ]; }; then
                    if need "$1" "disable ($3)"; then
                        touch "$d/down"; sv -w 60 stop "$d"
                        [ "$(sv_first "$d")" = down: ] || { echo "! $1 did not stop" >&2; exit 1; }
                        ok "$1" "disabled"
                    fi
                else skip "$1" "$4 ($3)"; fi
            }
            sv_row spark-check 1 "" ""
            sv_row spark-serve "$serve_ready" "$serve_why" "on demand"
            sv_row spark-forge "$forge_ready" "$forge_why" off
        fi
    else
        # the user bus, as lib/spark/engine.py user_bus_env gives it to every
        # systemctl --user: a plain ssh brings neither, and the manager runs on
        XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"; export XDG_RUNTIME_DIR
        DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
        export DBUS_SESSION_BUS_ADDRESS
        if ! systemctl --user show-environment >/dev/null 2>&1; then
            lifecycle offline "$TMP/user-manager"
            skip systemd "no user systemd here"
        else
            [ "$MODE" = dry ] || systemctl --user daemon-reload
            # first, before a unit starts a server: linger. headless: nobody
            # logs in, so the login session's gift is replaced by linger (the
            # user's units run from boot, not from login). A workstation keeps
            # linger from its login session; SITE_HEADLESS=no sets nothing there.
            if [ "$headless" = 0 ]; then
                skip linger "a workstation: units run from login"
            elif [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" = yes ]; then ok linger "units run from boot"
            elif need linger "loginctl enable-linger $(id -un) (sudo)"; then
                as_root loginctl enable-linger "$(id -un)"; made linger; ok linger "units run from boot"; fi
            user_unit() {
                unit=$1; label=${unit%.*}; wanted=$2; reason=$3
                state=$(lifecycle state "$unit")
                en=${state% *}; active=${state#* }
                if [ "$wanted" = 1 ]; then
                    # Updating software grants no startup permission, even
                    # for an enabled unit that has stopped or failed.
                    if [ "${SPARK_UPDATING:-}" = 1 ] && [ "$unit" != spark-check.timer ]; then
                        case "$active" in
                            active) ok "$label" "$en, active" ;;
                            inactive) skip "$label" "$en, stopped" ;;
                            failed) echo "! $label failed -- to start it, run systemctl --user start $unit" >&2; exit 1 ;;
                            *) echo "! $label is $active -- retry spark update when it settles" >&2; exit 1 ;;
                        esac
                        return 0
                    fi
                    if [ "$en" != enabled ]; then
                        need "$label" "systemctl --user enable --now $unit" || return 0
                        systemctl --user enable --now "$unit"
                    elif [ "$active" != active ]; then
                        need "$label" "systemctl --user start $unit" || return 0
                        systemctl --user start "$unit"
                    fi
                    if [ "$state" != "enabled active" ]; then
                        state=$(lifecycle state "$unit")
                        if [ "$state" != "enabled active" ]; then
                            echo "! $unit failed to start -- $SK check services" >&2; exit 1
                        fi
                    fi
                    ok "$label" "enabled (active)"
                elif [ "$en" = enabled ] || [ "$en" = enabled-runtime ] ||
                     { [ "$active" != inactive ] && [ "$active" != failed ]; }; then
                    need "$label" "disable ($reason)" || return 0
                    lifecycle disable "$unit"
                    ok "$label" "disabled (stopped)"
                else
                    skip "$label" "$reason"
                fi
            }
            user_unit spark-check.timer 1 ""
            user_unit spark-serve.service "$serve_ready" "on demand ($serve_why)"
            user_unit spark-forge.service "$forge_ready" "off ($forge_why)"
        fi
    fi
    if [ "$INIT" = runit ]; then
        # no sleep targets and no logind on runit: a Void box that is a brain
        # needs no mask, and its lid is elogind's or acpid's; a hand-set
        # SITE_HEADLESS=yes stands (the services run from boot by construction)
        skip sleep "runit: nothing here sleeps on its own"
        skip lid "runit: left to elogind or acpid"
    else
        # Restore only changes made here, and only on explicit request.
        power_rows
    fi
fi

# =============================================================== 11. share
# One engine for every OS user on this machine: a `spark` group may read a
# 0640 copy of the api-token, so a group member's spark (spark client) uses
# this box's llama-server without a token of its own -- its own soul and
# memory, one model loaded once. The owner's api-token stays 0600 in $HOME;
# the shared copy is re-synced here, so a rotated token is picked up. macOS
# and WSL 2 keep one user per box in this version.
section share
share_tok=${SPARK_SHARE_TOKEN:-/etc/spark/token}
share_url=${SPARK_SHARE_URL:-/etc/spark/url}
if [ "$client" = 1 ]; then
    # a client joins a shared engine, it does not run one: never touch the
    # owner's token or the group, and never a root step (a joining user has
    # no sudo). This is what lets a second OS user set up in userspace.
    skip share "$CLIENT_OF"
elif [ "$OS" = Darwin ] || is_wsl; then
    if [ "$SITE_SHARE" = yes ]; then row todo share "macOS and WSL have one user per machine -- $SK serve share off"
    else skip share "not shared"; fi
elif [ "$SITE_SHARE" != yes ]; then
    if { [ -f "$share_tok" ] || [ -f "$share_url" ]; } && need share "remove $share_tok, $share_url (SITE_SHARE=no) (sudo)"; then
        as_root rm -f "$share_tok" "$share_url"; ok share "not shared"
    else skip share "not shared"; fi
elif [ -L "$tok" ]; then
    # root copies this file: a link would have root read wherever it points
    row todo share "$tok is a symbolic link: refused -- remove it, then $SK serve on"
elif [ ! -s "$tok" ]; then
    row todo share "no api-token yet: $SK serve on first, then $SK serve share on"
else
    if getent group spark >/dev/null 2>&1; then ok share "group spark exists"
    elif need share "groupadd spark (sudo)"; then as_root groupadd spark; ok share "group spark created"; fi
    # freshness by mtime, not contents: the owner is not in the spark group
    # and cannot read the 0640 copy, so a content compare would never
    # converge -- the copy is current when it is no older than the source
    if [ -f "$share_tok" ] \
       && [ "$(stat -c %Y "$share_tok" 2>/dev/null || echo 0)" -ge "$(stat -c %Y "$tok" 2>/dev/null || echo 0)" ] \
       && [ "$(stat -c '%a %G' "$share_tok" 2>/dev/null)" = "640 spark" ]; then
        ok share "$share_tok (0640 root:spark)"
    elif need share "copy the api-token to $share_tok (0640 root:spark) (sudo)"; then
        # the copy is read as this user, never as root (a path swapped for
        # a link after the test above still reads only what this user can);
        # root installs that private copy, mode and group in one step
        staged=$(mktemp)
        cp "$tok" "$staged"
        as_root mkdir -p "$(dirname "$share_tok")"
        as_root install -m 0640 -g spark "$staged" "$share_tok" || { rm -f "$staged"; exit 1; }
        rm -f "$staged"
        ok share "$share_tok (0640 root:spark)"
    fi
    # the engine's address, so a joining user finds it without reading the
    # owner's $HOME. Not a secret (the token gates use): 0644.
    surl=$(cat "$SPARK_STATE_DIR/serve-url" 2>/dev/null || true)
    if [ -z "$surl" ]; then row todo share "engine URL unknown yet ($share_url): $SK serve on, then $SK serve share on"
    elif [ -f "$share_url" ] && [ "$(cat "$share_url" 2>/dev/null)" = "$surl" ]; then ok share "$share_url ($surl)"
    elif need share "publish the engine URL to $share_url (sudo)"; then
        as_root mkdir -p "$(dirname "$share_url")"
        printf '%s\n' "$surl" | as_root tee "$share_url" >/dev/null
        as_root chmod 0644 "$share_url"
        ok share "$share_url ($surl)"
    fi
fi

# ============================================================ 12. handback
# v1.62 took the look out of spark. What an older spark painted here goes
# back as it was, once: the console palette and font, the quiet login and
# boot, Terminal.app's spark profiles. lib/spark/handback.py is the one
# undo (spark uninstall runs it too). It finds spark's own files and
# marks, so a machine that never had them has nothing to do, and it asks
# root only for what is there. A later release drops this row.
section handback
handback() { SPARK_OS=$OS PYTHONPATH="$REPO/lib" python3 -m spark.handback "$@"; }
hb=$(handback --dry-run 2>/dev/null) || hb=
if [ -z "$hb" ]; then
    skip handback "nothing of an older sk's look is left here"
elif [ "$MODE" = dry ]; then
    printf '%s\n' "$hb"
    todo=$((todo + $(printf '%s\n' "$hb" | grep -c '^would' || true)))
else
    hb=$(handback) || true
    printf '%s\n' "$hb"
    todo=$((todo + $(printf '%s\n' "$hb" | grep -c '^ok' || true)))
    needs=$((needs + $(printf '%s\n' "$hb" | grep -c '^todo' || true)))
fi

# =========================================================== 13. knowledge
# What this machine can run -- its programs' manuals, its apps, spark's own
# verbs -- read into the store the prompt line's knowledge comes from
# (lib/spark/intake.py, STATE/knowledge/). Last, so every package above is
# in it. Rebuilt only when the machine's fingerprint moved (a package, a
# PATH or man dir, spark's tree): the question the check row asks too.
# The build runs the --help of programs with no manual for 30 seconds,
# and the check timer reads the ones left, 16 a run. A client has no
# timer, so there the row also wants nothing waiting (`fresh whole`) and
# each `spark update` reads on.
section knowledge
knowledge() { PYTHONPATH="$REPO/lib" python3 -m spark.intake "$@"; }
knowledge_fresh() {
    if [ "$client" = 1 ]; then knowledge fresh whole; else knowledge fresh; fi
}
if knowledge_fresh 2>/dev/null; then
    skip knowledge "fresh"
elif need knowledge "read this machine's programs and manuals"; then

    ok knowledge "$(knowledge build 2>/dev/null || true)"
fi

# =============================================================== report
printf '\n'
# --dry-run ends as contract 1 says. An apply run says what it changed,
# and what needs you apart from that: a count read as "to do" after a
# good run looked unfinished.
if [ "$MODE" = dry ]; then
    if [ "$todo" -eq 0 ]; then echo "Nothing to do"; else echo "$todo to do"; fi
else
    if [ "$needs" -eq 1 ]; then you="1 needs you"; else you="$needs need you"; fi
    if [ "$todo" -eq 0 ] && [ "$needs" -eq 0 ]; then echo "Nothing to do"
    elif [ "$needs" -eq 0 ]; then echo "$todo changed"
    elif [ "$todo" -eq 0 ]; then echo "$you"
    else echo "$todo changed -- $you"; fi
fi
