#!/usr/bin/env python3
"""Synthetic platform facts and safety rules, independent of host ownership."""
import os
import stat
from pathlib import Path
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
    def test_linux_workers(self):
        from spark import engine, config, bench
        # Adjacent P cores 0 and 1, four E cores, no SMT. Counting every
        # other P and ignoring E cores gave b11960 just one worker.
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "CPU_ROOT", tmp), patch.object(engine, "CGROUP_ROOT", tmp), \
             patch.object(engine, "PROC_CGROUP", tmp + "/membership"), \
             patch("os.sched_getaffinity", create=True, return_value=set(range(6))) as affinity, \
             patch.dict(os.environ, {}, clear=True):
            root = Path(tmp)
            (root / "membership").write_text("0::/user.slice/service\n")
            child = root / "user.slice/service"
            child.mkdir(parents=True)
            (child / "cpu.max").write_text("max 100000\n")
            for cpu in range(6):
                topology = root / ("cpu%d/topology" % cpu)
                topology.mkdir(parents=True)
                (topology / "thread_siblings_list").write_text(str(cpu))
            cfg = config.Config()

            def check(n):
                args = engine.tuning_args(cfg)
                self.assertEqual(args[args.index("-t") + 1], str(n))
                self.assertEqual(bench._args(bench.settings_of(cfg))[-2:], ["-t", str(n)])
                for name in engine.ROLES:
                    self.assertIn("threads = %s\n" % n, engine._preset(name, "x", 4096, cfg, ""))

            check(6)
            (child.parent / "cpu.max").write_text("400000 100000")
            check(4)
            affinity.return_value = {2, 4}
            check(2)
            for cpu in (2, 4):
                (root / ("cpu%d/topology/thread_siblings_list" % cpu)).write_text("2,4")
            check(1)
            affinity.return_value = set(range(6))
            (root / "cpu.max").write_text("50000 100000")
            check(1)
            (root / "membership").write_text("2:cpu,cpuacct:/job")
            group = root / "cpu/job"
            group.mkdir(parents=True)
            (group / "cpu.cfs_quota_us").write_text("250000")
            (group / "cpu.cfs_period_us").write_text("100000")
            check(2)
            os.environ["SPARK_THREADS"] = "3"
            check(3)
            del os.environ["SPARK_THREADS"]
            with patch.object(engine, "IS_MAC", True):
                self.assertNotIn("-t", engine.tuning_args(cfg))

    def test_intel_build_and_launch(self):
        from spark import engine, config
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "SYSFS_DRM", tmp), patch.dict(os.environ, {}, clear=True):
            cfg = config.Config()
            dev = Path(tmp) / "card1/device"
            dev.mkdir(parents=True)
            (dev / "mem_info_vram_total").write_text("0")
            self.assertEqual(engine.backend(cfg), "cpu")
            (dev / "vendor").write_text("0x8086\n")
            (dev / "driver").symlink_to("../i915")
            self.assertEqual(engine.backend(cfg), "cpu")
            (dev / "drm/renderD129").mkdir(parents=True)
            self.assertEqual(engine.backend(cfg), "vulkan")
            self.assertEqual(engine.gpu_info(), {})  # no invented VRAM
            (dev / "driver").unlink()
            (dev / "driver").symlink_to("../xe")
            self.assertEqual(engine.backend(cfg), "vulkan")
            with patch.object(engine, "engine_bin", return_value="llama-server"), \
                 patch.object(engine, "render_wrap", side_effect=lambda a: a), patch.object(engine, "run") as probe:
                for rc, name, expected in ((0, "Intel(R) Graphics", "auto"), (0, "llvmpipe", "0"),
                                           (0, "SwiftShader", "0"), (1, "Intel(R) Graphics", "0"),
                                           (-1, "", "0")):
                    probe.return_value = rc, "Available devices:\n  Vulkan0: %s (7612 MiB, 6684 MiB free)\n" % name
                    self.assertEqual(engine.launch_layers(cfg), expected)
                self.assertIn("--list-devices", probe.call_args[0][0])
                probe.return_value = 0, "Available devices:\n  (none)\n"
                self.assertEqual(engine.launch_layers(cfg), "0")
                probe.reset_mock()
                for build, ngl, wanted in (("cpu", "", "0"), ("vulkan", "", "999"),
                                           ("auto", "0", "0"), ("auto", "27", "27")):
                    os.environ.update(SITE_AI_BUILD=build, SPARK_NGL=ngl)
                    self.assertEqual(engine.backend(cfg), "cpu" if build == "cpu" else "vulkan")
                    self.assertEqual(engine.launch_layers(cfg), wanted)
                probe.assert_not_called()
                os.environ.update(SITE_AI_BUILD="auto", SPARK_NGL="", SPARK_EXTRA_ARGS="--device none")
                self.assertEqual(engine.launch_layers(cfg), cfg.ngl)
                probe.assert_not_called()
            os.environ.clear()
            (dev / "vendor").write_text("0x1234")
            self.assertEqual(engine.backend(cfg), "cpu")
            (dev / "mem_info_vram_total").write_text("8589934592")
            self.assertEqual(engine.backend(cfg), "vulkan")

    def test_two_cards(self):
        from spark import engine, config, check
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "SYSFS_DRM", tmp), patch.dict(os.environ, {}, clear=True):
            built_in, card = Path(tmp) / "card0/device", Path(tmp) / "card1/device"
            for dev in (built_in, card):
                dev.mkdir(parents=True)
            (built_in / "mem_info_vram_total").write_text(str(2**29))
            model = Path(tmp) / "m.gguf"
            with open(model, "wb") as f:
                f.truncate(2**30)
            with patch.object(engine, "roles", return_value={"spark": str(model)}), \
                 patch.object(engine, "render_node", return_value=tmp + "/none"):
                ctx = SimpleNamespace(cfg=config.Config())
                self.assertEqual(check.row_gpu(ctx).status, "warn")
                (card.parent / "nvidia").mkdir()
                (card / "driver").symlink_to("../nvidia")       # no memory counter: nothing to compare
                self.assertEqual(check.row_gpu(ctx).status, "na")
                (card / "driver").unlink()
                (card / "mem_info_vram_total").write_text(str(2**33))
                self.assertEqual(engine.gpu_info()["name"], "card1")
                self.assertEqual(check.row_gpu(ctx).status, "ok")

    def test_nvidia_choice(self):
        from spark import engine, config
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(config, "IS_MAC", False), patch.object(engine, "SYSFS_DRM", tmp), \
             patch.dict(os.environ, {}, clear=True):
            dev = Path(tmp) / "card0/device"
            dev.mkdir(parents=True)
            vram = dev / "mem_info_vram_total"

            def pick(ram, built_in, mib):
                vram.write_text(str(int(built_in * 2**30)))
                os.environ.update(SPARK_MEM_TOTAL_GB=str(ram + built_in), SITE_CARD_MIB=str(mib))
                cfg = config.Config()
                return engine.chosen_rows(cfg)["spark"][0], engine.backend(cfg)
            # RAM, the built-in AMD graphics' memory, the NVIDIA card: without it, with it
            for ram, built_in, mib, today, counted in (
                    (15, 0.5, 8151, ("gemma4-e4b", "vulkan"), ("gemma4-e4b", "vulkan")),
                    (15, 0, 12282, ("gemma4-e4b", "cpu"), ("gemma4-e4b", "vulkan")),
                    (31, 0, 24564, ("gemma4-e4b", "cpu"), ("gemma4-26b-a4b", "vulkan")),
                    (62, 0.5, 8151, ("gemma4-26b-a4b", "vulkan"), ("gemma4-e4b", "vulkan")),
                    (15, 0, 6144, ("gemma4-e4b", "cpu"), ("gemma4-e4b", "vulkan"))):
                with self.subTest(ram=ram, mib=mib):
                    self.assertEqual(pick(ram, built_in, 0), today)
                    self.assertEqual(pick(ram, built_in, mib), counted)
            # a small card beside a model that scores better: nothing to count
            self.assertEqual(pick(31, 0, 0), ("gemma4-e4b", "cpu"))
            self.assertIsNone(engine.card_choice(config.Config(), 4096))

    def test_nvidia_driver(self):
        import time
        from spark import engine, config
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(config, "IS_MAC", False), patch.object(engine, "nvidia_card", return_value=True), \
             patch.object(engine, "gpu_info", return_value={}), patch.object(engine, "render_wrap", side_effect=lambda a: a), \
             patch.object(engine, "CARD_TRY", tmp + "/card-start"), \
             patch.dict(os.environ, {"PATH": tmp + ":/usr/bin:/bin", "SITE_CARD_MIB": "8151"}, clear=True):
            smi, binary = Path(tmp) / "nvidia-smi", Path(tmp) / "llama-server"

            def script(path, body):
                path.write_text("#!/bin/sh\n" + body + "\n")
                path.chmod(0o755)
            self.assertEqual(engine.nvidia_mib(), -1)                   # no nvidia-smi
            script(smi, "echo 8151; echo 24564")
            self.assertEqual(engine.nvidia_mib(), 24564)                # the larger card, never the sum
            script(smi, "echo '[N/A]'")
            self.assertEqual(engine.nvidia_mib(), 0)
            script(smi, "echo 8151; exit 9")
            self.assertEqual(engine.nvidia_mib(), -1)
            script(smi, "exec sleep 30")
            t0, real = time.monotonic(), engine._run_apart
            with patch.object(engine, "_run_apart", side_effect=lambda c, t, e=None: real(c, 0.3, e)):
                self.assertEqual(engine.nvidia_mib(), -1)               # a driver that hangs
                cfg = config.Config()
                with patch.object(engine, "engine_bin", return_value=str(binary)), patch.object(engine, "_drivers", True), \
                     patch.object(spark, "say") as say:
                    script(binary, "exec sleep 30")
                    self.assertEqual(engine.card_layers(cfg), "0")
                    self.assertEqual(engine.server_env(cfg)["VK_DRIVER_FILES"], os.devnull)
                    say.assert_called_once_with("! " + engine.NO_CARD)
            self.assertLess(time.monotonic() - t0, 10)
            with patch.object(engine, "engine_bin", return_value=str(binary)), patch.object(engine, "_drivers", True), \
                 patch.object(spark, "say"):
                script(binary, "echo '  Vulkan0: NVIDIA GeForce RTX 5060 (8151 MiB, 7800 MiB free)'")
                self.assertEqual(engine.card_layers(cfg), "auto")
                self.assertNotIn("VK_DRIVER_FILES", engine.server_env(cfg))
                self.assertEqual(engine.card_layers(cfg), "auto")       # one start was cut short
                self.assertEqual(engine.card_layers(cfg), "0")          # two never answered
                self.assertEqual(engine.card_layers(cfg), "auto")       # the one after tries the card again
                engine.card_failed()
                self.assertEqual(engine.card_layers(cfg), "0")          # it hung
                self.assertEqual(engine.card_layers(cfg), "auto")
                engine.card_answered()
                self.assertFalse(os.path.exists(engine.CARD_TRY))

    def test_card_silent_at_setup(self):
        from spark import engine, config, setup
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "SYSFS_DRM", tmp), patch.object(engine, "engine_bin", return_value=""), \
             patch.object(engine, "live_args", return_value=[]), \
             patch.object(engine, "_run_apart", return_value=(-1, "")) as ask, patch.dict(os.environ, {}, clear=True):
            dev = Path(tmp) / "card0/device"
            dev.mkdir(parents=True)

            def said(choice="auto"):
                opts = {}
                setup._count_card(config.Config(), opts)
                return [key for key, _ in setup._card_lines(opts, choice)]
            self.assertEqual(said(), [])                                # no such card: not a word
            for driver, wanted in (("nouveau", []), ("nvidia", ["card-silent"])):
                (Path(tmp) / driver).mkdir()
                (dev / "driver").symlink_to("../../" + driver)
                self.assertEqual(said(), wanted)
                self.assertEqual(said("none"), [])
                (dev / "driver").unlink()
            self.assertEqual(ask.call_count, 2)

    def test_secondary_render_node(self):
        from spark import engine, facts
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "SYSFS_DRM", tmp), patch.dict(os.environ, {}, clear=True):
            dev = Path(tmp) / "card1/device"
            (dev / "drm/renderD129").mkdir(parents=True)
            (dev / "vendor").write_text("0x8086")
            (dev / "driver").symlink_to("../xe")
            node = "/dev/dri/renderD129"
            with patch("os.path.exists", return_value=True), \
                 patch("os.access", side_effect=lambda path, mode: path != node), \
                 patch("pwd.getpwuid", return_value=SimpleNamespace(pw_name="user")), \
                 patch("grp.getgrnam", return_value=SimpleNamespace(gr_mem=["user"])), \
                 patch("shutil.which", return_value="/usr/bin/sg"):
                self.assertEqual(engine.render_wrap(["llama-server"])[:2], ["sg", "render"])
            self.assertEqual(dict(facts.facts())["RENDER_NODE"], node)

    def test_intel_server_command(self):
        from spark import engine, config, check
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "IS_MAC", False), \
             patch.object(engine, "intel_render", return_value=True), patch.object(engine, "gpu_info", return_value={}), \
             patch.object(engine, "render_wrap", side_effect=lambda a: a), patch.dict(os.environ, {}, clear=True):
            exe = Path(tmp) / "llama-server"
            exe.write_text("#!/bin/sh\n"
                           'test "$1" = --list-devices && test -z "$LLAMA_ARG_HOST" || exit 1\n'
                           "echo '  Vulkan0: Intel(R) Graphics (7900 MiB, 7130 MiB free)'\n")
            exe.chmod(0o700)
            model = Path(tmp) / "local.gguf"
            model.write_bytes(b"gguf" * 64)
            os.environ.update(SPARK_MODEL=str(model), SPARK_ENGINE_DIR=tmp, LLAMA_ARG_HOST="unused",
                              SITE_EMBER_MODEL="none", SPARK_THREADS="3", SPARK_EXTRA_ARGS="--threads-batch 2")
            cfg = config.Config()
            args = engine.server_cmd(cfg, "127.0.0.1", launch=True)
            self.assertEqual(args[args.index("-ngl") + 1], "auto")
            self.assertEqual(args[-4:], ["-t", "3", "--threads-batch", "2"])
            preset = Path(engine.ROUTER_DIR) / "presets.ini"
            self.assertIn("n-gpu-layers = auto", preset.read_text())
            exe.write_text("#!/bin/sh\necho 'Available devices: (none)'\n")
            args = engine.server_cmd(cfg, "127.0.0.1", launch=True)
            self.assertEqual(args[args.index("-ngl") + 1], "0")
            self.assertIn("n-gpu-layers = 0", preset.read_text())
            with patch.object(check, "IS_MAC", False), patch.object(check, "is_wsl", return_value=False), \
                 patch.object(engine, "live_args", return_value=args):
                ctx = SimpleNamespace(cfg=cfg)
                self.assertIn("layers off", check.row_gpu(ctx).value)
                args += ["--gpu-layers=2"]
                self.assertIn("unconfirmed", check.row_gpu(ctx).value)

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


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        HOME.cleanup()
