#!/bin/sh
# spark tests/get_test.sh -- the one-liner against a throwaway HOME and a
# file:// bare clone of this tree. Hermetic: no network, and a sudo that
# shouts. Proves: a fresh clone with no SPARK_REF lands detached on the
# newest tag on origin, SPARK_REF=main lands attached to main, the second
# run on an attached clone pulls, a detached clone moves to a newer SIGNED
# tag on origin, a fresh clone is verified with the key get embeds (not
# the clone's own file; SPARK_SIGNERS is the seam), an unsigned tag, an
# old signed release under a new name and a tag behind the clone are each
# skipped in one line naming why (never a freeze), a fresh clone without
# a signed release is refused before publication, the refusals (a foreign
# directory, no git, an old python3), the pipe form, and the hand-off to
# `spark setup` in its non-interactive mode
# (SPARK_NO_APPLY=1: site.env is written, nothing is applied).
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export HOME="$T/home" XDG_CONFIG_HOME="$T/home/.config" XDG_STATE_HOME="$T/home/.local/state" XDG_DATA_HOME="$T/home/.local/share"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
mkdir -p "$HOME" "$T/bin"
printf '#!/bin/sh\necho "SUDO CALLED: $*" >&2; exit 97\n' > "$T/bin/sudo"; chmod +x "$T/bin/sudo"
# not the person's own ~/.local/bin: an old `spark` there renames the hints
export PATH="$T/bin:$(printf %s "$PATH" | tr : '\n' | grep -v '/\.local/bin/*$' | paste -s -d : -)"
unset SPARK_HOME SPARK_NO_APPLY SITE_AI_MODEL SPARK_REF
fail=0
ok() { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }
all=''
note() { all="$all
$1"; }

echo "get_test: $T"
# the origin: a bare clone of this repository; when the working tree has
# changes, one commit on top of HEAD carries them, so the test proves the
# tree at hand (the pre-commit case), not only what was last committed
# a bare clone of this repository's common git dir, not of $REPO: from a
# linked worktree a clone of the worktree path aliases the real repository
# (a run from one wrote a branch and a commit into it, 2026-09-05). The
# tested tree is $REPO's HEAD, published as the fixture's main, so a
# detached source (a CI checkout at a tag) and a worktree land the same.
common=$(cd "$REPO" && cd "$(git rev-parse --git-common-dir)" && pwd)
git clone -q --bare "$common" "$T/origin.git"
git -C "$T/origin.git" update-ref refs/heads/main "$(git -C "$REPO" rev-parse HEAD)"
git -C "$T/origin.git" symbolic-ref HEAD refs/heads/main
if [ -n "$(git -C "$REPO" status --porcelain)" ]; then
    tree=$(GIT_INDEX_FILE="$T/index" sh -c 'cd "$1" && git add -A >/dev/null && git write-tree' sh "$REPO")
    commit=$(git -C "$REPO" commit-tree "$tree" -p HEAD -m "get_test: the working tree")
    git -C "$REPO" push -q --no-verify "$T/origin.git" "$commit:refs/heads/get-test"   # no pre-push hook: it runs this test
    git -C "$T/origin.git" symbolic-ref HEAD refs/heads/get-test
fi
# the real repository's release tags are signed by a key this fixture does
# not hold: drop them, give the tested tip one commit whose allowed-signers
# is a throwaway key's public half, and tag with that key -- get moves a
# clone to a tag that key signed and to no other
for t in $(git -C "$T/origin.git" tag -l); do git -C "$T/origin.git" tag -d "$t" >/dev/null; done
ssh-keygen -q -t ed25519 -N '' -f "$T/key"
printf 'spark-release namespaces="git" %s\n' "$(cut -d' ' -f1,2 "$T/key.pub")" > "$T/allowed-signers"
head=$(git -C "$T/origin.git" symbolic-ref HEAD)
tip=$(git -C "$T/origin.git" rev-parse "$head")
blob=$(git -C "$T/origin.git" hash-object -w "$T/allowed-signers")
stree=$(GIT_INDEX_FILE="$T/signers-index" sh -c 'git -C "$1" read-tree "$2" && git -C "$1" update-index --add --cacheinfo "100644,$3,allowed-signers" && git -C "$1" write-tree' sh "$T/origin.git" "$tip" "$blob")
tip=$(git -C "$T/origin.git" commit-tree "$stree" -p "$tip" -m "get_test: the release key")
git -C "$T/origin.git" update-ref "$head" "$tip"
# sign TAG COMMIT: an annotated tag signed with the release key
sign() { git -C "$T/origin.git" -c gpg.format=ssh -c user.signingkey="$T/key" tag -s -m "$1" "$1" "$2"; }
sign v1.0 "$tip"
export SPARK_URL="file://$T/origin.git"
# SPARK_SIGNERS is get's test seam: a fresh clone is verified against the
# release key get itself carries, never the clone's own file -- this
# fixture's tags are signed by the throwaway key, so the seam points get
# at its public half. Step 0 runs without it.
export SPARK_SIGNERS="$T/allowed-signers"
newest_tag=$(git -C "$T/origin.git" tag -l 'v[0-9]*' --sort=-v:refname | head -1)

# 0. the key get carries, not the clone's: the fixture's clone brings an
#    allowed-signers holding the throwaway key, and its tag verifies
#    against that file -- yet without the seam get checks the release key
#    it embeds, so the fresh clone is refused and removed
rc=0; out=$(unset SPARK_SIGNERS; SPARK_HOME="$T/embedded" sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q 'sk get: no tag signed by a known key: refused -- nothing installed' \
    && ok "get verifies a fresh clone with its own embedded key, not the clone's file" || bad "embedded key: rc $rc: $out"
printf '%s\n' "$out" | grep -qx '!      clone        skipped v1.0 (not signed by a known key)' \
    && ok "the embedded key: the refused tag is named with why" || bad "embedded key skip line: $out"
[ ! -e "$T/embedded" ] && ok "the embedded key: the refused clone is gone" || bad "embedded key: the refused clone stayed"
printf '%s\n' "$out" | grep -q 'a test seam' && bad "the seam spoke without being set: $out" || ok "no seam set: no seam line"

# The source link is an offer for a specific build. Never infer it
# from the version string or offer an operator URL containing secrets.
git clone -q "$SPARK_URL" "$T/source"
if PYTHONPATH="$REPO/lib" python3 - "$T/source" <<'PYTEST'
import contextlib
import io
from pathlib import Path
import subprocess
import sys
from spark import setup, version
repo = Path(sys.argv[1])
def git(*args):
    return subprocess.check_output(["git", "-C", str(repo), *args]).decode().strip()
def offer(v="1.0", url=""):
    return version.source_url(v, url, str(repo))
assert not offer()
host = "github.com"
transports = (("https://", "/", ""), ("https://", "/", ".git"), ("git@", ":", ".git"))
for slug in ("spark", "sk"):
    project = "forgewright-ai/" + slug
    for transport, separator, suffix in transports:
        address = transport + host + separator + project + suffix
        git("remote", "set-url", "origin", address)
        assert offer() == "https://github.com/forgewright-ai/sk/tree/" + git("rev-parse", "HEAD")
for address in ("https://github.com/example/sk.git", "https://github.com/forgewright-ai/sk-fork.git"):
    git("remote", "set-url", "origin", address)
    assert not offer()
git("remote", "set-url", "origin", "https://github.com/forgewright-ai/sk.git")
git("tag", "v1.1")
git("tag", "-a", "-m", "v1.2", "v1.2")
assert not offer("1.1") and not offer("1.2") and not offer("1.0+2")
for bad in ("http://example.org/src", "https://x:y@fixture/src", "javascript:example",
            "https://example.org/?key=y", "https://example.org/#a", "https://example.org/\\a"):
    assert not offer(url=bad)
(repo / "extra").write_text("local")
assert not offer()
(repo / "extra").unlink()
(repo / "get").write_text("local")
assert not offer()
git("add", "get")
assert not offer()
custom = "https://example.org/releases/42/source.tar.gz"
assert offer("dev", custom) == custom
setup.NOTICED = str(repo / "old-marker")
Path(setup.NOTICED).touch()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert setup.notice() and setup.notice()
assert out.getvalue().count(setup.NOTICE[0]) == 1
PYTEST
then ok "source follows a clean signed release or an explicit URL, old markers migrate once"
else bad "source provenance, operator URL or old notice transition"; fi

# A historical release is governed by its own license. Use the same
# throwaway signer as the other installer fixtures.
git clone -q "$SPARK_URL" "$T/historical"
cp "$REPO/LICENSES/MIT.txt" "$T/historical/LICENSE"
git -C "$T/historical" add LICENSE
git -C "$T/historical" commit -qm "earlier terms"
git -C "$T/historical" -c gpg.format=ssh -c user.signingkey="$T/key" tag -s -m v1.1 v1.1
out=$(SPARK_URL="file://$T/historical" SPARK_HOME="$T/old" sh "$REPO/get" --clone-only 2>&1) || bad "historical clone"
printf '%s\n' "$out" | grep -q 'sk code is MIT ' && ! printf '%s\n' "$out" | grep -q 'sk code is AGPL' \
    && ok "the program notice follows the historical checkout" || bad "historical terms: $out"

# 0b. A usable default branch but no release tag. Neither the default
# setup path nor a retry with --clone-only may use it. The fixture's
# setup does nothing except record that get ran it.
git init -q "$T/tagless"
mkdir "$T/tagless/bin"
printf '#!/bin/sh\necho called > "$HOME/tagless-setup"\n' > "$T/tagless/bin/spark"
chmod +x "$T/tagless/bin/spark"
git -C "$T/tagless" add bin/spark
git -C "$T/tagless" commit -qm "get_test: a branch without a release"
tagless_url="file://$T/tagless"
for mode in setup clone-only; do
    set --
    [ "$mode" != clone-only ] || set -- --clone-only
    rc=0; out=$(SPARK_URL="$tagless_url" SPARK_HOME="$T/no-release" sh "$REPO/get" "$@" 2>&1 < /dev/null) || rc=$?; note "$out"
    [ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q 'no tag signed by a known key: refused -- nothing installed' \
        && ok "no release ($mode): refused" || bad "no release ($mode): rc $rc: $out"
    [ ! -e "$T/no-release" ] && [ ! -e "$HOME/tagless-setup" ] \
        && ok "no release ($mode): no clone or setup" || bad "no release ($mode): left a clone or ran setup"
done
branch=$(git -C "$T/tagless" symbolic-ref --short HEAD)
rc=0; out=$(SPARK_URL="$tagless_url" SPARK_HOME="$T/developer" SPARK_REF="$branch" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
[ "$rc" -eq 0 ] && [ "$(cat "$HOME/tagless-setup" 2>/dev/null)" = called ] \
    && ok "explicit SPARK_REF can run setup without a release" || bad "explicit SPARK_REF: rc $rc: $out"
printf '%s\n' "$out" | grep -qF 'the developer checkout is not verified' \
    && ok "explicit SPARK_REF says it is unverified" || bad "explicit SPARK_REF: no developer notice"
rc=0; out=$(SPARK_URL="$tagless_url" SPARK_HOME="$T/bad-ref" SPARK_REF=missing-ref sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && [ ! -e "$T/bad-ref" ] \
    && ok "a failed developer checkout leaves no clone" || bad "bad developer ref: rc $rc: $out"

# A refusal must not remove a caller's pre-existing, empty directory.
rm -f -- "$HOME/tagless-setup"
mkdir "$T/empty"
empty=$(ls -di "$T/empty")
rc=0; out=$(SPARK_URL="$tagless_url" SPARK_HOME="$T/empty/" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && [ -d "$T/empty" ] && [ "$(ls -di "$T/empty")" = "$empty" ] \
    && [ -z "$(ls -A "$T/empty")" ] && [ ! -e "$HOME/tagless-setup" ] \
    && ok "tagless refusal preserves an existing empty destination and does not run setup" || bad "empty destination: rc $rc: $out"

# Exercise the default signed hand-off with harmless setup. It observes
# the checkout only via its published path, and fails once on purpose.
git clone -q "$tagless_url" "$T/verified"
git -C "$T/verified" config uploadpack.allowFilter true
retired=$(git -C "$T/verified" rev-parse HEAD:bin/spark)
cp "$SPARK_SIGNERS" "$T/verified/allowed-signers"
cat > "$T/verified/bin/spark" <<'EOF'
#!/bin/sh
set -eu
[ "$1" = setup ]
[ "$0" = "$SPARK_HOME/bin/spark" ]
[ "$(git -C "$SPARK_HOME" rev-parse HEAD)" = "$EXPECTED_COMMIT" ]
echo called >> "$HOME/verified-setup"
[ -f "$HOME/allow-verified-setup" ] || exit 23
EOF
git -C "$T/verified" add allowed-signers bin/spark
git -C "$T/verified" commit -qm "get_test: retryable setup"
vc=$(git -C "$T/verified" rev-parse HEAD)
git -C "$T/verified" -c gpg.format=ssh -c user.signingkey="$T/key" tag -s -m v1.0 v1.0
verified_url="file://$T/verified"
mkdir "$T/verified-home"
rc=0; out=$(EXPECTED_COMMIT="$vc" SPARK_URL="$verified_url" SPARK_HOME="$T/verified-home" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
[ "$rc" -eq 23 ] && [ "$(git -C "$T/verified-home" rev-parse HEAD)" = "$vc" ] \
    && [ "$(cat "$HOME/verified-setup")" = called ] \
    && ok "signed checkout is published over an empty destination before setup, and survives setup failure" \
    || bad "failed setup after publication: rc $rc: $out"
touch "$HOME/allow-verified-setup"
rc=0; out=$(EXPECTED_COMMIT="$vc" SPARK_URL="$verified_url" SPARK_HOME="$T/verified-home" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
[ "$rc" -eq 0 ] && [ "$(grep -c '^called$' "$HOME/verified-setup")" -eq 2 ] \
    && ok "retry reuses the verified checkout and completes setup" || bad "setup retry: rc $rc: $out"

# The earlier file stays in history. Inspect the local object set without
# triggering a lazy fetch of the very blob under test.
git -C "$T/verified-home" rev-list --objects --all --missing=print | grep -Fxq "?$retired" \
    && ok "signed install and retry leave retired contents upstream" || bad "retired blob downloaded"

# Model someone populating the destination after the initial check. The
# staged release is not nested under their directory or allowed to run.
# A fixture-local checkout hook works even when get prepends Homebrew
# to PATH on macOS. --no-checkout keeps the hook dormant until the
# staged release checkout; the refusal proves the late directory existed.
mkdir -p "$T/late-template/hooks"
cat > "$T/late-template/hooks/post-checkout" <<'EOF'
#!/bin/sh
set -eu
mkdir "$SPARK_HOME"
echo keep > "$SPARK_HOME/file"
EOF
chmod +x "$T/late-template/hooks/post-checkout"
rc=0; out=$(GIT_TEMPLATE_DIR="$T/late-template" EXPECTED_COMMIT="$vc" \
    SPARK_URL="$verified_url" SPARK_HOME="$T/late" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q 'cannot install at' \
    && [ "$(ls -A "$T/late")" = file ] && [ "$(cat "$T/late/file")" = keep ] \
    && [ "$(grep -c '^called$' "$HOME/verified-setup")" -eq 2 ] \
    && ok "publication refuses a destination populated after the initial check and never runs setup there" \
    || bad "late destination: rc $rc: $out"
set -- "$T"/.spark-get.*
[ ! -e "$1" ] && ok "no private stage is left after success or refusal" || bad "private stages remain: $*"

# 1. --clone-only, no ref: a full clone at ~/.spark, detached at the newest tag
out=$(sh "$REPO/get" --clone-only 2>&1) || bad "get --clone-only failed: $out"; note "$out"
printf '%s\n' "$out" | head -1 | grep -q '^sk get -- installs sk in ~/.spark (no sudo)$' \
    && ok "the first line says what it does" || bad "first line: $(printf '%s\n' "$out" | head -1)"
# The installer notice precedes the clone. The program terms follow it.
[ "$(printf '%s\n' "$out" | sed -n '2,3p')" = "* installer is AGPL-3.0-only with no warranty
* a model can be wrong -- read a command before you run it" ] \
    && [ "$(printf '%s\n' "$out" | grep -n '^ok     clone' | head -1 | cut -d: -f1)" -gt 3 ] \
    && printf '%s\n' "$out" | grep -qx '\* sk code is AGPL-3\.0-only with no warranty -- see LICENSE' \
    && ok "the notice comes next, before the clone" || bad "notice: $(printf '%s\n' "$out" | sed -n '2,6p')"
[ -x "$HOME/.spark/bin/spark" ] && ok "cloned to ~/.spark, bin/spark present" || bad "no bin/spark in the clone"
# a full clone: get passes no --depth; a CI checkout is itself shallow, so the
# clone can only be as deep as its source
! grep -q -- '--depth' "$REPO/get" && ok "get clones with no --depth" || bad "get clones shallow"
if [ "$(git -C "$REPO" rev-parse --is-shallow-repository)" = false ]; then
    [ "$(git -C "$HOME/.spark" rev-parse --is-shallow-repository)" = false ] && ok "a full clone, not shallow" || bad "shallow clone"
fi
[ "$(git -C "$HOME/.spark" remote get-url origin)" = "$SPARK_URL" ] && ok "remote origin is SPARK_URL" || bad "origin: $(git -C "$HOME/.spark" remote get-url origin)"
if [ -n "$newest_tag" ]; then
    ! git -C "$HOME/.spark" symbolic-ref -q HEAD >/dev/null 2>&1 && ok "no SPARK_REF: lands detached" || bad "no SPARK_REF: attached to a branch"
    [ "$(git -C "$HOME/.spark" describe --tags --exact-match 2>/dev/null)" = "$newest_tag" ] \
        && ok "no SPARK_REF: at the newest tag $newest_tag" || bad "no SPARK_REF: not at $newest_tag"
else
    bad "origin has no v* tag to test the default landing against"
fi

# 2. SPARK_REF=main: a fresh clone attaches to main, not the newest tag
out=$(SPARK_HOME="$T/main-clone" SPARK_REF=main sh "$REPO/get" --clone-only 2>&1) && ok "SPARK_REF=main clone exits 0" || bad "SPARK_REF=main: $out"; note "$out"
[ "$(git -C "$T/main-clone" symbolic-ref -q --short HEAD 2>/dev/null)" = main ] \
    && ok "SPARK_REF=main lands attached to main" || bad "SPARK_REF=main: $(git -C "$T/main-clone" symbolic-ref -q --short HEAD 2>/dev/null)"

# 3. the second run, on that attached clone, pulls --ff-only and exits 0
tip=$(git -C "$T/origin.git" rev-parse refs/heads/main)
otree=$(git -C "$T/origin.git" rev-parse "$tip^{tree}")
newc=$(git -C "$T/origin.git" commit-tree "$otree" -p "$tip" -m "get_test: one more commit on main")
git -C "$T/origin.git" update-ref refs/heads/main "$newc"
out=$(SPARK_HOME="$T/main-clone" sh "$REPO/get" --clone-only 2>&1) && ok "second run exits 0" || bad "second run: $out"; note "$out"
printf '%s\n' "$out" | grep -q 'is sk already: pulled' && ok "second run pulls" || bad "second run did not pull: $out"
printf '%s\n' "$out" | grep -qF 'the existing branch checkout is not release-verified' \
    && ok "existing branch stays explicitly unverified" || bad "existing branch: no developer notice"
[ "$(git -C "$T/main-clone" rev-parse HEAD)" = "$newc" ] && ok "second run landed on the new commit" || bad "second run: HEAD is $(git -C "$T/main-clone" rev-parse HEAD)"

# 4. a detached clone (from step 1) moves to a newer tag pushed to origin
if [ -n "$newest_tag" ]; then
    base=$(git -C "$T/origin.git" rev-parse "$newest_tag^{commit}")
    rtree=$(git -C "$T/origin.git" rev-parse "$base^{tree}")
    newer=$(git -C "$T/origin.git" commit-tree "$rtree" -p "$base" -m "get_test: a newer release")
    newer_tag="${newest_tag%.*}.$((${newest_tag##*.} + 1))"
    sign "$newer_tag" "$newer"
    out=$(sh "$REPO/get" --clone-only 2>&1) && ok "moved run exits 0" || bad "moved run: $out"; note "$out"
    printf '%s\n' "$out" | grep -q "moved to $newer_tag" && ok "detached clone moves to the newer signed tag" || bad "moved run: $out"
    [ "$(git -C "$HOME/.spark" describe --tags --exact-match 2>/dev/null)" = "$newer_tag" ] && ok "landed on $newer_tag" || bad "not on $newer_tag"

    # 4b. an unsigned tag on origin is no release: skipped in one line,
    #     never a freeze -- the detached clone stays at the newest signed
    #     tag (exit 0), and a fresh clone lands there
    unsigned="${newer_tag%.*}.$((${newer_tag##*.} + 1))"
    c3=$(git -C "$T/origin.git" commit-tree "$rtree" -p "$newer" -m "get_test: $unsigned, unsigned")
    git -C "$T/origin.git" tag "$unsigned" "$c3"
    rc=0; out=$(sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 0 ] && ok "unsigned tag: the re-run skips it, exit 0 (no freeze)" || bad "unsigned tag re-run: rc $rc: $out"
    printf '%s\n' "$out" | grep -qx "!      clone        skipped $unsigned (not signed by a known key)" && ok "unsigned tag: one line names it and why" || bad "unsigned tag: $out"
    printf '%s\n' "$out" | grep -q "is sk already: at $newer_tag" && [ "$(git -C "$HOME/.spark" describe --tags --exact-match 2>/dev/null)" = "$newer_tag" ] \
        && ok "unsigned tag: still at $newer_tag" || bad "unsigned tag: $out"
    rc=0; out=$(SPARK_HOME="$T/fresh-unsigned" sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -qx "!      clone        skipped $unsigned (not signed by a known key)" \
        && [ "$(git -C "$T/fresh-unsigned" describe --tags --exact-match 2>/dev/null)" = "$newer_tag" ] \
        && ok "unsigned tag: a fresh clone skips it and lands on $newer_tag" || bad "unsigned tag fresh clone: rc $rc: $out"
    git -C "$T/origin.git" tag -d "$unsigned" >/dev/null

    # 4c. an old signed release pushed again under a higher name: the
    #     signature covers the tag object, not the ref, so v9.9 carrying
    #     $newest_tag's object verifies -- its object names $newest_tag,
    #     and get skips it, on a re-run and on a fresh clone alike (the
    #     re-run's clone keeps the tags deleted on origin above: fetch
    #     --tags never prunes, so the skip line names them too)
    git -C "$T/origin.git" update-ref refs/tags/v9.9 "$(git -C "$T/origin.git" rev-parse "refs/tags/$newest_tag")"
    rc=0; out=$(sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q "^!      clone        skipped .*v9.9 (named $newest_tag inside)" \
        && [ "$(git -C "$HOME/.spark" rev-parse HEAD)" = "$newer" ] \
        && ok "a renamed old release: skipped on a re-run, the clone stays at $newer_tag" || bad "renamed re-run: rc $rc: $out"
    rc=0; out=$(SPARK_HOME="$T/fresh-renamed" sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q "^!      clone        skipped .*v9.9 (named $newest_tag inside)" \
        && [ "$(git -C "$T/fresh-renamed" rev-parse HEAD)" = "$newer" ] \
        && ok "a renamed old release: a fresh clone skips it and lands on $newer_tag" || bad "renamed fresh clone: rc $rc: $out"
    git -C "$T/origin.git" tag -d v9.9 >/dev/null

    # 4d. forward only on a re-run: a signed tag named as it says, but
    #     behind the clone (on $newest_tag's commit), is skipped
    sign v8.0 "$base"
    rc=0; out=$(sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q "^!      clone        skipped .*v8.0 (behind this checkout)" \
        && [ "$(git -C "$HOME/.spark" rev-parse HEAD)" = "$newer" ] \
        && ok "a signed tag behind the clone: skipped, never moved back" || bad "behind: rc $rc: $out"
    git -C "$T/origin.git" tag -d v8.0 >/dev/null

    # 4e. no tag passes (the seam names a key nobody signed with): a fresh
    #     clone is refused and removed -- exit 1, before spark setup
    ssh-keygen -q -t ed25519 -N '' -f "$T/otherkey"
    printf 'spark-release namespaces="git" %s\n' "$(cut -d' ' -f1,2 "$T/otherkey.pub")" > "$T/other-signers"
    rc=0; out=$(SPARK_SIGNERS="$T/other-signers" SPARK_HOME="$T/refused" sh "$REPO/get" 2>&1 < /dev/null) || rc=$?; note "$out"
    [ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q "no tag signed by a known key: refused -- nothing installed" && ok "no known key: a fresh clone is refused before setup" || bad "no known key fresh clone: rc $rc: $out"
    [ ! -e "$T/refused" ] && ok "no known key: the refused clone is gone" || bad "no known key: the refused clone stayed"
fi

# 5. a non-empty directory that is not spark is refused, untouched
mkdir -p "$T/other"; echo keep > "$T/other/file"
if out=$(SPARK_HOME="$T/other" sh "$REPO/get" --clone-only 2>&1); then bad "a foreign directory was not refused"; else ok "a foreign directory is refused"; fi
note "$out"
printf '%s\n' "$out" | grep -qx '\* a model can be wrong -- read a command before you run it' && ok "the notice shows before a refusal too" || bad "no notice before the refusal: $out"
printf '%s\n' "$out" | grep -q 'exists and is not sk -- move it or set SPARK_HOME' && ok "the refusal names the remedy" || bad "refusal text: $out"
[ "$(cat "$T/other/file")" = keep ] && [ ! -e "$T/other/.git" ] && ok "the directory is untouched" || bad "the directory was touched"

# 6. the pipe form: the script on stdin, arguments after -s --
out=$(SPARK_HOME="$T/piped" sh -s -- --clone-only < "$REPO/get" 2>&1) && ok "pipe form exits 0" || bad "pipe form: $out"; note "$out"
[ -x "$T/piped/bin/spark" ] && ok "pipe form cloned to SPARK_HOME" || bad "pipe form: no clone"

rc=0; out=$(cd "$T" && SPARK_HOME="new parent/relative/" sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 0 ] && [ -x "$T/new parent/relative/bin/spark" ] || bad "relative clone: rc $rc: $out"
rc=0; out=$(cd "$T" && SPARK_HOME="new parent/relative/" sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q 'is sk already: at ' \
    && ok "a relative destination under a new parent works on install and retry" || bad "relative retry: rc $rc: $out"

# 7. no git on PATH: a PATH of only the other tools get needs
mkdir "$T/nogit"
for t in sh uname ls python3 apt-get pacman xbps-install dnf zypper xcode-select; do
    p=$(command -v "$t" 2>/dev/null || true); [ -z "$p" ] || ln -s "$p" "$T/nogit/$t"
done
if out=$(PATH="$T/nogit" SPARK_HOME="$T/nogit-home" /bin/sh "$REPO/get" --clone-only 2>&1); then bad "no git: not refused"; else ok "no git: refused"; fi
note "$out"
printf '%s\n' "$out" | grep -q 'missing: git' && ok "no git: the refusal names git" || bad "no git: $out"
[ ! -e "$T/nogit-home" ] && ok "no git: nothing cloned" || bad "no git: a clone appeared"

# 7b. the family probe (get's Linux arm; a uname stub says Linux, so both
#     OSes prove it): a PATH with none of apt-get, pacman, xbps-install,
#     dnf or zypper is refused naming the five, before any clone; an
#     xbps-install alone passes it (Void) and the clone lands; a musl loader
#     where SPARK_LD_MUSL points refuses in one line (the pinned engine is
#     a glibc build); a dnf alone passes (Fedora) and its fix line names
#     dnf's packages, a zypper alone the same (openSUSE); an atomic system
#     (rpm-ostree's boot mark where SPARK_OSTREE_BOOTED points, or a
#     transactional-update on PATH) refuses in one line, nothing cloned
tools() {   # tools DIR -- what get runs after the probe, and a uname that says Linux x86_64
    mkdir -p "$1"
    for t in sh ls python3 git git-upload-pack ssh-keygen head rm find cut sed tr mktemp cat mkdir; do p=$(command -v "$t" 2>/dev/null || true); [ -z "$p" ] || ln -s "$p" "$1/$t"; done
    printf '#!/bin/sh\ncase ${1:-} in -s) echo Linux ;; -m) echo x86_64 ;; *) exec /usr/bin/uname "$@" ;; esac\n' > "$1/uname"; chmod +x "$1/uname"
}
tools "$T/nopm"
rc=0; out=$(PATH="$T/nopm" SPARK_HOME="$T/nopm-home" /bin/sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && ok "no apt-get, pacman, xbps-install, dnf or zypper: refused, exit 1" || bad "no package manager: rc $rc: $out"
printf '%s\n' "$out" | grep -qF 'sk get: no apt-get, pacman, xbps-install, dnf or zypper -- a Debian-family, Arch, Void, Fedora or openSUSE Linux in this version' \
    && ok "the refusal names the five managers and the five families" || bad "no package manager: $out"
[ ! -e "$T/nopm-home" ] && ok "no package manager: nothing cloned" || bad "no package manager: a clone appeared"
tools "$T/xbps"; printf '#!/bin/sh\nexit 0\n' > "$T/xbps/xbps-install"; chmod +x "$T/xbps/xbps-install"
out=$(PATH="$T/xbps" SPARK_LD_MUSL="$T/no-ld-musl-*.so.1" SPARK_HOME="$T/xbps-home" /bin/sh "$REPO/get" --clone-only 2>&1) \
    && ok "xbps-install alone: the probe passes (Void), get runs on" || bad "xbps-install alone: $out"; note "$out"
[ -x "$T/xbps-home/bin/spark" ] && ok "xbps-install alone: the clone landed" || bad "xbps-install alone: no clone"
: > "$T/ld-musl-x86_64.so.1"
rc=0; out=$(PATH="$T/xbps" SPARK_LD_MUSL="$T/ld-musl-x86_64.so.1" SPARK_HOME="$T/musl-home" /bin/sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -qF "sk get: musl libc: the pinned engine is a glibc build -- Void's glibc flavour runs sk" \
    && ok "a musl loader: refused in one line, exit 1" || bad "musl: rc $rc: $out"
[ ! -e "$T/musl-home" ] && ok "a musl loader: nothing cloned" || bad "musl: a clone appeared"
# dnf alone (Fedora), zypper alone (openSUSE): the probe passes and the
# clone lands; without a git on PATH the fix line is that manager's own
for pm in dnf zypper; do
    tools "$T/$pm"; printf '#!/bin/sh\nexit 0\n' > "$T/$pm/$pm"; chmod +x "$T/$pm/$pm"
    out=$(PATH="$T/$pm" SPARK_LD_MUSL="$T/no-ld-musl-*.so.1" SPARK_OSTREE_BOOTED="$T/no-ostree-booted" SPARK_HOME="$T/$pm-home" /bin/sh "$REPO/get" --clone-only 2>&1) \
        && ok "$pm alone: the probe passes, get runs on" || bad "$pm alone: $out"; note "$out"
    [ -x "$T/$pm-home/bin/spark" ] && ok "$pm alone: the clone landed" || bad "$pm alone: no clone"
    rm -f "$T/$pm/git"
    rc=0; out=$(PATH="$T/$pm" SPARK_LD_MUSL="$T/no-ld-musl-*.so.1" SPARK_OSTREE_BOOTED="$T/no-ostree-booted" SPARK_HOME="$T/$pm-nogit" /bin/sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
    [ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -qF "sk get: missing: git -- sudo $pm install -y git openssh-clients python3 curl, then run this again" \
        && ok "$pm, no git: the fix line is $pm's own" || bad "$pm fix line: rc $rc: $out"
done
: > "$T/ostree-booted"
rc=0; out=$(PATH="$T/dnf" SPARK_LD_MUSL="$T/no-ld-musl-*.so.1" SPARK_OSTREE_BOOTED="$T/ostree-booted" SPARK_HOME="$T/ostree-home" /bin/sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -qF 'sk get: an atomic system (rpm-ostree): no package manager to install with -- Fedora Workstation or Server runs sk' \
    && ok "rpm-ostree's boot mark: refused in one line, exit 1" || bad "ostree: rc $rc: $out"
[ ! -e "$T/ostree-home" ] && ok "rpm-ostree's boot mark: nothing cloned" || bad "ostree: a clone appeared"
printf '#!/bin/sh\nexit 0\n' > "$T/zypper/transactional-update"; chmod +x "$T/zypper/transactional-update"
rc=0; out=$(PATH="$T/zypper" SPARK_LD_MUSL="$T/no-ld-musl-*.so.1" SPARK_OSTREE_BOOTED="$T/no-ostree-booted" SPARK_HOME="$T/microos-home" /bin/sh "$REPO/get" --clone-only 2>&1) || rc=$?; note "$out"
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -qF 'sk get: an atomic system (transactional-update): no package manager to install with -- openSUSE Tumbleweed runs sk' \
    && ok "transactional-update on PATH: refused in one line, exit 1" || bad "transactional-update: rc $rc: $out"
[ ! -e "$T/microos-home" ] && ok "transactional-update on PATH: nothing cloned" || bad "transactional-update: a clone appeared"

# 8. an old python3: the version check fails
mkdir "$T/oldpy"; printf '#!/bin/sh\nexit 1\n' > "$T/oldpy/python3"; chmod +x "$T/oldpy/python3"
if out=$(PATH="$T/oldpy:$PATH" SPARK_HOME="$T/oldpy-home" sh "$REPO/get" --clone-only 2>&1); then bad "old python3: not refused"; else ok "old python3: refused"; fi
note "$out"
printf '%s\n' "$out" | grep -q 'python3>=3.9' && ok "old python3: the refusal names 3.9" || bad "old python3: $out"

# 9. the hand-off: get without --clone-only execs spark setup; stdin is not
#    a tty, so setup takes every default; SITE_AI_MODEL=none and
#    SPARK_NO_APPLY=1 keep it from downloading or applying anything.
#    SPARK_REF=main: today's code under test, not whatever the newest
#    release tag happens to be
#    (the fixture's HEAD: the working tree's commit when there is one).
#    setup says the terms and the warning itself, so get prints neither
ref=$(git -C "$T/origin.git" symbolic-ref --short HEAD)
out=$(SPARK_HOME="$T/handoff" SPARK_REF="$ref" SPARK_NO_APPLY=1 SITE_AI_MODEL=none sh "$REPO/get" < /dev/null 2>&1) && ok "get -> spark setup (non-interactive) exits 0" || bad "get -> setup: rc $? $(printf '%s\n' "$out" | tail -5)"
note "$out"
site="$HOME/.config/spark/site.env"
[ -f "$site" ] && grep -q '^SITE_AI_MODEL=none$' "$site" && ok "setup wrote SITE_AI_MODEL=none" || bad "site.env: $(cat "$site" 2>/dev/null | grep SITE_AI_MODEL)"
grep -q 'SITE_SHELL' "$site" 2>/dev/null && bad "setup wrote a shell key (there is none)" || ok "setup writes no shell key"
[ "$(printf '%s\n' "$out" | grep -v '^NOTICE')" = "$(printf '%s\n' "ok     clone        $T/handoff at $ref" \
    'note   license      sk: AGPL-3.0-only, no warranty' 'note   ai           AI can be wrong: read a command before you run it.' \
    'ok     packages     installed' 'ok     settings     saved' 'ok     check        all is well' \
    'next   try          open a new terminal, then: sk model list' \
    'next   ask          type ? and what you want; nothing runs until a second Enter')" ] \
    && ok "get -> setup: a row a step, the terms and the warning once" || bad "get -> setup rows: $out"
[ -e "$HOME/.local/state/spark/notice-shown" ] && ok "get -> setup: the notice is marked shown" || bad "no notice-shown marker after get -> setup"
printf '%s\n' "$out" | grep -q 'yes/NO' && bad "get -> setup with no terminal asked a question" || ok "get -> setup with no terminal asks nothing"
rm -rf "$HOME/.config/spark" "$HOME/.local/state/spark"
out=$(SPARK_HOME="$T/handoff" SPARK_REF="$ref" SPARK_NO_APPLY=1 sh "$REPO/get" --yes --quiet --model none --user 'Ana B' < /dev/null 2>/dev/null) \
    && ! printf '%s\n' "$out" | grep -qv '^NOTICE' && grep -q "^SITE_AI_MODEL=none$" "$site" && grep -q "Ana B" "$site" \
    && ok "get --yes --quiet --model none --user 'Ana B': setup takes them, and prints nothing" || bad "get with setup's options: $out $(cat "$site" 2>&1)"
for a in --nope '--lang'; do
    rc=0; out=$(SPARK_HOME="$T/never" sh "$REPO/get" $a 2>&1 < /dev/null) || rc=$?
    [ "$rc" -eq 2 ] && [ ! -e "$T/never" ] && ok "get $a: refused with 2, nothing fetched" || bad "get $a: rc $rc $out"
done

# 10. sudo was never called, anywhere above
printf '%s\n' "$all" | grep -q 'SUDO CALLED' && bad "sudo was called" || ok "sudo never called"

[ "$fail" -eq 0 ] && echo "get_test: all ok" || { echo "get_test: FAILED"; exit 1; }
