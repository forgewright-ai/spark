#!/bin/sh
# spark tests/land_test.sh -- the pre-push guard and tests/land.sh, against
# a stub gh and a bare repository standing in for GitHub. Hermetic: no
# network, no real gh. Proves: --passed says passed, not passed, could not
# ask and not github.com by exit code; the guard refuses main and a v* tag
# (asked by the commit an annotated tag points at) when ci.yml has not
# passed, lets them through when it has, lets every other ref and a
# deletion through unasked, and only notes a remote that is not on
# github.com or a machine without gh; land.sh refuses a dirty tree and a
# main that is not behind HEAD, --dry-run touches nothing, a green run
# fast-forwards main and deletes the try branch, a red run leaves main
# untouched and the try branch in place.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export HOME="$T/home"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export GIT_CONFIG_NOSYSTEM=1 SPARK_LAND_POLL=0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GITHUB_REPOSITORY
mkdir -p "$HOME" "$T/bin"
fail=0
ok() { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }
echo "land_test: $T"

# the stub gh: `api` logs the URL and prints the count in $T/count (or
# fails when the file holds "down"); `run list` prints a run id; `run
# watch` exits as $T/watch says, and a green watch is a passed run from
# then on; `run view` prints one line of a failed log. The stub curl logs
# the URL and answers the public API's JSON with that many push runs, or
# fails on "down". Every case names both seams: a real curl would reach
# the network.
cat > "$T/bin/gh" <<'EOF'
#!/bin/sh
case "$1 ${2:-}" in
    api\ *branch=main*)
                printf '%s\n' "$2" >> "$STUB/asked"
                [ "$(cat "$STUB/count")" != down ] || exit 1
                [ -s "$STUB/landed" ] || { printf '{"workflow_runs": []}\n'; exit 0; }
                printf '{"workflow_runs": [{"head_branch": "main", "created_at": "%s"}, {"head_branch": "try/x", "created_at": "2000-01-01T00:00:00Z"}]}\n' "$(cat "$STUB/landed")" ;;
    api\ *)     printf '%s\n' "$2" >> "$STUB/asked"
                [ "$(cat "$STUB/count")" != down ] || exit 1
                cat "$STUB/count" ;;
    run\ list)  echo 4242 ;;
    run\ watch) rc=$(cat "$STUB/watch"); [ "$rc" -ne 0 ] || echo 1 > "$STUB/count"; exit "$rc" ;;
    run\ view)  echo "the failed step's log" ;;
    *)          exit 2 ;;
esac
EOF
chmod +x "$T/bin/gh"
cat > "$T/bin/curl" <<'EOF'
#!/bin/sh
for a; do case $a in https://*) printf '%s\n' "$a" >> "$STUB/asked" ;; esac; done
[ "$(cat "$STUB/count")" != down ] || exit 22
n=$(cat "$STUB/count"); i=0
printf '{"workflow_runs": ['
while [ "$i" -lt "$n" ]; do [ "$i" -eq 0 ] || printf ','; printf '{"event": "push"}'; i=$((i + 1)); done
printf ']}\n'
EOF
chmod +x "$T/bin/curl"
export STUB="$T" SPARK_GH="$T/bin/gh" SPARK_CURL="$T/bin/absent"
echo 0 > "$T/count"; echo 0 > "$T/watch"; : > "$T/asked"
HUB=https://github.com/example/scratch

# the work tree: the hooks and land.sh from the tree under test, an origin
# whose URL is on github.com and whose bytes are a bare repository here
git init -q --bare -b main "$T/origin.git"
# a bare repository refuses to delete the branch its HEAD names
git -C "$T/origin.git" symbolic-ref HEAD refs/heads/unborn
git init -q -b main "$T/w"
W="$T/w"
mkdir -p "$W/.githooks" "$W/tests"
cp "$REPO/.githooks/pre-push" "$W/.githooks/pre-push"
cp "$REPO/tests/land.sh" "$W/tests/land.sh"
chmod +x "$W/.githooks/pre-push"
git -C "$W" config core.hooksPath .githooks
git -C "$W" config "url.$T/origin.git.insteadOf" "$HUB"
git -C "$W" remote add origin "$HUB"
git -C "$W" add -A
git -C "$W" commit -q -m one
c1=$(git -C "$W" rev-parse HEAD)
at() { git -C "$T/origin.git" rev-parse -q --verify "$1" 2>/dev/null || echo none; }
land() { (cd "$W" && sh tests/land.sh "$@" 2>&1); }

# --- --passed: one check, four answers -------------------------------------
rc=0; out=$(land --passed "$c1" example/scratch) || rc=$?
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q '^! land: ci.yml has not passed for .* -- sh tests/land.sh$' \
    && ok "--passed: no successful run is exit 1, one line naming land.sh" || bad "--passed not passed: rc $rc: $out"
grep -q "repos/example/scratch/actions/workflows/ci.yml/runs?head_sha=$c1&status=success" "$T/asked" \
    && ok "--passed asks ci.yml's successful runs for that sha" || bad "--passed asked: $(cat "$T/asked")"
echo 1 > "$T/count"
rc=0; out=$(land --passed "$c1" "$HUB.git") || rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "land: ci.yml passed for $(printf '%s' "$c1" | cut -c1-7)" ] \
    && ok "--passed: a successful run is exit 0 (the repository read from an https URL)" || bad "--passed passed: rc $rc: $out"
rc=0; out=$(land --passed "$c1") || rc=$?
[ "$rc" -eq 0 ] && ok "--passed: no repository named, origin's is asked" || bad "--passed origin: rc $rc: $out"
echo down > "$T/count"
rc=0; out=$(land --passed "$c1" example/scratch) || rc=$?
[ "$rc" -eq 2 ] && printf '%s\n' "$out" | grep -q '^! land: could not ask GitHub' \
    && ok "--passed: a gh that fails is exit 2, could not ask" || bad "--passed down: rc $rc: $out"
echo 1 > "$T/count"
rc=0; out=$(land --passed "$c1; id" example/scratch) || rc=$?
[ "$rc" -eq 2 ] && ok "--passed: a sha that is not 40 hex digits is never sent" || bad "--passed bad sha: rc $rc: $out"
rc=0; out=$(SPARK_GH="$T/bin/absent" sh "$W/tests/land.sh" --passed "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 2 ] && ok "--passed: no gh and no curl is exit 2" || bad "--passed no gh: rc $rc: $out"
: > "$T/asked"
rc=0; out=$(SPARK_GH="$T/bin/absent" SPARK_CURL="$T/bin/curl" sh "$W/tests/land.sh" --passed "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 0 ] && grep -q "^https://api.github.com/repos/example/scratch/actions/workflows/ci.yml/runs?head_sha=$c1&status=success$" "$T/asked" \
    && ok "--passed: without gh, curl asks the public API for the same runs, no token" || bad "--passed curl: rc $rc: $out: $(cat "$T/asked")"
echo 0 > "$T/count"
rc=0; out=$(SPARK_GH="$T/bin/absent" SPARK_CURL="$T/bin/curl" sh "$W/tests/land.sh" --passed "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 1 ] && ok "--passed through curl: no run is exit 1" || bad "--passed curl none: rc $rc: $out"
echo down > "$T/count"
rc=0; out=$(SPARK_GH="$T/bin/absent" SPARK_CURL="$T/bin/curl" sh "$W/tests/land.sh" --passed "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 2 ] && ok "--passed through curl: a curl that fails is exit 2" || bad "--passed curl down: rc $rc: $out"
echo 1 > "$T/count"
rc=0; out=$(land --passed "$c1" "$T/origin.git") || rc=$?
[ "$rc" -eq 3 ] && ok "--passed: a remote that is not on github.com is exit 3" || bad "--passed not github: rc $rc: $out"

# --- --landed-at: when the commit reached main, by GitHub's clock ----------
: > "$T/landed"
rc=0; out=$(land --landed-at "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 1 ] && printf '%s\n' "$out" | grep -q "no ci.yml run of .* on main -- not landed" \
    && ok "--landed-at: no run on main is exit 1, not landed" || bad "--landed-at none: rc $rc: $out"
grep -q "head_sha=$c1&branch=main" "$T/asked" && ok "--landed-at asks ci.yml's runs of that sha on main" || bad "--landed-at asked: $(cat "$T/asked")"
echo 2001-02-03T04:05:06Z > "$T/landed"
rc=0; out=$(land --landed-at "$c1" example/scratch) || rc=$?
[ "$rc" -eq 0 ] && [ "$out" = 981173106 ] && ok "--landed-at prints the first main run's epoch, a try branch's run not counted" || bad "--landed-at epoch: rc $rc: $out"
echo down > "$T/count"
rc=0; out=$(land --landed-at "$c1" example/scratch 2>&1) || rc=$?
[ "$rc" -eq 2 ] && printf '%s\n' "$out" | grep -q "could not ask GitHub when" && ok "--landed-at: gh down is exit 2, could not ask" || bad "--landed-at down: rc $rc: $out"
echo 0 > "$T/count"
rc=0; out=$(land --landed-at zzz example/scratch 2>&1) || rc=$?
[ "$rc" -eq 2 ] && ok "--landed-at: a bad sha is exit 2" || bad "--landed-at bad sha: rc $rc: $out"


# --- the guard ---------------------------------------------------------------
echo 0 > "$T/count"; : > "$T/asked"
rc=0; out=$(git -C "$W" push -q origin main 2>&1) || rc=$?
[ "$rc" -ne 0 ] && [ "$(at refs/heads/main)" = none ] \
    && [ "$(printf '%s\n' "$out" | grep -c '^! pre-push: ')" -eq 1 ] \
    && printf '%s\n' "$out" | grep -q '^! pre-push: ci.yml has not passed for .* (main) -- sh tests/land.sh$' \
    && ok "guard: main refused in one line naming land.sh, nothing pushed" || bad "guard main refused: rc $rc: $out"
: > "$T/asked"
rc=0; out=$(git -C "$W" push -q origin main:refs/heads/try/x main:refs/heads/topic 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ -z "$out" ] && [ "$(at refs/heads/try/x)" = "$c1" ] && [ ! -s "$T/asked" ] \
    && ok "guard: a try branch and a topic branch pass, silent and unasked" || bad "guard other refs: rc $rc: $out"
git -C "$W" tag -a -m v9.9 v9.9
rc=0; out=$(git -C "$W" push -q origin v9.9 2>&1) || rc=$?
[ "$rc" -ne 0 ] && [ "$(at refs/tags/v9.9)" = none ] && printf '%s\n' "$out" | grep -q '^! pre-push: .*(v9.9) -- sh tests/land.sh$' \
    && ok "guard: a v* tag refused" || bad "guard tag refused: rc $rc: $out"
grep -q "head_sha=$c1&" "$T/asked" && ! grep -q "head_sha=$(git -C "$W" rev-parse v9.9)&" "$T/asked" \
    && ok "guard: an annotated tag is asked by the commit it points at" || bad "guard tag sha: $(cat "$T/asked")"
git -C "$W" tag note
rc=0; out=$(git -C "$W" push -q origin note 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ "$(at refs/tags/note)" = "$c1" ] && ok "guard: a tag that is not v* passes" || bad "guard other tag: rc $rc: $out"
echo down > "$T/count"
rc=0; out=$(git -C "$W" push -q origin main 2>&1) || rc=$?
[ "$rc" -ne 0 ] && [ "$(at refs/heads/main)" = none ] && printf '%s\n' "$out" | grep -q '^! pre-push: could not ask GitHub' \
    && ok "guard: a gh that fails refuses main, could not ask" || bad "guard down: rc $rc: $out"
rc=0; out=$(SPARK_GH="$T/bin/absent" git -C "$W" push -q origin main:refs/heads/main 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ "$(at refs/heads/main)" = "$c1" ] && printf '%s\n' "$out" | grep -q '^NOTICE: pre-push: neither gh nor curl found' \
    && ok "guard: no gh and no curl is a NOTICE, the push goes on" || bad "guard no gh: rc $rc: $out"
git -C "$W" push -q origin :refs/heads/main
echo 0 > "$T/count"
rc=0; out=$(SPARK_GH="$T/bin/absent" SPARK_CURL="$T/bin/curl" git -C "$W" push -q origin main 2>&1) || rc=$?
[ "$rc" -ne 0 ] && [ "$(at refs/heads/main)" = none ] && printf '%s\n' "$out" | grep -q '^! pre-push: ci.yml has not passed for .* (main)' \
    && ok "guard: without gh, curl asks and main is refused the same" || bad "guard curl: rc $rc: $out"
echo 0 > "$T/count"; : > "$T/asked"
rc=0; out=$(git -C "$W" push -q origin :refs/heads/main 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ "$(at refs/heads/main)" = none ] && [ ! -s "$T/asked" ] \
    && ok "guard: a deletion passes unasked" || bad "guard deletion: rc $rc: $out"
git init -q --bare -b main "$T/plain.git"
rc=0; out=$(git -C "$W" push -q "$T/plain.git" main v9.9 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ "$(git -C "$T/plain.git" rev-parse main)" = "$c1" ] && [ ! -s "$T/asked" ] \
    && [ "$(printf '%s\n' "$out" | grep -c '^NOTICE: pre-push: not a github.com remote')" -eq 2 ] \
    && ok "guard: a remote that is not on github.com is a NOTICE, unasked" || bad "guard plain remote: rc $rc: $out"
echo 1 > "$T/count"
rc=0; out=$(git -C "$W" push -q origin main v9.9 2>&1) || rc=$?
[ "$rc" -eq 0 ] && [ -z "$out" ] && [ "$(at refs/heads/main)" = "$c1" ] && [ "$(at 'refs/tags/v9.9^{commit}')" = "$c1" ] \
    && ok "guard: main and the tag pass once ci.yml passed, silent" || bad "guard passed: rc $rc: $out"

# --- land.sh -----------------------------------------------------------------
echo two > "$W/two"
rc=0; out=$(land) || rc=$?
[ "$rc" -eq 1 ] && [ "$out" = "! land: the tree is dirty -- commit first" ] \
    && ok "land: a dirty tree refused in one line" || bad "land dirty: rc $rc: $out"
git -C "$W" add -A; git -C "$W" commit -q -m two
c2=$(git -C "$W" rev-parse HEAD); s2=$(git -C "$W" rev-parse --short HEAD)
before=$(git -C "$T/origin.git" for-each-ref | sort)
rc=0; out=$(land --dry-run) || rc=$?
[ "$rc" -eq 0 ] && printf '%s\n' "$out" | grep -q "git push origin $s2:refs/heads/main" \
    && [ "$(git -C "$T/origin.git" for-each-ref | sort)" = "$before" ] \
    && ok "land --dry-run: the steps, nothing pushed" || bad "land --dry-run: rc $rc: $out"
echo 0 > "$T/count"; echo 1 > "$T/watch"
rc=0; out=$(land) || rc=$?
[ "$rc" -eq 1 ] && [ "$(at refs/heads/main)" = "$c1" ] && [ "$(at "refs/heads/try/$s2")" = "$c2" ] \
    && printf '%s\n' "$out" | grep -q "the failed step's log" \
    && printf '%s\n' "$out" | grep -q "^! land: ci.yml did not pass for $s2: main is untouched, try/$s2 stays$" \
    && ok "land: a red run prints the failed log, main untouched, the try branch stays" || bad "land red: rc $rc: $out"
echo 0 > "$T/watch"
rc=0; out=$(land) || rc=$?
[ "$rc" -eq 0 ] && [ "$(at refs/heads/main)" = "$c2" ] && [ "$(at "refs/heads/try/$s2")" = none ] \
    && printf '%s\n' "$out" | grep -q "^land: main is at $s2$" \
    && ok "land: a green run fast-forwards main to the same commit, the try branch gone" || bad "land green: rc $rc: $out"
rc=0; out=$(land) || rc=$?
[ "$rc" -eq 0 ] && [ "$out" = "land: main is already at $s2" ] && ok "land: nothing to land says so" || bad "land again: rc $rc: $out"
# main moved elsewhere: HEAD no longer holds it
git -C "$W" commit -q --amend -m "two, again"
rc=0; out=$(land) || rc=$?
[ "$rc" -eq 1 ] && [ "$(at refs/heads/main)" = "$c2" ] && printf '%s\n' "$out" | grep -q "^! land: origin's main is not an ancestor of HEAD" \
    && ok "land: a main that is not behind HEAD refused, never forced" || bad "land diverged: rc $rc: $out"
rc=0; out=$(cd "$W" && SPARK_GH="$T/bin/absent" sh tests/land.sh 2>&1) || rc=$?
[ "$rc" -eq 1 ] && [ "$out" = "! land: gh is not on PATH: it watches the run" ] && ok "land: no gh refused" || bad "land no gh: rc $rc: $out"

# The release verifier uses the API's run and job records, not the top
# check or a workflow name alone. Stub the API at its command boundary.
if ! python3 - "$REPO/.github/release-proof.py" <<'PY'
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import runpy
import subprocess
import sys
from unittest.mock import patch

verify = runpy.run_path(sys.argv[1])["main"]
repo, sha = "example/scratch", "a" * 40
base = "repos/" + repo + "/actions/"
end = "?head_sha=" + sha + "&event=push&branch=main&per_page=100"
vr, cr = ("workflows/" + w + ".yml/runs" + end for w in ("validation", "codeql"))
vj, cj = ("runs/%d/attempts/2/jobs?per_page=100" % i for i in (123, 456))
success = {"status": "completed", "conclusion": "success"}


def run(w, rid):
    identity = {"full_name": repo}
    return dict(success, id=rid, run_number=42, run_attempt=2, path=".github/workflows/" + w + ".yml",
                event="push", head_branch="main", head_sha=sha, repository=identity, head_repository=identity)


def job(name, rid, step):
    return dict(success, name=name, run_id=rid, run_attempt=2, head_branch="main", head_sha=sha,
                steps=[dict(success, name=step)])


def check(label, alter, code, message):
    real = "the real section alone, required"
    analysis = "Run github/codeql-action/analyze@" + "b" * 40
    pages = {vr: [run("validation", 123)], cr: [run("codeql", 456)],
             vj: [job("isolation (ubuntu-latest, python3)", 123, real),
                  job("isolation (macos-latest, /usr/bin/python3)", 123, real),
                  dict(job("harness", 123, "the harness"), conclusion="skipped")],
             cj: [job("analyze (python)", 456, analysis), job("analyze (javascript-typescript)", 456, analysis)]}
    alter(pages)

    def gh(argv, **kwargs):
        assert argv[:6] == ["gh", "api", "--hostname", "github.com", "--method", "GET"], argv
        assert argv[6].startswith(base), argv
        endpoint = argv[6][len(base):]
        rows = pages[endpoint]
        if rows is None:
            raise subprocess.TimeoutExpired(argv, 30)
        key = "workflow_runs" if endpoint.startswith("workflows/") else "jobs"
        doc = {"total_count": len(rows), key: rows} if isinstance(rows, list) else rows
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(doc))

    with patch.object(subprocess, "run", side_effect=gh), redirect_stdout(io.StringIO()) as out, \
            redirect_stderr(io.StringIO()) as err:
        actual = verify([sha, repo])
    log = out.getvalue() + err.getvalue()
    assert actual == code and message in log, (label, actual, log)
    print("  ok   release proof: " + label)


check("successful main push with four actual proofs", lambda p: None, 0, "codeql.yml passed")
check("main proof absent", lambda p: p[vr].clear(), 1, "validation.yml has no main push run")
check("try branch proof refused", lambda p: p[vr][0].update(head_branch="try/a"), 1, "no main push run")
check("scheduled harness cannot count", lambda p: p[vr][0].update(event="schedule"), 1, "no main push run")
check("PR CodeQL cannot count", lambda p: p[cr][0].update(event="pull_request"), 1, "no main push run")
check("wrong SHA refused", lambda p: p[vr][0].update(head_sha="b" * 40), 1, "no main push run")
check("wrong workflow refused", lambda p: p[cr][0].update(path=".github/workflows/other.yml"), 1, "no main push run")
check("wrong source repository refused", lambda p: p[vr][0].update(head_repository={"full_name": "fork/scratch"}),
      1, "no main push run")
check("wrong run repository refused", lambda p: p[vr][0].update(repository={"full_name": "fork/scratch"}),
      1, "no main push run")
check("latest pending run not hidden by an earlier success", lambda p: p[cr].append(
      dict(run("codeql", 457), run_number=43, status="in_progress", conclusion=None)), 1, "has not passed")
check("failed run refused", lambda p: p[cr][0].update(conclusion="failure"), 1, "has not passed")
check("an absent macOS job is refused", lambda p: p[vj].pop(1), 1, "did not pass isolation (macos-latest")
check("a skipped isolation job is refused", lambda p: p[vj][0].update(conclusion="skipped"), 1,
      "did not pass isolation (ubuntu-latest")
check("a green job with skipped real proof is refused", lambda p: p[vj][0]["steps"][0].update(conclusion="skipped"),
      1, "did not pass isolation (ubuntu-latest")
check("a green job without the actual CodeQL action is refused", lambda p: p[cj][1]["steps"][0].update(
      name="Post Run github/codeql-action/analyze@" + "b" * 40), 1, "did not pass analyze (javascript-typescript)")
check("job from an older attempt is refused", lambda p: p[vj][1].update(run_attempt=1), 1, "did not pass isolation")
check("job from a different run is refused", lambda p: p[vj][1].update(run_id=454), 1, "did not pass isolation")
check("job from a different ref is refused", lambda p: p[cj][0].update(head_branch="try/a"), 1, "did not pass analyze")
check("jobs from a different SHA are refused", lambda p: p[cj][0].update(head_sha="b" * 40), 1, "did not pass analyze")
check("incomplete API page refused", lambda p: p.update({cr: {"total_count": 1001, "workflow_runs": p[cr]}}),
      1, "incomplete workflow_runs")
check("API unavailable refuses release", lambda p: p.update({vr: None}), 1, "could not read workflow_runs")
PY
then
    bad "release proof fixtures"
fi

# Verify the published file set from an actual annotated tag in an
# isolated repository. The release key here exists only in this fixture.
if command -v ssh-keygen >/dev/null 2>&1; then
    A="$T/asset-tree"
    mkdir -p "$A" "$T/ambient/spark"
    git -C "$REPO" archive HEAD get bin lib engine.env models.env voice.env distro .github/workflows \
        | tar -xf - -C "$A"
    # Outside the SBOM inputs, including binary data and a link. Hash the
    # stored link text, never the file it happens to name on disk.
    mkdir "$A/docs"
    printf 'release\000notes\n' > "$A/docs/with spaces"
    ln -s 'docs/with spaces' "$A/notes"
    git -C "$A" init -q -b main
    git -C "$A" add -A
    GIT_AUTHOR_DATE=2001-02-03T04:05:06Z GIT_COMMITTER_DATE=2001-02-03T04:05:06Z \
        git -C "$A" commit -q -m "asset fixture"
    base=$(git -C "$A" rev-parse HEAD)
    ssh-keygen -q -t ed25519 -N '' -C t -f "$T/asset-key"
    ssh-keygen -q -t ed25519 -N '' -C t -f "$T/other-key"
    for label in asset other; do
        printf 'spark-release namespaces="git" %s\n' "$(cut -d' ' -f1,2 "$T/$label-key.pub")" > "$T/$label-signers"
    done
    git -C "$A" -c gpg.format=ssh -c user.signingkey="$T/asset-key" tag -s -m "asset fixture" v9.9
    tag_object=$(git -C "$A" rev-parse 'refs/tags/v9.9^{tag}')
    asset() { (cd "$A" && python3 "$REPO/.github/release-assets.py" "$@"); }
    asset build v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" >/dev/null
    git -C "$A" show "$base:get" > "$T/tree-get"
    cmp -s "$T/tree-get" "$T/bundle/get" \
        && ok "release assets: get uses the exact signed tree's bytes" || bad "release assets: get bytes"

    if python3 - "$T/bundle" "$base" "$tag_object" "$A" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import sys

bundle, commit, tag_object, repo = sys.argv[1:]
bundle = Path(bundle)
manifest = json.loads((bundle / "release-manifest.json").read_bytes())
assert manifest["source"] == {"tag": "v9.9", "tag_object": tag_object, "commit": commit}
assert manifest["inventory"] == "declared"
assert manifest["sha256"] == {name: hashlib.sha256((bundle / name).read_bytes()).hexdigest()
                              for name in ("get", "sbom.cdx.json")}
paths = subprocess.check_output(["git", "-C", repo, "ls-files", "-z"]).decode().split("\0")[:-1]
hashes = manifest["tree_sha256"]
assert manifest["schema"] == 2 and set(hashes) == set(paths)
for name in paths:
    path = Path(repo) / name
    data = str(path.readlink()).encode() if path.is_symlink() else path.read_bytes()
    assert hashes[name] == hashlib.sha256(data).hexdigest(), name
assert hashes["get"] == manifest["sha256"]["get"]
assert hashes["docs/with spaces"] == hashlib.sha256(b"release\0notes\n").hexdigest()
assert hashes["notes"] == hashlib.sha256(b"docs/with spaces").hexdigest()
bom = json.loads((bundle / "sbom.cdx.json").read_bytes())
assert bom["bomFormat"] == "CycloneDX" and bom["specVersion"] == "1.5"
assert bom["metadata"]["timestamp"] == "2001-02-03T04:05:06Z"
assert bom["metadata"]["component"]["version"] == "9.9"
assert {"name": "spark:inventory", "value": "declared"} in bom["metadata"]["properties"]
PY
    then ok "release assets: manifest covers the signed tree, links, installer and declared SBOM"
    else bad "release assets: manifest metadata"; fi

    printf '\nworktree-only bytes\n' >> "$A/get"
    printf 'not a model table in the working tree\n' > "$A/models.env"
    rm "$A/docs/with spaces"
    printf 'not tracked\n' > "$A/untracked"
    printf 'not a model table in the home directory\n' > "$T/ambient/spark/models.env"
    XDG_CONFIG_HOME="$T/ambient" TZ=Pacific/Honolulu SPARK_REPO="$T/ambient" \
        asset build v9.9 "$T/rebuilt" --allowed-signers "$T/asset-signers" >/dev/null
    for name in get sbom.cdx.json release-manifest.json; do
        cmp -s "$T/bundle/$name" "$T/rebuilt/$name" \
            && ok "release assets: $name ignores wall clock and ambient source" || bad "release assets: changed $name"
    done
    printf 'lib/spark/sbom.py export-ignore\nmodels.env export-ignore\n' > "$A/.git/info/attributes"
    asset build v9.9 "$T/with-attributes" --allowed-signers "$T/asset-signers" >/dev/null
    cmp -s "$T/rebuilt/get" "$T/with-attributes/get" && cmp -s "$T/rebuilt/sbom.cdx.json" "$T/with-attributes/sbom.cdx.json" \
        && cmp -s "$T/rebuilt/release-manifest.json" "$T/with-attributes/release-manifest.json" \
        && ok "release assets: local export-ignore attributes do not change any bytes" \
        || bad "release assets: local export attributes changed assets"
    asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" >/dev/null \
        && ok "release assets: offline verification accepts the trusted signed tag" || bad "release assets: verification"

    # Reproduce the original manifest format independently of the builder.
    mkdir "$T/legacy"
    cp "$T/bundle/get" "$T/bundle/sbom.cdx.json" "$T/legacy/"
    python3 - "$T/legacy" "$base" "$tag_object" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
source = {"tag": "v9.9", "tag_object": sys.argv[3], "commit": sys.argv[2]}
digests = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
           for name in ("get", "sbom.cdx.json")}
legacy = {"schema": 1, "source": source, "inventory": "declared", "sha256": digests}
(root / "release-manifest.json").write_text(json.dumps(legacy, indent=2) + "\n")
PY
    asset verify v9.9 "$T/legacy" --allowed-signers "$T/asset-signers" >/dev/null \
        && ok "release assets: offline verification accepts a signed schema 1 bundle" || bad "release assets: schema 1"
    printf ' ' >> "$T/legacy/release-manifest.json"
    rc=0; out=$(asset verify v9.9 "$T/legacy" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'release-manifest.json does not match' \
        && ok "release assets: a changed schema 1 manifest is refused" || bad "release assets: changed schema 1: $out"

    rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/other-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'not trusted by the supplied SSH allowlist' \
        && ok "release assets: an unrelated SSH allowlist is refused" || bad "release assets: wrong key: $out"

    git -C "$A" cat-file tag "$tag_object" | sed 's/^asset fixture$/changed fixture/' > "$T/changed-tag"
    changed=$(git -C "$A" hash-object -w -t tag "$T/changed-tag")
    git -C "$A" update-ref refs/tags/v9.9 "$changed" "$tag_object"
    rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'not trusted by the supplied SSH allowlist' \
        && ok "release assets: a modified tag with the original signature is refused" || bad "release assets: changed tag: $out"
    git -C "$A" update-ref refs/tags/v9.9 "$tag_object" "$changed"

    sed 's/"docs\/with spaces": "[0-9a-f]*"/"docs\/with spaces": "changed"/' \
        "$T/rebuilt/release-manifest.json" > "$T/bundle/release-manifest.json"
    rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'release-manifest.json does not match' \
        && ok "release assets: a changed tree hash is refused" || bad "release assets: changed tree hash: $out"
    cp "$T/rebuilt/release-manifest.json" "$T/bundle/release-manifest.json"

    for name in get sbom.cdx.json release-manifest.json; do
        printf 'different bytes\n' >> "$T/bundle/$name"
        rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
        [ "$rc" -eq 1 ] && echo "$out" | grep -Fq "$name does not match" \
            && ok "release assets: modified $name is refused" || bad "release assets: modified $name: $out"
        cp "$T/rebuilt/$name" "$T/bundle/$name"
    done
    printf 'different bytes\n' >> "$T/bundle/get"
    python3 - "$T/bundle" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
p = root / "release-manifest.json"
d = json.loads(p.read_bytes())
d["sha256"]["get"] = hashlib.sha256((root / "get").read_bytes()).hexdigest()
p.write_text(json.dumps(d, indent=2) + "\n")
PY
    rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'get does not match' \
        && ok "release assets: a coordinated manifest change cannot vouch for new get bytes" \
        || bad "release assets: coordinated change: $out"
    rm "$T/bundle/get"
    ln -s "$T/rebuilt/get" "$T/bundle/get"
    rc=0; out=$(asset verify v9.9 "$T/bundle" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'read the bundle' \
        && ok "release assets: a downloaded asset cannot redirect the verifier through a link" \
        || bad "release assets: linked get: $out"

    git -C "$A" update-ref refs/tags/v9.8 "$tag_object"
    rc=0; out=$(asset verify v9.8 "$T/rebuilt" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'its own matching name' \
        && ok "release assets: a renamed signed object is refused" || bad "release assets: renamed tag: $out"
    git -C "$A" add -A
    git -C "$A" commit -q -m "different fixture bytes"
    git -C "$A" replace "$base" HEAD
    asset verify v9.9 "$T/rebuilt" --allowed-signers "$T/asset-signers" >/dev/null \
        && ok "release assets: verification ignores Git replacement objects and working HEAD" \
        || bad "release assets: replaced object or wrong working HEAD"
    rc=0; out=$(asset build v9.9 "$T/wrong-head" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'not at the checked-out commit' \
        && ok "release assets: the builder refuses the wrong checked-out commit" || bad "release assets: build wrong HEAD: $out"

    git -C "$A" replace -d "$base" >/dev/null
    rm "$A/models.env"
    ln -s engine.env "$A/models.env"
    git -C "$A" add models.env
    git -C "$A" commit -qm "linked input fixture"
    git -C "$A" -c gpg.format=ssh -c user.signingkey="$T/asset-key" tag -s -m "linked input fixture" v9.10
    rc=0; out=$(asset build v9.10 "$T/linked-input" --allowed-signers "$T/asset-signers" 2>&1) || rc=$?
    [ "$rc" -eq 1 ] && echo "$out" | grep -q 'expected a regular file' \
        && ok "release assets: signed linked inputs are refused before execution" || bad "release assets: linked input: $out"
else
    echo "land_test: NOTICE: ssh-keygen not found; release assets fixture skipped"
fi

[ "$fail" -eq 0 ] && echo "land_test: all ok" || { echo "land_test: FAILED"; exit 1; }
