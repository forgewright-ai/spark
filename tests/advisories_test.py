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


def triage(runtime, pin, commit, rows):
    verdict, _ = APP["triage"](runtime, pin, commit, rows)
    return verdict


class AdvisoryCases(unittest.TestCase):
    def test_native_range_matching(self):
        for spec in ("= 1.13.8", "= v1.13.8", "1.13.8", "< 2.0.0", ">= 1.9.0, < 1.14.0",
                     ">= 1.13.8, <= 1.13.8", "<= 1.13.8", "> 1.13.7"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, [product(spec)]), APP["MATCH"])
        for spec in ("< 1.13.8", "> 1.13.8", "= 1.13.80", ">= 2.0.0", "= 1.13.7"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, [product(spec)]), APP["OUTSIDE"])

    def test_zero_version_with_and_without_a_lower_bound(self):
        for spec in ("<= 0.0.0", "< 1.0.0", ">= 0.0.0", ">= 0.0.0, < 1.0.0"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, "v0.0.0", COMMIT, [product(spec)]), APP["MATCH"])
        for spec in ("< 0.0.0", "> 0.0.0", "> 0.0.0, < 1.0.0"):
            with self.subTest(spec=spec):
                self.assertEqual(triage(SHERPA, "v0.0.0", COMMIT, [product(spec)]), APP["OUTSIDE"])

    def test_unknown_schema_does_not_exclude(self):
        rows = ([product(">= 1.9.0", ecosystem="pip")],
                [product(">= 1.9.0", name="sherpa-onnx-go")],
                [product(">= 1.13.7-rc1")], [product(">= 01.13.8")],
                [product(">= 2.0.0, < 1.0.0")],
                [product("> 1.13.8, <= 1.13.8")],
                [product("*")], [product(None)], [None], [],
                [product("< 1.0.0"), product("*")], [product(">= 1.0.0", fixed=">= 1.13.8")],
                [product("= 1.13.8"), product("= 1.13.7", fixed="v1.13.8")])
        for products in rows:
            with self.subTest(products=products):
                self.assertEqual(triage(SHERPA, PIN, COMMIT, products), APP["UNKNOWN"])
        self.assertEqual(triage(SHERPA, PIN, None, [product("= 1.13.8")]), APP["UNKNOWN"])
        self.assertEqual(triage(SHERPA, "new-tag", COMMIT, [product("= 1.13.8")]), APP["UNKNOWN"])

    def test_llama_build_bounds_and_native_package_names(self):
        for spec, expected in (("= b11960", "MATCH"), ("b11960", "MATCH"),
                               ("<b11961", "MATCH"), (">= b9999,<= b11960", "MATCH"),
                               ("= b1196", "OUTSIDE"), ("< b11960", "OUTSIDE"),
                               ("> b11960", "OUTSIDE"), ("<=b9999", "OUTSIDE"),
                               ("= 11960", "UNKNOWN"), ("= 0.8.0", "UNKNOWN"),
                               ("< b11961 or later", "UNKNOWN"), ("< b11960-rc", "UNKNOWN")):
            with self.subTest(spec=spec):
                row = product(spec, name=LLAMA)
                self.assertEqual(triage(LLAMA, "b11960", COMMIT, [row]), APP[expected])
        for name, ecosystem in ((LLAMA, ""), ("ggml-org/llama.cpp", ""), ("", LLAMA)):
            row = product("<b11961", name=name, ecosystem=ecosystem)
            self.assertEqual(triage(LLAMA, "b11960", COMMIT, [row]), APP["MATCH"])
        for name, ecosystem in (("", ""), (LLAMA, "pip"), ("other", LLAMA)):
            row = product("<b11961", name=name, ecosystem=ecosystem)
            self.assertEqual(triage(LLAMA, "b11960", COMMIT, [row]), APP["UNKNOWN"])

    def test_engine_pin_matches_on_second_page(self):
        upstream = "repos/ggml-org/llama.cpp/"
        paths = {
            upstream + "git/ref/tags/b10000": {"ref": "refs/tags/b10000",
                                               "object": {"type": "commit", "sha": COMMIT}},
            upstream + "commits/" + COMMIT: {"sha": COMMIT, "commit": {"committer": {"date": CUTOFF}}},
            upstream + "security-advisories?state=published": [
                [advisory("out1", AFTER, product("<= b9999", LLAMA, fixed=">= b10000"))],
                [advisory("hit1", BEFORE, product("< b9999", LLAMA),
                          product(">= b9999, < b10001", LLAMA, fixed=">= b10001"))]],
        }
        with patch.object(Path, "read_text", autospec=True, return_value="LLAMA_VERSION=b10000\n") as read:
            report, failed = APP["run"](LLAMA, lambda path, *args: paths[path])
        read.assert_called_once_with(Path("engine.env"))
        self.assertTrue(failed)
        self.assertIn("GHSA-abcd-1234-hit1", report)
        self.assertIn(">= b9999, < b10001", report)
        self.assertNotIn("out1", report)
        self.assertNotIn("< b9999", report)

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
                target = Path("summary")

                def check(expected):
                    target.write_text("prior step\n")
                    with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(target)}):
                        self.assertEqual(APP["main"](SHERPA, api), expected)
                    self.assertEqual(set(os.listdir()), {"summary", "voice.env"})
                    summary = target.read_text()
                    self.assertTrue(summary.startswith("prior step\n"))
                    self.assertIn(PIN, summary)
                    return summary

                feed = upstream + "security-advisories?state=published"
                for ref in (exact, annotated):
                    paths[tag_path] = ref
                    summary = check(1)
                    self.assertIn(COMMIT, summary)
                    self.assertIn("old1", summary)  # Affected, even before the cutoff.
                    self.assertIn("= 1.13.8", summary)
                    self.assertNotIn("new1", summary)  # Outside, even after the cutoff.
                    self.assertIn("old2", summary)
                    self.assertIn("new2", summary)
                    self.assertIn("published after the pin", summary)
                    self.assertIn("nodt", summary)
                paths[feed] = [[advisory("safe", AFTER, product("< 1.13.8"))]]
                self.assertNotIn("safe", check(0))
                # No affected row here. A review alone fails only when
                # published strictly after the pin's commit.
                for published, expected in ((AFTER, 1), (CUTOFF, 0), (BEFORE, 0), (None, 0)):
                    with self.subTest(published=published):
                        paths[feed] = [[advisory("text", published, product("untrusted text"))]]
                        summary = check(expected)
                        self.assertIn("Affected (0)", summary)
                        self.assertIn("Needs review (1)", summary)
                        self.assertIn("GHSA-abcd-1234-text", summary)
                        self.assertEqual("published after the pin" in summary, published == AFTER)
                        self.assertNotIn("untrusted text", summary)
                paths[tag_path] = {"ref": "refs/tags/v1.13", "object": exact["object"]}
                self.assertIn("Upstream tag mapping unavailable", check(1))
                paths[tag_path] = exact
                paths[feed] = [[]]
                self.assertIn("No published advisories", check(0))
                for malformed in ([], {}, [[{"ghsa_id": "../unexpected"}]]):
                    paths[feed] = malformed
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
