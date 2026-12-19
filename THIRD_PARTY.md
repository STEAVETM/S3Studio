# S3 Studio 2.0.30 第三方组件与素材声明

## 随附素材与字体

- 游戏图标、徽章和贴纸取自 [Leanny/splat3](https://github.com/Leanny/splat3/tree/b669d55e0eef1f1a7f18cb7468c636ed7746c189/images) 与[任天堂页面](https://www.nintendo.com/jp/switch/av5ja/)。每张 PNG 的来源、原尺寸和摘要见 stock/graphics.json。
- 游戏字体对应 [Splatoon 3 字体档案](https://github.com/North-West-Wind/splatoon3-fonts/tree/670f36b51047623d6d37ff81001e08b5d7823c98/Decrypted) 中 13 个不同文件，按进程私有方式使用。这一套图形与字体保留原有权属。素材清单只记录来源与校验信息，第三方资源的使用和再分发须遵守权利人的授权条件。
- 中文补字使用 [Noto Sans CJK SC Bold](https://github.com/notofonts/noto-cjk/tree/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans) 和[霞鹜文楷](https://github.com/lxgw/LxgwWenKai/tree/f4cc16fa07f7d115135d203065e711d43c3076d3)。原文件以 SIL OFL 1.1 授权，见 licenses/NotoCJK-OFL.txt 和 licenses/LXGWWenKai-OFL.txt。

2026-12-17 · Windows x64

项目自有代码的许可见 [LICENSE](LICENSE)。第三方程序、模型、字体、截图和素材分别适用各自的授权。本文区分安装包携带的文件、由两种安装方式的运行环境和可选工具。[核验清单](licenses/sources.json)记录了识别器改动、七份图像、四段透明视频、15 份字体和随附声明的 SHA-256。

## 随包组件

| 组件 | 来源与使用方式 | 许可和说明 |
|---|---|---|
| s3si.ts 视频识别器 | spacemeowx2 及贡献者的 [video-analyzer 固定源码](https://github.com/spacemeowx2/s3si.ts/tree/c95cf013d507a5a8841b31770fb3718d7522b571/video-analyzer)，源码包中的本地适配位于 `engine/` | [上游 GPLv3](https://github.com/spacemeowx2/s3si.ts/blob/c95cf013d507a5a8841b31770fb3718d7522b571/LICENSE) 与[随附全文](licenses/s3si.ts.GPL-3.0.txt)。改动见下文。 |
| Practical-RIFE 4.25 | [hzwer 的模型清单](https://github.com/hzwer/Practical-RIFE#trained-model)中 2024-09-19 的 [4.25 模型](https://drive.google.com/file/d/1ZKjcbmt1hypiFprJPIKW0Tt0lr_2i7bg/view?usp=sharing)。`model/convert.py` 将参数转换成整帧中点推理图 `inference/rife425.onnx`。 | Copyright (c) 2021 hzwer。[MIT 全文](licenses/Practical-RIFE.MIT.txt)。作者明确将清单内链接的内容纳入同一许可。[上游说明](https://github.com/hzwer/Practical-RIFE) |
| RNNoise | [Xiph RNNoise](https://github.com/xiph/rnnoise) 与 [@shiguredo/rnnoise-wasm 2025.1.5](https://www.npmjs.com/package/@shiguredo/rnnoise-wasm/v/2025.1.5)。`rnnoise.wasm` 从包内 `dist/rnnoise.js` 提取，保留原始 WASM 字节。 | [RNNoise 的 BSD 三条款](https://github.com/xiph/rnnoise/blob/main/COPYING)和[封装的 Apache-2.0](https://github.com/shiguredo/rnnoise-wasm/blob/develop/LICENSE)。[随附版权及许可全文](licenses/rnnoise.LICENSE.txt) |
| Microsoft.Web.WebView2 SDK | Microsoft Corporation 的 [1.0.4402.50 NuGet 包](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4402.50)，使用 .NET Framework 版本的 Core、WinForms 和 x64 WebView2Loader 三个 DLL。 | [许可原文](licenses/WebView2.LICENSE.txt) · [NOTICE](licenses/WebView2.NOTICE.txt) · [包地址与文件摘要](licenses/WebView2.SOURCE.txt)。Evergreen Runtime 由系统单独提供。 |

RIFE 原始参数的本地 SHA-256 为 `6615790efd627772917205db291f51cd392528a157ecbb2ecaeec3bff8eb6de2`，转换后的 ONNX 为 `e3eaff83fa3a7d6418d22e6612b930cd034e66d0648c4020fb56635ef191fb50`。这两项是本地转换校验值。RNNoise 的 WASM SHA-256 为 `b3b67c9eae8f0791aad468c708659e0850bb37b0fb9c8a8666f2d7b0b6869bc4`。

### 识别器修改记录

基于 s3si.ts `shell-v0.10.1` 快照，提交 `c95cf013d507a5a8841b31770fb3718d7522b571`。2026-12-16 开始本地修改，2026-12-17 补入变更标记，2026-12-19 增加 GPU 导入和地图状态处理。上游和本地文件摘要见[核验清单](licenses/sources.json)。

| 路径 | 变更 |
|---|---|
| `engine/live_next/camera.ts` | 修改画面裁切及拼接区域，接入增长中的分段 MP4 输入，按顺序预读一帧。 |
| `engine/live_next/context.ts` | 导入时可接收外部场景分类结果，沿用原有校准阈值。 |
| `engine/live_next/map-reader.ts` | 支持在指定的 GPU 上识别地图中的玩家状态。 |
| `engine/live_next/packed_dml.ts` | 本地新增。为图标和地图识别模型配置 DirectML 设备。 |
| `engine/live_next/packed.test.ts` | 本地新增。测试导入数据的读取和设备选择。 |
| `engine/live_next/packed.ts` | 本地新增。读取导入时传入的场景数据和画面区域，转换为识别器使用的帧。 |
| `engine/live_next/roster.ts` | 支持用 DirectML 一次识别八个玩家图标。 |
| `engine/live_next/team.ts` | 允许导入时为玩家图标和地图识别选择 DirectML。 |
| `engine/live_next/pipeline.ts` | 调整检测分支、战术事件和击倒提示的过滤逻辑，限制事件历史长度，增加用于原帧核验的回调。支持读取导入时传入的画面区域。 |
| `engine/markers.ts` | 本地新增。通过管道输出本机分析所需的事件、时间和地图开关状态。 |
| `engine/live_next/feed_hint.ts` | 本地新增。根据提示条底板和轮廓提出候选位置，由原帧校准逻辑进一步判断。 |

## 运行组件与分发方式

2.0.30 的安装程序不附带开发源码。请从[该版本发布页](https://github.com/STEAVETM/S3Studio/releases/tag/v2.0.30)下载独立的 Source.zip，其中包含程序、识别器改动、依赖锁、编译和安装脚本。构建工具 esbuild 0.25.12 仅在生成发布资源时运行。Python 模块以 CPython 3.12 字节码发布，OpenCV 加载器改为读取编译后的配置，具体改动见源码中的 compile_modules.py。

命令行 FFmpeg 使用 [Gyan 9.0.2 essentials](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2)，对应 [FFmpeg 提交 946fcce07b](https://github.com/FFmpeg/FFmpeg/tree/946fcce07b)。本版附带 imageio-ffmpeg 许可，FFmpeg 构建使用 GPLv3 或更高版本。另见 [PyAV 19.1.0 源码](https://github.com/PyAV-Org/PyAV/tree/v19.1.0)、[PyAV 的 FFmpeg 构建脚本与补丁](https://github.com/PyAV-Org/pyav-ffmpeg)、[FFmpeg 9.1 源码](https://github.com/FFmpeg/FFmpeg/tree/n9.1) 和 [OpenCV 的 Windows 构建](https://github.com/opencv/opencv-python)。应用的源代码包与各第三方项目的源码及授权分别维护。

完整版随附清单所列的运行文件，轻量版首次启动按需获取。程序和脚本经编译或打包后随应用提供。源文件、修改记录及构建脚本在同版本 Source.zip 中单独提供。Python 包的来源和 SHA-256 见 `bootstrap/wheels.json`，npm 包的版本、下载地址和 SHA-512 见组装目录中的 `engine/package-lock.json`，模型的来源和 SHA-256 见 `bootstrap/models.json`。本节所列对应版本的通知可供离线查阅。若将准备完成的运行目录另行打包，请重新检查每个二进制文件的授权、对应源代码和第三方声明。

| 组件与版本 | 获取位置及相关文本 |
|---|---|
| CPython 3.12.10 x64 嵌入版 | [Python 官方版本页](https://www.python.org/downloads/release/python-31210/) · [Windows 归档](https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip) · [PSF 及历史许可](https://docs.python.org/3.12/license.html)。归档 SHA-256 为 `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3`。 |
| Deno 2.9.9 | [上游版本](https://github.com/denoland/deno/tree/v2.9.9) · [@deno/win32-x64](https://www.npmjs.com/package/@deno/win32-x64/v/2.9.9) · [MIT 全文](licenses/Deno-2.9.9.MIT.txt)。V8、Rust 依赖等另见[上游锁文件](https://github.com/denoland/deno/blob/v2.9.9/Cargo.lock)及各自许可。 |
| ONNX Runtime Node 1.31.1 | [上游版本](https://github.com/microsoft/onnxruntime/tree/v1.31.1) · [onnxruntime-node](https://www.npmjs.com/package/onnxruntime-node/v/1.31.1) · [onnxruntime-common](https://www.npmjs.com/package/onnxruntime-common/v/1.31.1) · [MIT](licenses/onnxruntime-1.31.1.MIT.txt) · [同版第三方声明](licenses/onnxruntime-1.31.1.ThirdPartyNotices.txt)。其他 15 个 npm 依赖的版本、来源、版权及条款见[依赖全文](licenses/npm-dependencies.txt)。 |
| ONNX Runtime DirectML 1.24.4 | [Python wheel](https://pypi.org/project/onnxruntime-directml/1.24.4/) · [MIT](licenses/onnxruntime-1.24.4.MIT.txt) · [同版第三方声明](licenses/onnxruntime-1.24.4.ThirdPartyNotices.txt)。其中的微软组件还涉及 [DirectML 1.15.4 条款](https://www.nuget.org/packages/Microsoft.AI.DirectML/1.15.4/License)和 [DirectX Shader Compiler 许可](https://github.com/microsoft/DirectXShaderCompiler/blob/v1.8.2502/LICENSE.TXT)。 |
| 科学计算与网络 | [NumPy 2.5.5](https://pypi.org/project/numpy/2.5.5/) 含多项子库许可及运行库例外。[websocket-client 1.9.0](https://pypi.org/project/websocket-client/1.9.0/) 采用 Apache-2.0。[packaging 26.4](https://pypi.org/project/packaging/26.4/) 提供 Apache-2.0 或 BSD-2-Clause 选项。各自的声明位于下载包的 `*.dist-info` 目录。 |
| PyAV、OpenCV 与命令行 FFmpeg | [PyAV 19.1.0](https://pypi.org/project/av/19.1.0/) 的 Python 封装采用 BSD-3-Clause。[OpenCV Headless 5.1.0.95](https://pypi.org/project/opencv-python-headless/5.1.0.95/) 含 OpenCV、Python 封装和独立的视频插件，见包内 `cv2/LICENSE*.txt`。[imageio-ffmpeg 0.8.2](https://pypi.org/project/imageio-ffmpeg/0.8.2/) 提供 Windows FFmpeg 9.0.2 可执行文件。 |
| [OBS Studio](https://obsproject.com/download) | 录屏联动需要用户自行安装。S3 Studio 可读取本机 OBS 的录制设置，并可选用 WebSocket 连接。 | 本项目不分发 OBS 程序或其压缩包。详见 [OBS 项目](https://github.com/obsproject/obs-studio)。 |
| Windows 桌面依赖 | 依赖系统 .NET Framework、WinForms。若本机缺少 [WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 或 [Visual C++ x64 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)，请按微软说明安装。 |

### 模型与编解码库的授权边界

识别器的五个网络、计时器外部权重和 OCR 字典来自 [video-models-v1](https://github.com/spacemeowx2/s3si.ts/releases/tag/video-models-v1)。七份摘要对应[固定提交的模型清单](https://github.com/spacemeowx2/s3si.ts/blob/c95cf013d507a5a8841b31770fb3718d7522b571/video-analyzer/live_next/models.ts)。发布页未列明这些文件的单独授权。[PP-OCRv5 原模型卡](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec)标有 Apache-2.0，当前转换的 ONNX 与字典仍需单独确认来源和再分发条件。

FFmpeg 授权随编译选项变化，参见 [FFmpeg 官方说明](https://ffmpeg.org/legal.html)。核查同版依赖时，命令行 FFmpeg 9.0.2 报告 GPL v3 或更高版本，PyAV 中的 FFmpeg 9.1 报告 LGPL v3 或更高版本，同时配置显示启用了 x264、x265。该差异待供应方澄清。OpenCV 和 OBS 的 FFmpeg 组件需逐份查看其构建配置。上游项目链接和版本号不能替代特定二进制所需的完整对应源码。

## 画面与参考素材

- 「日程已更新」和「鱿鱼旋转」参考 AAA南昌拌粉瓦罐汤眼师傅的[两款转场演示](https://xhslink.com/o/2FEjxneELQ6)，「墨水幕帘」参考[同一作者的幕帘演示](https://xhslink.com/o/4N5B6FvrjPG)。制作时使用了演示中的底板、蒙版和纹理，并重新排字或计算运动。此前保存的第一篇作者说明允许免费二创并禁止收费，第二篇说明允许免费使用。
- 「连接已中断」和「发生连接错误」按提供的游戏截图排版。中文使用 DFPZongYiW7-GB，英文使用 Splatoon2（BlitzMain），参见[字体参考](https://github.com/North-West-Wind/splatoon3-fonts/tree/main/Decrypted)。这两份画面仅包含渲染结果。
- `stock/斯普拉遁 3/` 中的三段弹窗和「鱿鱼旋转 · 黑场」以相应 PNG 和旧版蒙版算法生成 1080p60 透明 WebM。文件格式转换不改变原素材的权利归属。
- `ink-map.png`、`hit-rays.png` 分别用于墨水划像和命中光效。核验清单中的文件名以安装目录为基准，七张效果图的源文件位于 `src/assets/`。`engine/zh-hud.npy` 是简中提示文字的辅助定位模板。

游戏图案、截图、字形和商标的权利归相应权利人。项目的代码许可不为这些资源另行授予商业使用或独立再分发的权利。个人目录中自行添加的素材由使用者管理。

### 弹窗声音与动作

「日程已更新」的提示声与弹出动作参考[弹窗演示](https://xhslink.com/o/2FEjxneELQ6)。两种连接弹窗共用从[连接中断演示](https://xhslink.com/o/7H8TocV1yRd)末尾截取的提示声。动画以透明底素材重建，未收录关闭声。声音、图形和文字的原有权利归相应权利人所有。
