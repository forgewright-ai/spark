#!/usr/bin/env python3
"""Narrow ownership checks for config and outbound credentials, not a layer graph."""

import ast
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
sys.path.insert(0, str(LIB))


def direct_spark_imports(source):
    """Immediate module imports, including inside functions; not transitive imports."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[1] for a in node.names if a.name.startswith("spark."))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 1:
                if module:
                    names.add(module.split(".")[0])
                else:
                    names.update(a.name for a in node.names)
            elif module == "spark":
                names.update(a.name for a in node.names)
            elif module.startswith("spark."):
                names.add(module.split(".")[1])
    return names


class OwnershipTests(unittest.TestCase):
    def test_direction(self):
        adapters = {"cli", "forgeserve", "mcp", "site", "model", "check", "forge"}
        # config reads and resolves settings, not network requests or service
        # commands. wire owns outgoing permission; it must not consult its
        # callers. Its existing local engine lookup for diagnostics is allowed.
        for owner, forbidden in (("config", adapters | {"wire", "engine"}), ("wire", adapters)):
            with self.subTest(owner=owner):
                code = (LIB / "spark" / (owner + ".py")).read_text(encoding="utf-8")
                wrong = direct_spark_imports(code) & forbidden
                self.assertFalse(wrong, "%s imports its consumers: %s" % (owner, sorted(wrong)))

    def test_guard_sees_local_and_absolute_imports(self):
        self.assertEqual(direct_spark_imports(
            "def f():\n from . import cli as c\n from spark.site import apply\n"
            " from .wire import models\n import spark.mcp as m\n from spark import forge\n"),
            {"cli", "site", "wire", "mcp", "forge"})

    def test_outgoing_adapters_agree_on_account_authority(self):
        """A known Forge's bound login may reach each adapter. Peer-user calls
        do not substitute the machine's admin credential if there is no login."""
        admin, user = "fixture-admin", "fixture-personal"
        peer, other, local = "https://peer.example.invalid", "https://other.example.invalid", "http://127.0.0.1:8081"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HOME": tmp, "PATH": os.defpath}, clear=True):
            from spark import check, config, forge, model, users, wire
            key = Path(tmp, "admin")
            key.write_text(admin, encoding="utf-8")
            with patch.object(config, "SITE_ENV", str(Path(tmp, "site.env"))), \
                    patch.object(config, "SPARK_ENV", str(Path(tmp, "spark.env"))):
                cfg = config.load()
            seen = []

            def receiver(route):
                def receive(req, timeout):
                    seen.append((route, req.full_url, req.get_header("Authorization")))
                    response = io.BytesIO(b'{"models":[],"data":[],"threads":[]}')
                    response.status = 200
                    return response
                return receive

            # Both final HTTP transports are inert. A future direct caller must
            # not accidentally contact even a localhost service from this test.
            with patch.object(urllib.request, "urlopen", side_effect=receiver("normal")), \
                    patch.object(wire._LOCAL_FORGE, "open", side_effect=receiver("direct")), \
                    patch("socket.create_connection", side_effect=AssertionError("unexpected connection")) as connect, \
                    patch.object(wire, "peer_kind", return_value="spark"), \
                    patch.object(wire, "forge_url", return_value=local):
                cfg._file.update(SITE_AI_MODEL="none", SPARK_FORGE_TOKEN_FILE=str(key))
                empty = ("", "", "")
                http = "http://peer.example.invalid"
                for url, saved, route, general, personal in (
                        (peer, ("reader", user, peer), "normal", user, user),
                        (other, ("reader", user, peer), "normal", None, None),
                        (local, empty, "direct", admin, None),
                        (local, ("reader", user, "local"), "direct", user, user),
                        (http, ("reader", user, http), None, None, None),
                        (http, empty, None, None, None)):
                    with self.subTest(destination=url, login=saved[0]), patch.object(users, "login_record", return_value=saved):
                        cfg._file["SITE_PEER_AI_URL"] = url
                        seen.clear()
                        wire.models(cfg, url, forge=True)
                        model.peer_models(cfg)
                        check._peer_status(cfg, "/api/me")
                        forge.peer_head(cfg)
                        # An ordinary HTTPS request can be anonymous, but an
                        # off-machine HTTP Forge gets no private request at all.
                        expected = []
                        if route:
                            paths = [("/v1/models", general), ("/api/models", general), ("/api/me", personal)]
                            if personal:
                                paths.append(("/api/threads?n=1", personal))
                            expected = [(route, url + path, "Bearer " + token if token else None)
                                        for path, token in paths]
                        self.assertEqual(seen, expected)
                        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
