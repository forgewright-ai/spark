#!/bin/sh
# spark install.sh -- put the tracked configuration into $HOME.
#
#   home/<path>        -> symlink at ~/<path>          (shared by both OSes)
#   <os>/home/<path>   -> symlink at ~/<path>          (linux/ or macos/)
#   templates/<path>   -> regular file at ~/<path>, rendered with @KEY@
#
# A symlink means: edit the file in the repo, the machine sees it at once,
# and `git status` shows every change. A rendered file exists only where a
# value must be baked in (your name, a palette, an absolute path). An
# existing regular file, or a symlink that points outside the repo, is
# never overwritten: it is moved to <path>.bak (<path>.bak.<epoch> when
# an earlier back-up already holds that name).
#
# One layer: the AI -- the widgets, the hooks, the banner,
# spark.env.example, the service units (systemd's links, launchd's plists,
# runit's service dirs). The rc files are yours (bootstrap's rc row adds
# one line); an editor's plugin is its own repository's
# (github.com/forgewright-ai/spark-micro). spark installs neither.
#
#   install.sh --dry-run    print what would change, touch nothing
#   install.sh --verbose    every row, not only what changed
#
# Output rows (contract 2): ok | would link | would render | would back up
# in dry-run; ok | link | render | back up when applied.
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
. "$REPO/lib/env.sh"

DRY=0
case ${1:-} in
    --dry-run) DRY=1 ;;
    --verbose|-v) VERBOSE=1 ;;
    '') ;;
    *) echo "usage: install.sh [--dry-run] [--verbose]" >&2; exit 2 ;;
esac
OS=$(uname -s)
case $OS in Darwin) OSDIR=macos ;; *) OSDIR=linux ;; esac

site_load
# a client (SITE_AI_MODEL=none + SITE_PEER_AI_URL, spark client URL) runs no
# units: the systemd units and the launchd plists stay out
client=0; [ "$SITE_AI_MODEL" = none ] && [ -n "$SITE_PEER_AI_URL" ] && client=1
# Ask the same question as bootstrap and the verbs before rendering sv
# templates. Debian's openssh-server alone can put /etc/runit here.
init=$(SPARK_OS=$OS python3 -I -B -c '
import sys
sys.path.insert(0, sys.argv[1])
from spark import init_shape
if sys.argv[2] == "0":
    from spark.lifecycle import check_units
    try:
        check_units()
    except (ValueError, OSError) as exc:
        sys.exit("! spark -- %s" % exc)
print(init_shape())
' "$REPO/lib" "$client")
changes=0
: "${VERBOSE:=0}"
# An apply run says what it CHANGED. `ok` means a file was already in
# place, which is the whole output on a converged machine and none of it
# is news; --dry-run (the report `spark check` reads) and --verbose keep
# every row.
row() {
    if [ "$1" = ok ] && [ "$DRY" -eq 0 ] && [ "$VERBOSE" -eq 0 ]; then return 0; fi
    printf '%-14s %s\n' "$1" "$2"
}

# --- helpers --------------------------------------------------------------
backup() {
    changes=$((changes + 1))
    if [ "$DRY" -eq 1 ]; then row "would back up" "$1"; return; fi
    # an earlier back-up is not overwritten either: the next one is stamped
    to="$1.bak"; [ ! -e "$to" ] && [ ! -L "$to" ] || to="$1.bak.$(date +%s)"
    mv "$1" "$to"
    row "back up" "$1 -> $to"
}

link_one() {   # link_one SRC DST
    if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then row ok "$2"; return; fi
    # a regular file, or someone else's symlink (one into this repo is an
    # older layout of ours: replaced), is backed up first
    if [ -e "$2" ] && [ ! -L "$2" ]; then backup "$2"
    elif [ -L "$2" ]; then case $(readlink "$2") in "$REPO"/*) ;; *) backup "$2" ;; esac; fi
    changes=$((changes + 1))
    if [ "$DRY" -eq 1 ]; then row "would link" "$2"; return; fi
    mkdir -p "$(dirname "$2")"
    ln -sfn "$1" "$2"
    row link "$2"
}

# sed-escape a replacement value: \ & and our | delimiter
esc() { printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'; }

render_expr() {
    # what the templates (the launchd plists, the runit run scripts) use
    e="s|@HOME@|$(esc "$HOME")|g"
    e="$e;s|@USER@|$(esc "$(id -un)")|g"
    e="$e;s|@BREW_PREFIX@|$(esc "${HOMEBREW_PREFIX:-$(command -v brew >/dev/null 2>&1 && brew --prefix || echo /usr/local)}")|g"
    printf '%s' "$e"
}

TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
EXPR=$(render_expr)

render_one() {   # render_one SRC DST
    sed -e "$EXPR" "$1" > "$TMP"
    if grep -q '@[A-Z_0-9]*@' "$TMP"; then
        printf 'install.sh: %s: unrendered placeholder: %s\n' "$1" "$(grep -o '@[A-Z_0-9]*@' "$TMP" | head -1)" >&2
        exit 1
    fi
    if [ -f "$2" ] && [ ! -L "$2" ] && cmp -s "$TMP" "$2"; then row ok "$2"; return; fi
    # a file we rendered before is ours to re-render; anything else is backed up
    if [ -f "$2" ] && [ ! -L "$2" ] && ! grep -q 'rendered by spark' "$2"; then backup "$2"; fi
    changes=$((changes + 1))
    if [ "$DRY" -eq 1 ]; then row "would render" "$2"; return; fi
    mkdir -p "$(dirname "$2")"
    rm -f "$2"                      # a stale symlink from an older layout
    cp "$TMP" "$2"
    # a template tracked executable (a runit run script) renders executable
    if [ -x "$1" ]; then chmod 0755 "$2"; else chmod 0644 "$2"; fi
    row render "$2"
}

# --- 1. links: shared tree, then the OS tree (the OS tree wins) -----------
for tree in "$REPO/home" "$REPO/$OSDIR/home"; do
    [ -d "$tree" ] || continue
    for src in $(find "$tree" -type f | sort); do
        rel=${src#"$tree"/}
        case $rel in
            .config/systemd/user/*)
                [ "$client" = 0 ] || continue ;;
        esac
        link_one "$src" "$HOME/$rel"
    done
done

# --- 2. templates ---------------------------------------------------------
# the runit service dirs (templates/.config/spark/sv) land only where runit
# is the init, and never for a client. A new run script gets a `down` file
# beside it: nothing starts before bootstrap.sh decides. The `down` file
# lands FIRST, before any file of the dir: runsvdir scans every 5 s, and
# a dir it finds with a run and no `down` starts at once.
for src in $(find "$REPO/templates" -type f | sort); do
    rel=${src#"$REPO"/templates/}
    fresh=0
    case $rel in
        .config/spark/launchd/*)
            [ "$OS" = Darwin ] || continue
            [ "$client" = 0 ] || continue ;;
        .config/spark/sv/*)
            [ "$init" = runit ] || continue
            [ "$client" = 0 ] || continue
            svc=${rel#.config/spark/sv/}; svc="$HOME/.config/spark/sv/${svc%%/*}"
            [ -e "$svc/run" ] || fresh=1 ;;
    esac
    if [ "$fresh" = 1 ] && [ "$DRY" -eq 0 ]; then mkdir -p "$svc"; : > "$svc/down"; fi
    render_one "$src" "$HOME/$rel"
done

if [ "$changes" -eq 0 ]; then echo "Nothing to do"; else echo "$changes to do"; fi
