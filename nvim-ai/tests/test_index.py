"""Run with python3 -B -m unittest discover -s nvim-ai/tests."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


CONFIG = Path(__file__).resolve().parents[1]
SCRIPT = CONFIG / "tools" / "aicx.py"


class IndexTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "project with spaces"
        (self.root / ".git").mkdir(parents=True)
        self.env = dict(os.environ, AIVIM_CACHE=str(self.tmp / "cache"))
        self.env.pop("ARCH", None)

    def source(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def run_cli(self, *args, check=True):
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args], cwd=self.root,
                                env=self.env, text=True, capture_output=True, check=check)
        return result.stdout

    def test_module_discovery_and_config(self):
        self.source("kernel_platform/common/arch/arm64/init.c")
        self.source("kernel_platform/common/arch/x86/init.c")
        a = self.source("vendor/one/soc/board/kernel_modules/mm/budget.c")
        b = self.source("vendor/two/extra/sound/device.c")
        self.source("vendor/two/extra/sound/Kbuild")
        self.source("vendor/two/extra/sound/omit/deeper/skip.c")
        self.source("vendor/two/extra/sound/ignore.c")
        platform = self.source("vendor/one/apps/normal.c")
        self.source(".aivim-index.json", json.dumps({"skip_dirs": ["omit"], "exclude": ["*/ignore.c"]}))
        for path in (a, b):
            info = json.loads(self.run_cli("workspace", "detect", path, "--json"))
            self.assertEqual((info["profile"], info["arch"]), ("platform-kernel", "arm64"))
        self.assertEqual(json.loads(self.run_cli("workspace", "detect", platform, "--json"))["profile"],
                         "android-platform")
        self.assertEqual(self.run_cli("index", "files", a).splitlines(), [
            "kernel_platform/common/arch/arm64/init.c",
            "vendor/one/soc/board/kernel_modules/mm/budget.c",
            "vendor/two/extra/sound/device.c",
        ])
        self.source(".aivim-index.json", json.dumps({
            "profile": "generic-c", "include": ["vendor/one/apps"], "extensions": [".c"]
        }))
        self.assertEqual(self.run_cli("index", "files", a).splitlines(), ["vendor/one/apps/normal.c"])

    def test_unknown_profile_cannot_create_an_index(self):
        self.source("src/main.c", "int main(void) { return 0; }\n")
        for args in (("--profile", "retired"), ()):
            if not args:
                self.source(".aivim-index.json", json.dumps({"profile": "retired"}))
            with self.assertRaises(subprocess.CalledProcessError) as error:
                self.run_cli("index", "update", *args)
            self.assertIn("unknown profile", error.exception.stderr)
            self.assertFalse((self.tmp / "cache" / "index").exists())

    def test_incremental_same_second_and_old_cache(self):
        src = self.source("src/file.c", "int old_name(void) { return 1; }\n")
        cache = Path(json.loads(self.run_cli("index", "build", "--json"))["cache"])
        listing = cache / "files.list"
        self.assertEqual(listing.read_text(), "src/file.c\n")
        listing.unlink()
        self.assertEqual(self.run_cli("index", "files"), "src/file.c\n")
        new = self.source("src/new file.c", "int added(void) { return 3; }\n")
        self.assertIn("src/new file.c", self.run_cli("index", "files", "--current", new))
        # Force a rewrite in GTAGS' own second, irrespective of test runner speed.
        stamp = int((cache / "GTAGS").stat().st_mtime) + 0.999
        src.write_text("int replacement(void) { return 2; }\n")
        os.utime(src, (stamp, stamp))
        self.run_cli("index", "update")
        self.assertEqual(listing.read_text(), "src/file.c\nsrc/new file.c\n")
        self.assertIn("file.c:1:", self.run_cli("query", "def", "replacement"))
        self.assertIn("new file.c:1:", self.run_cli("query", "def", "added"))
        self.assertEqual(self.run_cli("query", "def", "old_name"), "")
        meta = cache / "meta.json"
        data = json.loads(meta.read_text())
        data["built_at"] = time.time() - 9 * 86400
        meta.write_text(json.dumps(data))
        self.assertFalse(json.loads(self.run_cli("index", "status", "--json"))["stale"])
        data["updated_at"] = data["built_at"]
        meta.write_text(json.dumps(data))
        self.assertTrue(json.loads(self.run_cli("index", "status", "--json"))["stale"])

    def test_busy_and_failed_build_preserve_list(self):
        self.source("original.c", "int original(void) { return 1; }\n")
        cache = Path(json.loads(self.run_cli("index", "build"))["cache"])
        self.source("later.c")
        with cache.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for args in (("build", "--force"), ("update",)):
                self.assertTrue(json.loads(self.run_cli("index", *args))["busy"])
        fake = self.tmp / "gtags"
        fake.write_text("#!/bin/sh\nexit 1\n")
        fake.chmod(0o755)
        self.env["PATH"] = str(self.tmp) + os.pathsep + self.env["PATH"]
        for args in (("build", "--force"), ("update",)):
            self.assertFalse(json.loads(self.run_cli("index", *args, check=False))["ok"])
            self.assertEqual((cache / "files.list").read_text(), "original.c\n")
            self.assertIn("original.c:1:", self.run_cli("query", "def", "original"))

    def test_nvim(self):
        (self.tmp / "nvim-ai").symlink_to(CONFIG)
        self.env.update(AIVIM_TEST_ROOT=str(self.root), XDG_CONFIG_HOME=str(self.tmp), NVIM_APPNAME="nvim-ai",
                        NVIM_LOG_FILE=str(self.tmp / "nvim.log"))
        self.source(".aivim-index.json", json.dumps({"skip_dirs": ["ignored"]}))
        self.source("ignored/duplicate.c", "int jump_here(void) { return 0; }\n")
        self.source("driver code.c", "int before(void) { return 1; }\n")
        self.run_cli("index", "build")
        subprocess.run(["nvim", "--headless", "-u", "NONE", "-n", "-i", "NONE", "-l",
                        str(CONFIG / "tests" / "index.lua")], cwd=self.root,
                       env=self.env, check=True, timeout=40)
