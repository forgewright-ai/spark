#!/usr/bin/env python3
"""Synthetic platform facts and safety rules, independent of host ownership."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fixtures import init_env, chat_readline_unavailable

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# All spark paths are captured at import. Keep them inside this fixture.
HOME = tempfile.TemporaryDirectory(prefix="spark-platform-")
ROOT = os.path.realpath(HOME.name)
os.environ.update(HOME=ROOT, XDG_CONFIG_HOME=ROOT + "/config",
                  XDG_STATE_HOME=ROOT + "/state", XDG_DATA_HOME=ROOT + "/data")
sys.path.insert(0, os.path.join(REPO, "lib"))
import spark
from spark import mcp, uninstall


class PlatformTests(unittest.TestCase):
    def test_systemd_boot_with_runit_files(self):
        # Debian's openssh-server ships /etc/runit even without runit.
        for booted, installed, expected in ((True, True, "systemd"), (True, False, "systemd"),
                                            (False, True, "runit"), (False, False, "systemd")):
            dirs = {"/run/systemd/system": booted, "/etc/runit": installed}
            with self.subTest(booted=booted, installed=installed), patch.dict(os.environ, {}, clear=True), \
                 patch.object(spark, "IS_MAC", False), patch.object(spark, "RUNIT_DIR", "/etc/runit"), \
                 patch("os.path.isdir", side_effect=lambda path: dirs.get(path, False)):
                self.assertEqual(spark.init_shape(), expected)

    def test_init_overrides(self):
        for host in ("linux", "darwin"):
            with self.subTest(host=host), patch("fixtures.sys.platform", host):
                default = init_env(ROOT)
                self.assertEqual("SPARK_ETC_RUNIT" in default, host == "linux")
                for os_name in ("Linux", "Darwin"):
                    for marker in ("installed", "absent"):
                        for live in (True, False):
                            env = init_env(ROOT, SPARK_OS=os_name,
                                           SPARK_ETC_RUNIT=marker, SPARK_VAR_SERVICE="service")
                            self.assertEqual(env["SPARK_ETC_RUNIT"], marker)
                            with patch.dict(os.environ, env), patch.object(spark, "IS_MAC", os_name == "Darwin"), \
                                 patch.object(spark, "RUNIT_DIR", marker), patch.object(spark, "VAR_SERVICE", "service"), \
                                 patch("os.path.isdir", side_effect=lambda p: p in ("installed", "/run/systemd/system")
                                       or (p == "service" and live)):
                                self.assertEqual(spark.init_shape(), "runit" if marker == "installed" else "systemd")
                                self.assertEqual(spark.runit_live(), live)
        with patch.dict(os.environ, {}, clear=True), patch.object(spark, "IS_MAC", True):
            self.assertEqual(spark.init_shape(), "launchd")

    def test_systemd_user_manager_with_ssh_package(self):
        from spark import check

        def systemctl(argv, timeout, env):
            self.assertEqual(argv[:2], ["systemctl", "--user"])
            if argv[2] == "show-environment":
                return (0 if bus else 1), ""
            return 0, {"is-enabled": "enabled", "is-active": "active"}[argv[2]]

        ctx = SimpleNamespace(sh=systemctl)
        with patch.dict(os.environ, {}, clear=True), patch.object(spark, "IS_MAC", False), \
             patch.object(check, "IS_MAC", False), patch.object(check, "is_wsl", return_value=False), \
             patch.object(spark, "RUNIT_DIR", "/etc/runit"), \
             patch("os.path.isdir", side_effect=lambda path: path in ("/etc/runit", "/run/systemd/system")):
            bus = True
            self.assertEqual(check.row_services(ctx).status, check.OK)
            bus = False
            row = check.row_services(ctx)
            self.assertEqual((row.status, row.value), (check.NA, "no user systemd here"))

    def test_repository_markers(self):
        root = os.path.join(ROOT, "membership")
        os.makedirs(root)
        target = os.path.join(root, "profile")
        link = os.path.join(root, "rc")
        content = b"# mine\n\n. ~/.config/spark/hook.bash\n"
        os.symlink(target, link)
        real_exists = os.path.lexists
        # Model the ancestor tree, not git's willingness to open it. Even
        # an unrelated or malformed marker must retain the conservative refusal.
        for marker in (None, root, os.path.dirname(root), os.path.sep):
            with self.subTest(marker=marker):
                with open(target, "wb") as f:
                    f.write(content)
                def exists(p):
                    if os.path.basename(p) == ".git":
                        return marker is not None and os.path.dirname(p) == marker
                    return real_exists(p)
                with patch("os.path.lexists", side_effect=exists):
                    self.assertEqual(uninstall.rc_tracked(link), target if marker else "")
                    uninstall.strip_rc_line(link)
                with open(target, "rb") as f:
                    self.assertEqual(f.read(), content if marker else b"# mine\n")
                self.assertTrue(os.path.islink(link))
        # Both ordinary .git directories and linked-worktree .git files
        # are real markers. No git subprocess or ownership exception.
        for directory in (True, False):
            marker = os.path.join(root, ".git")
            if directory:
                os.mkdir(marker)
            else:
                with open(marker, "w") as f:
                    f.write("gitdir: ../elsewhere\n")
            with open(target, "wb") as f:
                f.write(content)
            self.assertEqual(uninstall.rc_tracked(link), target)
            uninstall.strip_rc_line(link)
            with open(target, "rb") as f:
                self.assertEqual(f.read(), content)
            os.rmdir(marker) if directory else os.unlink(marker)

    def test_program_ownership(self):
        uid = 1234
        safe = SimpleNamespace(st_uid=uid, st_gid=uid, st_mode=stat.S_IFDIR | 0o755)
        file = SimpleNamespace(st_uid=uid, st_gid=uid, st_mode=stat.S_IFREG | 0o755)
        for owner, mode, private, allowed in ((uid, 0o755, False, True), (0, 0o755, False, True),
                (4321, 0o755, False, False), (uid, 0o777, True, False),
                (uid, 0o775, False, False), (uid, 0o775, True, True),
                (0, 0o1777, False, True), (4321, 0o1777, True, False)):
            with self.subTest(owner=owner, mode=oct(mode), private=private):
                ancestor = SimpleNamespace(st_uid=owner, st_gid=uid, st_mode=stat.S_IFDIR | mode)
                def info(p):
                    return file if p == "/fixture/bin/tool" else ancestor if p == "/fixture" else safe
                with patch("os.getuid", return_value=uid), patch("os.stat", side_effect=info), \
                     patch("os.path.realpath", return_value="/fixture/bin/tool"), patch("os.access", return_value=True), \
                     patch.object(mcp, "private_group", return_value=private):
                    self.assertEqual(mcp.program_problem("/alias/tool") == "", allowed)

    def test_terminal_prerequisites(self):
        self.assertTrue(chat_readline_unavailable("linux", "libedit"))
        self.assertTrue(chat_readline_unavailable("darwin", "no readline"))
        self.assertEqual(chat_readline_unavailable("linux", "GNU readline"), "")
        self.assertEqual(chat_readline_unavailable("darwin", "libedit"), "")



class ServiceSafety(unittest.TestCase):
    def setUp(self):
        import pathlib
        self.home = h = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        self.units = h / ".config/systemd/user"
        for d in (self.units, h / ".config/spark", h / ".local/bin", h / "bin"):
            d.mkdir(parents=True)
        self.env = dict(HOME=str(h), PATH=str(h / "bin") + ":" + os.environ["PATH"],
                        XDG_CONFIG_HOME=str(h / ".config"), XDG_STATE_HOME=str(h / ".local/state"),
                        XDG_DATA_HOME=str(h / ".local/share"), SPARK_NO_APPLY="1", SPARK_NO_REFRESH="1",
                        SPARK_OS="Linux", SPARK_ETC_RUNIT=str(h / "no-runit"), TERM="dumb")
        self.stub("systemctl", 'echo "$*" >> "$HOME/log"; case "$*" in *is-enabled*) echo enabled;; esac')
        self.stub("sudo", "exit 1")

    def stub(self, name, body):
        f = self.home / "bin" / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o700)

    def call(self, *args, **env):
        p = subprocess.run(args, cwd=REPO, text=True, capture_output=True, input="",
                           env=dict(self.env, **env), timeout=45)
        self.assertNotIn("Traceback", p.stderr)
        return p

    def test_foreign_units(self):
        for name in ("spark-serve.service", "spark-forge.service", "spark-check.service", "spark-check.timer"):
            (self.units / name).write_text("mine")
        for args in (("client", "http://127.0.0.1:39112"), ("update", "--converge"),
                     ("uninstall", "--yes", "--keep-packages")):
            self.call(sys.executable, "bin/spark", *args, SPARK_NO_APPLY="" if args[0] == "uninstall" else "1")
            self.assertEqual([p.read_text() for p in self.units.iterdir()], ["mine"] * 4)
            if (self.home / "log").exists():
                self.assertNotRegex((self.home / "log").read_text(), r"disable|restart|reset-failed| stop ")

    def test_client_never_restarts(self):
        self.call(sys.executable, "bin/spark", "update", "--converge",
                  SITE_AI_MODEL="none", SITE_PEER_AI_URL="http://127.0.0.1:39112")
        if (self.home / "log").exists():
            self.assertNotIn("restart", (self.home / "log").read_text())

    def test_backup_and_drift(self):
        from spark import lifecycle
        dest = self.home / ".local/bin/explain"
        dest.write_text("my tool")
        with patch.object(lifecycle, "BIN_DIR", str(dest.parent)), patch.object(
                lifecycle, "STATE_DIR", str(self.home)):
            lifecycle.tool("explain", "install")
            self.assertTrue(dest.is_symlink())
            lifecycle.tool("explain", "remove")
            self.assertEqual(dest.read_text(), "my tool")
            lifecycle.tool("explain", "install")
            backup = dest.with_name("explain.before-spark")
            backup.write_text("changed")
            with self.assertRaises(ValueError):
                lifecycle.tool("explain", "remove")
            self.assertTrue(dest.is_symlink())
            self.assertEqual(backup.read_text(), "changed")

    def test_unrelated_symlink(self):
        path = self.units / "spark-serve.service"
        path.symlink_to(self.home / "elsewhere")
        result = self.call(sys.executable, "bin/spark", "client", "http://127.0.0.1:39112")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(path.is_symlink())


    def test_no_serve_is_saved(self):
        p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve", "--model", "none")
        self.assertEqual(p.returncode, 0, p.stdout)
        f = self.home / ".config/spark/spark.env"
        self.assertTrue(f.is_file())
        self.assertIn("SPARK_SERVICE=none", f.read_text())
        self.assertIn("SPARK_FORGE=off", f.read_text())

    def test_loopback(self):
        from spark import config
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(config.load().serve_host, "127.0.0.1")


    def activation(self, state="down", host=""):
        return self.call(sys.executable, "-c", """
import os, sys
sys.path.insert(0, "lib")
from spark import engine, lifecycle
engine.unit_state = lambda *_: (os.environ["STATE"], 0)
host = os.environ["LIVE_HOST"]
engine.live_args = lambda *_: ["engine", "--host", host] if host else None
lifecycle.main(["activation", "apply"])
""", STATE=state, LIVE_HOST=host)

    def test_prior_inactive_needs_a_choice(self):
        path = self.home / ".config/spark/spark.env"
        path.write_text("SPARK_SERVICE=auto\nSPARK_SERVE_HOST=\n")
        self.assertEqual(self.activation().stdout.strip(), "held")
        self.assertIn("SPARK_SERVICE=none", path.read_text())
        self.assertIn("SPARK_FORGE=off", path.read_text())
        self.assertEqual(self.activation().stdout.strip(), "configured")
        self.assertIn("SPARK_SERVICE=none", path.read_text())

    def test_live_address_needs_authority(self):
        path = self.home / ".config/spark/spark.env"
        path.write_text("SPARK_SERVICE=auto\n")
        p = self.activation("run", "192.0.2.3")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("SPARK_SERVE_HOST", p.stderr)
        self.assertEqual(path.read_text(), "SPARK_SERVICE=auto\n")
        path.write_text("SPARK_SERVE_HOST=192.0.2.3\n")
        self.assertEqual(self.activation("run", "192.0.2.3").stdout.strip(), "configured")
        self.assertEqual(path.read_text(), "SPARK_SERVE_HOST=192.0.2.3\n")

    def test_server_launch_requires_model_and_permission(self):
        for key in (dict(SITE_AI_MODEL="none"), dict(SPARK_SERVICE="none")):
            p = self.call(sys.executable, "bin/spark", "serve", "--foreground", **key)
            self.assertEqual(p.returncode, 78)
            self.assertIn("automatic serving is off", p.stderr + p.stdout)

    def test_failed_restart_is_not_success(self):
        from spark import engine, update
        cfg = SimpleNamespace(client=False, base_url="", service="auto", model_choice="auto", forge="off")
        with patch.object(engine, "service_state", return_value="loaded"), \
                patch.object(engine, "kickstart", return_value=True) as start, \
                patch.object(engine, "init_shape", return_value="systemd"), \
                patch.object(engine, "unit_state", return_value=("down", 0)), \
                patch.dict(os.environ, {"SPARK_NO_APPLY": ""}):
            self.assertEqual(update._restart_units(cfg), 1)
            self.assertEqual(update._restart_units(cfg, restart=False), 1)
            start.assert_called_once()
            start.return_value = False
            self.assertEqual(update._restart_units(cfg), 1)


    def test_absent_sudo(self):
        from spark import setup
        with patch("subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaises(setup.Abort):
                setup._sudo(["would  packages     install: libgomp1 (sudo)"], True)

    @unittest.skipIf(sys.platform == "darwin", "apt fixture on Linux")
    def test_translated_apt(self):
        (self.home / "os").write_text("ID=debian\n")
        self.stub("dpkg-query", 'case "$*" in *libgomp1*) exit 1;; esac; echo "install ok installed"')
        self.stub("apt-cache", 'if [ "$LC_ALL" = C ]; then echo "  Candidate: 1"; else echo "  Candidato: 1"; fi')
        p = self.call("sh", "bootstrap.sh", "--dry-run", SPARK_OS_RELEASE=str(self.home / "os"),
                      SITE_AI_MODEL="none", SPARK_SYSFS_DRM=str(self.home / "none"))
        self.assertIn("install: libgomp1", p.stdout)
        self.assertNotIn("6 packages installed", p.stdout)


        self.stub("apt-cache", 'echo "  Candidate: (none)"')
        p = self.call("sh", "bootstrap.sh", SPARK_OS_RELEASE=str(self.home / "os"),
                      SITE_AI_MODEL="none", SPARK_SYSFS_DRM=str(self.home / "none"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no apt candidate: libgomp1", p.stdout)
        self.assertNotIn("6 packages installed", p.stdout)


    @unittest.skipIf(sys.platform == "darwin", "systemd apply on Linux")
    def test_installed_no_serve_and_timer_recovery(self):
        import hashlib
        h = self.home
        (h / "os").write_text("ID=debian\n")
        self.stub("dpkg-query", 'echo "install ok installed"')
        self.stub("llama-server", "exit 77")
        self.stub("systemctl", """
echo "$*" >> "$HOME/log"
case "$2" in
    is-enabled|is-active)
        op=$2
        test "$3" != --quiet || shift
        case "$3" in
            spark-check.timer)
                if [ "$op" = is-active ] && [ ! -f "$HOME/running" ]; then echo inactive; exit 3; fi
                if [ "$op" = is-active ]; then echo active; else echo enabled; fi ;;
            *) echo disabled; exit 1 ;;
        esac ;;
    start) test "$3" = spark-check.timer && touch "$HOME/running" ;;
esac
""")
        self.env.update(SPARK_NO_APPLY="", SPARK_OS_RELEASE=str(h / "os"), SPARK_ENGINE_DIR=str(h / "bin"),
                        SPARK_MODELS_DIR=str(h / "models"), SITE_EMBER_MODEL="none", SHELL="/bin/bash",
                        SPARK_MEM_TOTAL_GB="2", SPARK_SYSFS_DRM=str(h / "none"))
        (h / "models").mkdir()
        (h / "models/fixture.gguf").write_bytes(b"model")
        (h / ".config/spark/models.env").write_text(
            'MODEL_FIXTURE="fixture.gguf https://example.invalid/m 5 %s 1"\nMODEL_FIXTURE_LICENSE="MIT"\n'
            % hashlib.sha256(b"model").hexdigest())
        p = self.call(sys.executable, "bin/spark", "setup", "--yes", "--no-demo", "--no-serve", "--model", "fixture")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((h / "running").exists())
        self.assertTrue((h / ".local/bin/spark").is_symlink())
        p = self.call(str(h / ".local/bin/spark"), "update", "--converge")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        (h / ".config/spark/site.env").write_text("SITE_AI_MODEL=none\n")
        p = self.call("sh", "bootstrap.sh", SPARK_SERVICE="auto", SPARK_FORGE="on")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotRegex((h / "log").read_text(), r" (enable|start|restart) .*spark-(serve|forge)")
        self.assertIn("start spark-check.timer", (h / "log").read_text())
        (h / "running").unlink()
        self.stub("systemctl", 'case "$2" in is-enabled) echo enabled;; is-active) echo inactive; exit 3;; esac')
        p = self.call("sh", "bootstrap.sh")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("spark-check.timer failed", p.stderr)

    def test_managed_link_foreign_manager_and_bus_loss(self):
        from spark import lifecycle
        name = "spark-serve.service"
        (self.units / name).symlink_to(lifecycle.unit_source(name))
        self.stub("systemctl", 'echo "$*" >> "$HOME/log"; echo FragmentPath=/elsewhere')
        p = self.activation()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unrecognized", p.stderr)
        wants = self.units / "default.target.wants"
        wants.mkdir()
        (wants / name).symlink_to(self.units / name)
        self.stub("systemctl", "exit 1")
        p = self.activation()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("user manager", p.stderr)
        self.assertTrue((self.units / name).is_symlink())


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        HOME.cleanup()
