<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/images/yue-night.jpg"><img src="./docs/images/yue-day.jpg" width="100%" alt="月 · 本地提取服务｜从画面读字幕，从声音听出一字之差。"></picture>

<p align="center"><strong><a href="https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/download/1.1.0/yue-douyin-knowledge-backend-1.1.0.zip">下载 1.1.0</a> · <a href="https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/tag/1.1.0">更新说明</a> · <a href="https://github.com/yuegu7800/yue-douyin-knowledge">插件主页</a></strong> · <a href="https://community.obsidian.md/plugins/yue-douyin-knowledge">安装插件</a> · <a href="./NOTICE.md">授权</a></p>

**Yue Douyin Knowledge 的配套服务** 在本机识别字幕和语音，按页提取图文。浏览旧笔记、写摘录、对读和生成白板只需安装插件。需要从分享链接提取内容时，再启动本服务。

![第 4.5 秒，画面显示日记，语音说的是笔记](./docs/images/one-word.png)

[下载 12.6 秒短片](https://github.com/yuegu7800/yue-douyin-knowledge/raw/1.1.0/examples/three-seconds/%E6%A0%A1%E5%AF%B9%E7%BB%83%E4%B9%A0/%E6%9C%88%E5%85%89%E5%92%8C%E6%97%A5%E5%87%BA.mp4) · [下载可离线校对的体验库](https://github.com/yuegu7800/yue-douyin-knowledge/releases/download/1.1.0/yue-demo-1.1.0.zip)

The local companion for [Yue Douyin Knowledge](https://github.com/yuegu7800/yue-douyin-knowledge) returns timestamped captions, speech, image pages and optional comparison results. Windows users can install 64-bit Python 3.11+ and FFmpeg, extract the [service ZIP](https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/download/1.1.0/yue-douyin-knowledge-backend-1.1.0.zip), run `setup-windows.bat`, then start `run-web.bat`. The plugin connects to `http://127.0.0.1:5051` by default.

## Windows 快速开始

1. 准备 64 位 Python 3.11 或更高版本，包含 `py` 启动器。本次测试使用 Python 3.13。安装 [FFmpeg](https://ffmpeg.org/) 后重新打开终端。也可以使用 `winget install --id Gyan.FFmpeg -e`。
2. [下载服务 ZIP](https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/download/1.1.0/yue-douyin-knowledge-backend-1.1.0.zip) 并解压到新目录。运行 `setup-windows.bat` 创建虚拟环境并安装依赖。首次使用语音模型时可能需要联网下载。
3. 在 Obsidian 的当前库安装并启用 [Yue Douyin Knowledge](https://community.obsidian.md/plugins/yue-douyin-knowledge)。双击 **run-web.bat**，保持终端运行。按 `Ctrl + P` 搜「抖音」，在面板右上角检查连接、服务版本和依赖。
4. 从旧版升级时先停止自己运行的旧服务。保留旧目录和设置，确认插件与新服务使用相同的端口。旧版可能仍指向 `5050`。

### 可选的多库启动器

通过 Windows PowerShell 运行 `.\launch-yue-douyin-knowledge.ps1`，选择目标库，点「开始收集」或「回看笔记」。后者不会启动提取进程。

如果目标库尚未安装插件，解压[插件安装包](https://github.com/yuegu7800/yue-douyin-knowledge/releases/download/1.1.0/yue-douyin-knowledge-1.1.0.zip)，将两个文件夹并排放置。若已通过社区插件安装，保留库内的插件目录即可。

```text
安装目录/
├── yue-douyin-knowledge/
│   ├── main.js
│   ├── manifest.json
│   └── styles.css
└── yue-douyin-knowledge-backend/
    ├── setup-windows.bat
    ├── launch-yue-douyin-knowledge.ps1
    └── run-web.bat
```

桌面启动器按库安装或启用插件。它不会变更 Obsidian 的安全模式，不设为开机启动，也不会停止占用端口的其他程序。如果安装或启用前库已经打开，请重新加载该库。初次使用第三方插件时请按 Obsidian 自己的提示决定是否信任。

### 启动器参数

在配套服务目录中使用 PowerShell。以下示例中的路径应替换为自己的库目录。

```powershell
.\launch-yue-douyin-knowledge.ps1 -ListVaults
.\launch-yue-douyin-knowledge.ps1 -SkipObsidian -NoDialog
.\launch-yue-douyin-knowledge.ps1 -VaultPath "D:\Notes\示例" -View library
.\launch-yue-douyin-knowledge.ps1 -VaultPath "D:\Notes\示例" -InstallOnly -NoDialog
```

| 参数 | 行为 |
| --- | --- |
| `-ListVaults` | 列出可选库后退出 |
| `-SkipObsidian` | 只启动或检查 5051 上的服务，不改库 |
| `-VaultPath` | 指定包含 `.obsidian` 的库 |
| `-View capture` | 打开收集页并启动服务，默认选项 |
| `-View library` | 打开回看，不启动服务 |
| `-InstallOnly` | 仅安装或修复所选库的配置 |
| `-SkipOpen` | 执行选定操作后不唤起 Obsidian |
| `-NoDialog` | 不弹窗，需要选库时须指定路径 |

安装器保留其他插件、未知设置、队列与自定义服务地址。同版本或更新且完整的市场安装不会被覆盖。旧 Windows PowerShell 可能写入带 BOM 的 JSON，或将 ID 数组变成字符串、嵌套列表。安装器只修复可识别的格式，无法解析时停止。配置使用 UTF-8 无 BOM，替换前会检查是否有并发改动。

有改动时，原文件备份在 `logs/vault-backups/<时间>-<库名>/`。`files.json` 记录哪些文件原先存在。需要恢复时先关闭目标库，另备份当前插件文件，再对照清单按需恢复。旧配置可能含有损坏的启用列表，不要直接覆盖新列表，其他插件的开关也可能已变化。

## 提取和校对

| 模式 | 视频处理 |
| --- | --- |
| `auto` | 优先 RapidOCR 读取画面字幕。字幕不足时改用 FFmpeg 和本地 faster-whisper |
| `ocr` | 只读画面字幕 |
| `asr` | 直接转写语音，适合无字幕口播 |
| `compare` | 对齐相近的字幕与语音，只报告差异。缺少一路时尽量保留另一路 |

对照会花更多时间。比较时忽略标点、空格等差别，按相邻时间寻找相似文字。它无法判定哪一方正确，也会漏掉词序变化较大的片段。在插件里点击「校对 N 处」，选择或修改文字后另存。可选的 `hotwords` 是本地转写提示，最多 160 字，按逗号或顿号分隔。它只影响语音模型，不自动替换正文。

图文保留描述、图片顺序和 OCR 页码。某一页未能识别不影响后续页。作品下载与平台检索需要网络。搜索和相关推荐还依赖本机浏览器和平台状态，可能要求本人验证或没有结果。需要时可在 `run-browser-login.bat` 打开的专用浏览器中自行完成官方登录。请遵守平台规则。

## 其他运行方式

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python web/app.py
```

Windows 可用 `.venv\Scripts\python.exe` 运行命令。手动运行服务支持 `PORT` 环境变量，桌面启动器固定使用 5051。旧配置若指向 5050，请检查服务实际端口后决定是否调整。

```sh
python main.py --help
python main.py --model small --transcript-mode compare --hotwords "潮汐,海马体" "<分享链接>"
python -m script --transcript-mode asr "<整段分享文字>"
python -m unittest discover -s tests
```

## HTTP 接口

| 方法 | 路径 | 主要字段 |
| --- | --- | --- |
| GET | `/api/health` | 服务标识、版本、支持模式、依赖状态。不会预载语音模型 |
| POST | `/api/video/info` | `url`，返回作品编号与元数据 |
| POST | `/api/video/extract` | `url`、`model`、`transcript_mode`、可选 `hotwords`、`keep_media`。返回 `text`、`segments`、`review`、`images` 和作品信息 |
| POST | `/api/video/search` | `query`、`limit`，返回 `items` |
| POST | `/api/video/related` | `url`、`limit`，返回 `items` |
| GET | `/files/<path>` | 读取服务输出目录内的结果 |

请求使用 JSON。作品编号使用字符串。错误可带 `error`、`error_code`、`stage`、`request_id` 和 `retryable`。在 `logs/backend.log` 按请求编号定位。请先检查日志里的私人路径和作品信息再分享诊断片段。

- `SERVICE_BUSY` 表示有提取任务在进行。服务同一时间处理一个提取请求，稍后可以重试。
- `DOUYIN_VERIFICATION_REQUIRED` 或 `DOUYIN_BROWSER_LOGIN_REQUIRED` 表示平台需要本人介入。也可以从官方页面复制公开作品链接，或先回看本库。
- `pipeline_ready=false` 时先检查 FFmpeg 与 Whisper，再查看 `checks.rapidocr`。语音和 OCR 是独立能力。依赖可见并不保证模型已下载、可用或已登录。
- 开始提取后若客户端超时，服务可能仍在工作。先等待当前任务完成，避免重复提交。

## 数据与许可

结果保存在 `output/<作品ID>_<标题>/`。文案、时间段、元数据、图片和部分来源链接会留在本机。插件默认请求 `keep_media=false`，临时音视频用后清理。命令行 `--keep-media` 或视频单独导出会保留媒体。常规提取不会删除之前主动导出的独立文件。服务侧图文缓存与是否将图片写入库是两项独立行为。

本地服务没有公共网络的访问控制，不要暴露到公网。日志、备份、输出、专用浏览器资料、虚拟环境、模型和个人配置不属于源码发布内容。语音和 OCR 在本地进行，不要求付费 AI API。解析和搜索会连接抖音和相关媒体主机。

本项目基于 [lyxdream 的原项目](https://github.com/lyxdream/obsidian-content-capture-backend) 改进，由 yuegu7800 独立维护。来源及授权说明见 [NOTICE.md](NOTICE.md)。请仅处理有权使用的内容，遵守平台规则、著作权及当地法律。
