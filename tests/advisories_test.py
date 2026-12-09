"""Offline GitHub API fixtures for published native-runtime advisory triage."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

APP = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/advisories.py"))
LLAMA, SHERPA = "llama.cpp", "sherpa-onnx"
COMMIT = "a" * 40
TAG = "b" * 40
PIN = "v1.13.8"
CUTOFF = "2026-10-01T00:00:00Z"
BEFORE = "2026-09-01T00:00:00Z"
AFTER = "2026-11-01T00:00:00Z"


def product(spec, name=SHERPA, ecosystem="other", fixed=None):
    return {"package": {"name": name, "ecosystem": ecosystem},
            "vulnerable_version_range": spec, "patched_versions": fixed}


def advisory(label, published, *products):
    return {"ghsa_id": "GHSA-abcd-1234-" + label, "published_at": published,
            "vulnerabilities": list(products)}


class AdvisoryCases(unittest.TestCase):
    def test_native_range_matching(self):
        triage = APP["triage"]
        for spec in ("= 1.13.8", "= v1.13.8", "< 2.0.0", ">= 1.9.0, < 1.14.0",
                     ">= 1.13.8, <= 1.13.8", "<= 1.13.8", "> 1.13.7"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, [product(spec)]), APP["MATCH"])
        for spec in ("< 1.13.8", "> 1.13.8", "= 1.13.80", ">= 2.0.0", "= 1.13.7"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, [product(spec)]), APP["OUTSIDE"])

    def test_zero_version_with_and_without_a_lower_bound(self):
        for spec in ("<= 0.0.0", "< 1.0.0", ">= 0.0.0", ">= 0.0.0, < 1.0.0"):
            with self.subTest(spec=spec):
                self.assertEqual(APP["triage"](SHERPA, "v0.0.0", COMMIT, [product(spec)]), APP["MATCH"])
        for spec in ("< 0.0.0", "> 0.0.0", "> 0.0.0, < 1.0.0"):
            with self.subTest(spec=spec):
                self.assertEqual(APP["triage"](SHERPA, "v0.0.0", COMMIT, [product(spec)]), APP["OUTSIDE"])

    def test_unknown_schema_does_not_exclude(self):
        triage = APP["triage"]
        rows = ([product(">= 1.9.0", ecosystem="pip")],
                [product(">= 1.9.0", name="sherpa-onnx-go")],
                [product(">= 1.13.7-rc1")], [product(">= 01.13.8")],
                [product(">= 2.0.0, < 1.0.0")],
                [product("> 1.13.8, <= 1.13.8")],
                [product("*")], [product(None)], [None], [],
                [product("< 1.0.0"), product("*")],
                [product("= 1.13.8"), product("= 1.13.7", fixed="v1.13.8")])
        for products in rows:
            with self.subTest(products=products):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, products), APP["UNKNOWN"])
        self.assertEqual(triage(SHERPA, PIN, None, [product("= 1.13.8")]), APP["UNKNOWN"])
        self.assertEqual(triage(SHERPA, "new-tag", COMMIT, [product("= 1.13.8")]), APP["UNKNOWN"])

    def test_llama_builds_have_no_numeric_order_or_aliases(self):
        for spec, expected in (("= b11960", "MATCH"), ("= b1196", "UNKNOWN"),
                               ("< b11961", "UNKNOWN"), ("= 11960", "UNKNOWN"),
                               ("= 0.8.0", "UNKNOWN")):
            with self.subTest(spec=spec):
                self.assertEqual(APP["triage"](LLAMA, "b11960", COMMIT,
                                                [product(spec, name=LLAMA)]), APP[expected])

    def test_verified_reference_and_pagination(self):
        upstream = "repos/k2-fsa/sherpa-onnx/"
        tag_path = upstream + "git/ref/tags/" + PIN
        exact = {"ref": "refs/tags/" + PIN, "object": {"type": "commit", "sha": COMMIT}}
        annotated = {"ref": exact["ref"], "object": {"type": "tag", "sha": TAG}}
        paths = {
            upstream + "git/tags/" + TAG: {"tag": PIN, "sha": TAG, "object": exact["object"]},
            upstream + "commits/" + COMMIT: {"sha": COMMIT, "commit": {"committer": {"date": CUTOFF}}},
            upstream + "security-advisories?state=published": [
                [advisory("old1", BEFORE, product("= 1.13.8")),
                 advisory("old2", BEFORE, product("*"))],
                [advisory("new1", AFTER, product("< 1.13.8")),
                 advisory("new2", AFTER, product("= 1.13.8", ecosystem="pip")),
                 advisory("nodt", None, product("*"))]],
        }

        def api(path, *args):
            if path.endswith("?state=published"):
                self.assertEqual(args, ("--paginate",))
            return paths[path]

        old_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as temp:
            try:
                os.chdir(temp)
                Path("voice.env").write_text("VOICE_RUNTIME_VERSION=" + PIN + "\n")
                for ref in (exact, annotated):
                    paths[tag_path] = ref
                    summary = APP["run"](SHERPA, api)
                    issue = Path("body.md").read_text()
                    self.assertIn(COMMIT, issue)
                    self.assertIn("old1", issue)  # Positive match wins even before the cutoff.
                    self.assertIn("new2", issue)  # New unknown follows the prior notice rule.
                    self.assertIn("nodt", issue)  # Unknown time cannot exclude review.
                    self.assertIn("old2", summary)
                    self.assertNotIn("old2", issue)
                    self.assertNotIn("new1", issue)
                paths[tag_path] = {"ref": "refs/tags/v1.13", "object": exact["object"]}
                summary = APP["run"](SHERPA, api)
                self.assertIn("Upstream tag mapping unavailable", summary)
                self.assertIn("old2", Path("body.md").read_text())
                self.assertNotIn(APP["MATCH"], summary)
                paths[upstream + "security-advisories?state=published"] = [[]]
                self.assertIn("No published advisories", APP["run"](SHERPA, api))
                self.assertEqual(Path("body.md").read_text(), "")
                for malformed in ([], {}, [[{"ghsa_id": "../unexpected"}]]):
                    paths[upstream + "security-advisories?state=published"] = malformed
                    with self.assertRaises(ValueError):
                        APP["run"](SHERPA, api)
            finally:
                os.chdir(old_cwd)

    def test_real_parser_with_mock_cli(self):
        with patch("subprocess.check_output", return_value='[1, "a"]\n[2]\n') as gh:
            self.assertEqual(APP["gh_json"]("fixed/path", "--paginate"), [[1, "a"], [2]])
            gh.assert_called_once_with(["gh", "api", "fixed/path", "--paginate"], text=True)
        with patch("subprocess.check_output", return_value="[1] junk"):
            with self.assertRaises(json.JSONDecodeError):
                APP["gh_json"]("fixed/path", "--paginate")
        with patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "gh")):
            with self.assertRaises(subprocess.CalledProcessError):
                APP["gh_json"]("fixed/path", "--paginate")


if __name__ == "__main__":
    unittest.main()
