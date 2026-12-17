"""OS ごとの違い（compat.py）が、Ubuntu でも Windows でも同じ結果になるか。"""
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from overleaf_compiler import comments, compat  # noqa: E402


class CompatTests(unittest.TestCase):
    def test_pid_alive_does_not_kill(self):
        # Windows の os.kill(pid, 0) はプロセスを終わらせてしまう。pid_alive は調べるだけで、止めない
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **compat.group())
        try:
            self.assertTrue(compat.pid_alive(p.pid))
            self.assertTrue(compat.pid_alive(p.pid))
            self.assertIsNone(p.poll())
        finally:
            compat.kill_tree(p.pid)
            p.wait(10)
        self.assertFalse(compat.pid_alive(p.pid))

    def test_kill_tree_stops_grandchildren(self):
        # latexmk → platex のように、孫まで止まること
        code = ("import subprocess, sys, time; "
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                "print(c.pid, flush=True); time.sleep(30)")
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, **compat.group())
        child = int(p.stdout.readline())
        self.assertTrue(compat.pid_alive(child))
        compat.kill_tree(p.pid)
        p.wait(10)
        p.stdout.close()
        self.assertTrue(compat.wait_gone(child, 5))

    def test_dir_lock_is_exclusive(self):
        with tempfile.TemporaryDirectory() as d:
            order = []

            def other():
                with compat.dir_lock(Path(d)):
                    order.append("other")

            with compat.dir_lock(Path(d)):
                t = threading.Thread(target=other)
                t.start()
                time.sleep(0.3)
                order.append("first")
            t.join(5)
            self.assertEqual(order, ["first", "other"])
            self.assertEqual(list(Path(d).iterdir()), [])   # 原稿のフォルダに余計なファイルを作らない

    def test_comment_paths_use_slashes(self):
        with tempfile.TemporaryDirectory() as d:
            tex = Path(d) / "main.tex"
            (Path(d) / "chapter").mkdir()
            self.assertEqual(comments._rel(tex, Path(d) / "chapter" / "01.tex"), "chapter/01.tex")

    def test_tool_in_finds_windows_names(self):
        with tempfile.TemporaryDirectory() as d:
            name = "latexmk.exe" if compat.WINDOWS else "latexmk"
            (Path(d) / name).write_text("")
            self.assertEqual(compat.tool_in(Path(d), "latexmk"), Path(d) / name)
            self.assertIsNone(compat.tool_in(Path(d), "tlmgr"))

    def test_app_command_runs(self):
        r = subprocess.run([*compat.app_command("--help")], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("overleaf-compiler", r.stdout)


if __name__ == "__main__":
    unittest.main()
