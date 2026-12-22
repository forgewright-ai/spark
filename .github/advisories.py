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
UNKNOWN = "Applicability unknown"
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
    """Compare one native exact version or interval. Leave other syntax unresolved."""
    if not isinstance(spec, str) or len(spec) > 128:
        return None
    if runtime == "llama.cpp":
        # Only compare upstream bNNN builds with other bNNN builds.
        tag = bound = BUILD
    else:
        tag, bound = "v" + TRIPLET, "v?" + TRIPLET
    if not re.fullmatch(tag, pin):
        return None

    def number(value):
        return tuple(map(int, value.lstrip("bv").split(".")))

    version = number(pin)
    limit = "(" + bound + ")"
    spec = spec.strip(" ")
    exact = re.fullmatch(r"(?:==? *)?" + limit, spec)
    if exact:
        return number(exact[1]) == version
    ranged = re.fullmatch(r"(>=|>) *" + limit + r"(?: *, *(<=|<) *" + limit + r")?", spec)
    upper = re.fullmatch(r"(<=|<) *" + limit, spec)
    if not (ranged or upper):
        return None
    lower_op, lower_ver, upper_op, upper_ver = (
        ranged.groups() if ranged else (None, None, *upper.groups())
    )
    lo = number(lower_ver) if lower_ver else None
    hi = number(upper_ver) if upper_ver else None
    if lo and hi and (lo > hi or (lo == hi and (lower_op == ">" or upper_op == "<"))):
        return None
    after_lower = lo is None or (version >= lo if lower_op == ">=" else version > lo)
    before_upper = hi is None or (version <= hi if upper_op == "<=" else version < hi)
    return after_lower and before_upper


def native_package(runtime, package):
    # Some upstream entries put the project name in the ecosystem field
    # alone. Never infer a native package from an unrelated binding.
    if not isinstance(package, dict):
        return False
    names = (runtime, RUNTIMES[runtime][0])
    name, ecosystem = package.get("name"), package.get("ecosystem")
    if name in names:
        return ecosystem in (None, "", "other", *names)
    return name in (None, "") and ecosystem in names


def triage(runtime, pin, commit, rows):
    """Return the verdict and only ranges that parsed and matched the pin."""
    if not commit or not isinstance(rows, list) or not rows:
        return UNKNOWN, []
    matches = []
    unknown = patched_here = False
    for row in rows:
        if not isinstance(row, dict) or not native_package(runtime, row.get("package")):
            unknown = True
            continue
        spec = row.get("vulnerable_version_range")
        result = affected(runtime, pin, spec)
        if result:
            matches.append(spec)
        elif result is None:
            unknown = True
        # A contradictory fix claim needs review. A list of exact fixes
        # and a single interval are both common in patched_versions.
        patch = row.get("patched_versions")
        if isinstance(patch, str) and patch:
            fixed = affected(runtime, pin, patch)
            if fixed is None:
                fixed = any(affected(runtime, pin, "= " + v.strip()) for v in patch.split(","))
            patched_here |= fixed
    if matches:
        return (UNKNOWN, []) if patched_here else (MATCH, matches)
    return (UNKNOWN if unknown else OUTSIDE), []


def run(runtime, api=gh_json):
    repo, filename, key = RUNTIMES[runtime]
    pin = raw_pin(filename, key)
    try:
        commit, cutoff = resolve_pin(repo, pin, api)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError, AttributeError):
        commit, cutoff = None, None
    pages = api("repos/%s/security-advisories?state=published" % repo, "--paginate")
    if not isinstance(pages, list) or not pages or not all(isinstance(page, list) for page in pages):
        raise ValueError("upstream advisory response was not a complete paginated list")
    matches, review = [], []
    recent_review = False
    outside = 0
    for page in pages:
        for advisory in page:
            ident = advisory.get("ghsa_id", "") if isinstance(advisory, dict) else ""
            if not isinstance(ident, str) or not re.fullmatch(r"GHSA-(?:[a-z0-9]{4}-){2}[a-z0-9]{4}", ident):
                raise ValueError("upstream returned an advisory without a recognizable ID")
            verdict, ranges = triage(runtime, pin, commit, advisory.get("vulnerabilities"))
            if verdict == MATCH:
                matches.append("- %s in %s" % (ident, ", ".join("`%s`" % spec for spec in ranges)))
            elif verdict == UNKNOWN:
                published = utc_date(advisory.get("published_at"))
                note = ""
                if cutoff and published and published > cutoff:
                    recent_review = True
                    note = " (published after the pin)"
                review.append("- %s%s" % (ident, note))
            else:
                outside += 1

    report = ["## %s `%s`" % (runtime, pin), "",
              "Upstream tag commit `%s`." % commit if commit else "Upstream tag mapping unavailable.",
              "", "### Affected (%d)" % len(matches), "", *matches]
    if not matches and not outside and not review:
        report.append("No published advisories returned by this repository.")
    if review:
        report.extend(["", "### Needs review (%d)" % len(review), "", *review])
    report.extend(["", "%d outside the listed ranges." % outside, ""])
    return "\n".join(report), bool(matches) or recent_review or not commit


def main(runtime, api=gh_json):
    report, failed = run(runtime, api)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            summary.write(report)
    else:
        print(report, end="")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
