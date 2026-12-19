# Windows x64 运行环境

安装后第一次打开 S3 Studio 2 会先检查本机依赖。若缺少组件，桌面窗口会显示准备进度。轻量版全新环境需联网获取约 335 MiB，完整版已内置运行组件，建议为展开与缓存预留 2 GB。需要录屏联动时，请自行安装 [OBS Studio](https://obsproject.com/download)，启动一次并保存录像目录。打开本地录像或使用独立素材库无需安装 OBS。

## 来源与校验

| 依赖 | 固定版本和校验依据 |
| --- | --- |
| [Python 3.12.10 x64 嵌入式 ZIP](https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip) | SHA-256 为 `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3`，宿主先核验归档，再核验解压后的 Python 文件 |
| PyPI 二进制 wheel | [wheels.json](wheels.json) 列出文件名、官方下载地址、大小和 SHA-256。含 PyAV 19.1.0、NumPy 2.5.5、OpenCV Headless 5.1.0.95、websocket-client 1.9.0、imageio-ffmpeg 0.8.2、ONNX Runtime DirectML 1.24.4、packaging 26.4 |
| npm | [package-lock.json](../engine/package-lock.json) 提供 18 份归档的固定地址和 SHA-512，包括 Deno 2.9.9、ONNX Runtime Node 1.31.1。只展开所需文件，不运行 npm 生命周期脚本 |
| [s3si.ts 识别模型](https://github.com/spacemeowx2/s3si.ts/releases/tag/video-models-v1) | [models.json](models.json) 的七个文件、大小和 SHA-256 对应上游识别器清单。模型、字典由轻量版按需从上游获取，完整版随附 |
| [OBS Studio](https://obsproject.com/download) | 由用户自行安装。引导程序不会下载、安装或启动 OBS。 |

PyAV 通过官方 wheel 在本机展开，用于编码和解码。其 FFmpeg 的许可标识与启用 x264、x265 的构建选项仍有疑点，需由供应方解释。单独的 FFmpeg 9.0.2 命令行程序来自 imageio-ffmpeg wheel。完整版按 packed.sha256 清单携带运行文件，轻量版只补齐清单中的缺项。开发源码和构建脚本单独发布。请勿直接分发使用过的程序目录、下载缓存或用户工程。其余组件和声明见 [THIRD_PARTY.md](../THIRD_PARTY.md)。

## 本机缓存、修复与离线使用

默认下载缓存为 %LOCALAPPDATA%\S3Studio2\Downloads。已下载完成且通过校验的文件可复用。需要预置缓存时，请保留各官方下载地址末尾的原始文件名，包括 Python ZIP、wheel、npm 的 tgz 和识别模型。工程、录像与 OBS 密码不参与下载。准备引擎只访问上游依赖地址及其 HTTPS 重定向，网络故障时可通过系统 curl.exe 重试。程序对缓存与网上获取的文件使用相同的摘要要求。

[legacy.sha256](legacy.sha256) 记录 2.0.15 全量安装的可复用组件，[runtime.sha256](runtime.sha256) 记录原始依赖文件。构建时生成 packed.sha256 和精简后的 downloads.json，逐项记录应用所需的运行文件、归档大小和下载顺序。下载窗口显示当前文件、组件序号/总数、当前文件百分比和按归档大小加权的总进度。初次运行与覆盖安装都会校验组件。正常启动检查就绪标记和文件是否存在。缺文件、下载失败、网络中断时，重新打开应用会继续准备。若文件损坏、希望强制重新校验，或要在首次打开工程前使用后台接口，可在应用目录中运行以下 PowerShell 命令。

~~~powershell
$run = Start-Process -FilePath .\S3Studio2.exe -ArgumentList '--prepare-runtime' -WindowStyle Hidden -Wait -PassThru
Get-Content .\bootstrap.log -Encoding UTF8
$run.ExitCode
~~~

返回码 0 表示完成。若缺少桌面或 C++ 运行库，请通过微软官方页面安装 [WebView2 Evergreen](https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/) 和 [VC++ x64](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist)。这些系统组件需要单独安装。

新环境的文件选择框由 WinForms 提供，已有完整 Python 环境可继续使用原有 Tk。下载缓存可在应用关闭后自行清理。保留缓存可以避免修复时重复下载。卸载程序按清单移除安装文件，保留用户数据目录及其缓存。
