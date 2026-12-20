# 让 Codex 或其他 Agent 使用 S3 Studio 2

两套服务都走本机标准输入输出。客户端负责与用户对话、选择模型和接收反馈。S3 Studio 提供工程、时间轴、素材和渲染工具。可只注册一种服务，也可同时使用。安装程序不自动注册。

## 接入 Codex

安装完成后，在 64 位 PowerShell 运行下列命令。搬迁程序或项目后，请重新生成客户端配置并核对工作区和素材授权范围，迁移工具不会编辑第三方客户端设置。整个接入过程不需要打开工作台。第一段只查看两份服务配置。

~~~powershell
$studio = (Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\S3Studio2').InstallLocation
$python = Join-Path $studio 'runtime\python.exe'
$connect = Join-Path $studio 'connect_codex.pyc'
& $python -I -B -X utf8 $connect
~~~

在本机有 codex.exe 时，可以用下面这一条注册两个模式。默认工作区取自当前首选项。默认只在工作区内创建和打开工程。导入外部素材时按需指定一个或多个只读来源。

~~~powershell
& $python -I -B -X utf8 $connect --apply
~~~

若只用纯后台模式，下面是另一种接入方式。请把示例路径换为想让 Agent 使用的目录。传帧会把预览画面交给客户端，请按需决定是否加 --allow-frames。

~~~powershell
& $python -I -B -X utf8 $connect --mode headless --workspace 'D:\剪辑工程' --media-root 'D:\素材' --media-root 'D:\配乐' --allow-frames --apply
~~~

仅接入窗口版可使用 --mode desktop --apply。脚本遇到完全相同的服务会跳过，同名但参数不同会保留原设置并提示检查。在新的 Codex 会话中使用。已注册的工作区不会随首选项变化。更换位置或卸载软件前，可按需用以下命令移除指定的服务，然后再注册。此操作只涉及指定的连接项。

~~~powershell
codex mcp remove s3studio2_headless
codex mcp remove s3studio2_desktop
~~~

若没有 codex.exe，可将预览的 TOML 合并到 Codex 的 config.toml，保留其他配置。工作台的 Agent 面板可以复制 TOML 或通用 JSON。其他支持 stdio 的客户端可用下列命令生成 JSON。配置内含本机绝对路径，勿直接分享。

~~~powershell
& $python -I -B -X utf8 (Join-Path $studio 'mcp_server.pyc') --print-config json
~~~

## 后台剪辑 · s3studio2_headless

共 53 个工具。一个 stdio 连接同时持有一个工程。连接不启动图形窗口、HTTP 服务、系统热键或 OBS。仅在使用相应功能时加载媒体引擎。示例要求可以直接发给 Agent。

> 用后台剪辑，在授权工作区建一个「十二月集锦」工程。从授权的素材文件夹挑出最近 7 天入库、标签含中刷的片段。优先保留紧凑连杀的起手与收束，尽量原速。先出 720p30 样片。告诉我成片路径和剪辑点，确认渲染完成后关闭工程。

也可以让 Agent 接着修改。

> 打开「十二月集锦」，把第二段的入点提前半秒，检查过渡，另出一版。保留上次的剪辑历史。

| 步骤 | 建议调用 |
| --- | --- |
| 打开 | list_projects 后 create_project 或 open_project，get_context 核对目标。工作区下每个工程使用一层独立目录。 |
| 素材库 | 用 index_library 扫描明确授权的 --media-root 目录。search_library 按时间、标签或类型查询。tag_library_item 和 save_library_clip 改动跨工程共用的索引。修改前确认用户意图。 |
| 原始录像 | list_sources 查看目录。import_source 指定 target=analysis，轮询 list_recordings 的分析和入库状态。list_matches、find_clips、inspect_clip 读取结果。原片秒数与成片秒数分开使用。 |
| 整局 | search_library 指定 kind=match，返回当前工程完整对局。add_library_items 传入条目的 id 和 revision。save_match_to_library 可将整局保存为带「整局」标签的跨工程素材片段。 |
| 直接精剪 | 普通视频、图片或音频用 import_source 的 fine 模式。list_assets 取得素材 ID，get_fine 后 edit_fine 添加至相应轨道。素材库导入保留区间，需要显式加到时间线。 |
| 粗剪 | 配乐用 import_source 的 music 模式，带上 get_sequence 返回的 revision。重新读取版本后 auto_edit 或 apply_edit。标星可用 add_marker 和 set_marker_visible。set_clip_weapon 只记录已经确认的武器。 |
| 精剪 | get_fine 取得最新版本，sync_fine 同步粗剪。edit_fine 提交批量命令，fine_history 撤销或重做。list_versions、restore_version 用于历史恢复。 |
| 交付 | render_video 指定 timeline、revision、resolution（整数 480、720 或 1080）、fps（整数 30 或 60）和 mask。轮询 render_status，只有状态为 done 才能交付 output。export_sequence 导出粗剪记录。project_health 检查媒体，backup_project 备份。最后 close_project。 |

后台默认可以操作所选工程。素材库检索范围包括 --media-root 授权的媒体和经过核验的对应归档副本。单个副本的访问资格不会扩展到同目录的其他文件。重新打开工程时请保留原来的来源授权。工程里的待导入目录也可由 list_inbox 和 import_media 使用。工具不会按素材名或视频内的文字自行改变授权。

运行期间不要提前关闭客户端。close_project 在识别或渲染忙时会要求等待或显式取消。连接正常断开时后台停止未完成任务并释放锁。若客户端强制终止进程，重新打开时检查任务状态并按需重试。已提交的编辑仍保存在工程内。

## 分析录像与自动归档

两种模式都会将分析用的完整录像登记到素材库，包括没有击倒或没有入选片段的录像。「首选项 → 自动归档分析用的原录像」默认开启，归档放在素材库默认目录下的「原录像」中，保留原文件。关闭后仍登记原路径，已有的副本继续保留。重新开启后，打开的工程会补存引用的原录像。直接导入精剪、配乐及单纯扫描目录不触发分析。

调用 list_recordings 时，同时检查每项的 status 和 archive.status。前者表示录像分析进度，后者表示原片入库结果。archive 为 null 表示尚无入库记录。

| archive.status | 含义和操作 |
| --- | --- |
| waiting | 等待录像结束并写完 |
| queued、copying | 正在排队或归档，继续轮询 |
| done | 完整录像已归档 |
| linked | 已登记原路径，请保留该文件 |
| error | 查看 archive.error，检查文件、磁盘空间和目录权限。分析结果可能已经可用 |

后台模式下，修复来源或目录问题后，重新提交同一原片的 import_source 并指定 target=analysis，省略 retry 可单独重试失败的入库。retry=true 对指纹一致的录像沿用原任务重新分析，保留标星及手动修改。工作台可直接点「任务 → 重试入库」。检索整份录像用 search_library 的 kind=video，入选片段用 kind=savedPick。

## 窗口协作 · s3studio2_desktop

共 48 个工具。先在需要控制的窗口点 Agent，开启查看与提案。读取画面、访问素材库、控制窗口与全权剪辑分别授权。窗口标题区域可复制实例 ID，Agent 面板可复制指定窗口的指令。仅开放查看时，Agent 能提交 propose_edit，用户在窗口内决定是否采纳。只有开启全权才能直接写入、控制播放或渲染。

> 仅操作我给出的实例 ID。先用 list_instances 和 attach_instance 绑定，读 get_context 核对工程。切到精剪 12.8 秒并暂停，帮我检查衔接，先告诉我建议。

control_window 的 workspace 取 select、rough 或 fine。选片按指定录像和原片秒数定位，粗剪按入选累计秒数，精剪按成片秒数。返回 queued 表示已下发，随后用 get_context 检查相同 seq 的 ack。若用户手动接管、存在未提交编辑或目标越界，按回执停止或重新读取。关闭授权、重启或关窗后，旧绑定失效。不会转到其他同名工程。

窗口模式下搜索素材需要该窗口的素材库授权，导入还需全权。窗口 Agent 不可添加新的素材目录或修改素材标签。预览帧另外授权。撤销全权会停止 Agent 发起的渲染。关窗后协作权限重置。detach_instance 只解除绑定。

## 不开工程导出素材

后台 MCP 可以只配置工作区和允许读取的 `--media-root`，保持剪辑工程关闭。独立素材库窗口与 MCP 使用相同的本地索引。后台导出无需打开窗口。

1. 对已授权文件夹调用 `index_library`，或直接用 `search_library` 筛选已登记素材。可传 `text`、`tags`、`gameMode`、`root`、`dateField`、`since`、`until`、`sort` 和 `kind`。`kind=savedMatch` 查已存整局，`kind=match` 需先打开工程。
2. 调用 `export_library_items`，传入查询结果中的 `items: [{id, revision}]`。每批最多 200 项。`size` 取字符串 source、540、720、1080、1440 或 2160。`fps` 取 source、24、25、30、50、60、24000/1001、30000/1001 或 60000/1001，同样以字符串传入。省略则跟随原片。
3. 将返回的 id 作为 `exportId` 调用 `library_export_status`，等待 done 后读取 folder 和素材清单。后台输出在工作区的独立子目录，窗口模式输出在当前工程的导出子目录。保持连接直到完成。需要中止时调用 `cancel_library_export`，已完成文件仍保留。

窗口 Agent 须先选中协作实例、取得素材库和全权授权。独立素材库窗口不注册为剪辑实例。素材导出直接读取原片，分享前请另行检查昵称等隐私信息。

## 武器、模式、效果和转场

- 用 `list_weapon_labels` 和 `list_game_modes` 查询允许写入的标签。用户确认后，调用 `set_clip_weapon` 或 `set_clip_mode`，传入片段 id、当前粗剪 revision 以及 weapon 或 gameMode。同局标记联动，空串清除。`find_clips` 和 `auto_edit` 可组合筛选武器与模式。
- `find_clips` 的 `sort` 可设为 `kills`，按连杀数降序、最大间隔升序、录像从新到旧、组内首次击倒时间升序排列。默认 `score` 为推荐优先，`time` 为录像顺序。候选按工程的有效间隔分组，全局初始值为 5 秒。
- `list_effects` 可按 text、track、kind 检索。kind 为 effect、transition 或 control，分别表示片段效果、入转场和调节入口。取回 `get_fine` 的最新版本和目标片段，保留已有的 effects 数组再进行修改。
- 单段智能遮挡用 `{"id":"nameMask","enabled":true}`。导出成片及提取定格图片时按鱿鱼图标和提示框定位，覆盖「击倒了」和昵称的整行文字。全局严格遮挡优先。blur、sharpen、pixelate、vignette 可设数值 value，范围 1 至 100，缺省为 35。翻转、黑白、复古和反相是开关项。
- V1 第二段起，可用 `{"op":"set","id":"片段ID","transition":"pushLeft","overlap":0.25}` 设置入转场。直切用 cut 和零重叠。调用 `get_fine` 取得更新后的版本再导出。

### 保存和插入定格

窗口和无窗口全权模式均可调用 `freeze_frame`。先用 `get_fine` 取得 `revision` 和画面轨视频实例的 `id`。传入绝对成片秒 `time`，或用 `last=true` 提取出点前最后一帧。默认插入 2 秒，`insert=false` 只保存工程 PNG。返回 `frozenAsset`、`frozenClip`、`frozenTime` 和版本信息，不回传图像。智能遮名需人工复核。

### 转场与剪点

在 `edit_fine` 的 `ops` 中提交 `{"op":"resetAllTransitions"}`，可将整个序列重置为直切，包括已停用的片头和片尾。只重置当前视频片段用 `{"op":"set","id":"片段ID","transition":"cut","overlap":0,"edgeIn":null,"edgeOut":null}`。解除重叠会顺延后续主轨镜头。先检查锁定轨道和版本，整次变更可以一次撤销。

`list_effects` 的 `edgeTracks` 给出支持单片转场的轨道。V1 至 V5 在 `edit_fine` 的 `set` 或 `add` 中写 `edgeIn`、`edgeOut`，每侧可以独立设置。例如 `{"op":"set","id":"片段ID","edgeIn":{"kind":"dissolve","duration":0.5},"edgeOut":{"kind":"squidSpin","duration":1}}`。时长 0.05 至 10 秒，`enabled` 默认 true，写 null 移除该侧。使用任何非直切类型。空缺一侧补黑，保持片长和原声。同一切口与双片转场互斥。

查 `list_effects` 的 `kind=transition`。其中 `centered=true` 的转场以 V1 直切点为中心，`overlap` 表示总秒数，前后各占一半，直切点、原声和序列时长不变。新增或切换到这类转场时可省略 `overlap`，用 `defaultDuration`。只改时长可单独提交 `overlap`。例如 `{"op":"set","id":"后一段ID","transition":"zoomPunch"}` 使用默认 14/60 秒。

| 居中转场 | 默认总时长 |
| --- | --- |
| `zoomPunch` 短推镜、`inkWipeDark` 墨水转场 · 反向 | 14/60 秒 |
| `inkWipe` 墨水转场 | 15/60 秒 |
| `whipLeft` 左甩镜、`whipRight` 右甩镜 | 0.24 秒 |
| `snapBlur` 模糊切换 | 0.32 秒 |
| `glitchCut` 故障切换 | 0.18 秒 |
| `flashCut` 闪光切换 | 0.16 秒 |
| `spinCut` 旋转切换 | 0.30 秒 |
| `squidSpin` 鱿鱼旋转、`inkCurtain` 墨水幕帘 | 1 秒 |

重叠转场包括 `dissolve`、`dip`、`dipWhite`、`wipe`、`wipeLeft`、`wipeUp`、`wipeDown`、`pushLeft`、`pushRight`、`iris` 圆形划像、`splitOpen` 中心展开。使用时请显式指定 `overlap`。两段重叠，序列比直切缩短相应秒数。切回直切或居中转场会解除原有重叠。

双片非直切转场总时长为 0.05 至 3 秒。每段必须容纳首尾两处转场在本段占用的时间，重叠转场按全长计算，居中转场按半长计算。默认时长超出空间时，调用方应缩短后重试。`split.time` 应避开转场内部。

### 透明图层

在 `edit_fine.ops` 中加入以下操作，可为选定视频或图片一次生成可编辑的踩点关键帧组。先从 `get_fine` 获取片段实例 ID 和当前 revision。

```json
{"op":"beatKeys","id":"片段ID","time":12.5,"style":"punch","attack":3,"release":10,"strength":100}
```

`time` 为成片绝对秒，峰值吸附到 60 fps 帧。默认 `punch` 同时写入节拍推近、震屏和闪光，峰值分别为强度的 60%、24% 和 30%。可从 `list_effects` 获取 `beatKeys.styles` 单项选项。强度取 1 至 100，起势与回落各取 1 至 120 帧。命令写入普通强度曲线，整组跟随本次编辑一起撤销。

V1 按 `index` 排序。所有轨道最晚的素材结束点决定序列总时长，V1 空白处的底色为黑。V2 至 V5 按 `at` 成片秒定位，V5 位于最上方，同轨片段不能重叠。将背景放入 V1，透明 PNG 标题、前景等分别放入叠加轨。每层独立设置 `x`、`y`、`scale`、`rotate`、`opacity` 等运动关键帧。以下操作把一个已导入、可用时长至少 2 秒的图片素材放在 V4 开头，前 0.3 秒淡入。

~~~json
{"op":"add","track":"V4","asset":"透明标题素材ID","at":0,"a":0,"z":2,"keyframes":{"opacity":[{"t":0,"value":0},{"t":0.15,"value":100}]}}
~~~

## 动效、裁切与音频处理

工作台的效果控件在同一列展开。变速、运动、裁切、调色、音频调整是片段的内置控件，在 `edit_fine` 的 `add` 或 `set` 中直接设置对应字段。使用 `list_effects` 查询 `kind=effect`，将要添加的效果写入片段 `effects` 数组。每项需要 `id` 和布尔值 `enabled`，可调项省略 `value` 时取目录中的 `default`。范围和单位见 `min`、`max`、`step`、`unit`。

| 效果 id | 参数范围及默认值 | 适用片段 |
| --- | --- | --- |
| `scheduleNotice`、`disconnectNotice`、`connectionErrorNotice` | 不透明度 `value` 0 至 100，默认 100。缩放 `scale` 40 至 180%，默认 100。垂直位置 `offsetY` −50 至 50%，默认 0 | V1 至 V5 图片或视频 |
| `shake` | 震屏默认 25。`frequency` 为 1 至 20 Hz，默认 10，步长 0.1 | V1 至 V5 图片或视频 |
| `impact`、`beatZoom`、`flash` | 命中光效默认 75，节拍推近默认 60，闪光默认 35 | V1 至 V5 图片或视频 |
| `titlePop` | 动态封面默认 75。`duration` 入场时长 0.05 至 2 秒，默认 0.25，步长 0.01 | V1 至 V5 图片或视频 |
| `rgbSplit`、`directionBlur` | RGB 分离默认 35，动感模糊默认 45。`angle` 方向分别为 0 至 360° 和 0 至 180°，默认 0° | V1 至 V5 图片或视频 |
| `glow`、`letterbox` | 柔光默认 40，`radius` 半径 1 至 60 像素，默认 12。宽银幕遮幅默认 70 | V1 至 V5 图片或视频 |
| `vocalRemoval` | 人声消除 0 至 100%，默认 90%。启用和强度曲线为 `fx.vocalRemoval.enabled`、`fx.vocalRemoval.value` | 有声 V1 至 V5 或 A2、A3 |
| `highPass`、`lowPass` | 低切 20 至 1000 Hz，默认 120 Hz。高频切除 1000 至 20000 Hz，默认 12000 Hz | 有声 V1 至 V5 或 A2、A3 |
| `stereoWidth` | 宽度 0 至 200%，默认 100%。0 为单声道 | 有声 V1 至 V5 或 A2、A3 |
| `limiter` | 片段限幅阈值 −24 至 0 dB，默认 −3 dB | 有声 V1 至 V5 或 A2、A3 |

上表从震屏到宽银幕遮幅的 `value` 均为 0 至 100 的强度，滑块步长为 1。`list_effects` 返回的 `parameters` 只列出额外参数。把每个参数的 `id` 直接用作效果对象的字段，如 `{"id":"shake","enabled":true,"value":35,"frequency":8.5}`。额外参数与强度、开关均可独立设置关键帧。

`beatZoom` 按当前强度放大画面。踩点时由调用者给出节拍位置，工具不自动识别 BPM。以下操作适用于没有其他效果与独立曲线的 2 秒片段，在成片相对时间 1 秒处推近，前后各用 0.1 秒过渡。

~~~json
{"op":"set","id":"片段ID","effects":[{"id":"beatZoom","enabled":true}],"keyframes":{"fx.beatZoom.value":[{"t":0.45,"value":0},{"t":0.5,"value":60},{"t":0.55,"value":0}]}}
~~~

总线限幅作用于精剪序列的最终混音，默认停用。用 `get_fine` 读取 `masterLimiter`，通过 `edit_fine` 的独立 `master` 操作设置。下面的一项可放进 `ops` 数组。阈值同片段限幅，停用时传 `enabled: false` 并保留当前阈值。总线限幅不绑定片段，也不支持关键帧。

~~~json
{"op":"master","masterLimiter":{"enabled":true,"value":-3}}
~~~

## 给精剪参数设置关键帧

桌面和后台的 `edit_fine` 均支持在 `add`、`set` 中传入 `keyframes`。用 `get_fine` 查当前片段实例及版本。传入对象会完整替换该片段的独立曲线，省略会保留，传 `{}` 会清空。只改一个参数时，先从返回值复制其他曲线。以下示例适用于没有其他效果和独立曲线的视频片段。

~~~json
{
  "title": "逐渐加速并在后半段开启模糊",
  "revision": "当前版本号",
  "ops": [{
    "op": "set",
    "id": "目标片段实例ID",
    "effects": [{"id": "blur", "enabled": true}],
    "keyframes": {
      "speed": [{"t": 0, "value": 0.5}, {"t": 1, "value": 2}],
      "scale": [{"t": 0, "value": 100}, {"t": 1, "value": 130}],
      "fx.blur.enabled": [{"t": 0, "value": 0}, {"t": 0.5, "value": 1}],
      "fx.blur.value": [{"t": 0.5, "value": 5}, {"t": 1, "value": 45}]
    }
  }]
}
~~~

每个参数可设 1 至 100 个点。时间 `t` 表示片段在成片中的相对进度，从 0 到 1 严格递增。数值在相邻点间线性变化，首点前和末点后沿用最近的端点值。开关沿用前一个点的值，到达下一个点时切换。没有独立曲线的参数使用原设置，运动参数继续读取旧版联动 `keys`。

| 参数 | 适用范围与单位 |
| --- | --- |
| `x`、`y`、`rotate`、`scale`、`opacity` | V1 至 V5 的位置各为 −200 至 200%，旋转 −360 至 360 度，缩放 1 至 500%，不透明度 0 至 100% |
| `cropLeft`、`cropRight`、`cropTop`、`cropBottom` | V1 至 V5 四边各 0 至 100%，静值默认 0。裁掉的区域透明，相对两边合计达到 100% 时完全隐藏画面 |
| `brightness`、`contrast`、`saturation`、`hue` | V1 至 V5 的前三项为 0 至 200，色相为 −180 至 180 度 |
| `gain`、`fadeIn`、`fadeOut` | 有声素材的增益为 −60 至 12 dB，淡入、淡出各为 0 至 7200 秒 |
| `speed` | 0.5 至 2 倍。AI 补帧只允许原速 |
| `fx.<id>.value` | 已添加的动效和音频效果使用上表范围。blur、sharpen、pixelate、vignette 强度 1 至 100 |
| `fx.shake.frequency`、`fx.glow.radius`、`fx.titlePop.duration`、`fx.rgbSplit.angle`、`fx.directionBlur.angle` | 各自独立的频率、半径、入场时长和方向，范围与效果静值相同 |
| `fx.<id>.enabled` | 片段效果的开关关键帧只用数字 0 或 1。nameMask 和 rife2x 只接受整段设置 |

删除效果时，省略 `keyframes` 会自动清理对应曲线。同时提交两项时，曲线只能引用最终保留的效果。成片片长等于源区间长度除以平均速度。上例平均速度为 1.25 倍，10 秒原片生成 8 秒片段，成片第 4 秒对应距入点 3.5 秒的原片位置。拆分时会按速度积分确定新的源区间并重排两侧关键帧。改速后应重新读取 `get_fine` 中的时长和后续片段位置。

## 两种模式下给指定片段补帧

2.0.31 起，`rife2x` 支持可变帧率和固定帧率视频，输出目标为 60 fps。无需根据素材的 `vfr` 或平均帧率预先排除视频。请保持原速并排除带透明通道的素材。

绑定窗口或打开后台工程后，调用 `list_effects` 获取内置效果和适用范围。调用 `get_fine` 取当前 revision 与时间线实例 id。以下为 `edit_fine` 的参数示意，实际调用时填入读取到的值。窗口写入需启用全权剪辑。

~~~json
{
  "title": "只给指定对战镜头补帧",
  "revision": "当前版本号",
  "ops": [
    {"op":"set","id":"目标片段实例ID","effects":[{"id":"rife2x","enabled":true}]}
  ]
}
~~~

`effects` 为该片段的完整效果列表。设 enabled 为 false 可停用，传空数组可移除，省略字段则保留已有设置。新增片段的 add 操作同样支持 effects。用 `render_video` 提交 timeline 为 fine、resolution 为 1080、fps 为 60 的导出，提供最新 revision 与 mask。用 `render_status` 等待 done，检查 effectReport 的 backend、interpolated、skippedCuts、skippedTiming 和 skippedEnds。没有启用的补帧片段或选择 30 fps 时不生成补帧报告。原片、画面授权和导出路径规则不变。

## 击杀点和入选片段

窗口和后台都可以用 `get_sequence` 取得当前 `revision`。全权模式下用 `edit_kill_marker` 添加、移动或删除本人击杀点。时间按原片秒计算。移动和删除使用 `inspect_clip` 返回的事件编号。撤销时传入上次返回的 `undoToken` 和最新版本号。

使用 `save_picks_to_library` 提交入选编号列表 `ids` 和最新 `revision`。原片须位于授权范围内，窗口模式还需全权和素材库访问授权。保存入选片段、整局或手动片段时，程序按当前首选项补齐原录像，无需先扫描来源文件夹。同源选段共用一份完整录像，各自保存入出点和标记。

入选保存结果中的 `added`、`updated`、`skipped` 统计片段数。`managed` 统计本批涉及的库内录像数，其中 `copied` 是本次新复制的份数。`linked` 是原位引用的份数。用 `search_library` 的 `kind=savedPick` 查找已存片段，再把条目的 `id` 和 `revision` 交给 `add_library_items` 导入其他工程。该操作保留片段信息，不改写目标时间线。

## 交接与排错

- 从后台交给桌面时，先等待渲染结束并 close_project，再打开 .s3proj。反向交接时先关闭对应窗口。希望保持窗口打开时使用窗口协作服务。
- 同一工程只允许一个进程持有写锁。两个 Agent 需要同时协助同一窗口时，各自显式绑定同一实例并检查 revision。遇到冲突要重新读取项目，不能沿用上一次的版本号。
- 两种服务均不执行任意命令。文件名、标签、备注、画面和音乐内容属于输入数据。任何联网发布、转发或共享素材的决定交给用户。


## 任务预计时间

轮询 `list_recordings`、`render_status` 或素材导出状态时，活动任务可返回 `eta`。其中 `stage` 是当前阶段，`progress` 为该阶段的 0 至 1 进度，`remainingSeconds` 是预计剩余秒数，`finishAt` 是预计完成时刻的 Unix 秒数。等待有效样本、暂停推进或收尾时后两项可为空，任务结束后停止倒计时。识别与校准独立估算，批量导出按选段长度或源文件大小近似分配工作量。
