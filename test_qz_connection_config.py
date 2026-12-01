import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qz_connection_config import _config_path, load_qz_endpoint, save_qz_endpoint


class QzConnectionConfigTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("qz_connection_config.sys", SimpleNamespace(platform="win32")))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": directory}))
        self.path = Path(directory) / "TreadCraft" / "qz_connection.json"

    def test_windows_path_and_missing_localappdata(self):
        self.assertEqual(_config_path(), self.path)
        for value in (None, ""):
            with self.subTest(value=value):
                settings = {"LOCALAPPDATA": value} if value is not None else {}
                with patch.dict(os.environ, settings, clear=True):
                    with self.assertRaisesRegex(OSError, "LOCALAPPDATA is unavailable"):
                        save_qz_endpoint("ws://127.0.0.1:8765/")
                    self.assertIsNone(load_qz_endpoint())
        self.assertFalse(self.path.exists())

    def test_save_and_replace_persisted_endpoint(self):
        self.assertIsNone(load_qz_endpoint())
        save_qz_endpoint("http://192.168.1.12:41373/floating/floating.htm")
        self.assertEqual(load_qz_endpoint(), "ws://192.168.1.12:41373/")
        save_qz_endpoint("192.168.1.12:41157")
        self.assertEqual(load_qz_endpoint(), "ws://192.168.1.12:41157/")
        self.assertEqual(json.loads(self.path.read_text()), {
            "endpoint": "ws://192.168.1.12:41157/",
        })
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_corrupt_and_non_local_settings_fall_back_to_manual_entry(self):
        self.path.parent.mkdir()
        for content in ("{", "[]", '{"endpoint":123}', '{"endpoint":"ws://8.8.8.8:53/"}'):
            with self.subTest(content=content):
                self.path.write_text(content)
                self.assertIsNone(load_qz_endpoint())


class LinuxQzConnectionConfigTests(unittest.TestCase):
    endpoint = "ws://127.0.0.1:8765/"

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.home = self.directory / "home"
        self.enterContext(patch("qz_connection_config.sys", SimpleNamespace(platform="linux")))
        self.enterContext(patch("qz_connection_config.Path.home", return_value=self.home))
        environment = os.environ.copy()
        environment.pop("XDG_CONFIG_HOME", None)
        environment.update({
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "LOCALAPPDATA": str(self.directory / "windows-only"),
        })
        self.enterContext(patch.dict(os.environ, environment, clear=True))
        self.fallback = self.home / ".config" / "treadcraft" / "qz_connection.json"

    def test_absolute_xdg_config_home(self):
        path = self.directory / "xdg" / "treadcraft" / "qz_connection.json"
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.directory / "xdg")}):
            self.assertEqual(_config_path(), path)
            save_qz_endpoint(self.endpoint)
            self.assertEqual(load_qz_endpoint(), self.endpoint)
        self.assertEqual(json.loads(path.read_text()), {"endpoint": self.endpoint})
        self.assertFalse(self.fallback.exists())

    def test_missing_xdg_config_home_uses_temporary_home(self):
        self.assertNotIn("XDG_CONFIG_HOME", os.environ)
        self.assertEqual(_config_path(), self.fallback)
        save_qz_endpoint(self.endpoint)
        self.assertEqual(load_qz_endpoint(), self.endpoint)
        self.assertTrue(self.fallback.exists())
        self.assertFalse((self.directory / "windows-only").exists())

    def test_invalid_xdg_config_home_uses_fallback(self):
        for value in ("", "relative/config"):
            with self.subTest(value=value), patch.dict(os.environ, {"XDG_CONFIG_HOME": value}):
                self.assertEqual(_config_path(), self.fallback)
                save_qz_endpoint(self.endpoint)
                self.assertEqual(load_qz_endpoint(), self.endpoint)

    def test_saved_endpoint_survives_a_new_process(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.directory / "xdg")}):
            save_qz_endpoint(self.endpoint)
            result = subprocess.run(
                [sys.executable, "-c",
                 "from unittest.mock import patch\n"
                 "from qz_connection_config import load_qz_endpoint\n"
                 "with patch('qz_connection_config.sys.platform', 'linux'):\n"
                 "    print(load_qz_endpoint())\n"],
                cwd=Path(__file__).parent, env=os.environ.copy(),
                capture_output=True, text=True, check=True,
            )
        self.assertEqual(result.stdout.strip(), self.endpoint)

    def test_corrupt_and_invalid_saved_endpoint_return_none(self):
        self.fallback.parent.mkdir(parents=True)
        for content in ("{", "[]", '{"endpoint":"ws://8.8.8.8:53/"}'):
            with self.subTest(content=content):
                self.fallback.write_text(content)
                self.assertIsNone(load_qz_endpoint())

    def test_invalid_endpoint_does_not_change_existing_config(self):
        save_qz_endpoint(self.endpoint)
        original = self.fallback.read_bytes()
        with self.assertRaises(ValueError):
            save_qz_endpoint("ws://8.8.8.8:53/")
        self.assertEqual(self.fallback.read_bytes(), original)

    def test_directory_error_and_read_error(self):
        with patch("qz_connection_config.Path.mkdir", side_effect=PermissionError("read only")):
            with self.assertRaises(PermissionError):
                save_qz_endpoint(self.endpoint)
        self.assertFalse(self.fallback.exists())
        with patch("qz_connection_config.Path.read_text", side_effect=OSError("read failed")):
            self.assertIsNone(load_qz_endpoint())

    def test_replace_error_preserves_previous_config_and_removes_temporary(self):
        save_qz_endpoint(self.endpoint)
        original = self.fallback.read_bytes()
        with patch("qz_connection_config.Path.replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                save_qz_endpoint("ws://127.0.0.1:8766/")
        self.assertEqual(self.fallback.read_bytes(), original)
        self.assertEqual(list(self.fallback.parent.iterdir()), [self.fallback])

    def test_successful_replace_uses_temporary_in_destination_directory(self):
        save_qz_endpoint(self.endpoint)
        original = self.fallback.read_bytes()
        replace = Path.replace
        calls = []

        def inspect_replace(temporary, target):
            calls.append((temporary, target))
            self.assertEqual(temporary.parent, self.fallback.parent)
            self.assertTrue(temporary.exists())
            self.assertEqual(self.fallback.read_bytes(), original)
            return replace(temporary, target)

        with patch.object(Path, "replace", inspect_replace):
            save_qz_endpoint("ws://127.0.0.1:8766/")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], self.fallback)
        self.assertEqual(load_qz_endpoint(), "ws://127.0.0.1:8766/")
        self.assertEqual(list(self.fallback.parent.iterdir()), [self.fallback])
