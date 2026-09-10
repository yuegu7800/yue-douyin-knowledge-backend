# 月 · 抖音知识提取后端

从抖音分享链接或整段分享文案，在本地完成解析、下载与文案提取：

- **字幕视频**：临时下载 → 本地 OCR 提取画面字幕 → 自动清理媒体
- **口播视频**：字幕不足时自动回退 FFmpeg + [faster-whisper](https://github.com/SYSTRAN/faster-whisper) → [zhconv](https://github.com/Gowee/zhconv) 简体 → 自动清理媒体
- **图文（note）**：提取 `desc`、下载配图并执行本地 OCR

**无需付费语音 API。** 抖音当前可能要求登录状态；Windows 默认使用项目内的专用 Chrome 配置，不读取日常 Chrome 的 Cookie 数据库。

## 功能

| 能力 | 说明 |
|------|------|
| 链接 | `v.douyin.com` 短链、`www.douyin.com/note\|video`、`iesdouyin.com/share/...`、整段分享文案 |
| 解析 | 可替换 extractor：分享页 SSR → 专用浏览器 → yt-dlp 后备 |
| 下载 | 视频无水印 CDN；图文 `images/01.jpg` … |
| 输出 | 每作品一个文件夹 `output/{作品ID}_{标题}/` |

## 项目结构

```
yue-douyin-knowledge-backend/
├── script/                 # 核心库 + CLI（插件化时优先依赖此目录）
│   ├── douyin_resolver.py  # 多 extractor 调度
│   ├── extractors/         # 嵌入页、专用浏览器与 yt-dlp 解析器
│   ├── pipeline.py         # 主流水线
│   ├── transcriber.py      # Whisper + 简体
│   ├── downloader.py
│   ├── audio_extractor.py
│   └── main.py
├── web/                    # Flask Web + JSON API
│   ├── app.py
│   └── templates/index.html
├── main.py                 # 根目录 CLI 入口（自动使用 .venv）
├── run-web.bat             # Windows 后端启动脚本（UTF-8）
├── run-browser-login.bat   # 初始化专用抖音登录状态
├── launch-yue-douyin-knowledge.ps1 # 知识库选择与插件启动器
├── tests/                  # 自动测试
├── output/                 # 提取结果（运行时生成）
└── requirements.txt
```

## 环境要求

- **Python 3.10+**
- **[FFmpeg](https://ffmpeg.org/)**（仅视频流水线需要抽音频）
- 首次视频转写会从 Hugging Face 下载 Whisper 模型（需联网）

```bash
# macOS
brew install ffmpeg

# Ubuntu / Debian
sudo apt install ffmpeg

# Windows
winget install --id Gyan.FFmpeg -e
```

## 安装

Windows 可先双击 `setup-windows.bat`，也可手动执行：

```bash
cd yue-douyin-knowledge-backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

| 依赖 | 用途 |
|------|------|
| `requests` | 请求分享页、下载文件 |
| `faster-whisper` | 本地语音转写 |
| `zhconv` | 繁体 → 简体 |
| `flask` | Web 界面 |
| `yt-dlp` | 抖音解析后备 extractor |
| `playwright` | 驱动独立 Chrome 配置并捕获作品数据 |

> 若终端报 `No module named 'zhconv'`，请使用项目 `.venv`，或直接用 `python main.py`（会自动尝试 `.venv`）。

## 使用

### Web（推荐）

```bash
python web/app.py
```

Windows 首次使用先双击或执行：

```bat
run-browser-login.bat
```

在弹出的专用 Chrome 窗口中登录抖音；确认首页可访问后回到命令窗口按 Enter。登录数据只保存在项目的 `.browser-profile\douyin`。日常 API 请求默认无窗口运行，并把专用登录状态导出到同目录的本地 Cookie 后备文件，不读取日常 Chrome 数据库。

随后启动后端：

```bat
run-web.bat
```

如果专用 Chrome 无法启动，可切换为系统 Edge 后重新执行登录脚本：

```bat
set DOUYIN_BROWSER_CHANNEL=msedge
run-browser-login.bat
```

以下旧式 Cookie 配置仍保留兼容，但不再推荐从正在运行的日常浏览器直接读取：

```bat
set DOUYIN_COOKIES_FILE=C:\path\to\douyin-cookies.txt
run-web.bat
```

或让 yt-dlp 从指定浏览器读取（仅在你明确接受本地读取时设置）：

```bat
set DOUYIN_COOKIES_FROM_BROWSER=chrome
run-web.bat
```

`DOUYIN_COOKIES_FROM_BROWSER` 也支持 `edge`，以及 `chrome:Profile 1` 形式。Cookie 文件使用 Netscape 格式。

浏览器打开 **http://127.0.0.1:5050**（默认端口；macOS 上 5000 常被 AirPlay 占用）。

#### 使用步骤

1. **粘贴链接**  
   在「分享链接」输入框粘贴抖音短链（如 `https://v.douyin.com/...`）或整段分享文案。支持 `⌘ + Enter`（Windows：`Ctrl + Enter`）快捷提交。

2. **（可选）获取信息**  
   点击 **获取信息**，左侧「作品信息」会显示类型（视频/图文）、标题、作者、作品 ID；视频可在此 **下载无水印原视频**，无需转写时够用。

3. **选择 Whisper 模型**  
   输入框下方选择模型（默认 `small`）。越大越准、越慢；长视频可试 `base` / `tiny` 加快。

4. **提取文案**  
   点击 **提取文案**，开始完整流水线。右侧出现「提取中」与四步进度：
   - 解析分享链接 → 下载视频 → 提取音频 → 语音识别（图文作品跳过转写，通常几秒完成）

   > 视频转写可能需数分钟，请勿关闭页面；终端需保持 `python web/app.py` 运行。

5. **查看与导出结果**  
   完成后右侧「提取结果」显示简体文案与字数，可 **复制** 或 **下载** `transcript.txt`；本地文件在 `output/{作品ID}_{标题}/`。

#### 界面说明

| 区域 | 作用 |
|------|------|
| 分享链接 | 输入 URL 或分享文案，选择模型并触发提取 |
| 作品信息 | 解析后的元数据；视频可单独下载无水印 MP4 |
| 提取中 / 提取结果 | 实时进度与最终文案（复制、下载） |

指定端口：`PORT=8080 python web/app.py`

### 命令行

```bash
# 任选一种（均建议在项目根目录执行）
python main.py "https://v.douyin.com/xxxxx/"
python -m script "https://v.douyin.com/xxxxx/"

# 图文 note 页
python main.py "https://www.douyin.com/note/7640701464617132402"

# 整段分享文案（内含短链即可）
python main.py "7.48 复制打开抖音… https://v.douyin.com/xxxxx/ …"

# 交互输入（无参数时从 stdin 读取）
python main.py

# 指定 Whisper 模型（仅视频）
python main.py --model base "https://v.douyin.com/xxxxx/"

# 排错时保留视频与音频；默认会自动清理
python main.py --keep-media "https://v.douyin.com/xxxxx/"
```

可选参数：`--output`、 `--device`、`--compute-type`、`--keep-media`（见 `python -m script --help`）。

## 输出结构

**视频：**

```
output/{作品ID}_{标题}/
├── transcript.txt
├── transcript_segments.json
└── meta.json
```

视频和音频默认只作为临时文件。使用 `--keep-media` 或 API 的 `"keep_media": true` 时，额外保留 `video.mp4`、`audio.wav` 与 `download_url.txt`；`mode=video_only` 保持旧行为并保留视频。

**图文：**

```
output/{作品ID}_{标题}/
├── images/01.jpg …
├── image_urls.txt
├── transcript.txt
└── meta.json
```

`transcript.txt` 含元数据头与 `--- 文案 ---` 分隔的正文。

## HTTP API（供集成 / 插件参考）

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/health` | 健康检查，并返回 FFmpeg / faster-whisper 实际状态 |
| `POST` | `/api/video/info` | JSON `{ "url": "..." }`，仅元数据 |
| `POST` | `/api/video/extract` | JSON `{ "url": "...", "model": "small" }`，完整流水线；可选 `keep_media` |
| `GET` | `/api/video/download` | 查询参数 `url`、`filename`，代理下载视频 |
| `GET` | `/files/<path>` | 访问 `output/` 下已生成文件 |

## 在代码中调用

```python
from script.config import Settings
from script.douyin_resolver import resolve_douyin_share
from script.pipeline import process_douyin_share

# 仅解析，不下载、不转写
meta = resolve_douyin_share("https://v.douyin.com/xxxxx/")
print(meta.title, meta.content_type, meta.download_url)

# 完整流水线
out_dir = process_douyin_share(
    "https://v.douyin.com/xxxxx/",
    settings=Settings(whisper_model="small"),
)
```

## 技术说明

| 环节 | 实现 |
|------|------|
| 解析 | 分享页 SSR 优先；失败后用隔离 Chrome 捕获作品 JSON；最后回退 yt-dlp |
| 无水印 | `play_addr` → `play` 端点（`playwm` → `play`） |
| 视频文案 | 字幕 OCR 优先；字幕不足时 CDN 下载 → FFmpeg 16kHz wav → faster-whisper → zhconv |
| 图文文案 | 使用 `desc`；图片直链批量下载并本地 OCR |
| 日志 | UTF-8 JSON Lines 写入 `logs/backend.log`，按 `request_id` 关联请求与 traceback |

## 常见问题

| 现象 | 建议 |
|------|------|
| `DOUYIN_BROWSER_LOGIN_REQUIRED` | 运行 `run-browser-login.bat`，在专用窗口中完成登录后重试 |
| `DOUYIN_BROWSER_NO_DATA` | 再次运行登录脚本，确认链接在专用窗口里能正常打开；可能需要完成人机验证 |
| `DOUYIN_COOKIE_DATABASE_LOCKED` | 旧式 yt-dlp 正在读取日常浏览器；删除 `DOUYIN_COOKIES_FROM_BROWSER`，改用专用浏览器 |
| `/api/health` 的 `pipeline_ready=false` | 查看 `checks.ffmpeg` 与 `checks.faster_whisper`；Windows 安装 FFmpeg 后重新启动 `run-web.bat` |
| API 返回 500 | 用响应里的 `request_id` 在 `logs/backend.log` 搜索完整 `stage`、`error_code` 与 traceback |
| 视频很慢 | CPU + `small` 模型下长视频数分钟正常，可试 `tiny` / `base` |
| 终端 `float16 → float32` | CPU 上 ctranslate2 自动降级，可忽略 |
| Web 长时间无响应 | 同步处理中，视频转写完成前页面不会更新 |
| 字幕视频错字较多 | 使用默认 `auto`；它会优先选择字幕 OCR，字幕不足才回退语音识别 |

## Obsidian 插件

配套插件：[Yue Douyin Knowledge](https://github.com/yuegu7800/yue-douyin-knowledge)。保持兼容 `/api/health`、`/api/video/info`、`/api/video/extract`，并提供 `/api/video/search` 与 `/api/video/related`。

## 后续规划

业务逻辑集中在 `script/`，计划通过 adapter（MCP / 子进程 / Obsidian 等）对外提供插件能力；`web/` 仅作演示与本地调试。

## 许可与声明

本项目是独立维护的“月”版配套服务。来源与授权说明见 [NOTICE.md](NOTICE.md)。仅处理用户有权访问的公开内容；请遵守相关法律法规、平台规则和著作权要求。
