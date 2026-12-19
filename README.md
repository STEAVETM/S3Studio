# S3 Studio

Windows x64 上的《斯普拉遁 3》录屏选片和剪辑工具。可以从 OBS 录制或已有视频中提取对局与击倒提示，按连杀和对局筛选，组成音乐粗剪，再完成多轨精剪和成片导出。

[下载 Windows x64 安装包和 SHA-256 校验文件](https://github.com/STEAVETM/S3Studio/releases) · [使用说明](docs/使用说明.md) · [剪辑工作流](docs/剪辑工作流.md) · [版本记录](CHANGELOG.md) · [第三方声明](THIRD_PARTY.md)

## 选择安装包

| 文件 | 建议用途 |
|---|---|
| **Lite 轻量版** | 已安装用户升级，或可以访问依赖下载源的新用户。首次运行会校验并补齐缺少的组件。 |
| **Full 完整版** | 首次安装、网络受限或需要离线准备剪辑环境。已包含应用所需运行组件和识别模型。 |
| **Source.zip** | 开发、审阅和自行构建。日常使用无需下载。 |

两版功能、工程格式、安装位置相同，任选其一即可覆盖升级。两份安装包都使用编译后的程序和运行资源，完整源码另见同版本 ZIP。

## 开始使用

1. 校验安装包的 SHA-256，运行下载的 Windows x64 安装包。安装包未签名。系统需要 .NET Framework 4.6.2+、WebView2 和 VC++ x64 运行库。
2. 预留至少 2 GB 可用空间。轻量版全新安装需联网获取约 335 MiB 的运行组件，准备窗口显示文件名、组件序号、当前文件百分比和总进度。完整版优先使用随包组件。使用录屏联动前请在电脑上自行安装 [OBS Studio](https://obsproject.com/download)。S3 Studio 不含 OBS，也不会代为下载或安装。剪辑已有录像无需安装 OBS。详见[依赖说明](bootstrap/README.md)。
3. 创建工程后，在选片页导入录像，或从素材库筛选已归档的片段。也可以在工程中心单独打开素材库，直接导出到文件夹。
4. 精剪支持 V1–V5、A1–A3 和 S1 字幕轨。可导入透明视频和图片，叠加文字、应用色度键、添加节拍触发和转场。导出前在节目监视器逐帧检查。
5. 在精剪的节目监视器点「封面编辑」，截取当前画面或导入图片，叠加内置贴纸和标题。确认后，成片使用封面作为首帧，导出目录里另有一张完整 PNG。

首次启动时选择「开启自动检查」或「仅手动检查」，以后可在首选项更改。开启后在启动时后台检查，成功后 24 小时内不会重复自动检查。在工程中心或首选项点「检查更新」可随时查看必要更新和可选更新，安装包由你手动下载。

## 工程与自动化

从项目移除素材时，时间轴上的片段、效果和关键帧会保留。若预览显示「素材缺失」，点击「处理」可恢复素材或重新链接普通导入文件。工程管理的录像、配乐和字幕请放回原位置。导出前需恢复缺失引用或移除对应的时间轴片段。

通过 [MCP 接入](docs/MCP接入.md)，Agent 可以连接已授权的窗口，或在限定的工作目录独立执行后台任务。使用后台模式前先完成运行环境准备。

## 仓库结构

| 目录 | 内容 |
| --- | --- |
| `src/backend/` | Python 服务、工程管理、选片、渲染和 MCP 接口 |
| `src/ui/` | 工作台与素材库页面，脚本和样式分别放在 `scripts/` 和 `styles/` |
| `src/assets/` | 转场和弹窗图像、音频降噪组件 |
| `native/`、`bootstrap/` | Windows 桌面宿主、安装脚本和首次启动时的依赖准备 |
| `engine/`、`model/`、`inference/` | 对局与击倒识别、模型转换和补帧模型 |
| `stock/`、`fonts/`、`licenses/` | 内置素材、字体和许可文件 |
| `docs/`、`tests/` | 用户文档、Python 回归测试和 `tests/ui/` 下的界面测试 |

从仓库根目录运行 `build.py`。构建时会把 `src/` 下的程序文件按原文件名放入安装目录，安装版以编译后的 .pyc 作为 MCP 入口。若客户端仍指向旧版 mcp_server.py，请按 [MCP 接入](docs/MCP接入.md) 更新为 mcp_server.pyc。

## 从源码构建

在 Windows x64 安装 Python 3.11 或更高版本、Windows PowerShell 5.1、.NET Framework 及 [NSIS 3](https://nsis.sourceforge.io/Download)。在源码根目录运行以下命令。

```powershell
python -B -X utf8 build.py --edition both
```

可用 `--nsis "C:\Program Files (x86)\NSIS\makensis.exe"` 指定编译器，`--stage` 只组装程序，`--output` 指定安装包路径。单独构建可选 --edition lite（默认）或 --edition full。首次构建需联网下载并校验 WebView2 SDK、esbuild、嵌入式 Python 和组件归档。可用 --cache 指定缓存目录。默认在源码目录的上一级创建 `work/v2029` 和 `outputs`。两个安装包共用编译产物，完整版本额外携带经摘要校验的二进制文件和模型。构建不需要用户工程、录屏或旧版程序。

## 回归验证

完成组装后，可运行 `python -B tests/test_distribution.py ../work/v2029/public` 核对两个安装包的文件边界、摘要与下载清单。用 `git archive --format=zip --prefix=S3Studio-2.0.29/ -o ../S3Studio-2.0.29-Source.zip v2.0.29` 可单独导出源码。

`test_layout.py` 直接检查源码目录、文档链接和打包清单。其余示例会加载 `$stage` 里的程序和依赖。验证本地修改时，请将 `$stage` 指向本次构建且已完成运行环境准备的测试副本。

```powershell
$stage = Join-Path $env:LOCALAPPDATA 'Programs\S3Studio2'
python -B -X utf8 tests/test_layout.py
& "$stage\runtime\python.exe" -I -B -X utf8 tests/test_captions16.py $stage
& "$stage\runtime\python.exe" -I -B -X utf8 tests/test_visual16.py $stage
& "$stage\runtime\python.exe" -I -B -X utf8 tests/test_missing_media.py $stage
```

部分测试使用 Node.js。界面回归还需本机 Edge、Playwright 以及指向 Playwright 模块的环境变量 S3_PLAYWRIGHT。运行 `tests/ui/effects_check.py` 时传入安装目录、独立临时目录和 `--edition`。

封面和快捷键分别使用 `--cover` 与 `--shortcuts` 运行界面测试。桌面版分级逻辑的离线用例在 `native/tests/UpdateFeedTests.cs`。

## 发布更新

请使用形如 `v2.0.23` 的正式版标签。在 GitHub Release 正文单独一行写入 `<!-- s3studio-update:required -->` 标明必要更新，或 `<!-- s3studio-update:optional -->` 标明可选更新。未标记的版本按可选处理。如果用户跨过的正式版中有必要更新，客户端会保留必要更新提示，并引导用户前往最新正式版。

## 许可和素材

自有源码采用 [GNU GPL 第 3 版](LICENSE)。识别器基于 [spacemeowx2/s3si.ts](https://github.com/spacemeowx2/s3si.ts)，相关文件已标记改动。外部运行库、商标、模型、游戏画面和第三方素材的适用范围见[第三方声明](THIRD_PARTY.md)。本项目为独立工具，与任天堂没有隶属关系。用户个人素材不会随项目分发。

## Star 数量趋势

<a href="https://www.star-history.com/?repos=STEAVETM%2FS3Studio&amp;type=date&amp;legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=STEAVETM/S3Studio&amp;type=date&amp;legend=top-left&amp;theme=dark" />
    <img alt="S3 Studio 的 GitHub Star 数量随时间的变化" src="https://api.star-history.com/chart?repos=STEAVETM/S3Studio&amp;type=date&amp;legend=top-left" width="100%" />
  </picture>
</a>
