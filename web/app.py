#!/usr/bin/env python3
"""Web 入口：浏览器内输入抖音链接并提取文案。"""

from __future__ import annotations

import hashlib
import json
import importlib.util
import logging
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

_ROOT = Path(__file__).resolve().parent.parent


def _reexec_with_venv_if_needed() -> None:
    try:
        import flask  # noqa: F401
    except ImportError:
        candidates = (
            _ROOT / ".venv" / "Scripts" / "python.exe",
            _ROOT / ".venv" / "bin" / "python",
        )
        for venv_python in candidates:
            if venv_python.is_file():
                os.execv(
                    str(venv_python),
                    [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]],
                )
        print(
            "缺少依赖。请先激活项目 .venv 并执行 pip install -r requirements.txt。",
            file=sys.stderr,
        )
        raise SystemExit(1)


_reexec_with_venv_if_needed()

if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import requests
from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    make_response,
    render_template,
    request,
    send_from_directory,
)

from script.config import Settings
from script.audio_extractor import FFmpegNotFoundError, ensure_ffmpeg
from script.douyin_resolver import DouyinResolveError, expand_share_url, resolve_douyin_share
from script.errors import PipelineStageError
from script.extraction_jobs import ExtractionJobs
from script.extractors.browser import PersistentBrowserExtractor
from script.observability import configure_logging, reset_request_id, set_request_id
from script.paths import OUTPUT_DIR
from script.pipeline import process_douyin_share

LOG_PATH = configure_logging(_ROOT / "logs")
LOGGER = logging.getLogger(__name__)
app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v2", "large-v3"]
TRANSCRIPTION_MODES = {"auto", "ocr", "asr", "compare"}
EXTRACTION_LOCK = threading.Lock()
JOBS = ExtractionJobs(OUTPUT_DIR / ".jobs", EXTRACTION_LOCK)


def _json_fields() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _share_link(data: dict) -> str:
    value = data.get("url")
    if not isinstance(value, str):
        return ""
    try:
        return expand_share_url(value)
    except DouyinResolveError:
        return ""


@app.before_request
def _request_started() -> None:
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    g.request_id = request_id
    g.request_started_at = time.perf_counter()
    g.request_id_token = set_request_id(request_id)
    LOGGER.info(
        "http.request.started",
        extra={
            "event": "request.started",
            "method": request.method,
            "path": request.path,
        },
    )


@app.after_request
def _request_finished(response: Response) -> Response:
    response.headers["X-Request-ID"] = getattr(g, "request_id", "-")
    started = getattr(g, "request_started_at", time.perf_counter())
    LOGGER.info(
        "http.request.completed",
        extra={
            "event": "request.completed",
            "method": request.method,
            "path": request.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )
    token = getattr(g, "request_id_token", None)
    if token is not None:
        reset_request_id(token)
    return response


def _api_error(exc: Exception, *, status: int, default_stage: str):
    request_id = getattr(g, "request_id", uuid.uuid4().hex[:12])
    if isinstance(exc, PipelineStageError):
        pipeline_error = exc
    else:
        pipeline_error = PipelineStageError(
            stage=default_stage,
            code="INTERNAL_ERROR",
            message=str(exc) or "后端处理失败",
            details={"exception_type": type(exc).__name__},
        )
    LOGGER.exception(
        "http.request.failed",
        extra={
            "event": "request.failed",
            "stage": pipeline_error.stage,
            "error_code": pipeline_error.code,
            "status": status,
            "retryable": pipeline_error.retryable,
        },
    )
    return jsonify(pipeline_error.to_payload(request_id)), status


def _validation_error(message: str):
    error = PipelineStageError(
        stage="request",
        code="INVALID_INPUT",
        message=message,
    )
    LOGGER.warning(
        "http.request.rejected",
        extra={
            "event": "request.rejected",
            "stage": error.stage,
            "error_code": error.code,
            "status": 400,
        },
    )
    return jsonify(error.to_payload(getattr(g, "request_id", "-"))), 400


def _read_transcript(out_dir: Path) -> str:
    path = out_dir / "transcript.txt"
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    marker = "--- 文案 ---"
    if marker in text:
        return text.split(marker, 1)[1].strip()
    return text.strip()


def _read_segments(out_dir: Path) -> list[dict]:
    """Only return display data. Never include the resolver's raw metadata."""
    path = out_dir / "transcript_segments.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        LOGGER.warning("Could not read optional timestamp data")
        return []
    rows = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        {key: row[key] for key in ("text", "start", "end", "image_index", "score") if key in row}
        for row in rows if isinstance(row, dict) and isinstance(row.get("text"), str)
    ]


def _list_images(out_dir: Path, meta: dict | None = None) -> list[str]:
    images_dir = out_dir / "images"
    if not images_dir.is_dir():
        return []
    rel = out_dir.relative_to(OUTPUT_DIR)
    details = (meta or {}).get("source_details") or {}
    names = details.get("image_files") if isinstance(details, dict) else None
    if isinstance(names, list):
        files = [images_dir / f for f in names if isinstance(f, str) and re.fullmatch(r"\d+\.(?:jpe?g|png|webp|gif)", f)]
    else:
        files = sorted(images_dir.glob("*"))
    return [
        "/files/" + quote(f"{rel.as_posix()}/images/{f.name}")
        for f in files
        if f.is_file() and f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    ]


def _meta_payload(meta) -> dict:
    return {
        "success": True,
        "video_id": meta.aweme_id,
        "aweme_id": meta.aweme_id,
        "title": meta.title,
        "author": meta.author,
        "content_type": meta.content_type,
        "aweme_type": meta.aweme_type,
        "download_url": meta.download_url,
        "cover_url": meta.cover_url,
        "image_urls": meta.image_urls,
        "image_count": len(meta.image_urls),
        "source_url": meta.source_url,
    }


def _discovery_item(meta) -> dict:
    return {
        "video_id": meta.aweme_id,
        "aweme_id": meta.aweme_id,
        "title": meta.title,
        "author": meta.author,
        "content_type": meta.content_type,
        "source_url": meta.source_url,
        "cover_url": meta.cover_url,
        "duration_seconds": meta.duration_seconds,
    }


def _render_index_page(*, result=None, error=None):
    return render_template(
        "index.html",
        models=WHISPER_MODELS,
        default_model="small",
        result=result,
        error=error,
    )


@app.route("/", methods=["GET", "POST"])
def index():
    """GET 渲染 SPA；POST 兼容旧版表单或缓存页面提交到 / 的情况。"""
    if request.method == "GET":
        resp = make_response(_render_index_page())
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return resp

    # 旧表单字段 share_text / model
    share_text = (request.form.get("share_text") or request.form.get("url") or "").strip()
    if not share_text and request.is_json:
        data = request.get_json(silent=True) or {}
        share_text = (data.get("url") or data.get("share_text") or "").strip()

    if not share_text:
        return _render_index_page(error="请输入抖音分享链接或分享文案"), 400

    model = request.form.get("model") or "small"
    if model not in WHISPER_MODELS:
        model = "small"

    try:
        with EXTRACTION_LOCK:
            out_dir = process_douyin_share(
                share_text,
                settings=Settings(output_dir=OUTPUT_DIR, whisper_model=model),
            )
        meta_path = out_dir / "meta.json"
        meta = {}
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        rel = out_dir.relative_to(OUTPUT_DIR).as_posix()
        result = {
            "content_type": meta.get("content_type", "video"),
            "aweme_id": meta.get("aweme_id", ""),
            "title": meta.get("title", ""),
            "author": meta.get("author", ""),
            "out_dir": str(out_dir.resolve()),
            "rel_dir": rel,
            "transcript": _read_transcript(out_dir),
            "images": _list_images(out_dir, meta),
        }
        return _render_index_page(result=result)
    except Exception as e:
        LOGGER.exception("web.form.failed", extra={"event": "form.failed"})
        return _render_index_page(error=str(e)), 500


@app.route("/api/health")
def api_health():
    """服务存活检查；同时暴露流水线依赖状态但保留原字段。"""
    try:
        ffmpeg_path = ensure_ffmpeg()
    except FFmpegNotFoundError:
        ffmpeg_path = None
    # Presence checks should not load the model runtime or stall an editor's
    # startup. Import/model failures are reported by the transcription stage.
    whisper_available = all(
        importlib.util.find_spec(name) is not None for name in ("faster_whisper", "ctranslate2")
    )
    ocr_available = (
        importlib.util.find_spec("rapidocr") is not None
        and importlib.util.find_spec("onnxruntime") is not None
    )
    browser = PersistentBrowserExtractor.from_environment()
    browser_dependency = importlib.util.find_spec("playwright") is not None
    from script.requirements_check import browser_present
    browser_installed = browser_present(browser.channel)
    login_marker = browser.profile_dir / "login-state.json"
    return jsonify(
        {
            "success": True,
            "service_id": "yue-douyin-knowledge-backend",
            "service_version": "1.2.1",
            "extraction_jobs": True,
            "api_key_configured": True,
            "engine": "local",
            "whisper": "faster-whisper",
            "models": WHISPER_MODELS,
            "transcription_modes": sorted(TRANSCRIPTION_MODES),
            "pipeline_ready": bool(ffmpeg_path and whisper_available),
            "interactive_search": True,
            "checks": {
                "ffmpeg": {"available": bool(ffmpeg_path), "path": ffmpeg_path},
                "faster_whisper": {"available": whisper_available},
                "rapidocr": {"available": ocr_available, "engine": "onnxruntime"},
                "douyin_browser": {
                    "available": browser_dependency and browser_installed is not False,
                    "installed": browser_installed,
                    "playwright": browser_dependency,
                    "enabled": browser.enabled,
                    "channel": browser.channel,
                    "headless": browser.headless,
                    "profile_dir": str(browser.profile_dir.resolve()),
                    "login_initialized": login_marker.is_file(),
                },
            },
            "log_file": str(LOG_PATH.resolve()),
        }
    )


@app.route("/api/video/info", methods=["POST"])
def api_video_info():
    share_text = _share_link(_json_fields())
    if not share_text:
        return _validation_error("请输入分享链接")
    try:
        meta = resolve_douyin_share(share_text)
        return jsonify(_meta_payload(meta))
    except Exception as e:
        wrapped = PipelineStageError(
            stage="resolve",
            code=str(getattr(e, "code", "DOUYIN_RESOLVE_FAILED")),
            message=str(e) or "抖音解析失败",
            retryable=True,
            details={
                "exception_type": type(e).__name__,
                **(
                    {"attempts": getattr(e, "attempts")}
                    if getattr(e, "attempts", None)
                    else {}
                ),
            },
        )
        return _api_error(wrapped, status=400, default_stage="resolve")


@app.route("/api/video/search", methods=["POST"])
def api_video_search():
    data = _json_fields()
    query = data["query"].strip() if isinstance(data.get("query"), str) else ""
    if not query:
        return _validation_error("请输入搜索关键词")
    if len(query) > 120 or query in {".", ".."}:
        return _validation_error("请填写不超过 120 字的搜索主题")
    try:
        limit = max(1, min(int(data.get("limit") or 20), 30))
    except (TypeError, ValueError):
        return _validation_error("limit 必须是 1 到 30 的整数")
    interactive = data.get("interactive", False)
    if not isinstance(interactive, bool):
        return _validation_error("interactive 必须为布尔值")
    if interactive and (
        request.remote_addr not in {"127.0.0.1", "::1"}
        or request.headers.get("X-Source-Scout-Window") != "open"
        or request.headers.get("Origin") not in (None, "app://obsidian.md")
    ):
        return _validation_error("请在本机探知面板中手动开启查找窗口")
    try:
        items = PersistentBrowserExtractor.from_environment().discover_search(
            query,
            limit=limit,
            interactive=interactive,
        )
        return jsonify(
            {
                "success": True,
                "query": query,
                "count": len(items),
                "items": [_discovery_item(item) for item in items],
            }
        )
    except Exception as exc:
        error = PipelineStageError(
            stage="discovery",
            code=str(getattr(exc, "code", "DOUYIN_SEARCH_FAILED")),
            message=str(exc) or "抖音关键词搜索失败",
            retryable=True,
        )
        return _api_error(error, status=_discovery_status(error), default_stage="discovery")


def _discovery_status(error: PipelineStageError) -> int:
    if error.code in {"DOUYIN_VERIFICATION_REQUIRED", "DOUYIN_BROWSER_LOGIN_REQUIRED"}:
        return 403
    if error.code in {"DOUYIN_BROWSER_BUSY", "DOUYIN_BROWSER_DISABLED", "DOUYIN_BROWSER_LAUNCH_FAILED"}:
        return 503
    if "TIMEOUT" in error.code:
        return 504
    return 500


@app.route("/api/video/related", methods=["POST"])
def api_video_related():
    data = _json_fields()
    share_text = _share_link(data)
    if not share_text:
        return _validation_error("请输入来源视频链接")
    try:
        limit = max(1, min(int(data.get("limit") or 20), 30))
    except (TypeError, ValueError):
        return _validation_error("limit 必须是 1 到 30 的整数")
    try:
        items = PersistentBrowserExtractor.from_environment().discover_related(
            share_text,
            limit=limit,
        )
        return jsonify(
            {
                "success": True,
                "source_url": share_text,
                "count": len(items),
                "items": [_discovery_item(item) for item in items],
            }
        )
    except Exception as exc:
        error = PipelineStageError(
            stage="discovery",
            code=str(getattr(exc, "code", "DOUYIN_RELATED_FAILED")),
            message=str(exc) or "抖音相关推荐获取失败",
            retryable=True,
        )
        return _api_error(error, status=_discovery_status(error), default_stage="discovery")


def _extraction(data: dict, *, legacy: bool) -> tuple[str, Settings]:
    share = _share_link(data)
    mode = str(data.get("transcript_mode") or "auto").strip().lower()
    model = data.get("model") or "small"
    hints = data.get("hotwords", "")
    if not isinstance(hints, str) or len(hints) > 160:
        raise ValueError("hotwords 应为不超过 160 字的字符串")
    if mode not in TRANSCRIPTION_MODES:
        raise ValueError("transcript_mode 必须是 auto、ocr、asr 或 compare")
    if not share:
        raise ValueError("请输入有效的抖音分享链接")
    return share, Settings(
        output_dir=OUTPUT_DIR, whisper_model=model if model in WHISPER_MODELS else "small",
        transcription_mode=mode, hotwords=hints.strip(),
        skip_transcribe=legacy and (data.get("skip_transcribe") is True or data.get("mode") == "video_only"),
        keep_media=legacy and data.get("keep_media") is True,
    )


def _extract(share: str, settings: Settings, *, legacy: bool = False) -> dict:
    out_dir = process_douyin_share(share, settings=settings)
    meta_path = out_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    content_id = str(meta.get("aweme_id", ""))
    kind = "note" if meta.get("content_type") == "image" else "video"
    source = f"https://www.douyin.com/{kind}/{content_id}"
    if not re.fullmatch(r"\d{1,30}", content_id):
        if not legacy:
            raise PipelineStageError("save", "INVALID_OUTPUT", "提取结果没有有效的作品编号。")
        source = share
    result = {
        "success": True, "video_id": content_id, "source_url": source,
        "segments": _read_segments(out_dir),
        "review": (meta.get("source_details") or {}).get("review"),
        "title": meta.get("title", ""), "author": meta.get("author", ""),
        "content_type": meta.get("content_type", "video"),
        "text": _read_transcript(out_dir), "transcript_source": meta.get("transcript_source"),
        "images": _list_images(out_dir, meta),
    }
    if legacy:
        video_dl = ""
        if meta.get("content_type") == "video":
            dl_path = out_dir / "download_url.txt"
            video_dl = meta.get("download_url") or (dl_path.read_text(encoding="utf-8").strip() if dl_path.exists() else "")
        result.update(download_url=video_dl, out_dir=str(out_dir.resolve()))
    return result


@app.route("/api/video/extract", methods=["POST"])
def api_video_extract():
    try:
        share, settings = _extraction(_json_fields(), legacy=True)
    except ValueError as exc:
        return _validation_error(str(exc))
    if not EXTRACTION_LOCK.acquire(blocking=False):
        err = PipelineStageError(
            stage="request", code="SERVICE_BUSY", retryable=True,
            message="另一项提取还在运行，完成后请重试。",
        )
        return jsonify(err.to_payload(g.request_id)), 409
    try:
        return jsonify(_extract(share, settings, legacy=True))
    except Exception as e:
        return _api_error(e, status=500, default_stage="unknown")
    finally:
        EXTRACTION_LOCK.release()


@app.post("/api/video/jobs", defaults={"lookup": False})
@app.post("/api/video/jobs/status", defaults={"lookup": True})
def extraction_job(lookup: bool):
    # Identifiers travel only in the JSON body, never in URLs or access logs.
    if (request.remote_addr not in {"127.0.0.1", "::1"}
            or request.headers.get("X-Source-Scout-Job") != "1"
            or request.headers.get("Origin") not in (None, "app://obsidian.md")):
        return _validation_error("请通过本机的探知插件查看或提交后台提取。")
    data = _json_fields()
    job_id = data.get("job_id")
    try:
        if lookup:
            reply = JOBS.status(job_id)
        else:
            share, settings = _extraction(data, legacy=False)
            params = [share, settings.transcription_mode, settings.whisper_model, settings.hotwords]
            signature = hashlib.sha256(json.dumps(params).encode("utf-8")).hexdigest()
            reply = JOBS.submit(job_id, signature, g.request_id, lambda: _extract(share, settings))
    except ValueError as exc:
        return _validation_error(str(exc))
    except PipelineStageError as exc:
        status = {"INVALID_INPUT": 400, "JOB_NOT_FOUND": 404, "JOB_STORAGE_ERROR": 503}.get(exc.code, 409)
        return jsonify(exc.to_payload(g.request_id)), status
    except OSError:
        return _api_error(PipelineStageError(
            "request", "JOB_STORAGE_ERROR", "无法保存任务记录，请检查服务目录的磁盘空间。", retryable=True
        ), status=503, default_stage="request")
    response = jsonify(reply)
    response.headers["Cache-Control"] = "no-store"
    return response, 202 if not lookup and reply["state"] == "running" else 200


@app.route("/api/video/download")
def api_video_download():
    """代理下载无水印视频直链。"""
    raw_url = request.args.get("url", "")
    filename = request.args.get("filename", "video.mp4")
    if not raw_url:
        abort(400)
    safe_name = Path(filename).name
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
            "AppleWebKit/605.1.15"
        ),
        "Referer": "https://www.iesdouyin.com/",
    }
    upstream = requests.get(raw_url, headers=headers, stream=True, timeout=120)
    upstream.raise_for_status()

    def generate():
        for chunk in upstream.iter_content(chunk_size=1024 * 256):
            if chunk:
                yield chunk

    resp = Response(generate(), content_type="video/mp4")
    resp.headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    return resp


@app.route("/files/<path:subpath>")
def serve_output(subpath: str):
    """预览已下载的图片、视频等资源。"""
    subpath = unquote(subpath)
    target = (OUTPUT_DIR / subpath).resolve()
    root = OUTPUT_DIR.resolve()
    if not target.is_relative_to(root) or target.is_relative_to(root / ".jobs") or not target.is_file():
        abort(404)
    return send_from_directory(target.parent, target.name)


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("PORT", "5051"))
    debug = os.environ.get("FLASK_DEBUG", "").strip().lower() in {"1", "true", "yes"}
    print(f"打开浏览器访问: http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=debug, use_reloader=debug)
