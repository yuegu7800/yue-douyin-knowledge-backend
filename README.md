<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/images/scout-dark.jpg"><img src="./docs/images/scout-light.jpg" width="100%" alt="探知 Source Scout · 粘贴抖音链接，或按关键词找视频。筛选后批量提取，保存有出处的 Obsidian 笔记。"></picture>

**探知 · Source Scout 的本地服务**。配合 [Obsidian 插件](https://github.com/yuegu7800/yue-douyin-knowledge)，按关键词查找抖音作品，处理分享链接，提取有时间点的字幕、语音转写和按页排列的图文。[先看操作演示](https://yuegu7800.github.io/yue-douyin-knowledge/#tour)。

**[下载 Windows 服务 ZIP](https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/download/1.3.0/yue-douyin-knowledge-backend-1.3.0.zip)** · [本次更新](https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/tag/1.3.0) · [安装插件](https://community.obsidian.md/plugins/yue-douyin-knowledge) · [来源及授权](NOTICE.md)

先启动服务，再到探知的「收集」粘贴分享链接，或在「发现」输入关键词查找。选中作品后再提取。在线查询需要 Chrome，可能遇到本人验证或空结果。只在库里读写、导入字幕文件无需启动服务。

The companion for [Source Scout](https://github.com/yuegu7800/yue-douyin-knowledge) supports Douyin search, caption and speech extraction, and ordered image posts. On Windows install 64-bit Python 3.11+, FFmpeg and Chrome, extract the service ZIP, run `setup-windows.bat` once, then start `run-web.bat` and keep it running. Use `http://127.0.0.1:5051` in the plugin.

## 1.3.0 字幕识别与语音回退

- 改进浅色背景上的描边字幕识别。多行字幕只改了一个数字，或同一句隔了一段时间再次出现时，会尽量保留变化。
- 自动提取遇到长片只有零星标题、字幕覆盖不足时，会尝试本机语音转写。只想读画面文字仍可选择「只读字幕」。
- 配套插件新增[整理单篇笔记](https://github.com/yuegu7800/yue-douyin-knowledge/blob/1.3.0/docs/GUIDE.md#整理单篇笔记)。已有 Markdown 可直接用插件和自己的兼容模型整理。`5051` 是提取服务端口，模型地址需要另填。

## 长视频后台提取

使用配套插件 1.2.1 或更新版本，点「提取入库」即可。服务会继续处理超过十分钟的作品。可以关闭插件面板，请保持本地服务运行。重开原库后，探知会自动接收已提交的任务。升级前先让旧任务完成，再停止旧服务。启动新版服务后，点探知右上角的连接状态，确认显示「支持后台提取」。

## 1.2.0 的搜索与链接改进

- 列出搜索结果时优先使用作品编号、标题和作者。搜索结果不含播放地址时也能展示，选好后再提取。修复分享页含多个作品时可能选错内容的问题。
- 抖音需要本人验证时，在探知的「发现」页点「在专用浏览器查找」。在弹出的官方页面完成验证。约两分钟内获得的结果会回到面板，关闭窗口即可结束。专用浏览器资料会保留在本机。平台仍可能不返回结果。
- 双击 `check-setup.bat` 离线查看依赖、FFmpeg 和浏览器状态。缺少 Chrome 时可安装 Chrome，或将环境变量 `DOUYIN_BROWSER_CHANNEL` 设为 `msedge` 后重启服务以使用已安装的 Edge。

## Windows 快速开始

1. 准备 64 位 Python 3.11 或更高版本，包含 `py` 启动器。搜索建议安装 Google Chrome。安装 [FFmpeg](https://ffmpeg.org/) 后重新打开终端。也可以使用 `winget install --id Gyan.FFmpeg -e`。
2. [下载服务 ZIP](https://github.com/yuegu7800/yue-douyin-knowledge-backend/releases/download/1.3.0/yue-douyin-knowledge-backend-1.3.0.zip) 并解压到新目录。运行 `setup-windows.bat` 创建虚拟环境并安装依赖。首次使用语音模型时可能需要联网下载。
3. 在 Obsidian 的当前库安装并启用 [Source Scout](https://community.obsidian.md/plugins/yue-douyin-knowledge)。双击 **run-web.bat**，保持终端运行。按 `Ctrl + P` 搜「抖音」，在面板右上角检查连接、服务版本和依赖。
4. 从旧版升级时先停止自己运行的旧服务。保留旧目录和设置，确认插件与新服务使用相同的端口。旧版可能仍指向 `5050`。

### 可选的多库启动器

通过 Windows PowerShell 运行 `.\launch-yue-douyin-knowledge.ps1`，选择目标库，点「开始收集」或「回看笔记」。后者不会启动提取进程。列表只显示在 Obsidian 注册过且路径仍然存在的库。找不到时，先在 Obsidian 中打开该库，或使用 `-VaultPath` 指定目标目录。

如果目标库尚未安装插件，解压[插件安装包](https://github.com/yuegu7800/yue-douyin-knowledge/releases/latest)，将两个文件夹并排放置。若已通过社区插件安装，保留库内的插件目录即可。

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
| `auto` | 优先 RapidOCR 读取画面字幕。长片仅零星几个画面有文字时，改用 FFmpeg 和本地 faster-whisper |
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
| POST | `/api/video/jobs` | 使用客户端生成的 32 位小写十六进制 `job_id` 提交 `url`、`model`、`transcript_mode` 和可选 `hotwords`。接受后立即返回 202。同一编号与参数重复提交只返回原任务。 |
| POST | `/api/video/jobs/status` | 仅发送 `job_id`。返回 `state`、阶段、已用秒数、可用的进度。完成返回 `result`，失败返回 `failure`。 |
| POST | `/api/video/extract` | `url`、`model`、`transcript_mode`、可选 `hotwords`、`keep_media`。返回 `text`、`segments`、`review`、`images` 和作品信息 |
| POST | `/api/video/search` | `query`、`limit`，返回 `items`，可含时长与封面。专用窗口只能由本机用户主动发起 |
| POST | `/api/video/related` | `url`、`limit`，返回 `items` |
| GET | `/files/<path>` | 读取服务输出目录内的结果 |

请求使用 JSON。作品编号使用字符串。错误可带 `error`、`error_code`、`stage`、`request_id` 和 `retryable`。在 `logs/backend.log` 按请求编号定位。请先检查日志里的私人路径和作品信息再分享诊断片段。

- `SERVICE_BUSY` 表示有提取任务在进行。服务同一时间处理一个提取请求，稍后可以重试。
- `DOUYIN_VERIFICATION_REQUIRED` 或 `DOUYIN_BROWSER_LOGIN_REQUIRED` 表示平台需要本人介入。也可以从官方页面复制公开作品链接，或先回看本库。
- `pipeline_ready=false` 时先检查 FFmpeg 与 Whisper，再查看 `checks.rapidocr`。语音和 OCR 是独立能力。依赖可见并不保证模型已下载、可用或已登录。
- 后台任务接口只接受本机 JSON 请求，需有 `X-Source-Scout-Job: 1` 请求头。`/api/health` 中的 `extraction_jobs` 为 true 表示支持。单一进程同一时刻处理一个提取任务，同步和异步共用这个限制。
- 插件短暂离线后可以查询原任务。服务重启可再次读取已完成结果。服务停止时正在提取的任务会标为 `JOB_INTERRUPTED`，需手动重试。
- 同步接口仍保留供旧客户端使用。若这类请求超时，服务可能仍在工作，先检查输出再决定是否重新提交。

## 数据与许可

为支持重新接收，后台任务在 `output/.jobs` 中保存任务编号、参数摘要、状态和提取结果或错误。此目录不通过 `/files/` 提供。新任务提交时至多每小时清理一次超过 7 天的任务记录。清理不影响作品输出目录、已入库笔记及其附件。

结果保存在 `output/<作品ID>_<标题>/`。文案、时间段、元数据、图片和部分来源链接会留在本机。插件默认请求 `keep_media=false`，临时音视频用后清理。命令行 `--keep-media` 或视频单独导出会保留媒体。常规提取不会删除之前主动导出的独立文件。服务侧图文缓存与是否将图片写入库是两项独立行为。

在浏览器打开服务自带的网页时，页面还会从 Tailwind、jsDelivr 和 Google Fonts 加载样式、脚本与字体。使用 Obsidian 插件无须打开这个网页。

本地服务没有公共网络的访问控制，不要暴露到公网。日志、备份、输出、专用浏览器资料、虚拟环境、模型和个人配置不属于源码发布内容。语音和 OCR 在本地进行，不要求付费 AI API。解析和搜索会连接抖音和相关媒体主机。

本项目基于 [lyxdream 的原项目](https://github.com/lyxdream/obsidian-content-capture-backend) 改进，由 yuegu7800 独立维护。来源及授权说明见 [NOTICE.md](NOTICE.md)。请仅处理有权使用的内容，遵守平台规则、著作权及当地法律。
