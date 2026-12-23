"""Install the three release assets and repair only Yue's Obsidian configuration.

PowerShell 5.1 flattens or wraps arrays on the pipeline and emits a UTF-8 BOM.
Keep the reader and the atomic UTF-8 writer here so the result is identical
for Windows PowerShell, PowerShell Core and command-line users.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

PLUGIN = "yue-douyin-knowledge"
SERVICE = "http://127.0.0.1:5051"
ASSETS = ("main.js", "styles.css", "manifest.json")
ROOT = Path(__file__).resolve().parents[1]


def _decode(raw: bytes, label: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"{label} 不是可读的 JSON，已保留原文件。请先检查该文件。") from exc


def _encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _plugins(value: Any) -> list[str]:
    """Recognise old PowerShell output, never silently discard another plugin."""
    if isinstance(value, str) and value.strip():
        return [value]
    if isinstance(value, list):
        return [plugin for item in value for plugin in _plugins(item)]
    if (isinstance(value, dict) and set(value) == {"value", "Count"}
            and isinstance(value["value"], list) and value["Count"] == len(value["value"])):
        return _plugins(value["value"])
    raise ValueError("无法识别 community-plugins.json 的格式，已保留原插件列表。")


def _version(raw: bytes) -> tuple[int, int, int]:
    manifest = _decode(raw, "manifest.json")
    if not isinstance(manifest, dict) or manifest.get("id") != PLUGIN:
        raise ValueError("插件标识不匹配，已停止安装。")
    version = manifest.get("version", "")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("无法确认插件版本，已保留原文件。")
    a, b, c = version.split(".")
    return int(a), int(b), int(c)


def _replace(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".yue-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def install(vault: Path, source: Path, *, backup_root: Path | None = None) -> dict[str, Any]:
    config = vault.resolve() / ".obsidian"
    if not config.is_dir():
        raise ValueError(f"不是 Obsidian 知识库：{vault}")
    target = config / "plugins" / PLUGIN
    enabled_file = config / "community-plugins.json"
    data_file = target / "data.json"
    manifest = target / "manifest.json"
    originals: dict[Path, bytes | None] = {}
    changed: dict[Path, bytes] = {}

    def before(path: Path) -> bytes | None:
        if path not in originals:
            if not path.resolve().is_relative_to(config.resolve()):
                raise ValueError(f"插件目标不在此库的配置目录内：{path.name}")
            originals[path] = path.read_bytes() if path.exists() else None
        return originals[path]

    def plan(path: Path, content: bytes) -> None:
        if before(path) != content:
            changed[path] = content

    # Validate all inputs before writing anything. If the marketplace installed
    # an equal or newer version, preserve it (including its build markers).
    installed_raw = before(manifest)
    installed = _version(installed_raw) if installed_raw is not None else None
    available = all((source / name).is_file() for name in ASSETS)
    offered = _version((source / "manifest.json").read_bytes()) if available else None
    complete = installed and all(before(target / name) for name in ASSETS)
    if not complete or (offered and installed and offered > installed):
        if not offered or (installed and offered < installed):
            raise ValueError("缺少可用的插件文件。请在社区插件市场安装 Source Scout（原 Yue Douyin Knowledge） 或先构建插件。")
        for name in ASSETS:
            data = (source / name).read_bytes()
            if not data:
                raise ValueError(f"插件文件为空：{name}")
            plan(target / name, data)
        installed = offered

    raw = before(data_file)
    settings = _decode(raw, "data.json") if raw is not None else {}
    if not isinstance(settings, dict):
        raise ValueError("data.json 不是设置对象，已保留原文件。")
    if not settings.get("serverUrl"):
        settings["serverUrl"] = SERVICE
        plan(data_file, _encode(settings))
    elif raw and raw.startswith(b"\xef\xbb\xbf"):
        plan(data_file, raw[3:])

    raw = before(enabled_file)
    obj = _decode(raw, "community-plugins.json") if raw is not None else []
    enabled = list(dict.fromkeys([*_plugins(obj), PLUGIN]))
    if enabled != obj or (raw and raw.startswith(b"\xef\xbb\xbf")):
        plan(enabled_file, _encode(enabled))

    backup = None
    if changed and backup_root:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        backup = backup_root / (timestamp + "-" + vault.name)
        backup.mkdir(parents=True, exist_ok=False)
        for path in changed:
            old = originals[path]
            if old is not None:
                dest = backup / path.relative_to(config)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(old)
        (backup / "files.json").write_bytes(_encode({
            str(path.relative_to(config)): originals[path] is not None for path in changed
        }))

    applied = []
    try:
        for path, content in changed.items():
            current = path.read_bytes() if path.exists() else None
            if current != originals[path]:
                raise ValueError(f"Obsidian 刚刚更新了 {path.name}，请关闭该库后重试。")
            _replace(path, content)
            applied.append(path)
    except BaseException:
        for path in reversed(applied):
            if path.is_file() and path.read_bytes() == changed[path]:
                previous = originals[path]
                if previous is None:
                    path.unlink()
                else:
                    _replace(path, previous)
        raise
    return {
        "version": ".".join(map(str, installed or ())),
        "changed": [path.name for path in changed],
        "backup": str(backup) if backup else None,
        "customService": settings.get("serverUrl") != SERVICE,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("vault", type=Path)
    parser.add_argument("--source", type=Path, default=ROOT.parent / PLUGIN)
    args = parser.parse_args()
    try:
        result = install(args.vault, args.source, backup_root=ROOT / "logs" / "vault-backups")
    except (OSError, ValueError) as exc:
        print(str(exc))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
