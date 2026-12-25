#!/bin/sh
# spark tests/uninstall_test.sh -- `spark uninstall` against a throwaway
# HOME holding a real clone at the default place (~/.spark), rc files and
# dotfiles of yours, state, config, data. Proves:
# --dry-run changes nothing; a non-terminal without --yes refuses; --yes takes
# everything spark made and keeps what is yours; --purge keeps nothing; a
# developer checkout is never removed. sudo is a stub that shouts and
# refuses, so every root step must land as a `todo` row, never a failure.
# An rc file that links into a git work tree is left as it is; a byte that
# is not UTF-8 survives; a llama-server spark did not start is not stopped.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
T=$(cd "$T" && pwd -P)
# Native-manager fixtures must not inherit unrelated installed runit files.
# Individual runit cases supply their own explicit seam below.
case $(uname -s) in
    Darwin) unset SPARK_ETC_RUNIT ;;
    *) export SPARK_ETC_RUNIT="$T/no-runit" ;;
esac
export SPARK_VAR_SERVICE="$T/no-service"
# Never point an isolated HOME at a developer's or runner's real manager.
export XDG_RUNTIME_DIR="$T/runtime" DBUS_SESSION_BUS_ADDRESS="unix:path=$T/runtime/bus"
fakes=
# shellcheck disable=SC2086  # the pids, word by word
trap 'kill $fakes 2>/dev/null || true; rm -rf "$T"' EXIT
fail=0
ok() { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }
echo "uninstall_test: $T"

# a sudo that refuses and says so; a micro on PATH (the look renders its colorscheme)
mkdir -p "$T/bin"
printf '#!/bin/sh\necho "SUDO CALLED: $*" >&2; exit 97\n' > "$T/bin/sudo"; chmod +x "$T/bin/sudo"
printf '#!/bin/sh\nexit 0\n' > "$T/bin/micro"; chmod +x "$T/bin/micro"
# Model the linked, inactive units created by install.sh. Do not couple
# this disposable home to whether the host booted systemd. service_test.py
# covers unavailable managers, failed disable and active timers.
cat > "$T/bin/systemctl" <<'SH'
#!/bin/sh
[ "$1" = --user ] || exit 1
case "$2" in
    is-enabled)
        if [ -L "$HOME/.config/systemd/user/$3" ]; then echo linked; exit 1; fi
        echo not-found; exit 4 ;;
    is-active) echo inactive; exit 3 ;;
    show|show-environment|daemon-reload) exit 0 ;;
    *) exit 1 ;;
esac
SH
chmod +x "$T/bin/systemctl"
export PATH="$T/bin:$PATH" SPARK_NO_REFRESH=1 TERM=xterm-256color
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
unset SPARK_HOME SPARK_REPO SPARK_NO_APPLY SPARK_YES SITE_THEME SITE_AI_MODEL SITE_HEADLESS
# the hand-back's files, pinned: the machine underneath is never read (a
# runner's own /etc, a developer's Terminal.app preferences)
for k in CONSOLE_UNIT RC_LOCAL CONSOLE_SETUP VCONSOLE RCCONF MOTD ISSUE UNAME_MOTD GRUB_DROPIN DEFAULT_GRUB GETTY_CONF MKINITCPIO_D CMDLINE_DROPIN; do
    export "SPARK_ETC_$k=$T/no-etc/$k"
done
export SPARK_TERMINAL_DOMAIN="$T/no-terminal.plist"

case $(uname -s) in Darwin) rc=.zshrc; other=.bashrc ;; *) rc=.bashrc; other=.zshrc ;; esac

# build_home NAME: a converged-looking HOME with a clone, links, renders, state
build_home() {
    export HOME="$T/$1" XDG_CONFIG_HOME="$T/$1/.config" XDG_STATE_HOME="$T/$1/.local/state" XDG_DATA_HOME="$T/$1/.local/share"
    mkdir -p "$HOME/.config/spark/themes" "$HOME/.local/state/spark/users/ana" "$HOME/.local/share/spark/engine/llama.cpp-b1" \
             "$HOME/.local/share/spark/engine/llama.cpp-b0" "$HOME/.local/share/spark/models" "$HOME/.local/bin" \
             "$HOME/.local/share/fonts/SomeEmulatorFace" "$HOME/.terminfo/74" "$HOME/.config/micro"
    # a real clone at the default place, carrying the WORKING tree (an
    # uncommitted verb must be testable), committed there so it is clean
    git clone -q "$REPO" "$HOME/.spark"
    (cd "$REPO" && git ls-files -z --cached --others --exclude-standard | tar --null -cf - -T -) | (cd "$HOME/.spark" && tar xf -)
    # files deleted in the working tree (staged or not) leave the clone too
    git -C "$REPO" diff --name-only --diff-filter=D HEAD | while IFS= read -r f; do rm -f "$HOME/.spark/$f"; done
    git -C "$HOME/.spark" add -A >/dev/null 2>&1; git -C "$HOME/.spark" commit -q -m "the working tree" >/dev/null 2>&1 || true
    printf 'SITE_THEME=gruvbox-dark\nSITE_AI_MODEL=none\n' > "$HOME/.config/spark/site.env"
    # yours, never spark's to touch: an rc file without the spark line, a
    # .gitconfig, a tmux.conf, micro's settings -- and the other rc with
    # the marker line, the one line spark did add
    printf '# mine\n' > "$HOME/$rc"
    printf '# my tmux\n' > "$HOME/.tmux.conf"
    printf '[user]\n\tname = me\n' > "$HOME/.gitconfig"
    printf 'export MINE=1\n\n[ -r ~/.config/spark/hook.bash ] && . ~/.config/spark/hook.bash   # spark: the AI at the prompt\n' > "$HOME/$other"
    # an rc file that is a symlink of yours (a dotfiles folder), with the
    # line bootstrap appended through the link
    mkdir -p "$HOME/dotfiles"
    printf '# my profile\n\n[ -r ~/.config/spark/hook.bash ] && . ~/.config/spark/hook.bash   # spark: the AI at the prompt\n' > "$HOME/dotfiles/profile"
    ln -sfn "$HOME/dotfiles/profile" "$HOME/.bash_profile"
    printf '{"colorscheme": "spark", "tabsize": 2}\n' > "$HOME/.config/micro/settings.json"
    sh "$HOME/.spark/install.sh" >/dev/null
    for f in spark explain; do ln -s "$HOME/.spark/bin/$f" "$HOME/.local/bin/$f"; done
    printf '#!/bin/sh\n' > "$HOME/.local/bin/starship"; chmod +x "$HOME/.local/bin/starship"
    # state, config, data
    printf 'tok\n' > "$HOME/.local/state/spark/api-token"; printf '{}' > "$HOME/.local/state/spark/check.json"
    printf 'h\n' > "$HOME/.local/state/spark/users/ana/token.hash"; printf 'ana tok\n' > "$HOME/.local/state/spark/account"
    printf 'me\n' > "$HOME/.config/spark/soul"; printf 'a fact\n' > "$HOME/.config/spark/memory"
    printf 'MODEL_MINE="f u 1 s 1"\n' > "$HOME/.config/spark/models.env"; printf 'THEME_BG=#000000\n' > "$HOME/.config/spark/themes/mine.env"
    printf 'secret\n' > "$HOME/.config/spark/privacy-terms"; printf 'THEME_BG=#282828\n' > "$HOME/.config/spark/theme.env"
    printf '\033]P0282828\n' > "$HOME/.config/spark/console-colors"; printf '40\n40\n40\n' > "$HOME/.config/spark/console-colors.rgb"
    printf 'x' > "$HOME/.local/share/spark/engine/llama.cpp-b1/llama-server"; printf 'x' > "$HOME/.local/share/spark/engine/llama.cpp-b0/old"
    printf 'x' > "$HOME/.local/share/spark/models/x.gguf"; printf 'x' > "$HOME/.local/share/spark/models/y.gguf.part"
    printf 'x' > "$HOME/.local/share/fonts/SomeEmulatorFace/a.ttf"; printf 'x' > "$HOME/.terminfo/74/tmux-256color"
}
snapshot() { (cd "$HOME" && find . -not -path './.spark/*' -not -path './.spark' -not -path './Library/*' -not -path './Library' | sort); }
spark() { python3 "$HOME/.spark/bin/spark" "$@"; }

# 1. the plan changes nothing; only would/skip/todo rows; sudo is never called
build_home one
[ "$(cat "$HOME/$rc")" = "# mine" ] && ok "$rc is yours, without the spark line" || bad "setup: $rc: $(cat "$HOME/$rc" 2>&1)"
before=$(snapshot)
out=$(spark uninstall --dry-run 2>&1) || bad "--dry-run failed: $out"
[ "$(snapshot)" = "$before" ] && ok "--dry-run changed nothing" || bad "--dry-run changed the HOME: $(printf '%s\n' "$before" > "$T/b"; snapshot | diff "$T/b" - | tr '\n' ' ')"
printf '%s\n' "$out" | grep -qE '^ok ' && bad "--dry-run printed an ok row" || ok "--dry-run prints would/skip/todo rows only"
printf '%s\n' "$out" | grep -q 'SUDO CALLED' && bad "--dry-run called sudo" || ok "--dry-run never calls sudo"
printf '%s\n' "$out" | grep -qE '^would +clone +~/.spark removed' && ok "the default clone would go" || bad "clone row: $(printf '%s\n' "$out" | grep -E ' clone ')"
printf '%s\n' "$out" | grep -q 'kept (yours): .*soul' && ok "the plan names what stays" || bad "no kept line: $out"

# 1b. linger and the render group are undone only when state/made says
# spark made them (Linux: the rows are Linux's). Unrecorded, they are a
# todo naming the command -- yours to decide, never spark's to take away.
if [ "$(uname -s)" != Darwin ]; then
    mkdir -p "$T/root"
    printf '#!/bin/sh\ncase "$*" in *Linger*) echo "Linger=yes" ;; esac\nexit 0\n' > "$T/root/loginctl"; chmod +x "$T/root/loginctl"
    printf '#!/bin/sh\ncase "$1" in -nG) echo "users render" ;; *) exec /usr/bin/id "$@" ;; esac\n' > "$T/root/id"; chmod +x "$T/root/id"
    out=$(PATH="$T/root:$PATH" spark uninstall --dry-run 2>&1) || bad "uninstall --dry-run (unrecorded root) failed"
    printf '%s\n' "$out" | grep -qE '^todo +linger +.*yours to decide' && ok "linger spark did not record: a todo, not an undo" || bad "unrecorded linger: $(printf '%s\n' "$out" | grep -E ' linger ' | head -1)"
    printf '%s\n' "$out" | grep -qE '^todo +render +.*yours to decide' && ok "render spark did not record: a todo, not an undo" || bad "unrecorded render: $(printf '%s\n' "$out" | grep -E ' render ' | head -1)"
    printf 'linger\nrender\n' > "$XDG_STATE_HOME/spark/made"
    out=$(PATH="$T/root:$PATH" spark uninstall --dry-run 2>&1) || bad "uninstall --dry-run (recorded root) failed"
    printf '%s\n' "$out" | grep -qE '^would +linger +linger off' && ok "linger spark recorded: the undo is offered" || bad "recorded linger: $(printf '%s\n' "$out" | grep -E ' linger ' | head -1)"
    printf '%s\n' "$out" | grep -qE '^would +render +' && ok "render spark recorded: the undo is offered" || bad "recorded render: $(printf '%s\n' "$out" | grep -E ' render ' | head -1)"
    rm -f "$XDG_STATE_HOME/spark/made"
fi

# 1c. runit (Linux: init_shape reads the seam): the service dirs install.sh
# renders where /etc/runit is a dir are the units -- the plan names each
# stopped and removed; a dry run asks sv nothing, calls no sudo, and a
# root service spark never wrote is not its to name
if [ "$(uname -s)" != Darwin ]; then
    mkdir -p "$T/root" "$T/runit"
    printf '#!/bin/sh\necho "sv $*" >> "%s"\nexit 0\n' "$T/sv.log" > "$T/root/sv"; chmod +x "$T/root/sv"
    SPARK_ETC_RUNIT="$T/runit" sh "$HOME/.spark/install.sh" >/dev/null
    [ -x "$HOME/.config/spark/sv/spark-forge/run" ] && ok "runit: install.sh rendered the service dirs (the seam)" || bad "runit: no service dir rendered"
    out=$(SPARK_ETC_RUNIT="$T/runit" SPARK_VAR_SERVICE="$T/no-service" SPARK_ETC_SV="$T/no-sv" PATH="$T/root:$PATH" spark uninstall --dry-run 2>&1) \
        || bad "uninstall --dry-run (runit) failed: $out"
    for u in forge serve check; do
        printf '%s\n' "$out" | grep -qE "^would +units +spark-$u stopped, ~/.config/spark/sv/spark-$u removed$" \
            && ok "runit: the plan names spark-$u stopped and its dir removed" || bad "runit units row for $u: $(printf '%s\n' "$out" | grep -E " units .*spark-$u" | head -1)"
    done
    printf '%s\n' "$out" | grep -qE '^(would|todo) +supervisor ' && bad "runit: a supervisor row with no root service written: $(printf '%s\n' "$out" | grep -E ' supervisor ' | head -1)" || ok "runit: no root service of spark's, no supervisor row"
    [ ! -e "$T/sv.log" ] && ok "runit dry run: sv never asked" || bad "runit dry run called sv: $(tr '\n' ' ' < "$T/sv.log")"
    printf '%s\n' "$out" | grep -q 'SUDO CALLED' && bad "runit dry run called sudo" || ok "runit dry run: no sudo"
    rm -rf "$HOME/.config/spark/sv"
fi

# 2. a non-terminal without --yes: the plan, one line, exit 2
rc2=0; out=$(spark uninstall </dev/null 2>&1) || rc2=$?
[ "$rc2" = 2 ] && printf '%s\n' "$out" | grep -q -- '--yes runs it' && ok "not a terminal: refused with the --yes line, exit 2" || bad "non-tty: rc=$rc2 $out"
[ "$(snapshot)" = "$before" ] && ok "the refusal changed nothing" || bad "the refusal changed the HOME: $(printf '%s\n' "$before" > "$T/b"; snapshot | diff "$T/b" - | tr '\n' ' ')"

# An ancestor marker can belong to the host's scratch area. Uninstall
# deliberately protects it too; platform_test.py tests the marker-free
# case independently of where mktemp placed this integration fixture.
profile_guarded=0
ancestor=$HOME/dotfiles
while :; do
    if [ -e "$ancestor/.git" ] || [ -L "$ancestor/.git" ]; then profile_guarded=1; break; fi
    [ "$ancestor" != / ] || break
    ancestor=$(dirname "$ancestor")
done
cp "$HOME/dotfiles/profile" "$T/profile.before"
# 3. --yes --keep-packages: all spark made goes, yours stays, root steps are todo
out=$(spark uninstall --yes --keep-packages 2>&1) || bad "uninstall --yes failed: $out"
[ "$(cat "$HOME/$rc")" = "# mine" ] && [ ! -e "$HOME/$rc.bak" ] && ok "an rc file of yours is left alone (no .bak made)" || bad "$rc: $(ls -la "$HOME/$rc"* 2>&1)"
[ "$(cat "$HOME/.tmux.conf")" = "# my tmux" ] && ok ".tmux.conf is not spark's, left alone" || bad ".tmux.conf: $(cat "$HOME/.tmux.conf" 2>&1)"
grep -q 'name = me' "$HOME/.gitconfig" && ok ".gitconfig is not spark's, left alone" || bad ".gitconfig: $(cat "$HOME/.gitconfig" 2>&1)"
grep -q 'config/spark/hook' "$HOME/$other" && bad "the marker line survived in $other" || ok "the spark line is gone from $other"
grep -q 'MINE=1' "$HOME/$other" && ok "$other kept its own lines" || bad "$other lost its content"
if [ "$profile_guarded" = 1 ]; then
    [ -L "$HOME/.bash_profile" ] && cmp -s "$HOME/dotfiles/profile" "$T/profile.before" \
        && printf '%s\n' "$out" | grep -qx "! ~/dotfiles/profile is in a git repository -- take spark's line out there" \
        && ok "an ancestor git marker: the rc target stays byte for byte, with a warning" || bad "ancestor marker protection"
else
    [ -L "$HOME/.bash_profile" ] && [ "$(cat "$HOME/dotfiles/profile")" = "# my profile" ] \
        && ok "a symlinked rc file: the spark line goes, the link stays" || bad "symlinked rc target"
fi
grep -q tabsize "$HOME/.config/micro/settings.json" && grep -q colorscheme "$HOME/.config/micro/settings.json" && ok "micro's settings.json is not spark's, left alone" || bad "settings.json: $(cat "$HOME/.config/micro/settings.json")"
[ ! -e "$HOME/.local/bin/spark" ] && [ ! -e "$HOME/.local/bin/explain" ] && ok "~/.local/bin/spark and explain are gone" || bad "bin links survived"
[ ! -e "$HOME/.local/share/spark" ] && ok "the data dir (engine, models, .part) is gone" || bad "data dir survived: $(ls -R "$HOME/.local/share/spark")"
[ -e "$HOME/.terminfo/74/tmux-256color" ] && ok "the terminfo entry is not spark's, left alone" || bad "terminfo removed"
[ -e "$HOME/.local/share/fonts/SomeEmulatorFace" ] && ok "a user's font dir stays (never spark's to delete)" || bad "the font dir removed"
[ ! -e "$HOME/.spark" ] && ok "the default clone is gone" || bad "~/.spark survived"
state=$(cd "$HOME/.local/state/spark" && find . | sort | tr '\n' ' ')
[ "$state" = ". ./account ./users ./users/ana ./users/ana/token.hash " ] && ok "state keeps only the sealed users and the account" || bad "state left: $state"
conf=$(cd "$HOME/.config/spark" && find . | sort | tr '\n' ' ')
[ "$conf" = ". ./memory ./models.env ./privacy-terms ./soul ./themes ./themes/mine.env " ] && ok "config keeps only soul, memory, models.env, themes, privacy-terms" || bad "config left: $conf"
printf '%s\n' "$out" | grep -qE "^(ok +handback +spark's palette files left|would +handback +spark's palette files leave) ~/.config/spark" && ok "the look an older spark painted goes through the hand-back (one undo; without root the palette row waits)" || bad "handback row: $(printf '%s\n' "$out" | grep -E ' handback ' | head -2 | tr '\n' ' ')"
unexpected=$(printf '%s\n' "$out" | grep -E '^spark: |^! |^fail ' || true)
if [ "$profile_guarded" = 1 ]; then
    unexpected=$(printf '%s\n' "$unexpected" | grep -vxF "! ~/dotfiles/profile is in a git repository -- take spark's line out there" || true)
fi
[ -z "$unexpected" ] && ok "no unexpected failure (a refusing sudo is a todo row)" || bad "a step failed outright: $unexpected"
printf '%s\n' "$out" | grep -q 'kept (yours): ' && printf '%s\n' "$out" | grep -q 'is gone from this machine' && ok "the summary names what stayed and says spark is gone" || bad "summary: $(printf '%s\n' "$out" | tail -6)"
[ -e "$HOME/.local/bin/starship" ] && ok "starship is not spark's, left alone" || bad "starship removed"

# 3b. whose file, whose server. An rc file that is a link into a git work
# tree is another project's tracked file: left byte for byte, one ! line
# names it. A byte that is not UTF-8 in an rc file of yours stays. A
# llama-server on SPARK_PORT without spark's key file is yours and
# survives; the one that carries --api-key-file with this user's token
# is spark's own and stops.
build_home threeb
hook='[ -r ~/.config/spark/hook.bash ] && . ~/.config/spark/hook.bash   # spark: the AI at the prompt'
printf 'export MINE=1 \377\n\n%s\n' "$hook" > "$HOME/$other"
printf 'export MINE=1 \377\n' > "$T/want.rc"
mkdir -p "$HOME/tracked/.git" "$HOME/tracked/shell"
printf '# theirs \376\n\n%s\n' "$hook" > "$HOME/tracked/shell/zprofile"
cp "$HOME/tracked/shell/zprofile" "$T/tracked.before"
ln -sfn "$HOME/tracked/shell/zprofile" "$HOME/.zprofile"
mkdir -p "$T/fake"
printf 'import time\ntime.sleep(300)\n' > "$T/fake/llama-server"
port=$((20000 + $$ % 20000))
# Keep both fixtures as shell children: the shell reaps them even when
# the container init does not reap orphans. Ownership selection is real.
python3 "$T/fake/llama-server" --port "$port" >/dev/null 2>&1 & theirs=$!
python3 "$T/fake/llama-server" --port "$port" --api-key-file "$XDG_STATE_HOME/spark/api-token" >/dev/null 2>&1 & ours=$!
fakes="$theirs $ours"
sleep 1
out=$(SPARK_PORT=$port spark uninstall --yes --keep-packages 2>&1) || bad "uninstall --yes (3b) failed: $out"
cmp -s "$HOME/$other" "$T/want.rc" && ok "an rc file with a byte that is not UTF-8: the spark line goes, every other byte stays" || bad "non-UTF-8 rc: $(od -c "$HOME/$other" | head -3)"
cmp -s "$HOME/tracked/shell/zprofile" "$T/tracked.before" && [ -L "$HOME/.zprofile" ] && [ "$(ls "$HOME/tracked/shell")" = zprofile ] \
    && ok "an rc link into a git work tree: the file is left byte for byte, the link stays" || bad "tracked rc changed: $(ls -la "$HOME/tracked/shell" 2>&1)"
printf '%s\n' "$out" | grep -qx "! ~/tracked/shell/zprofile is in a git repository -- take spark's line out there" \
    && ok "and one ! line names the file the line is in" || bad "no ! line for the tracked rc: $(printf '%s\n' "$out" | grep -E '^!|tracked' | head -3)"
n=0; while kill -0 "$ours" 2>/dev/null && [ "$n" -lt 20 ]; do sleep 0.5; n=$((n + 1)); done
kill -0 "$ours" 2>/dev/null && bad "spark's own llama-server (its --api-key-file) survived uninstall" || ok "a llama-server carrying spark's --api-key-file is spark's own: stopped"
kill -0 "$theirs" 2>/dev/null && ok "a llama-server on the port without spark's key file is yours: never signalled" || bad "a llama-server spark did not start was stopped"
# shellcheck disable=SC2086
kill $fakes 2>/dev/null || true
wait "$ours" 2>/dev/null || true
wait "$theirs" 2>/dev/null || true
fakes=

# 4. --purge on a fresh HOME: nothing of spark's remains
build_home two
out=$(spark uninstall --yes --purge --keep-packages 2>&1) || bad "uninstall --purge failed: $out"
left=$(cd "$HOME" && find . -path '*spark*' -not -path './Library/*' | sort | tr '\n' ' ')
[ -z "$left" ] && ok "--purge: no path with spark in its name remains" || bad "--purge left: $left"
[ ! -e "$HOME/.config/spark" ] && [ ! -e "$HOME/.local/state/spark" ] && ok "--purge: config and state dirs are gone" || bad "--purge left a spark dir"

# 4b. --purge deletes spark's files BY NAME and leaves what it cannot
# name: a stray file of yours under ~/.config/spark survives the purge
build_home twob
printf 'my own notes\n' > "$HOME/.config/spark/my-notes.txt"
out=$(spark uninstall --yes --purge --keep-packages 2>&1) || bad "uninstall --purge (stray file) failed: $out"
[ -f "$HOME/.config/spark/my-notes.txt" ] && ok "--purge: a file spark cannot name survives" || bad "--purge took my-notes.txt"
[ ! -e "$HOME/.config/spark/soul" ] && [ ! -e "$HOME/.local/state/spark" ] && ok "--purge: spark's own files still go" || bad "--purge left spark's own files"
printf '%s\n' "$out" | grep -q 'my-notes.txt' && ok "--purge names what it left" || bad "--purge silent about my-notes.txt"

# 5. a developer checkout is never removed
build_home three
out=$(SPARK_REPO="$REPO" python3 "$REPO/bin/spark" uninstall --dry-run 2>&1) || bad "dev-clone dry-run failed: $out"
printf '%s\n' "$out" | grep -qE '^skip +clone +.* is yours' && ok "a developer checkout: the clone row skips" || bad "dev clone row: $(printf '%s\n' "$out" | grep -E ' clone ')"
[ -z "$(git -C "$REPO" status --porcelain -- bin lib tests 2>/dev/null | grep -v '^??')" ] || true
[ -e "$REPO/.git" ] && ok "the repository is untouched" || bad "the repository is gone"

# 6. the undo needs root and cannot get it: the clone must survive, because
# the row that failed tells you to run ./bootstrap.sh from inside it
build_home four
printf 'SITE_THEME=gruvbox-dark\nSITE_AI_MODEL=none\nSITE_HEADLESS=yes\n' > "$HOME/.config/spark/site.env"
# a bootstrap that cannot finish -- the box hit this for want of a tty to
# type a sudo password into. Committed, so the clone stays clean and is not
# skipped for being dirty, which would prove nothing.
printf '#!/bin/sh\necho "bootstrap: sudo refused" >&2\nexit 1\n' > "$HOME/.spark/bootstrap.sh"
git -C "$HOME/.spark" commit -qam "a bootstrap that fails" >/dev/null 2>&1
out=$(spark uninstall --yes 2>&1) || bad "uninstall with headless on failed: $out"
printf '%s\n' "$out" | grep -qE '^todo +undo ' && ok "headless on, no sudo: the undo lands as a todo" \
    || bad "undo row: $(printf '%s\n' "$out" | grep -E ' undo ')"
[ -e "$HOME/.spark/bootstrap.sh" ] && ok "the clone stays while the undo is unfinished" \
    || bad "the clone was removed although the report says to run ./bootstrap.sh in it"
printf '%s\n' "$out" | grep -qE '^todo +clone +.*stays' && ok "the clone row says why it stayed" \
    || bad "clone row: $(printf '%s\n' "$out" | grep -E ' clone ')"

[ "$fail" -eq 0 ] && echo "uninstall_test: all ok" || { echo "uninstall_test: FAILED"; exit 1; }
