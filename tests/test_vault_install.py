from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from script import vault_install as installer
from script.vault_install import PLUGIN, SERVICE, install


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.vault = self.base / "小说 灵感"
        self.config = self.vault / ".obsidian"
        self.target = self.config / "plugins" / PLUGIN
        self.config.mkdir(parents=True)
        self.source = self.base / "build"
        self.source.mkdir()
        self.enabled = self.config / "community-plugins.json"
        self.settings = self.target / "data.json"
        self.release(self.source)

    def release(self, directory: Path, version: str = "1.1.0") -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "manifest.json").write_text(
            json.dumps({"id": PLUGIN, "version": version}), encoding="utf-8"
        )
        (directory / "main.js").write_text(version, encoding="utf-8")
        (directory / "styles.css").write_text("body {}", encoding="utf-8")

    def put_enabled(self, value) -> None:
        self.enabled.write_text(json.dumps(value), encoding="utf-8-sig")

    def test_absent_list_makes_real_utf8_array_and_default_settings(self):
        result = install(self.vault, self.source)
        self.assertEqual(result["version"], "1.1.0")
        self.assertEqual(json.loads(self.enabled.read_text(encoding="utf-8")), [PLUGIN])
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), {"serverUrl": SERVICE})
        self.assertTrue((self.target / "main.js").exists())

    def test_repair_old_5_1_nested_wrappers_without_losing_plugins(self):
        for sample, expected in (
            ([], [PLUGIN]), (PLUGIN, [PLUGIN]),
            (["other"], ["other", PLUGIN]),
            ([{"value": [], "Count": 0}, PLUGIN], [PLUGIN]),
            ([{"value": ["a", "b"], "Count": 2}, PLUGIN], ["a", "b", PLUGIN]),
            ([["a", ["b"]], PLUGIN, PLUGIN], ["a", "b", PLUGIN]),
        ):
            with self.subTest(sample=sample):
                self.put_enabled(sample)
                install(self.vault, self.source)
                self.assertEqual(json.loads(self.enabled.read_text(encoding="utf-8")), expected)

    def test_bom_repair_keeps_custom_url_folder_and_queue(self):
        self.release(self.target, "1.0.3")
        value = {"serverUrl": "http://localhost:5050", "noteFolder": "灵感", "inbox": [{"thought": "文本"}]}
        self.settings.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8-sig")
        previous = self.settings.read_bytes()
        plan = install(self.vault, self.source, backup_root=self.base / "backups")
        self.assertTrue(plan["customService"])
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), value)
        self.assertEqual((Path(plan["backup"]) / "plugins" / PLUGIN / "data.json").read_bytes(), previous)

    def test_running_twice_changes_nothing(self):
        install(self.vault, self.source)
        before = self.enabled.stat().st_mtime_ns
        result = install(self.vault, self.source)
        self.assertEqual(result["changed"], [])
        self.assertEqual(self.enabled.stat().st_mtime_ns, before)

    def test_marketplace_install_is_enough_without_local_build(self):
        self.release(self.target)
        plan = install(self.vault, self.base / "missing")
        self.assertNotIn("main.js", plan["changed"])
        self.assertEqual(plan["version"], "1.1.0")

    def test_never_downgrades_newer_installed_build(self):
        self.release(self.target, "1.10.0")
        plan = install(self.vault, self.source)
        self.assertEqual(plan["version"], "1.10.0")
        self.assertEqual((self.target / "main.js").read_text(), "1.10.0")

    def test_unknown_json_is_not_treated_as_an_empty_list(self):
        self.put_enabled({"whatever": "calendar"})
        old = self.enabled.read_bytes()
        with self.assertRaises(ValueError):
            install(self.vault, self.source)
        self.assertEqual(old, self.enabled.read_bytes())
        self.assertFalse(self.target.exists())

    def test_bad_settings_stop_before_any_upgrade(self):
        self.release(self.target, "1.0.3")
        self.settings.write_bytes(b'{"broken":')
        with self.assertRaises(ValueError):
            install(self.vault, self.source)
        self.assertEqual((self.target / "main.js").read_text(), "1.0.3")
        self.assertFalse(self.enabled.exists())

    def test_rollback_after_partial_copy(self):
        self.release(self.target, "1.0.3")
        self.put_enabled(["calendar"])
        old = installer._replace

        def fail(path, data):
            if path == self.settings:
                raise OSError("disk full")
            old(path, data)

        with patch.object(installer, "_replace", side_effect=fail), self.assertRaises(OSError):
            install(self.vault, self.source)
        self.assertEqual((self.target / "main.js").read_text(), "1.0.3")
        self.assertIn("1.0.3", (self.target / "manifest.json").read_text())
        self.assertFalse(self.settings.exists())
        self.assertEqual(json.loads(self.enabled.read_text(encoding="utf-8-sig")), ["calendar"])

    def test_concurrent_edit_is_not_overwritten(self):
        self.put_enabled(["calendar"])
        old = installer._replace

        def simultaneous(path, data):
            old(path, data)
            if path == self.settings:
                self.put_enabled(["calendar", "new-plugin"])

        with patch.object(installer, "_replace", side_effect=simultaneous), self.assertRaises(ValueError):
            install(self.vault, self.source)
        self.assertEqual(json.loads(self.enabled.read_text(encoding="utf-8-sig")), ["calendar", "new-plugin"])
        self.assertFalse(self.settings.exists())

    def test_missing_vault_or_wrong_plugin_id(self):
        with self.assertRaises(ValueError):
            install(self.base / "missing", self.source)
        (self.source / "manifest.json").write_text('{"id":"other","version":"1.1.0"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            install(self.vault, self.source)
        self.assertFalse(self.target.exists())
