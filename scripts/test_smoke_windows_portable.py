"""Controlled checks of the portable smoke test, including real Windows processes."""

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile

from smoke_windows_portable import SmokeError, check_process, smoke_archive


class ArchiveStartupTests(unittest.TestCase):
    def test_missing_executable(self):
        with tempfile.TemporaryDirectory() as folder:
            archive_path = Path(folder) / "missing.zip"
            with ZipFile(archive_path, "w") as archive:
                archive.writestr("TreadCraft/README.md", "No executable in this ZIP.")
            with self.assertRaisesRegex(SmokeError, "Missing executable"):
                smoke_archive(archive_path)

    def test_invalid_executable(self):
        with tempfile.TemporaryDirectory() as folder:
            archive_path = Path(folder) / "invalid.zip"
            with ZipFile(archive_path, "w") as archive:
                archive.writestr("TreadCraft/TreadCraft.exe", "This is not a PE image.")
            with self.assertRaisesRegex(SmokeError, "Could not launch"):
                smoke_archive(archive_path)


@unittest.skipUnless(sys.platform == "win32", "requires the Windows desktop APIs")
class ProcessTests(unittest.TestCase):
    def start_fixture(self, script):
        # A Windows venv's python.exe redirects to a child interpreter. Launch
        # the base interpreter directly so Popen tracks the actual GUI owner.
        interpreter = Path(sys.base_prefix) / "python.exe"
        process = subprocess.Popen([str(interpreter), "-B", "-c", script])

        def cleanup():
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)

        self.addCleanup(cleanup)
        return process

    def test_zero_exit_before_window_is_failure(self):
        process = self.start_fixture("raise SystemExit(0)")
        with self.assertRaisesRegex(SmokeError, "exited before.*code 0"):
            check_process(process, startup_timeout=5)
        self.assertEqual(process.poll(), 0)

    def test_startup_timeout_reaps_process_without_window(self):
        process = self.start_fixture("import time; time.sleep(60)")
        with self.assertRaisesRegex(SmokeError, "Startup timeout"):
            check_process(process, startup_timeout=2)
        self.assertIsNotNone(process.poll(), "timed-out process is still running")

    def test_visible_window_without_message_pump_is_reaped(self):
        with tempfile.TemporaryDirectory() as folder:
            ready = Path(folder) / "window-created"
            process = self.start_fixture(
                "from pathlib import Path; import time, tkinter as tk; "
                "root = tk.Tk(); root.title('TreadCraft'); root.update(); "
                f"Path({str(ready)!r}).touch(); time.sleep(60)"
            )
            deadline = time.monotonic() + 8
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(ready.is_file(), "fixture never created its window")
            with self.assertRaisesRegex(SmokeError, "Startup timeout.*TkTopLevel"):
                check_process(process, startup_timeout=4)
            self.assertIsNotNone(process.poll(), "unresponsive window process is still running")

    def test_visible_tk_window_closes_on_request(self):
        process = self.start_fixture(
            "import tkinter as tk; root = tk.Tk(); root.title('TreadCraft'); root.mainloop()"
        )
        check_process(process, startup_timeout=10)
        self.assertEqual(process.poll(), 0)

    def test_visible_window_that_ignores_close_is_reaped(self):
        process = self.start_fixture(
            "import tkinter as tk; root = tk.Tk(); root.title('TreadCraft'); "
            "root.protocol('WM_DELETE_WINDOW', lambda: None); root.mainloop()"
        )
        with self.assertRaisesRegex(SmokeError, "Close timeout"):
            check_process(process, startup_timeout=10, close_timeout=2)
        self.assertIsNotNone(process.poll(), "process that ignored WM_CLOSE is still running")
