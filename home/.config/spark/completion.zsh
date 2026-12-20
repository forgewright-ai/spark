# spark completion.zsh -- TAB completes spark's verbs and their names.
# Self-contained and sourced by hook.zsh. Registered only when compinit is
# live -- nothing here runs compinit, so without it this file degrades
# silently (functions defined, nothing bound). Offline
# always, no python: the dynamic names come from the repository
# `command -v spark` links into (readlink), models by sed over
# the four model lists; when any of that fails, the static words
# still complete, silently. Binds no key of its own.
# Not completed on purpose (plumbing, or aliases of ver):
#   line version --version
# Older spellings, still dispatched and named nowhere (serve boot|share,
# serve --login|--audit, model --chat and status took their places):
#   forge ember headless share brain

_spark_repo() {
    # ~/.local/bin/spark is a symlink to <repo>/bin/spark; print <repo>
    local bin link
    bin=$(command -v spark 2>/dev/null) || return 1
    link=$(readlink "$bin" 2>/dev/null) || return 1
    case $link in /*) ;; *) link=${bin%/*}/$link ;; esac
    link=${link%/spark}
    print -r -- "${link%/bin}"
}

_spark_model_names() {
    # MODEL_QWEN3_1_7B= -> qwen3-1-7b, the same mapping bootstrap.sh makes
    # (tr 'A-Z_' 'a-z-'); the _LICENSE, _NOTE and _TESTED keys are not models
    local repo
    repo=$(_spark_repo) || return 0
    sed -n 's/^MODEL_\([A-Z0-9_]*\)=.*/\1/p' \
        "$repo/models.env" "$HOME/.config/spark/models.env" 2>/dev/null \
        | sed -e '/_LICENSE$/d' -e '/_NOTE$/d' -e '/_TESTED$/d' | tr 'A-Z_' 'a-z-'
}

_spark_mcp_names() {
    # MCP_SERVER_OUT= -> out: the servers on the list (contract 16); the
    # _TRUST keys are no servers
    sed -n 's/^MCP_SERVER_\([A-Z0-9_]*\)=.*/\1/p' "${XDG_CONFIG_HOME:-$HOME/.config}/spark/mcp.env" 2>/dev/null \
        | sed '/_TRUST$/d' | tr 'A-Z' 'a-z'
}

# lua: excluded on purpose -- not a verb anyone is told about
_spark() {
    local -a comp
    if (( CURRENT == 2 )); then
        comp=(chat do recall serve check update client setup
              ver last status history stats clear bench model
              soul memory bar look height off
              on user explain edit ask read drill watch reveal help uninstall
              awaken voice keys mcp steps)
    elif (( CURRENT == 5 )) && [[ "${words[2]} ${words[3]}" == "user login" ]]; then
        comp=(--peer)
    elif (( CURRENT == 3 )); then
        case ${words[2]} in
            model)   comp=(list verify budget rm add auto none status --chat ${(f)"$(_spark_model_names)"}) ;;
            memory)  comp=(add forget clear on off) ;;
            reveal)  comp=(auto off) ;;
            look)    comp=(on off auto status) ;;
            voice)   comp=(clear on off rate test listen stop status) ;;
            height)  comp=(1 2 3 4 5) ;;
            keys)    comp=(ask recall height listen stop off on reset status) ;;
            bar)     comp=(line) ;;
            check)   comp=(--all --history --watch --porcelain --report --fresh --fetch --selftest --chaos) ;;
            uninstall) comp=(--dry-run --yes --purge --packages --keep-packages) ;;
            serve)   comp=(on off boot share https own status --login --audit) ;;
            chat)    comp=(--thread) ;;
            read)    comp=(--part --name --ledger --warm) ;;
            do)      comp=(--sandbox --detach --porcelain --review --accept --discard) ;;
            soul)    comp=(show edit reset) ;;
            bench)   comp=(--line) ;;
            ver)     comp=(--credits --sbom) ;;
            stats)   comp=(--week --all --sends --porcelain) ;;
            clear)   comp=(--history) ;;
            client)  comp=(off status --key-file --ca --pin) ;;
            setup)   comp=(--yes --model --engine --name --user --no-serve --no-demo) ;;
            awaken)  comp=(--answer) ;;
            user)    comp=(list add remove login logout token claim status) ;;
            mcp)     comp=(add rm trust call read status ${(f)"$(_spark_mcp_names)"}) ;;
            steps)   comp=(--about --preflight) ;;
        esac
    fi
    (( ${#comp} )) && compadd -- "${comp[@]}"
    return 0
}

if (( $+functions[compdef] )); then
    compdef _spark spark
fi
