"""Windows Explorer launch behavior without installing software or using the network."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import venv


@unittest.skipUnless(os.name == "nt", "Windows installation")
class InstallerCmd(unittest.TestCase):
    def test_launch_with_or_without_local_venv_and_propagate_failure(self):
        name = "安装喵之一手.bat"
        source = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf8")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "喵之一手 安装（测试）"
            root.mkdir()
            (root / "install_windows.py").write_text(
                'import os, sys\nprint("setup-ok", sys.prefix != sys.base_prefix)\n'
                'sys.exit(int(os.getenv("TEST_STATUS", "0")))\n', encoding="ascii")
            env = os.environ.copy()
            # Exercise the python fallback even on systems with the py launcher.
            env["PATH"] = str(Path(sys._base_executable).parent) + ";" + os.path.join(os.environ["SystemRoot"], "System32")
            for local in (False, True):
                if local:
                    venv.EnvBuilder(with_pip=False).create(root / ".venv")
                for ending in ("\n", "\r\n"):
                    (root / name).write_text(source, encoding="utf8", newline=ending)
                    for code in (0, 1):
                        with self.subTest(local=local, ending=ending, code=code):
                            env["TEST_STATUS"] = str(code)
                            result = subprocess.run(
                                [os.environ["COMSPEC"], "/d", "/c", name], env=env, cwd=root,
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=20)
                            self.assertEqual(result.returncode, code, result)
                            self.assertIn(f"setup-ok {local}".encode(), result.stdout)
                            self.assertFalse(result.stderr, result)
