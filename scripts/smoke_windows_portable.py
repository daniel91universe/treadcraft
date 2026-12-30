"""Launch the extracted Windows portable and verify its Tk window and shutdown."""

import argparse
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile, ZipFile


WM_CLOSE = 0x0010
WM_GETTEXT = 0x000D
SMTO_BLOCK = 0x0001
SMTO_ABORTIFHUNG = 0x0002
SMTO_ERRORONEXIT = 0x0020


class SmokeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    class_name: str
    visible: bool
    width: int
    height: int

    def is_main_window(self):
        return (
            self.title == "TreadCraft" and self.class_name == "TkTopLevel"
            and self.visible and self.width > 0 and self.height > 0
        )


class Desktop:
    def __init__(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = wintypes.HWND
        dword = wintypes.DWORD
        boolean = wintypes.BOOL
        self.callback_type = ctypes.WINFUNCTYPE(boolean, hwnd, wintypes.LPARAM)

        self.enum_windows = user32.EnumWindows
        self.enum_windows.argtypes = (self.callback_type, wintypes.LPARAM)
        self.enum_windows.restype = boolean
        self.get_pid = user32.GetWindowThreadProcessId
        self.get_pid.argtypes = (hwnd, ctypes.POINTER(dword))
        self.get_pid.restype = dword
        self.get_title = user32.GetWindowTextW
        self.get_title.argtypes = (hwnd, wintypes.LPWSTR, ctypes.c_int)
        self.get_class = user32.GetClassNameW
        self.get_class.argtypes = self.get_title.argtypes
        self.is_visible = user32.IsWindowVisible
        self.is_visible.argtypes = (hwnd,)
        self.is_visible.restype = boolean
        self.get_rect = user32.GetClientRect
        self.get_rect.argtypes = (hwnd, ctypes.POINTER(wintypes.RECT))
        self.get_rect.restype = boolean
        self.send_timeout = user32.SendMessageTimeoutW
        self.send_timeout.argtypes = (
            hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
        )
        self.send_timeout.restype = wintypes.LPARAM
        self.post_message = user32.PostMessageW
        self.post_message.argtypes = (hwnd, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.post_message.restype = boolean

    def belongs_to(self, handle, pid):
        owner = wintypes.DWORD()
        return bool(self.get_pid(handle, ctypes.byref(owner))) and owner.value == pid

    def windows_for(self, pid):
        windows = []

        @self.callback_type
        def visit(handle, _):
            if self.belongs_to(handle, pid):
                title = ctypes.create_unicode_buffer(256)
                class_name = ctypes.create_unicode_buffer(256)
                rect = wintypes.RECT()
                self.get_title(handle, title, len(title))
                self.get_class(handle, class_name, len(class_name))
                self.get_rect(handle, ctypes.byref(rect))
                windows.append(Window(
                    handle, title.value, class_name.value, bool(self.is_visible(handle)),
                    rect.right - rect.left, rect.bottom - rect.top,
                ))
            return True

        if not self.enum_windows(visit, 0):
            raise SmokeError(f"EnumWindows failed with Win32 error {ctypes.get_last_error()}")
        return windows

    def responds(self, window, pid, timeout_ms):
        if not self.belongs_to(window.handle, pid):
            return False
        title = ctypes.create_unicode_buffer(256)
        count = ctypes.c_size_t()
        delivered = self.send_timeout(
            window.handle, WM_GETTEXT, len(title), ctypes.addressof(title),
            SMTO_BLOCK | SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT, timeout_ms, ctypes.byref(count),
        )
        return bool(delivered) and count.value == len(window.title) and title.value == window.title

    def request_close(self, window, pid):
        if not self.belongs_to(window.handle, pid):
            raise SmokeError(f"Window {window.handle:#x} no longer belongs to PID {pid}")
        if not self.post_message(window.handle, WM_CLOSE, 0, 0):
            raise SmokeError(f"WM_CLOSE failed for PID {pid}: Win32 error {ctypes.get_last_error()}")
        print(f"WM_CLOSE posted to PID {pid}, HWND {window.handle:#x}")


def check_process(process, startup_timeout=30, close_timeout=8):
    """Verify GUI readiness and reap the exact child held by this Popen object."""
    deadline = time.monotonic() + startup_timeout
    window = None
    close_requested = False
    try:
        print(f"Checking launched PID {process.pid}")
        desktop = Desktop()
        observed = []
        while (remaining := deadline - time.monotonic()) > 0:
            exit_code = process.poll()
            if exit_code is not None:
                raise SmokeError(f"PID {process.pid} exited before GUI readiness with code {exit_code}")
            observed = desktop.windows_for(process.pid)
            window = next((entry for entry in observed if entry.is_main_window()), None)
            if window and desktop.responds(window, process.pid, min(250, max(1, int(remaining * 1000)))):
                break
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))
        else:
            raise SmokeError(
                f"Startup timeout after {startup_timeout}s for PID {process.pid}. "
                f"Last windows owned by the process: {observed!r}"
            )

        if (exit_code := process.poll()) is not None:
            raise SmokeError(f"PID {process.pid} exited before WM_CLOSE with code {exit_code}")
        print(
            f"GUI ready: PID {process.pid}, HWND {window.handle:#x}, title {window.title!r}, "
            f"class {window.class_name}, visible client {window.width}x{window.height}, "
            "WM_GETTEXT answered by the window"
        )
        desktop.request_close(window, process.pid)
        close_requested = True
        try:
            exit_code = process.wait(timeout=close_timeout)
        except subprocess.TimeoutExpired as error:
            raise SmokeError(
                f"Close timeout after {close_timeout}s for PID {process.pid}. "
                f"Last windows owned by the process: {desktop.windows_for(process.pid)!r}"
            ) from error
        if exit_code != 0:
            raise SmokeError(f"PID {process.pid} exited after WM_CLOSE with code {exit_code}")
        print(f"PASS: PID {process.pid} exited with code 0 after WM_CLOSE; child reaped")
    finally:
        if process.poll() is None:
            try:
                if window is not None and not close_requested:
                    desktop.request_close(window, process.pid)
                    process.wait(timeout=2)
                    print(f"Child reaped during graceful cleanup: PID {process.pid}")
            except (SmokeError, subprocess.TimeoutExpired) as error:
                print(f"Graceful cleanup did not complete: {error}", file=sys.stderr)
            finally:
                if process.poll() is None:
                    print(f"Forcing cleanup of launched PID {process.pid}", file=sys.stderr)
                    process.kill()
                    process.wait(timeout=5)
                    print(f"Child reaped after forced cleanup: PID {process.pid}")


def smoke_archive(archive_path):
    with tempfile.TemporaryDirectory(prefix="treadcraft-smoke-") as temp_dir:
        temp = Path(temp_dir)
        extracted = temp / "extracted"
        archive_path = Path(archive_path).resolve(strict=True)
        with archive_path.open("rb") as archive_file:
            digest = hashlib.file_digest(archive_file, "sha256").hexdigest()
            archive_file.seek(0)
            with ZipFile(archive_file) as archive:
                archive.extractall(extracted)

        exe = extracted / "TreadCraft" / "TreadCraft.exe"
        if not exe.is_file():
            raise SmokeError(f"Missing executable in extracted ZIP: {exe}")

        profile = temp / "local-app-data"
        profile.mkdir()
        print(f"Launching extracted executable: {exe} (ZIP {archive_path.name}, SHA-256 {digest})")
        try:
            process = subprocess.Popen(
                [str(exe)], cwd=exe.parent, env={**os.environ, "LOCALAPPDATA": str(profile)},
            )
        except OSError as error:
            raise SmokeError(f"Could not launch {exe}: {error}") from error
        check_process(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        smoke_archive(args.archive)
    except (SmokeError, OSError, BadZipFile, subprocess.TimeoutExpired) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
