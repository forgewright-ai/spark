# spark widget.zsh -- the AI at the prompt, for zsh. Sourced by .zshrc
# after fzf. Symlinked from the spark repository.
#
#   ? words    or    words?     Enter sends the line to `spark line`; the
#              command it returns lands IN your line with a hint in the row
#              above the prompt. Nothing runs until you press Enter again.
#   Esc s      asks about whatever line you are on, question mark or not.
#              On an empty line after a failure it puts the failed command
#              back, piped to explain; after the fix works, it offers to
#              keep what happened (spark memory add). You press Enter.
#   * failed   a nonzero exit says so in the row above the next prompt;
#              the next thing spark says there replaces it. No model
#              call, no fork, nothing written: the command you typed on
#              one line and its exit code live in this pane's variables
#              and die with it.
#   Esc k      moves spark's row: 1, 2 or 3 rows above the line you type
#              on (`spark height N` keeps it). A two-line prompt needs 2.
#   Esc v      listens (spark voice on or clear): a pause ends it, and the
#              words land in your line -- as a `? ` question on an empty
#              one. Nothing runs until you press Enter.
#   Esc x      stops spark speaking. Both are bound only where the voice
#              is on or clear when the shell starts; off, the keys stay
#              the shell's own.
#   spark off / spark on        silence / restore (a flag file, checked at
#              every Enter and on the failing path, so one `spark off`
#              reaches every pane at once)
#   SPARK_OFF=1                 in the environment: bind nothing at all
#   spark keys off | on         bind none of the five keys below / bind
#              them again (KEYS=off in keys.env). The ? line, the row,
#              Enter, Ctrl-U, Ctrl-L and paste stay as they are.
#   spark keys                  lists the keys; `spark keys NAME KEY` moves
#              one (ask, recall, height, listen, stop), `none` leaves it to
#              the shell. ~/.config/spark/keys.env holds the choice, read
#              here as the shell starts; the hints name the key you chose.
#              Enter, Ctrl-U, Ctrl-L and paste stay as they are.
#
# The look file ($STATE_DIR/look, written by `spark awaken`, `spark look`
# and `spark height`) is read line by line when it changes -- never
# sourced. Until the machine is awake it only moves the row; awake, it
# adds the built-in colours and how long a failed command ran.
#
# The face (awake, the look's motion and words active, no `spark off`):
# every line spark says in its row carries the mood's face after the
# mark -- `* (^.^) Forty-two`, `! (O.O) <- deletes 3 files`. At an idle
# prompt the resting face sits alone in that row and is erased at Enter,
# so scrollback keeps no face. It is drawn only where the blank row is
# known: the prompt opens with a newline and has as many lines as the
# row's height, or starship draws it. At an empty line it blinks, sleeps
# after five minutes without a key and wakes on the next one -- a `sched`
# timer, builtins only, nothing in the background. The face says nothing.
# With the face off every byte is what it was. Ctrl-C at a prompt leaves
# no face behind either: the next prompt erases the one still standing.
#
# The alert file ($STATE_DIR/alert, written by `spark check`): when a
# check row turns worse, the next prompt says so in spark's row, once in
# each pane -- `! serve: nothing answers -- spark serve on` -- and once
# more when it heals, where the warning was shown. Awake or not; the
# face only where it is on. A failure line goes first and the warning
# waits one prompt; `spark off` keeps it for after `spark on`. A low
# battery is the desktop's to say where there is one. The file
# is read line by line when it changes, never sourced, and no pane
# writes it.

[[ -o interactive ]] || return 0
[[ -n ${_SPARK_WIDGET_LOADED:-} ]] && return 0
_SPARK_WIDGET_LOADED=1
[[ -n ${SPARK_OFF:-} ]] && return 0

: "${SPARK_BIN:=spark}"
# one mark, both OSes: the answer and warn marks are ASCII everywhere
_spark_h='*' _spark_w='!'
# the console font cannot draw …; ASCII there (TERM=linux) or on request
if [[ $TERM == linux || -n ${SPARK_ASCII:-} ]] || { [[ -n ${TMUX:-} ]] && [[ $(tmux display -p '#{client_termname}' 2>/dev/null) == linux ]]; }; then _spark_d='...'
else _spark_d='…'; fi
SPARK_DIR=${XDG_STATE_HOME:-$HOME/.local/state}/spark

# --- liveness marker ---------------------------------------------------------
# contract 6: <shell> <pid> <epoch> [hook] -- the fourth field says this
# shell's exit-code hook is armed; readers ignore fields they do not know.
# EPOCHSECONDS is empty until zsh/datetime is loaded (a bare zsh -f showed
# a two-field marker); load it, and keep 0 as the honest fallback.
zmodload zsh/datetime 2>/dev/null
typeset -g _spark_born=${EPOCHSECONDS:-0}
mkdir -p "$SPARK_DIR/widgets" 2>/dev/null && chmod 700 "$SPARK_DIR" 2>/dev/null
print -r -- "zsh $$ $_spark_born hook" > "$SPARK_DIR/widgets/$$" 2>/dev/null
_spark_gone() { _spark_reap; rm -f "$SPARK_DIR/widgets/$$"; }
autoload -Uz add-zsh-hook
add-zsh-hook zshexit _spark_gone

# --- the keys: today's defaults, moved by ~/.config/spark/keys.env -----------
# `spark keys` writes that file: KEYS_<NAME>=Esc a | Ctrl-g | none (Alt-a
# reads as Esc a). Read line by line, never sourced; a value of any other
# shape keeps the default (the letters are spelled out: a range such as
# a-z follows the locale's collation in bash 4). _spark_key NAME WIDGET binds it: nothing for
# none, else the sequence -- and notes what the key did before, a line of
# _spark_rec. _spark_was holds the shell's own bindings, asked once for
# every key spark takes (one fork, builtins only).
typeset -g _spark_k_ask='Esc s' _spark_k_recall='Esc r' _spark_k_height='Esc k'
typeset -g _spark_k_listen='Esc v' _spark_k_stop='Esc x' _spark_rec='' _spark_esc='' _spark_sq=''
typeset -gA _spark_was
() {
    local f=${XDG_CONFIG_HOME:-$HOME/.config}/spark/keys.env line v n=0 off=0
    [[ -r $f ]] || return 0
    while (( n++ < 32 )) && { IFS= read -r line || [[ -n $line ]]; }; do
        if [[ $line == KEYS=* ]]; then v=${line#*=}; v=${${v#\"}%\"}; [[ $v == off ]] && off=1 || off=0; continue; fi
        [[ $line == KEYS_[A-Z]*=* ]] || continue
        v=${line#*=}; v=${${v#\"}%\"}
        [[ $v == Alt-? ]] && v="Esc ${v#Alt-}"
        [[ $v == (none|Esc\ [abcdefghijklmnopqrstuvwxyz0123456789]|Ctrl-[abefgknoprtvwy]) ]] || continue
        case ${line%%=*} in
            KEYS_ASK) _spark_k_ask=$v ;;
            KEYS_RECALL) _spark_k_recall=$v ;;
            KEYS_HEIGHT) _spark_k_height=$v ;;
            KEYS_LISTEN) _spark_k_listen=$v ;;
            KEYS_STOP) _spark_k_stop=$v ;;
        esac
    done < "$f"
    # KEYS=off (spark keys off): none of the five is bound, so the Esc
    # wait stays the shell's own and no hint names a key
    (( off )) && _spark_k_ask=none _spark_k_recall=none _spark_k_height=none _spark_k_listen=none _spark_k_stop=none
    return 0
}
# the sequence bindkey takes for a key's name: sets _spark_sq ('' for none)
_spark_seq() {
    case $1 in
        Esc\ ?) _spark_sq=$'\e'${1#Esc } ;;
        Ctrl-?) _spark_sq="^${(U)1#Ctrl-}" ;;
        *) _spark_sq='' ;;
    esac
}
() {
    local k out
    local -a ask rows w
    for k in Ctrl-l Ctrl-u "$_spark_k_ask" "$_spark_k_recall" "$_spark_k_height" "$_spark_k_listen" "$_spark_k_stop"; do
        _spark_seq "$k"
        [[ -n $_spark_sq ]] && ask+=("$k" "$_spark_sq")
    done
    out=$(for k _spark_sq in "${ask[@]}"; do bindkey -- "$_spark_sq" 2>/dev/null || print; done)
    rows=("${(@f)out}")
    for k _spark_sq in "${ask[@]}"; do
        w=( ${(z)rows[1]} )
        rows[1]=()
        _spark_was[$k]=${w[2]:-}
    done
}
_spark_key() {
    local key=${(P)${:-_spark_k_$1}} was
    _spark_seq "$key"
    [[ -n $_spark_sq ]] || return 0
    was=${_spark_was[$key]:-}
    [[ -z $was || $was == (undefined-key|self-insert|spark-*) || $was == *[[:cntrl:]]* ]] && was=-
    _spark_rec+="$1"$'\t'"$key"$'\t'"${was[1,40]}"$'\n'
    [[ $key == Esc* ]] && _spark_esc=1
    bindkey -- "$_spark_sq" "$2"
}

# --- the look: read line by line, never sourced -----------------------------
# KEY=value lines; a value holding a control character (an escape) is
# dropped. The marker above doubles as the stamp: the file is read again
# only when it is newer than the marker, then the marker is written anew.
# SPARK_HEIGHT in the environment wins over the file's HEIGHT.
# A FACE_<MOOD> value is kept only as printable ASCII, 8 characters at
# most. BLINK (frames of 0.12 s between two blinks, 0 = never) becomes
# _spark_period, whole seconds: 14 -> 5, 28 -> 10, 50 -> 18, never under 4.
typeset -g _spark_height=1 _spark_lk_had='' _spark_lk_awake='' _spark_lk_colour=''
typeset -g _spark_lk_acc='' _spark_lk_warn='' _spark_lk_motion='' _spark_lk_words=''
typeset -g _spark_fc_idle='' _spark_fc_thinking='' _spark_fc_pleased='' _spark_fc_puzzled=''
typeset -g _spark_fc_alarmed='' _spark_fc_listening='' _spark_fc_asleep='' _spark_fc_waking=''
typeset -g _spark_fc_blink='' _spark_fc_glance=''
typeset -gi _spark_period=0
_spark_look_read() {
    local f=$SPARK_DIR/look line k v n=0
    _spark_height=1 _spark_lk_had='' _spark_lk_awake='' _spark_lk_colour=''
    _spark_lk_acc='' _spark_lk_warn='' _spark_lk_motion='' _spark_lk_words=''
    _spark_fc_idle='' _spark_fc_thinking='' _spark_fc_pleased='' _spark_fc_puzzled=''
    _spark_fc_alarmed='' _spark_fc_listening='' _spark_fc_asleep='' _spark_fc_waking=''
    _spark_fc_blink='' _spark_fc_glance='' _spark_period=0
    if [[ -r $f ]]; then
        _spark_lk_had=1
        while (( n++ < 64 )) && { IFS= read -r line || [[ -n $line ]]; }; do
            [[ $line == [A-Z]*=* ]] || continue
            k=${line%%=*} v=${line#*=}
            [[ $v == *[[:cntrl:]]* ]] && continue
            case $k in
                AWAKE) _spark_lk_awake=$v ;;
                MOTION) _spark_lk_motion=$v ;;
                COLOUR) _spark_lk_colour=$v ;;
                WORDS) _spark_lk_words=$v ;;
                HEIGHT) [[ $v == [1-5] ]] && _spark_height=$v ;;
                SGR_ACCENT) _spark_lk_acc=$v ;;
                SGR_WARN) _spark_lk_warn=$v ;;
                BLINK)
                    if [[ ( $v == [1-9]* || $v == 0 ) && -z ${v//[0-9]/} && ${#v} -le 3 ]]; then
                        _spark_period=$(( (v * 36 + 50) / 100 ))
                        (( v > 0 && _spark_period < 4 )) && _spark_period=4
                    fi ;;
                FACE_?*)
                    [[ -n $v && ${#v} -le 8 && $v != *[![:ascii:]]* ]] || continue
                    case $k in
                        FACE_IDLE) _spark_fc_idle=$v ;;
                        FACE_THINKING) _spark_fc_thinking=$v ;;
                        FACE_PLEASED) _spark_fc_pleased=$v ;;
                        FACE_PUZZLED) _spark_fc_puzzled=$v ;;
                        FACE_ALARMED) _spark_fc_alarmed=$v ;;
                        FACE_LISTENING) _spark_fc_listening=$v ;;
                        FACE_ASLEEP) _spark_fc_asleep=$v ;;
                        FACE_WAKING) _spark_fc_waking=$v ;;
                        FACE_BLINK) _spark_fc_blink=$v ;;
                        FACE_GLANCE) _spark_fc_glance=$v ;;
                    esac ;;
            esac
        done < "$f"
    fi
    [[ ${SPARK_HEIGHT:-} == [1-5] ]] && _spark_height=$SPARK_HEIGHT
}
_spark_look_check() {
    local f=$SPARK_DIR/look m=$SPARK_DIR/widgets/$$
    if [[ -e $f ]]; then
        [[ -z $_spark_lk_had || $f -nt $m ]] || return 0
    else
        [[ -n $_spark_lk_had ]] || return 0
    fi
    _spark_look_read
    print -r -- "zsh $$ $_spark_born hook" > "$m" 2>/dev/null
}
_spark_look_read

# --- the alert: a check row turned worse, said once in this pane ------------
# $SPARK_DIR/alert is `spark check`'s, rewritten whole by a rename: at
# most 8 lines, oldest first, `<seq> <epoch> <mark> <mood> <row> <text>`.
# The prompt hook pays one -nt test for it, against the same marker the
# look file uses, taken before _spark_look_check may write the marker
# anew; _spark_al_due carries the answer, so neither file hides the
# other. It starts set: a new shell reads the standing file once. It
# stays set while a line still waits (a note took this prompt, `spark
# off`, a second line), and the marker is then left as it is. Once
# nothing waits the marker is written anew -- after one more look at the
# look file, should it have changed meanwhile.
# A line is read with `read -r`, never sourced or eval'd, and dropped
# unless its seq is 1 to 12 digits, its mark ! or *, its row a-z, and its
# text printable ASCII, 200 characters at most. The mark and the mood
# shown are this widget's own, chosen by the file's mark; the file's
# mood is not used. A line whose epoch is a day or more from now is
# passed over, the age a check run applies (check.ALERT_HOURS). Said
# once per pane, in memory alone: _spark_al_seen is the highest seq
# shown, _spark_al_rows the rows whose warning this pane showed. A ! line shows when its seq is past the seen
# one (or equal to it for a row not shown yet: two rows of one run). A *
# line shows only for a row in the list, and takes it off: a pane that
# never showed the warning says no heal. One line a prompt, through
# _spark_note: the width, the height and the face are the row's own.
# The battery's own warning is the desktop's: in a terminal of a local
# graphical session its line, warning or heal, is passed over, never
# shown, never waited for and never marked seen. Read at each line, from
# variables alone: ssh first, since X forwarding sets DISPLAY there too.
# macOS sets no display variable and always warns. A tmux pane keeps the
# environment it was made with, so it answers for where it was made.
_spark_desktop() {
    [[ -z ${SSH_CONNECTION:-}${SSH_TTY:-} ]] || return 1
    [[ -n ${WAYLAND_DISPLAY:-}${DISPLAY:-} || ${OSTYPE:-} == darwin* ]]
}
typeset -g _spark_al_due=1 _spark_al_rows=' '
typeset -gi _spark_al_seen=0
_spark_alert() {
    local f=$SPARK_DIR/alert m=$SPARK_DIR/widgets/$$ s e k mood row text shown='' more='' n=0
    [[ -n $_spark_al_due ]] || return 0
    [[ -z $_spark_pending ]] || return 0  # a note took this prompt: the warning waits one
    [[ ! -e $SPARK_DIR/off ]] || return 0 # spark off: silent, and nothing is marked seen
    if [[ -r $f ]]; then
        while (( n++ < 8 )) && { IFS=' ' read -r s e k mood row text || [[ -n $s ]]; }; do
            [[ $s == [1-9]* && -z ${s//[0-9]/} && ${#s} -le 12 ]] || continue
            [[ -n $row && -z ${row//[a-z]/} && ${#row} -le 32 ]] || continue
            [[ -n $text && ${#text} -le 200 && $text != *[[:cntrl:]]* && $text != *[![:ascii:]]* ]] || continue
            [[ $row == battery ]] && _spark_desktop && continue   # the desktop says it
            # a day old or more: never said (check.ALERT_HOURS); a client
            # has no check timer to drop the line
            [[ -n $e && -z ${e//[0-9]/} && ${#e} -le 12 && -n $EPOCHSECONDS ]] &&
                (( EPOCHSECONDS - e >= 86400 || e - EPOCHSECONDS >= 86400 )) && continue
            if [[ $k == "$_spark_w" ]]; then
                (( s > _spark_al_seen )) || { (( s == _spark_al_seen )) && [[ $_spark_al_rows != *" $row "* ]]; } || continue
            elif [[ $k == "$_spark_h" ]]; then
                if [[ $_spark_al_rows != *" $row "* ]]; then
                    # a heal this pane has no warning for: passed over, and seen
                    [[ -z $shown ]] && (( s > _spark_al_seen )) && _spark_al_seen=$s
                    continue
                fi
            else
                continue
            fi
            if [[ -n $shown ]]; then more=1; break; fi
            shown=1
            (( s > _spark_al_seen )) && _spark_al_seen=$s
            if [[ $k == "$_spark_w" ]]; then
                [[ $_spark_al_rows == *" $row "* ]] || _spark_al_rows+="$row "
                _spark_note "$_spark_w $text" alarmed
            else
                _spark_al_rows=${_spark_al_rows/" $row "/ }
                _spark_note "$_spark_h $text" pleased
            fi
        done < "$f"
    fi
    [[ -z $more ]] || return 0            # one more line waits: the next prompt reads again
    _spark_al_due=''
    [[ -e $f ]] || return 0
    [[ $SPARK_DIR/look -nt $m ]] && _spark_look_read
    print -r -- "zsh $$ $_spark_born hook" > "$m" 2>/dev/null
}

# --- is this line a question? -----------------------------------------------
_spark_is_question() {
    local line=$1 w
    local -a m
    [[ $line == \?* ]] && return 0
    [[ $line == *\? ]] || return 1
    w=${line##*[[:space:]]}
    w=${w%\?}
    if [[ -n $w ]]; then
        m=( ${w}?(N) )          # ${w} is literal (no GLOB_SUBST); the ? is the glob
        (( ${#m} )) && return 1
    fi
    return 0
}

# --- colour: three optional exports, plain without them ---------------------
# SPARK_ACCENT_SGR / SPARK_WARN_SGR are SGR parameter strings (`1;94`);
# any rc may export them from a palette. Unset, or not
# digits and semicolons, the line stays plain. The text is cut to the
# width first, then painted: the escapes never count as columns. A
# `* ...` line gets the mark alone in the accent; a `! ...` line is
# whole in warn. Sets _spark_out. On an awake machine whose colour part
# is auto (a terminal that is not dumb, NO_COLOR unset) or on, the look
# file's built-in values stand in for an export that is not there.
# _spark_paint TEXT [N]: N is how many leading characters the accent
# takes -- the mark and its face, or a face alone; without it, the mark.
_spark_paint() {
    local t=$1 n=${2:-} a=${SPARK_ACCENT_SGR:-} w=${SPARK_WARN_SGR:-}
    _spark_out=$t
    if [[ $_spark_lk_awake == yes ]] && [[ $_spark_lk_colour == on || ( $_spark_lk_colour == auto \
            && $TERM != dumb && -z ${NO_COLOR:-} ) ]]; then
        [[ -n $a ]] || a=$_spark_lk_acc
        [[ -n $w ]] || w=$_spark_lk_warn
    fi
    case $t in
        "$_spark_w "*) [[ -n $w && -z ${w//[0-9;]/} ]] \
            && _spark_out=$'\e['"$w"'m'"$t"$'\e[0m' ;;
        *)  [[ -z $n && $t == "$_spark_h "* ]] && n=1
            (( ${n:-0} > 0 )) && [[ -n $a && -z ${a//[0-9;]/} ]] \
                && _spark_out=$'\e['"$a"'m'"${t[1,n]}"$'\e[0m'"${t[n+1,-1]}" ;;
    esac
}

# --- the face: beside the mark, and alone at an idle prompt ------------------
# On when the machine is awake, the look's words and motion are each on
# (or auto at a terminal that is not dumb) and `spark off` is not set.
# Off, nothing here writes a byte.
typeset -g _spark_mood='' _spark_ft='' _spark_fn='' _spark_faced=''
typeset -gi _spark_gen=0
_spark_face_on() {
    [[ $_spark_lk_awake == yes ]] || return 1
    [[ $_spark_lk_words == on || ( $_spark_lk_words == auto && $TERM != dumb ) ]] || return 1
    [[ $_spark_lk_motion == on || ( $_spark_lk_motion == auto && $TERM != dumb ) ]] || return 1
    [[ ! -e $SPARK_DIR/off ]]
}
# _spark_face TEXT: sets _spark_ft, TEXT with the face of _spark_mood
# (idle unless the caller set one) after its mark, and _spark_fn, the
# characters the accent then takes. The mood is spent: the next line is
# idle again. A mood the look file lacks shows the idle face.
_spark_face() {
    local f=''
    _spark_ft=$1 _spark_fn=''
    if [[ $1 == ("$_spark_h"|"$_spark_w")" "* ]] && _spark_face_on; then
        case $_spark_mood in
            thinking) f=$_spark_fc_thinking ;;
            pleased) f=$_spark_fc_pleased ;;
            puzzled) f=$_spark_fc_puzzled ;;
            alarmed) f=$_spark_fc_alarmed ;;
            listening) f=$_spark_fc_listening ;;
        esac
        [[ -n $f ]] || f=$_spark_fc_idle
        if [[ -n $f ]]; then
            _spark_ft="${1[1]} $f ${1[3,-1]}"
            _spark_fn=$(( ${#f} + 2 ))
        fi
    fi
    _spark_mood=''
}
# the resting face, alone in spark's row: the same frame _spark_say draws
_spark_idle_draw() {
    _spark_paint "$1" ${#1}
    print -rn -- $'\e7\e['"$_spark_height"$'A\r\e[2K'"$_spark_out"$'\e8'
    _spark_faced=1
}
# and gone again: only a row the resting face stands in is cleared
_spark_unface() {
    [[ -n $_spark_faced ]] || return 0
    _spark_faced=''
    print -rn -- $'\e7\e['"$_spark_height"$'A\r\e[2K\e8'
}

# --- the hint row: the blank line above the prompt --------------------------
# _spark_height rows up from the cursor (1 unless the look file or
# SPARK_HEIGHT says more: a two-line prompt takes 2), so the edit line must
# be a single row when this runs (a wrapped question would make "the row
# above" the prompt itself), and the text must fit the width (a wrapped
# hint would push the prompt down). The face counts toward that width.
# What it writes replaces the resting face: _spark_faced is spent.
# A prompt on the screen's first row (after clear or Ctrl-L) has no row
# above it. ESC M up and ESC D down, once a row, first open the rows it
# lacks, so the hint never lands on the command line. Where the rows are
# there, the cursor comes back to where it was and nothing moves.
typeset -g _spark_hinted=''   # spark drew in the row above since this prompt came
typeset -g _spark_ri=$'\eM\eM\eM\eM\eM' _spark_ind=$'\eD\eD\eD\eD\eD'
_spark_say() {
    local t=$1 n=$(( 2 * _spark_height ))
    [[ -n $t ]] && _spark_hinted=1
    _spark_face "$t"
    t=$_spark_ft
    (( ${#t} > COLUMNS - 2 )) && t=${t[1,COLUMNS-3]}$_spark_d
    _spark_paint "$t" $_spark_fn
    _spark_faced=''
    print -rn -- "${_spark_ri[1,n]}${_spark_ind[1,n]}"$'\e7\e['"$_spark_height"$'A\r\e[2K'"$_spark_out"$'\e8'
}

# The line streams (contract 4): line 1 -- the command, its danger known --
# arrives first and lands at once; the hint and the proof follow. The
# layout: everything spark says lives in the row above (the mark, the
# pulse, the facts, the hint, an answer); the prompt line holds only the
# command to run, empty for an answer. The mark is painted BEFORE the
# command lands, so a danger line is never in the buffer without its !.
# While spark thinks, the question stays as typed. After line 1, ZLE
# owns the buffer again. Its descriptor callback reads only ready bytes;
# a partial hint never holds up a key. Editing or leaving the line
# cancels the old reader and its model request before another can paint.
zmodload zsh/system 2>/dev/null
typeset -g _spark_rd='' _spark_lp='' _spark_reply_buf='' _spark_reply_for=''
typeset -g _spark_reply_mark='' _spark_reply_tail='' _spark_reply_mood=''
typeset -gi _spark_reply_phase=0
_spark_reap() {
    local fd=$_spark_rd pid=$_spark_lp
    _spark_rd='' _spark_lp='' _spark_reply_buf=''
    if [[ -n $fd ]]; then
        zle -F $fd 2>/dev/null
        exec {fd}<&-
    fi
    [[ -n $pid ]] && kill $pid 2>/dev/null
    return 0
}
_spark_reply() {
    local chunk='' rc line c=$CURSOR
    [[ $1 == $_spark_rd ]] || return 0
    if [[ $BUFFER != $_spark_reply_for || -e $SPARK_DIR/off ]]; then
        _spark_reap
        return 0
    fi
    sysread -i $1 -s 4096 -t 0 chunk
    rc=$?
    (( rc == 4 )) && return 0
    _spark_reply_buf+=$chunk
    if (( ${#_spark_reply_buf} > 8192 )); then _spark_reap; return 0; fi
    # EOF can end a partial hint. It cannot turn a partial proof into a call.
    if (( rc != 0 && _spark_reply_phase == 2 )) && [[ $_spark_reply_buf != *$'\n'* ]]; then
        _spark_reply_buf+=$'\n'
    fi
    while [[ $_spark_reply_buf == *$'\n'* ]]; do
        line=${_spark_reply_buf%%$'\n'*}
        _spark_reply_buf=${_spark_reply_buf#*$'\n'}
        if (( _spark_reply_phase == 2 )); then
            _spark_reply_phase=3
            _spark_mood=$_spark_reply_mood
            [[ -n $line || $_spark_mood == alarmed ]] || _spark_mood=puzzled
            CURSOR=0; zle -R
            _spark_say "$_spark_reply_mark ${line:-no hint came}$_spark_reply_tail"
            CURSOR=$c; zle -R
        else
            case $line in
                proof$'\t'*) _spark_proof=${line#*$'\t'} _spark_proof_for=$_spark_reply_for ;;
            esac
            _spark_reap
            return 0
        fi
    done
    (( rc != 0 )) && _spark_reap
    return 0
}
zle -N _spark_reply
_spark_ask() {
    local line=$1 fd kind cmd hint mark=$_spark_h tail='' mood=''
    _spark_reap
    # the cursor to the line's start: back on the prompt's row, so the
    # hint lands in the blank row above it however far a question wraps
    CURSOR=0; zle -R
    _spark_mood=thinking
    _spark_say "$_spark_h $_spark_d"
    _spark_proof='' _spark_proof_for=''
    # SPARK_HINT_ROW=N: spark line may pulse in that row, N up (text.Busy),
    # while the model answers -- then in the reply's own mark until the hint
    exec {fd}< <(SPARK_HINT_ROW=$_spark_height exec "$SPARK_BIN" line --cwd "$PWD" --shell zsh <<< "$line" 2>/dev/null)
    _spark_lp=$!
    IFS= read -r -u $fd kind
    case $kind in
        cmd$'\t'*|danger$'\t'*)
            cmd=${kind#*$'\t'}
            [[ $kind == danger$'\t'* ]] && mark=$_spark_w tail=' -- read it before Enter' mood=alarmed
            _spark_mood=${mood:-thinking}
            _spark_say "$mark $_spark_d$tail"
            BUFFER=$cmd; CURSOR=$#BUFFER; zle -R
            _spark_rd=$fd _spark_reply_for=$cmd _spark_reply_phase=2
            _spark_reply_mark=$mark _spark_reply_tail=$tail _spark_reply_mood=$mood
            zle -F -w $fd _spark_reply
            return ;;
        answer)
            BUFFER=''; CURSOR=0; zle -R           # an answer leaves the line empty
            IFS= read -r -u $fd hint
            _spark_mood=pleased
            [[ -n $hint ]] || _spark_mood=puzzled
            _spark_say "$_spark_h ${hint:-no answer came}" ;;
        *)
            IFS= read -r -u $fd hint
            [[ -n $kind && $kind != error ]] && hint=$kind    # not contract 4: say what came
            _spark_mood=alarmed
            _spark_say "$_spark_h ${hint:-no model answers}"
            BUFFER=$line; CURSOR=$#BUFFER ;;      # the question stays yours
    esac
    exec {fd}<&-
    _spark_lp=''
    zle -R
}

# --- the failure moment ------------------------------------------------------
# The verbatim command is captured at Enter from $BUFFER -- never from
# history -- and lives in shell variables: per pane, nothing on disk,
# never exported, gone with the shell. A capture still unconsumed at the
# next Enter means no prompt was drawn between them (a PS2 continuation):
# the lines accumulate and the newline refuses the offer.
typeset -g _spark_cmd='' _spark_fail='' _spark_fail_rc=0
typeset -g _spark_explained='' _spark_explained_rc='' _spark_fix='' _spark_offer_fix=''
typeset -g _spark_proof='' _spark_proof_for='' _spark_offer_proof=''
# One list per judgment, the same lists in widget.bash (tests/smoke.py
# compares them). DANGER: head words never offered a re-run. QUIET_ONE:
# exit 1 means "no match" or "differs" for these, not a failure.
# QUIET_RC: 128+INT/QUIT/CONT/TSTP -- Ctrl-C, Ctrl-\, Ctrl-Z and its
# resume are the user's own act (spark itself exits 130 on Ctrl-C too).
_SPARK_DANGER='rm dd mkfs shred chown chmod kill killall pkill shutdown reboot halt poweroff crontab truncate diskutil fdisk parted'
_SPARK_QUIET_ONE='grep egrep fgrep rg ag ack diff cmp test [ pgrep pkill false'
_SPARK_QUIET_RC='130 131 146 148'
# the first success after an explain is the fix -- unless it is only the
# user looking around
_SPARK_LOOKING='ls cd pwd clear cat echo bat eza exit spark explain'

# the head word of one command: the first word past leading VAR=val
# assignments and sudo/env/command/time/nohup, basename'd, mkfs.* folded
# to mkfs. Sets _spark_seg_head.
_spark_head_of() {
    local i=1
    local -a w
    w=( ${=1} )
    while (( i <= ${#w} )); do
        case ${w[i]} in
            [A-Za-z_]*=*|sudo|env|command|time|nohup) (( i++ )) ;;
            *) break ;;
        esac
    done
    _spark_seg_head=${w[i]:-}
    _spark_seg_head=${_spark_seg_head##*/}
    [[ $_spark_seg_head == mkfs.* ]] && _spark_seg_head=mkfs
}

# what a failed command deserves: sets _spark_kind to ask (the offer),
# danger (seen, never re-run) or none. A shell keyword (a continuation
# fragment), a history bang and a line already piping to explain are
# none. EVERY segment of a compound line (&&, ;, |) is classified: one
# dangerous segment makes the whole line danger, so `cp x y && rm -rf x`
# is never re-offered whole through explain.
_spark_kind_of() {
    local cmd=$1 rc=$2 head segs seg
    _spark_kind=none _spark_head=''
    case " $_SPARK_QUIET_RC " in *" $rc "*) return 0 ;; esac
    [[ $cmd == *$'\n'* ]] && return 0
    case $cmd in *"| explain"*|*"|explain"*) return 0 ;; esac
    _spark_head_of "$cmd"
    head=$_spark_seg_head
    _spark_head=$head
    case $head in ''|\!*|spark|explain|done|fi|esac|then|else|do) return 0 ;; esac
    if (( rc == 1 )); then
        case " $_SPARK_QUIET_ONE " in *" $head "*) return 0 ;; esac
    fi
    segs=${cmd//&&/$'\n'}
    segs=${segs//;/$'\n'}
    segs=${segs//|/$'\n'}
    for seg in ${(f)segs}; do
        [[ -n ${seg//[[:space:]]/} ]] || continue
        _spark_head_of "$seg"
        case " $_SPARK_DANGER " in
            *" $_spark_seg_head "*) _spark_kind=danger; _spark_head=$_spark_seg_head; return 0 ;;
        esac
    done
    _spark_kind=ask
    return 0
}

# the test surface: _spark_offer_kind CMD RC prints ask | danger | none
_spark_offer_kind() { _spark_kind_of "$1" "$2"; print -r -- "$_spark_kind"; }

# the failure line goes in the hint row, like every line spark says at
# the prompt, so the next one there replaces it. At precmd time the
# prompt (and its blank row) is not drawn yet: the line waits here, and
# the line editor's start draws it (zle-line-init, after the prompt),
# with its mood (_spark_note TEXT [MOOD]). With no line waiting, the
# resting face is drawn there instead (_spark_idle) -- at a fresh prompt
# only, never at a continuation line, whose row above is the command.
typeset -g _spark_pending='' _spark_pending_mood='' _spark_fresh=''
_spark_note() { _spark_pending=$1 _spark_pending_mood=${2:-}; }
_spark_line_init() {
    local fresh=$_spark_fresh
    _spark_fresh='' _spark_bl=$BUFFERLINES
    (( ++_spark_gen ))                    # a tick from an earlier line is stale
    if [[ -n $_spark_pending ]]; then
        _spark_mood=$_spark_pending_mood
        _spark_say "$_spark_pending"
        _spark_pending='' _spark_pending_mood=''
    fi
    [[ -n $fresh && $CONTEXT == start ]] || return 0
    _spark_idle
}
zle -N _spark_line_init
autoload -Uz add-zle-hook-widget && add-zle-hook-widget line-init _spark_line_init

# --- the resting face at an idle prompt --------------------------------------
# Drawn only where the blank row is known to be there: the prompt opens
# with a newline and has as many lines as the row is high, or starship
# draws the blank row (its add_newline). Anywhere else the row above
# holds the last command's output, and nothing is drawn. A note already
# in the row keeps it: it carries its own face.
#
# Motion (zsh only): _spark_tick is a `sched` event, so zle runs it
# while it waits for a key -- builtins alone, no process, nothing in the
# background. A tick draws only at a fresh prompt whose line is empty
# and whose row holds no note, with the face still on and the terminal
# the size it was. A blink is the blink face for one 0.12 s beat
# (zselect, cut short by a key it does not read), every _spark_period
# seconds; each third is a glance. After _spark_sleep_after seconds
# with no key the face sleeps, two frames in turn every 2 s; the next
# key (zle-line-pre-redraw) draws the waking face, and the tick after it
# the resting one. Text in the line: the face stands still. A resize or
# Ctrl-L: the tick stops until the next prompt. A generation counter
# makes a tick from an earlier prompt a no-op. Without zsh/sched or
# zsh/zselect the face is still. SPARK_IDLE_SLEEP is the tests' seam for
# the 300 seconds, nothing a person sets.
typeset -gi _spark_keyed=0 _spark_blinks=0 _spark_sleep_after=300
typeset -g _spark_can_tick='' _spark_asleep='' _spark_waking='' _spark_zz='' _spark_cols='' _spark_rows=''
[[ ${SPARK_IDLE_SLEEP:-} == [1-9]* && -z ${SPARK_IDLE_SLEEP//[0-9]/} && ${#SPARK_IDLE_SLEEP} -le 5 ]] \
    && _spark_sleep_after=$SPARK_IDLE_SLEEP
zmodload zsh/sched 2>/dev/null && zmodload zsh/zselect 2>/dev/null && _spark_can_tick=1
_spark_idle() {
    local nl
    [[ -n $_spark_fc_idle ]] && (( ${COLUMNS:-80} > 12 )) && _spark_face_on || return 0
    if [[ -z ${STARSHIP_SHELL:-} ]]; then
        [[ $PROMPT == $'\n'* ]] || return 0
        nl=${PROMPT//[^$'\n']/}
        (( ${#nl} == _spark_height )) || return 0
    fi
    [[ -n $_spark_hinted ]] || _spark_idle_draw "$_spark_fc_idle"
    [[ -n $_spark_can_tick ]] || return 0
    _spark_cols=$COLUMNS _spark_rows=$LINES _spark_keyed=${EPOCHSECONDS:-${SECONDS%.*}}
    _spark_asleep='' _spark_waking='' _spark_zz=''
    _spark_arm
}
# one tick from now, and only one: an earlier one of spark's is dropped
_spark_arm() {
    local -i i n=${1:-0} left
    if (( n == 0 )); then
        n=$_spark_period
        left=$(( _spark_sleep_after - ( ${EPOCHSECONDS:-${SECONDS%.*}} - _spark_keyed ) ))
        (( n == 0 || left < n )) && n=$left
        (( n < 1 )) && n=1
    fi
    for (( i = ${#zsh_scheduled_events}; i > 0; i-- )); do
        [[ ${zsh_scheduled_events[i]} == *:_spark_tick\ * ]] && sched -$i
    done
    sched +$n _spark_tick $_spark_gen
}
_spark_tick() {
    (( ${1:-0} == _spark_gen )) || return 0
    zle && zle spark-tick                 # a widget: it reads the line
    return 0
}
spark-tick() {
    local f
    local -a ready
    [[ $COLUMNS == $_spark_cols && $LINES == $_spark_rows && $CONTEXT == start ]] || return 0
    if ! _spark_face_on; then             # spark off, from any pane: the face goes
        (( BUFFERLINES == 1 )) && _spark_unface
        return 0
    fi
    if [[ -n $_spark_waking ]]; then
        _spark_waking=''
        [[ -n $_spark_faced && -z $_spark_hinted ]] && (( BUFFERLINES == 1 )) \
            && _spark_idle_draw "$_spark_fc_idle"
    elif [[ -n $BUFFER || -n $_spark_hinted ]]; then
        :                                 # text in the line, or a note in the row: still
    elif (( ${EPOCHSECONDS:-${SECONDS%.*}} - _spark_keyed >= _spark_sleep_after )); then
        _spark_asleep=1
        if [[ -z $_spark_zz ]]; then _spark_zz=1 f=$_spark_fc_asleep
        else _spark_zz='' f=$_spark_fc_blink; fi
        [[ -n $f ]] && _spark_idle_draw "$f"
        _spark_arm 2
        return 0
    elif (( _spark_period > 0 )); then
        (( ++_spark_blinks ))
        f=$_spark_fc_blink
        (( _spark_blinks % 3 == 0 )) && f=${_spark_fc_glance:-$f}
        if [[ -n $f ]]; then
            _spark_idle_draw "$f"
            zselect -a ready -t 12 -r 0   # one beat; a key ends it, and is not read
            _spark_idle_draw "$_spark_fc_idle"
        fi
    fi
    _spark_arm
}
zle -N spark-tick
# a key came: the one variable this tests is _spark_asleep. It also
# keeps how many rows the line takes (_spark_bl), for a prompt that ends
# with no Enter.
_spark_keyed_hook() {
    [[ -n $_spark_rd && $BUFFER != $_spark_reply_for ]] && _spark_reap
    _spark_keyed=${EPOCHSECONDS:-${SECONDS%.*}} _spark_bl=$BUFFERLINES
    [[ -n $_spark_asleep ]] || return 0
    _spark_asleep='' _spark_zz=''
    [[ -n $_spark_faced && -z $_spark_hinted && -n $_spark_fc_waking ]] || return 0
    _spark_idle_draw "$_spark_fc_waking"
    _spark_waking=1
    _spark_arm 1
}
zle -N _spark_keyed_hook
add-zle-hook-widget line-pre-redraw _spark_keyed_hook
# The resting face and a prompt that ends some other way than spark's
# Enter. A line accepted by a widget that is not spark's ends in
# zle-line-finish, with the cursor still in the line: the face goes
# there, as at Enter. Ctrl-C ends in no hook at all (zsh 5.9:
# zle-line-finish does not fire). A TRAPINT function would see it, but
# with one that returns 128+INT zsh runs no precmd after a Ctrl-C at
# the prompt, the user's own hooks included: spark defines none. So
# the face is still marked when the next prompt's hook runs
# (_spark_failed), and it erases it from there: the line took one row
# (_spark_bl) and zsh ended it with one newline, so the face stands its
# height and one row up. A line of more rows keeps its face.
typeset -gi _spark_bl=1
_spark_line_finish() {
    _spark_reap
    [[ -n $_spark_faced ]] || return 0
    (( BUFFERLINES == 1 )) && _spark_unface
    _spark_faced=''
}
zle -N _spark_line_finish
add-zle-hook-widget line-finish _spark_line_finish
# Ctrl-L keeps whatever it was, and the tick stops: the screen is new
_spark_orig_clear=${_spark_was[Ctrl-l]:-}
[[ -z $_spark_orig_clear || $_spark_orig_clear == (undefined-key|spark-clear-screen|\"*) ]] && _spark_orig_clear=clear-screen
spark-clear-screen() {
    _spark_reap
    (( ++_spark_gen ))
    _spark_faced='' _spark_asleep='' _spark_waking=''
    zle "$_spark_orig_clear"
}
zle -N spark-clear-screen
bindkey '^L' spark-clear-screen

# a capture still here means no prompt came between: a PS2 continuation
_spark_capture() {
    if [[ -n $_spark_cmd ]]; then _spark_cmd=$_spark_cmd$'\n'$1
    else _spark_cmd=$1; fi
}

# how long a command ran, for a failure on an awake machine
typeset -g _SPARK_LONG=30 _spark_t0=''

# $? is read first and handed back last, so a later precmd (a git
# prompt, starship) still sees the command's own status. A resting face
# the last prompt left standing (Ctrl-C) is erased first. Then the alert
# file's one test, the look file (one stat while it has not changed),
# the failure moment, and the alert in a row no note took.
_spark_failed() {
    local rc=$? took='' d
    _spark_reap
    if [[ -n $_spark_faced ]]; then       # no Enter ended the last prompt: its face still stands
        _spark_faced=''
        (( _spark_bl == 1 && _spark_height + 1 < ${LINES:-0} )) \
            && print -rn -- $'\e7\e['"$(( _spark_height + 1 ))"$'A\r\e[2K\e8'
    fi
    _spark_fresh=1                        # a prompt is coming: the resting face may go above it
    [[ -n $_spark_al_due || $SPARK_DIR/alert -nt $SPARK_DIR/widgets/$$ ]] && _spark_al_due=1
    _spark_look_check
    if [[ -n $_spark_t0 && $_spark_lk_awake == yes ]]; then
        d=$(( ${EPOCHSECONDS:-${SECONDS%.*}} - _spark_t0 ))
        if (( d > _SPARK_LONG )); then
            if (( d < 90 )); then took=" after $d s"; else took=" after $(( d / 60 )) min"; fi
        fi
    fi
    _spark_t0=''
    _spark_failure $rc "$took"
    _spark_alert
    return $rc
}

# the failure moment: RC and, for a long command, " after N s|min"
_spark_failure() {
    local rc=$1 took=$2 cmd=$_spark_cmd
    _spark_cmd='' _spark_hinted='' _spark_pending=''   # a new prompt: the row above is not spark's
    unset SPARK_EXPLAIN_CMD SPARK_EXPLAIN_RC
    _spark_offer_fix=''
    # no capture: an empty Enter, Ctrl-C at the prompt, or a key spark
    # does not own. Nothing prints twice; a standing offer survives.
    [[ -n $cmd ]] || return 0
    if (( rc == 0 )); then
        if [[ $cmd == *"| explain"* || $cmd == *"|explain"* ]]; then
            _spark_explained=${_spark_fail:-$_spark_explained}   # the offer was taken
            _spark_explained_rc=${_spark_fail_rc:-$_spark_explained_rc}
            _spark_offer_fix=1                                    # a second Esc s now proposes the fix
            _spark_fix=''
        elif [[ $cmd == "spark memory add"* ]]; then
            _spark_explained='' _spark_fix=''                    # the fact was kept
        elif [[ -n $_spark_explained && -z $_spark_fix ]]; then
            case " $_SPARK_LOOKING " in
                *" ${${=cmd}[1]:-} "*) ;;
                *) _spark_fix=$cmd ;;     # the first success after an explain
            esac
        fi
        if [[ -n $_spark_proof && $cmd == "$_spark_proof_for" ]]; then
            # contract 4's proof line: the proposed command just ran --
            # the read-only check is one Esc s away
            _spark_offer_proof=$_spark_proof
            if [[ $_spark_k_ask == none ]]; then _spark_note "$_spark_h done -- check it: $_spark_proof" pleased
            else _spark_note "$_spark_h done -- $_spark_k_ask checks it: $_spark_proof" pleased; fi
            _spark_proof='' _spark_proof_for=''
        fi
        _spark_fail=''
        return 0
    fi
    if [[ $cmd == *"| explain"* || $cmd == *"|explain"* ]]; then
        return 0                          # explain itself failed: the offer stays
    fi
    _spark_kind_of "$cmd" $rc
    [[ $_spark_kind == none ]] && return 0
    # stat'd on a failing path -- and, where the face is on, once a prompt
    # (_spark_face_on)
    if [[ -e $SPARK_DIR/off ]]; then
        _spark_fail=''
        return 0
    fi
    if [[ $_spark_kind == danger ]]; then
        _spark_fail=''
        _spark_note "$_spark_h failed ($rc)$took -- $_spark_head is not re-run; ? words asks about it" alarmed
    else
        _spark_fail=$cmd _spark_fail_rc=$rc _spark_explained='' _spark_explained_rc='' _spark_fix=''
        # failure memory: the ONE file this hook may read -- the
        # hash->fix index the ledger writes. Builtins only: no fork.
        local _fk='' _fh _fhd _frc _ffx
        if [[ -r $SPARK_DIR/fails ]]; then
            while read -r _fh _fhd _frc _ffx; do
                if [[ $_fhd == "$_spark_head" && $_frc == "$rc" ]]; then _fk=$_ffx; break; fi
            done < "$SPARK_DIR/fails"
        fi
        if [[ -n $_fk ]]; then
            _spark_note "$_spark_h failed ($rc)$took -- last time this fixed it: $_fk" alarmed
        elif [[ $_spark_k_ask == none ]]; then
            _spark_note "$_spark_h failed ($rc)$took -- ? words asks about it" alarmed
        elif (( rc == 127 )); then
            _spark_note "$_spark_h failed (127)$took -- $_spark_head not found; $_spark_k_ask gets the install line" alarmed
        else
            _spark_note "$_spark_h failed ($rc)$took -- $_spark_k_ask asks why" alarmed
        fi
    fi
    return 0
}
add-zsh-hook precmd _spark_failed         # add-zsh-hook refuses a duplicate

# --- Enter: wrap whatever accept-line already is ----------------------------
_spark_orig_accept=${widgets[accept-line]#user:}
[[ $_spark_orig_accept == builtin ]] && _spark_orig_accept=.accept-line
spark-accept-line() {
    _spark_reap
    (( ++_spark_gen ))                    # no tick while the command runs
    if [[ -n $_spark_faced ]]; then
        # the resting face goes before the line does: scrollback keeps
        # none. From the prompt's own row, however far the line wraps.
        local c=$CURSOR
        (( BUFFERLINES > 1 )) && { CURSOR=0; zle -R; }
        _spark_unface
        CURSOR=$c
    fi
    if [[ -e $SPARK_DIR/off ]]; then
        _spark_cmd=''                     # off: nothing arms, nothing prints
        zle "$_spark_orig_accept"
        return
    fi
    if ! _spark_is_question "$BUFFER"; then
        [[ -n $_spark_cmd ]] || _spark_t0=${EPOCHSECONDS:-${SECONDS%.*}}   # how long it runs
        _spark_capture "$BUFFER"          # verbatim, before anything expands
        zle "$_spark_orig_accept"
        return
    fi
    _spark_ask "$BUFFER"                  # a question: nothing runs, nothing
}                                         # is captured, no prompt is drawn
zle -N spark-accept-line
bindkey '^M' spark-accept-line
bindkey '^J' spark-accept-line

# --- Ctrl-U: an emptied line takes its hint with it ------------------------
# The hint labels the line; once the user empties the line, it labels
# nothing. Ctrl-U keeps whatever it already was (kill-whole-line unless
# the rc chose another), then clears the row above -- only when the line
# is now empty and spark drew in that row since the prompt came: a row
# spark never wrote is never touched.
_spark_orig_kill=${_spark_was[Ctrl-u]:-}
[[ -z $_spark_orig_kill || $_spark_orig_kill == (undefined-key|spark-kill-line|\"*) ]] && _spark_orig_kill=kill-whole-line
spark-kill-line() {
    _spark_reap
    zle "$_spark_orig_kill"
    [[ -z $BUFFER && -n $_spark_hinted ]] || return 0
    _spark_say ''
    _spark_hinted=''
}
zle -N spark-kill-line
bindkey '^U' spark-kill-line

# --- Esc s: ask about this line, no question mark needed --------------------
# On an empty line it serves the failure moment first: a pending failure
# becomes `cmd 2>&1 | explain` in your line (the command and its exit
# code ride along for that one run); a fix that just worked becomes a
# `spark memory add` line. Either way you press Enter.
spark-ask() {
    local fact
    if [[ -n $BUFFER ]]; then _spark_ask "$BUFFER"; return; fi
    if [[ -n $_spark_fail && $_spark_fail_rc == 127 ]]; then
        # command not found: Esc s asks for the install line (known tools
        # answer offline in `spark line`, the rest through the model)
        local SPARK_EXPLAIN_CMD=$_spark_fail SPARK_EXPLAIN_RC=127
        export SPARK_EXPLAIN_CMD SPARK_EXPLAIN_RC
        _spark_fail=''
        _spark_ask "install it"
    elif [[ -n $_spark_fail ]]; then
        # braces catch a compound's every branch; a trailing ; would
        # double up inside them, so it is trimmed
        fact=$_spark_fail
        while [[ $fact == *[\;\ ] ]]; do fact=${fact%?}; done
        export SPARK_EXPLAIN_CMD=$fact SPARK_EXPLAIN_RC=$_spark_fail_rc
        BUFFER="{ $fact; } 2>&1 | explain"
        CURSOR=$#BUFFER
        _spark_say "$_spark_h Enter explains the error"
    elif [[ -n $_spark_offer_proof ]]; then
        # the proof the line proposed: lands ready to run, read-only
        BUFFER=$_spark_offer_proof
        CURSOR=$#BUFFER
        _spark_offer_proof=''
        _spark_say "$_spark_h Enter runs the check"
        zle -R
    elif [[ -n $_spark_offer_fix ]]; then
        # the second Esc s, right after the explain: the corrected command
        export SPARK_EXPLAIN_CMD=$_spark_explained SPARK_EXPLAIN_RC=${_spark_explained_rc:-1}
        _spark_offer_fix=''
        _spark_ask "? fix it"
    elif [[ -n $_spark_fix ]]; then
        # the accepted fix also lands in the failure memory (a fork is
        # fine HERE: Esc s is the user's own key, not the prompt hook)
        "$SPARK_BIN" history --fix-worked "$_spark_fix" >/dev/null 2>&1 </dev/null
        fact="$_spark_explained failed until: $_spark_fix"
        BUFFER="spark memory add ${(qq)fact}"
        CURSOR=$#BUFFER
        _spark_say "$_spark_h Enter remembers the fix"
    else
        _spark_mood=puzzled
        _spark_say "$_spark_h type a question, then $_spark_k_ask"
    fi
    zle -R
}
zle -N spark-ask
_spark_key ask spark-ask

# --- Esc r: intent search over the shell's own history ---------------------
typeset -g _spark_recall_for=''
typeset -ga _spark_recall_cands
typeset -g _spark_recall_i=0
# land candidate _spark_recall_i in the line; a `!<TAB>` prefix from
# `spark recall` means the line can destroy -- stripped, and the warn
# mark shows instead of the answer mark
_spark_recall_show() {
    local cand=${_spark_recall_cands[$_spark_recall_i]} mark=$_spark_h note=''
    if [[ $cand == $'!\t'* ]]; then
        cand=${cand#$'!\t'}
        mark=$_spark_w note=' -- careful' _spark_mood=alarmed
    fi
    BUFFER=$cand
    CURSOR=$#BUFFER
    _spark_recall_for=$cand
    _spark_say "$mark $_spark_recall_i/${#_spark_recall_cands[@]}$note -- $_spark_k_recall for the next"
    zle -R
}
spark-recall() {
    [[ -e $SPARK_DIR/off ]] && return
    if [[ -n $BUFFER && $BUFFER == $_spark_recall_for && ${#_spark_recall_cands[@]} -gt 0 ]]; then
        _spark_recall_i=$(( _spark_recall_i % ${#_spark_recall_cands[@]} + 1 ))
        _spark_recall_show
        return
    fi
    local intent=$BUFFER
    if [[ -z $intent ]]; then
        _spark_mood=puzzled
        _spark_say "$_spark_h type what the command did, then $_spark_k_recall"
        zle -R
        return
    fi
    _spark_mood=thinking
    _spark_say "$_spark_h $_spark_d"
    local out
    # SPARK_HINT_ROW=N: spark recall may pulse in that row while it asks
    out=$(fc -ln -400 2>/dev/null | SPARK_HINT_ROW=$_spark_height "$SPARK_BIN" recall "$intent" 2>/dev/null)
    if [[ -z $out ]]; then
        _spark_mood=puzzled
        _spark_say "$_spark_h nothing in your history matches"
        zle -R
        return
    fi
    _spark_recall_cands=("${(@f)out}")
    _spark_recall_i=1
    _spark_recall_show
}
zle -N spark-recall
_spark_key recall spark-recall

# --- Esc k: move spark's row -------------------------------------------------
# 1, 2, 3, then 1 again: the row spark writes in, counted up from the line
# you type on. A two-line prompt (starship's default) needs 2. `spark
# height N` keeps the choice for every shell (quietly; without it the
# choice lasts this shell); a test line shows where the row is now. A row
# spark drew in at the old height is cleared first, and only that one.
spark-height() {
    local n=1
    [[ -e $SPARK_DIR/off ]] && return
    (( _spark_height < 3 )) && n=$(( _spark_height + 1 ))
    [[ -n $_spark_hinted ]] && _spark_say ''
    _spark_unface                         # the resting face leaves the old row too
    _spark_height=$n
    [[ -n ${SPARK_HEIGHT:-} ]] && SPARK_HEIGHT=$n
    "$SPARK_BIN" height $n </dev/null >/dev/null 2>&1
    _spark_say "$_spark_h spark writes here -- $_spark_k_height moves it"
    zle -R
}
zle -N spark-height
_spark_key height spark-height

# --- Esc v: listen; Esc x: stop speaking -------------------------------------
# Esc v hands the hearing to `spark voice listen --buffer` (the words on
# stdout and nothing else; a pause ends them) and lands the words at the
# cursor -- on an empty line as a `? ` question, so Enter asks spark and
# never runs what was heard. While it listens the row says so. Esc x is
# `spark voice stop`.
spark-listen() {
    local words rc
    [[ -e $SPARK_DIR/off ]] && return
    _spark_mood=listening
    _spark_say "$_spark_h listening -- a pause ends it"
    zle -R
    words=$("$SPARK_BIN" voice listen --buffer </dev/null 2>/dev/null)
    rc=$?
    words=${words//[[:cntrl:]]/ }
    if (( rc == 0 )) && [[ -n ${words//[[:space:]]/} ]]; then
        if [[ -z $BUFFER ]]; then
            BUFFER="? $words"; CURSOR=$#BUFFER
            _spark_say "$_spark_h heard -- Enter asks it"
        else
            [[ -n $LBUFFER && $LBUFFER != *[[:space:]] ]] && words=" $words"
            LBUFFER+=$words
            _spark_say "$_spark_h heard -- in your line"
        fi
    elif (( rc == 1 || rc == 130 )); then
        _spark_mood=puzzled
        _spark_say "$_spark_h nothing heard"
    else
        _spark_say "$_spark_h $_spark_k_listen needs the voice -- spark voice on"
    fi
    zle -R
}
zle -N spark-listen
spark-hush() { "$SPARK_BIN" voice stop </dev/null >/dev/null 2>&1; }
zle -N spark-hush
# bound only where the voice is on or clear as the shell starts --
# SPARK_VOICE from the environment, else spark.env's line, read line by
# line and never sourced; off, Esc x stays zsh's execute-named-cmd
typeset -g _spark_voice=${SPARK_VOICE-}
if [[ -z $_spark_voice && -r ${XDG_CONFIG_HOME:-$HOME/.config}/spark/spark.env ]]; then
    () {
        local line n=0
        while (( n++ < 256 )) && { IFS= read -r line || [[ -n $line ]]; }; do
            [[ $line == SPARK_VOICE=* ]] && _spark_voice=${line#SPARK_VOICE=}
        done < "${XDG_CONFIG_HOME:-$HOME/.config}/spark/spark.env"
    }
fi
_spark_voice=${${_spark_voice#\"}%\"}
if [[ ${(L)_spark_voice} == (on|clear) ]]; then
    _spark_key listen spark-listen
    _spark_key stop spark-hush
fi
# what each key did before spark took it, for `spark keys`: written only
# when it is not what the file already says
() {
    local f=$SPARK_DIR/replaced.zsh old=''
    [[ -r $f ]] && old=$(<$f)
    [[ $old == ${_spark_rec%$'\n'} ]] || print -rn -- "$_spark_rec" >| "$f"
} 2>/dev/null

# --- paste inspection: a multi-line paste into an EMPTY prompt --------------
# Read through the closing marker, including across a pause (newlines
# stay literal). For two or more lines into an empty prompt, one answer/danger
# line from `spark line --paste` lands in the hint row. spark off (and
# SPARK_OFF at load) disable the inspection; the paste always lands.
spark-bracketed-paste() {
    local before=$BUFFER buf='' ch
    _spark_reap
    while IFS= read -r -k 1 ch; do
        buf+=$ch
        [[ $buf == *$'\e[201~' ]] && { buf=${buf%$'\e[201~'}; break; }
    done
    LBUFFER+=$buf
    [[ -e $SPARK_DIR/off ]] && return
    if [[ -z $before && $BUFFER == *$'\n'?* ]]; then
        local out kind text
        out=$(print -rn -- "$BUFFER" | SPARK_HINT_ROW=$_spark_height "$SPARK_BIN" line --paste 2>/dev/null)
        kind=${out%%$'\n'*}
        text=${out#*$'\n'}
        text=${text%%$'\n'*}
        case $kind in
            danger) _spark_mood=alarmed; _spark_say "$_spark_w $text -- pasted, not run" ;;
            answer) _spark_mood=pleased; _spark_say "$_spark_h $text -- pasted, not run" ;;
        esac
        zle -R
    fi
}
zle -N bracketed-paste spark-bracketed-paste
# Esc and s are two keystrokes: give them a full second to be one chord
# (only where a key of spark's starts with Esc)
[[ -n $_spark_esc ]] && KEYTIMEOUT=100
unset _spark_was _spark_rec _spark_esc
