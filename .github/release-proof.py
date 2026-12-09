"""Require the real-isolation and CodeQL proofs for a tagged commit."""

import json
import re
import subprocess
import sys


REAL = re.compile(r"the real section alone, required")
ANALYZE = re.compile(r"Run github/codeql-action/analyze@[0-9a-f]{40}")
REQUIRED = {
    "validation": {"isolation (ubuntu-latest, python3)": REAL,
                   "isolation (macos-latest, /usr/bin/python3)": REAL},
    "codeql": {"analyze (python)": ANALYZE, "analyze (javascript-typescript)": ANALYZE},
}


class Refused(Exception):
    pass


def ask(endpoint, key):
    """Read one bounded API page; an incomplete result cannot prove release."""
    try:
        p = subprocess.run(["gh", "api", "--hostname", "github.com", "--method", "GET", endpoint],
                           capture_output=True, text=True, check=True, timeout=30)
        payload = json.loads(p.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Refused("could not read %s from GitHub Actions" % key) from None
    rows = payload.get(key) if isinstance(payload, dict) else None
    if (not isinstance(rows, list) or payload.get("total_count") != len(rows)
            or not all(isinstance(row, dict) for row in rows)):
        raise Refused("GitHub Actions returned incomplete %s" % key)
    return rows


def good(row):
    return row.get("status") == "completed" and row.get("conclusion") == "success"


def repo_name(obj):
    name = obj.get("full_name") if isinstance(obj, dict) else None
    return name.casefold() if isinstance(name, str) else ""


def numbered(n):
    return type(n) is int and n > 0


def proof(repo, sha, workflow):
    base = "repos/%s/actions" % repo
    path = "%s.yml" % workflow
    rows = ask("%s/workflows/%s/runs?head_sha=%s&event=push&branch=main&per_page=100"
               % (base, path, sha), "workflow_runs")
    runs = [r for r in rows if (
        r.get("event") == "push" and r.get("head_branch") == "main"
        and r.get("head_sha") == sha and r.get("path") == ".github/workflows/" + path
        and repo_name(r.get("repository")) == repo.casefold()
        and repo_name(r.get("head_repository")) == repo.casefold()
    )]
    if not runs:
        raise Refused("%s has no main push run for %s" % (path, sha[:12]))
    if not all(numbered(r.get(k)) for r in runs for k in ("id", "run_number", "run_attempt")):
        raise Refused("%s has incomplete run identity" % path)
    run = max(runs, key=lambda r: r["run_number"])
    rid, attempt = run["id"], run["run_attempt"]
    receipt = "https://github.com/%s/actions/runs/%d/attempts/%d" % (repo, rid, attempt)
    if not good(run):
        raise Refused("%s main push has not passed for %s: %s" % (path, sha[:12], receipt))
    jobs = ask("%s/runs/%d/attempts/%d/jobs?per_page=100" % (base, rid, attempt), "jobs")
    for name, required in REQUIRED[workflow].items():
        found = [j for j in jobs if j.get("name") == name]
        if len(found) != 1 or not job_proved(found[0], sha, rid, attempt, required):
            raise Refused("%s did not pass %s in this attempt; wait or rerun all jobs: %s"
                          % (path, name, receipt))
    return receipt


def job_proved(job, sha, rid, attempt, required):
    if (not good(job) or job.get("head_sha") != sha or job.get("head_branch") != "main"
            or job.get("run_id") != rid or job.get("run_attempt") != attempt):
        return False
    steps = job.get("steps")
    if not isinstance(steps, list):
        return False
    found = [s for s in steps if isinstance(s, dict) and isinstance(s.get("name"), str)
             and required.fullmatch(s["name"])]
    return len(found) == 1 and good(found[0])


def main(argv):
    if (len(argv) != 2 or not re.fullmatch(r"[0-9a-f]{40}", argv[0])
            or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", argv[1])
            or argv[1].split("/")[1] in (".", "..")):
        print("usage: release-proof.py SHA OWNER/REPO", file=sys.stderr)
        return 2
    sha, repo = argv
    try:
        for workflow in REQUIRED:
            receipt = proof(repo, sha, workflow)
            print("release: %s.yml passed the required jobs for %s: %s" % (workflow, sha[:12], receipt))
    except Refused as e:
        print("release: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
