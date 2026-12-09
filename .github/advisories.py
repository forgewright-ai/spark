#!/usr/bin/env python3
"""Triage GitHub repository advisories for the two pinned native releases."""
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys

RUNTIMES = {
    "llama.cpp": ("ggml-org/llama.cpp", "engine.env", "LLAMA_VERSION"),
    "sherpa-onnx": ("k2-fsa/sherpa-onnx", "voice.env", "VOICE_RUNTIME_VERSION"),
}
MATCH = "Pinned release listed as affected"
OUTSIDE = "Pinned release outside all listed affected versions"
UNKNOWN = "Applicability unknown; human review needed"
SHA = r"[0-9a-f]{40}"
BUILD = r"b[1-9][0-9]{0,8}"
TRIPLET = r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}"


def raw_pin(filename, key):
    values = [line[len(key) + 1:] for line in Path(filename).read_text().splitlines()
              if line.startswith(key + "=")]
    if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", values[0]):
        raise ValueError("expected one plain release tag in %s" % filename)
    return values[0]


def gh_json(path, *args):
    payload = subprocess.check_output(["gh", "api", path, *args], text=True)
    if "--paginate" not in args:
        return json.loads(payload)
    # gh emits one JSON array per page, including on versions without --slurp.
    parse = json.JSONDecoder()
    pages, remaining = [], payload.lstrip()
    while remaining:
        page, end = parse.raw_decode(remaining)
        pages.append(page)
        remaining = remaining[end:].lstrip()
    return pages


def utc_date(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T"
                                                r"[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        try:
            return datetime.datetime.fromisoformat(value[:-1] + "+00:00")
        except ValueError:
            pass
    return None


def resolve_pin(repo, pin, api):
    """Confirm the exact upstream tag and its commit; absence is not a verdict."""
    expected = "refs/tags/" + pin
    ref = api("repos/%s/git/ref/tags/%s" % (repo, pin))
    if ref.get("ref") != expected:
        return None, None
    obj = ref["object"]
    if obj.get("type") == "tag" and re.fullmatch(SHA, obj.get("sha", "")):
        tag = api("repos/%s/git/tags/%s" % (repo, obj["sha"]))
        if tag.get("tag") != pin or tag.get("sha") != obj["sha"]:
            return None, None
        obj = tag["object"]
    if obj.get("type") != "commit" or not re.fullmatch(SHA, obj.get("sha", "")):
        return None, None
    commit = api("repos/%s/commits/%s" % (repo, obj["sha"]))
    if commit.get("sha") != obj["sha"]:
        return None, None
    return obj["sha"], utc_date(commit["commit"].get("committer", {}).get("date"))


def affected(runtime, pin, spec):
    """True/False for mapped native syntax only, None for an unresolved range."""
    if not isinstance(spec, str):
        return None
    if runtime == "llama.cpp":
        # Build IDs are not SemVer. Do not interpret other build tags or
        # intervals without an upstream mapping for them.
        return True if re.fullmatch(BUILD, pin) and spec == "= " + pin else None
    if not re.fullmatch("v" + TRIPLET, pin):
        return None
    version = tuple(map(int, pin[1:].split(".")))
    # sherpa's release tag is vX.Y.Z; publishers may omit the v. No
    # prereleases, aliases, wildcards or ecosystem-specific interpretations.
    limit = "(v?" + TRIPLET + ")"
    exact = re.fullmatch("= " + limit, spec)
    if exact:
        return exact[1].removeprefix("v") == pin[1:]
    ranged = re.fullmatch(r"(>=|>) " + limit + r"(?:, (<=|<) " + limit + r")?", spec)
    upper = re.fullmatch(r"(<=|<) " + limit, spec)
    if not (ranged or upper):
        return None
    lower_op, lower_ver, upper_op, upper_ver = (
        ranged.groups() if ranged else (None, None, *upper.groups())
    )
    lo = tuple(map(int, lower_ver.removeprefix("v").split("."))) if lower_ver else None
    hi = tuple(map(int, upper_ver.removeprefix("v").split("."))) if upper_ver else None
    if lo and hi and (lo > hi or (lo == hi and (lower_op == ">" or upper_op == "<"))):
        return None
    after_lower = lo is None or (version >= lo if lower_op == ">=" else version > lo)
    before_upper = (version <= hi if upper_op == "<=" else version < hi) if hi else True
    return after_lower and before_upper


def triage(runtime, pin, commit, rows):
    if not commit or not isinstance(rows, list) or not rows:
        return UNKNOWN
    repo = RUNTIMES[runtime][0]
    verdicts = []
    patched_here = False
    for row in rows:
        package = row.get("package") if isinstance(row, dict) else None
        if (not isinstance(package, dict) or package.get("ecosystem") != "other"
                or package.get("name") not in (runtime, repo)):
            verdicts.append(None)
            continue
        result = affected(runtime, pin, row.get("vulnerable_version_range"))
        patch = row.get("patched_versions")
        # A patch claim never creates a verdict. A direct contradiction
        # must not produce an "affected" or "outside" conclusion.
        if isinstance(patch, str):
            patched_here |= any(affected(runtime, pin, "= " + v.strip()) is True for v in patch.split(","))
        verdicts.append(result)
    if True in verdicts:
        return UNKNOWN if patched_here else MATCH
    return OUTSIDE if all(v is False for v in verdicts) else UNKNOWN


def run(runtime, api=gh_json):
    repo, filename, key = RUNTIMES[runtime]
    pin = raw_pin(filename, key)
    try:
        commit, cutoff = resolve_pin(repo, pin, api)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError, AttributeError):
        commit, cutoff = None, None
    base = "https://github.com/%s/security/advisories" % repo
    pages = api("repos/%s/security-advisories?state=published" % repo, "--paginate")
    if not isinstance(pages, list) or not pages or not all(isinstance(page, list) for page in pages):
        raise ValueError("upstream advisory response was not a complete paginated list")
    heading = ["## %s `%s`" % (runtime, pin), "",
               "Upstream tag commit: `%s`." % commit if commit else "Upstream tag mapping unavailable.",
               "Date-only fallback cutoff: %s." % (cutoff.isoformat() if cutoff else "unavailable"),
               "A missing match is not a claim that the release is fixed.", ""]
    summary, issue = [], []
    for page in pages:
        for advisory in page:
            ident = advisory.get("ghsa_id", "") if isinstance(advisory, dict) else ""
            if not isinstance(ident, str) or not re.fullmatch(r"GHSA-(?:[a-z0-9]{4}-){2}[a-z0-9]{4}", ident):
                raise ValueError("upstream returned an advisory without a recognizable ID")
            verdict = triage(runtime, pin, commit, advisory.get("vulnerabilities"))
            published = utc_date(advisory.get("published_at"))
            row = "- [%s](%s/%s): %s" % (ident, base, ident, verdict)
            summary.append(row)
            if verdict == MATCH or (verdict == UNKNOWN and
                                    (not cutoff or not published or published > cutoff)):
                issue.append(row)
    if not summary:
        summary.append("No published advisories returned by this repository.")
    Path("pin").write_text(pin + "\n", encoding="utf-8")
    body = "\n".join(heading + issue + [
        "", "%s pins %s. Review applicable versions and release notes before changing it." % (filename, key), ""
    ]) if issue else ""
    Path("body.md").write_text(body, encoding="utf-8")
    summary.append("\n%d item(s) eligible for a review issue for this pin." % len(issue))
    return "\n".join(heading + summary) + "\n"


if __name__ == "__main__":
    report = run(sys.argv[1])
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)
    else:
        print(report, end="")
