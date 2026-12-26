"""Smoke-test the launcher with Windows PowerShell 5.1, without opening a vault."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "launch-yue-douyin-knowledge.ps1"


class WindowsLauncherTests(unittest.TestCase):
    def test_launcher_discovers_only_registered_vaults(self):
        original = LAUNCHER.read_text(encoding="utf-8-sig")
        discovery = original[original.index("function Get-ObsidianVaults"):original.index("function Select-ObsidianVault")]
        self.assertIn("$config.vaults", discovery)
        self.assertNotIn("Get-ChildItem", discovery)
        self.assertNotRegex(discovery, r"[A-Za-z]:\\")
        self.assertIn("Get-Item -LiteralPath $VaultPath", original)

    def test_launcher_has_5_1_compatible_encoding(self):
        raw = LAUNCHER.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn("回看笔记", raw.decode("utf-8-sig"))

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell only")
    def test_route_to_vault_by_id_and_keep_old_versions_working(self):
        original = LAUNCHER.read_text(encoding="utf-8-sig")
        function = original[original.index("function Get-YueOpenUri"):original.index("function Install-YuePlugin")]
        script = function + r"""
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$test = @([pscustomobject]@{Path="C:\A\书";VaultId="aa11"},[pscustomobject]@{Path="C:\B\书";VaultId="bb22"})
@(
    Get-YueOpenUri $test "C:\B\书" "1.1.0" "capture"
    Get-YueOpenUri $test "C:\A\书" "1.2.1" "library"
    Get-YueOpenUri $test "C:\A\书" "1.0.3" "capture"
    Get-YueOpenUri $test "C:\空 格" "1.1.0" "library"
) | ConvertTo-Json -Compress
"""
        # Only execute the extracted, pure URI builder. No .ps1 is installed,
        # and no machine or user execution policy is changed by the test.
        output = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=15
        )
        self.assertEqual(json.loads(output.decode("utf-8")), [
            "obsidian://yue-douyin-knowledge?vault=bb22&view=capture",
            "obsidian://yue-douyin-knowledge?vault=aa11&view=library",
            "obsidian://open?vault=aa11",
            "obsidian://open?path=C%3A%5C%E7%A9%BA%20%E6%A0%BC",
        ])
