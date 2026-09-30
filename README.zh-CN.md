<div align="center">

<img src="swiftcut/assets/icon_128.png" width="96" alt="SwiftCut">

# SwiftCut

**一款快速的原生桌面工具，用于视频与图片的裁剪、变速和压缩。**

逐帧精确预览 · 多片段剪辑 · 基于 FFmpeg 导出 · 界面永不卡顿

Python 3.10+ · PyQt6 · OpenCV · FFmpeg · MIT

[English](README.md) · **简体中文**

</div>

---

## 功能一览

| | |
|---|---|
| **速度控制** | 预设倍率（0.5× / 1× / 2× / 4× / 8×），以及 0.1×–20× 的自由滑杆与数值输入框。音频可选择重采样以保持音调自然、直接静音，或让音调随速度变化以获得经典的加速变声效果。**预览与导出使用同一倍率**——设定后点击“播放”，预览即按该速度播放。 |
| **视频压缩** | 可选择编码器——**H.264、H.265/HEVC、VP9、AV1 或 MPEG-4**——SwiftCut 会显示*该编码器自身的*画质刻度与速度选项。另有分辨率缩放（原始 / 1080p / 720p / 480p），以及按编码器分别调校的三档平衡预设——*网络快速*、*均衡*、*存档画质*。 |
| **图片压缩** | 批量压缩 PNG / JPG / WebP，支持目标质量、最大宽度缩放、移除元数据，以及格式转换（例如把臃肿的 PNG 转为优化后的 WebP）。 |
| **多片段剪辑** | 在同一个视频上标记任意多个 `[入点, 出点]` 区间，可直接拖动片段边缘与主体，然后分别导出为 `clip_01.mp4`、`clip_02.mp4`……**或**拼接为一个文件。 |
| **逐帧模式** | 使用 `←` / `→`（或界面按钮）精确逐帧移动，空格键播放/暂停，并可将当前画面导出为无损 PNG 或质量 95 的 JPG，文件名自动带上时间戳，如 `snapshot_00-01-24-12.png`。 |
| **多语言界面** | 内置英文与简体中文，可在 **语言** 菜单中即时切换，无需重启；选择会被记住，下次启动自动沿用。 |

所有耗时操作都在后台线程中执行，配有实时进度条与终端风格日志，界面在编码过程中不会冻结。

---

## 界面布局

![SwiftCut 工作区](swiftcut/assets/screenshot.png)

三区式工作台，全部功能集中在一屏内——你与素材之间没有任何弹窗阻隔：

* **上方 / 中央 —— 操作台。** 打开按钮、拖拽区域与视频预览画布，正下方紧跟播放控制：
  `|<`、`< 1f`、`播放`、`1f >`、`>|`，毫秒级时间码、当前帧计数，以及带 PNG/JPG
  选择的一键存帧按钮。
* **下方 —— 时间轴。** 每个已标记的 `[入点, 出点]` 区间都绘制为带可拖动边缘手柄的
  彩色方块，配有刻度尺与播放头。片段管理按钮就在其下方：*在播放头处添加片段*、
  *设为入点*、*设为出点*、*删除选中片段*、*全部清除*。
* **右侧 —— 设置卡片。** 可折叠分组：速度倍率、压缩与画质（**视频** 与 **图片**
  两个标签页）、导出模式、输出。
* **状态栏与处理日志。** 显示每项任务实际执行的 FFmpeg 命令、生成的文件、实时进度条与取消按钮。

顶部徽标会显示检测到的 FFmpeg 版本（找到为绿色，未找到为红色），日志中会记录所选用的
二进制文件与视频编码器。

> 截图为英文界面。切换到中文后，所有文字会立即变为中文。

---

## 安装

### 1. Python 依赖

```bash
git clone <你的仓库地址> SwiftCut
cd SwiftCut

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. FFmpeg（导出功能必需）

FFmpeg **不是** pip 包，需要单独安装二进制程序，并确保 `ffmpeg` 与 `ffprobe`
在系统 `PATH` 中：

| 平台 | 命令 |
|---|---|
| Windows | `winget install Gyan.FFmpeg`（或 `choco install ffmpeg-full`） |
| macOS | `brew install ffmpeg` |
| Debian / Ubuntu | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` |
| Arch | `sudo pacman -S ffmpeg` |

即使 `PATH` 尚未刷新，SwiftCut 也会自动查找 Windows 上的常见安装位置
（`C:\ffmpeg\bin`、`%LOCALAPPDATA%\Programs\ffmpeg\bin`、Chocolatey、WinGet Links、Scoop shims）。

<details>
<summary><b>没有 winget，也没有管理员权限？</b></summary>

Chocolatey 需要提权，而 winget 并非每台机器都有。下面的方式完全安装在用户目录下，
不会弹出管理员授权：

```powershell
$zip = "$env:TEMP\ffmpeg.zip"
$dest = "$env:LOCALAPPDATA\Programs\ffmpeg"

Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" `
                  -OutFile $zip -UseBasicParsing
Expand-Archive $zip "$env:TEMP\ffmpeg_extract" -Force
$inner = (Get-ChildItem "$env:TEMP\ffmpeg_extract" -Directory)[0].FullName
New-Item -ItemType Directory $dest -Force | Out-Null
Copy-Item "$inner\*" $dest -Recurse -Force

# 追加到*用户* PATH（持久生效，无需管理员权限）
$p = [Environment]::GetEnvironmentVariable('Path','User')
[Environment]::SetEnvironmentVariable('Path', "$p;$dest\bin", 'User')
```

完成后请打开一个新的终端以加载 `PATH`——不过即使不打开，SwiftCut 也能在该位置找到它。

</details>

如果没有 FFmpeg，SwiftCut 依然可以启动——顶部徽标会提示，并弹出安装说明——你仍然能够
预览视频、逐帧浏览和保存截图，只有导出功能会被禁用。

> **建议使用完整版。** 精简版 / LGPL 版 FFmpeg 不含 `libx264`。SwiftCut 会检测当前版本
> 实际支持的编码器，将缺失的显示为灰色，并默认选用可用的最佳编码器——详见
> [选择编码器](#选择编码器)。

### 3. 运行

```bash
python main.py                 # 空白启动
python main.py clip.mp4        # 启动时直接打开某个视频
python -m swiftcut             # 等效写法
```

---

## 选择编码器

在 **压缩与画质 → 视频 → 视频编码** 中选择编码器。不同编码器的参数"方言"各不相同，
下方的控件会随之切换，而不是假装一套刻度适用于所有编码器：

| 编码格式 | 编码器 | 画质 | 速度控制 | 封装格式 | 音频 |
|---|---|---|---|---|---|
| H.264 / AVC *（默认）* | `libx264` | CRF 18–32 | `-preset` ultrafast … veryslow | .mp4 .mkv .mov | AAC |
| H.265 / HEVC | `libx265` | CRF 20–38 | `-preset` ultrafast … veryslow | .mp4 .mkv .mov | AAC |
| AV1 | `libsvtav1` | CRF 15–50 | `-preset` 12 … 4 | .mp4 .mkv .webm | AAC / Opus |
| AV1 | `libaom-av1` | CRF 15–50 | `-cpu-used` 6 … 4 | .mp4 .mkv .webm | AAC / Opus |
| VP9 | `libvpx-vp9` | CRF 15–50 | `-cpu-used` 4 … 0 | .webm .mkv .mp4 | Opus / AAC |
| MPEG-4 Part 2 | `mpeg4` | q:v 2–15 | *（无）* | .mp4 .mkv .mov | AAC |

速度选项按从快到慢排列。在所有刻度上，画质数值越低，画质越好。

* **所见即所得。** 滑杆显示的是编码器的原生数值，不会在背后做任何换算。由于同样是
  CRF 23，对 x264 和 VP9 的含义完全不同，切换编码器时自定义数值**不会**沿用，
  而是从新编码器的*均衡*预设重新开始。
* **只提供真实有效的选项。** 速度列表在 FFmpeg 9.0.1 上实测过，只保留确实逐级变慢的档位：
  libvpx 的 `cpu-used 5` 实测反而*比 4 更慢*，libaom 的 `7`/`8` 在高画质模式下与 `6`
  速度相同，因此都没有提供。
* **预设经过跨编码器校准。** 在一段 720p 测试视频上，*网络快速*、*均衡*、*存档画质*
  在各编码器间都落在相同的 SSIM 区间（约 0.985–0.994 / 0.992–0.997 / 0.997–0.999）。
* **封装格式与音频随编码自动调整。** H.264 不能封装进 WebM，因此不会提供该选项；
  选择 VP9 会切换到 WebM，并按格式要求把音频改为 Opus。若你手动选过封装格式，
  只要新编码器支持，就会保留你的选择。
* **HEVC 可在苹果设备上播放**——MP4/MOV 输出会打上 `hvc1` 标记，拼接（流拷贝）后同样保留。
* 当前 FFmpeg 缺少的编码器会显示为灰色，方便你了解完整版能额外提供哪些选项。

---

## 切换界面语言

在菜单栏选择 **语言 / Language**，点击 **English** 或 **简体中文** 即可。界面会
立即切换，无需重启；你的选择会保存在 `QSettings` 中，下次启动时自动沿用。

首次启动时，SwiftCut 会读取系统区域设置：中文系统（`zh_CN`、`zh_TW`、`zh_HK`）
自动使用简体中文，其余默认英文。

新增语言只需在 `swiftcut/ui/i18n.py` 中增加一份字典，并在 `LANGUAGES` 里登记，
无需 `.ts` / `.qm` 文件，也不需要额外的构建步骤。

> 处理日志中的部分内容（FFmpeg 命令本身、编码器输出）始终保持英文——它们是
> 技术输出，而非界面文案。

---

## 双击启动

如果你不想使用命令行，SwiftCut 提供了会自动完成首次配置的启动器。

### 零构建方案

直接双击 **`SwiftCut.bat`**，无需任何构建步骤。首次运行时它会查找你的 Python、
创建独立的 `.venv`、安装 `requirements.txt`、在缺少 FFmpeg 时询问是否下载，
然后启动程序，全程显示一个小巧的进度窗口。之后每次启动都会跳过这些步骤，
直接打开程序，不会有窗口闪烁。

### 构建 `SwiftCut.exe`

```bash
python build_exe.py                          # 约 12 MB 启动器（默认）
python build_exe.py --bundled                # 约 245 MB 完全自包含程序
python build_exe.py --bundled --with-ffmpeg  # 约 440 MB，内置 FFmpeg
```

| | `--launcher`（默认） | `--bundled` |
|---|---|---|
| 体积 | 约 12 MB | 约 245 MB（含 FFmpeg 约 440 MB） |
| 目标机器需要 Python？ | **需要**，3.10+ | **不需要**，什么都不用装 |
| 首次运行 | 创建 `.venv` 并安装依赖（约 20 秒） | 直接启动 |
| 之后运行 | 瞬时 | 瞬时 |
| 能否反映你改动的代码 | **能**——它直接运行源码目录 | 不能，需要重新构建 |
| 适用场景 | 自己的机器、开发者 | 分发给他人 |

**该选哪个？** 如果目标电脑没有 Python，就必须使用 `--bundled`——启动器需要一个
Python 解释器才能完成引导。构建仍然在装有 Python 的机器上进行，之后把生成的
`dist/SwiftCut` 整个文件夹拷贝过去即可。

`--with-ffmpeg` 会把本机的 `ffmpeg.exe` 与 `ffprobe.exe` 一并打包。打包后的程序
会**优先**查找自身目录下的这两个文件，再去查 `PATH`，因此在一台什么都没装的电脑上
也能正常导出。不加该参数可以省下约 195 MB，但程序会提示用户自行安装 FFmpeg。

启动器模式会生成单个 `SwiftCut.exe` 并复制到项目根目录；自包含模式会生成
`dist/SwiftCut/` 文件夹——请整个文件夹一起分发，其中的 `SwiftCut.exe` 是入口。
加上 `--onefile` 可得到单文件版本（每次启动都要自解压，速度较慢），
加上 `--console` 可保留终端窗口便于排查问题。

打包后的程序没有控制台，若出现问题可运行 `SwiftCut.exe --diagnostics`，
它会在可执行文件旁生成 `swiftcut-diagnostics.txt`，列出检测到的 FFmpeg、
编码器、OpenCV 与 Qt 版本。

> 每当 `requirements.txt` 发生变化，启动器都会自动重新安装依赖——它会把该文件的
> 哈希值记录在虚拟环境中——因此拉取了新增依赖的更新后可以直接使用。如果程序启动失败，
> 它会显示真实的错误信息，而不是毫无反应。

---

## 键盘快捷键

| 按键 | 功能 |
|---|---|
| `空格` | 播放 / 暂停 |
| `←` / `→` | 后退 / 前进一帧 |
| `Shift` + `←` / `→` | 前进 / 后退 10 帧 |
| `Ctrl` + `←` / `→` | 前进 / 后退一秒 |
| `Home` / `End` | 第一帧 / 最后一帧 |
| `S` | 保存当前画面 |
| `A` | 在播放头处添加片段 |
| `I` / `O` | 将选中片段的入点 / 出点设为播放头位置 |
| `Delete` | 删除选中的片段 |
| `Ctrl` + `O` | 打开视频 |
| `Ctrl` + `E` | 导出 |

**时间轴鼠标操作：** 在空白轨道或刻度尺上拖动可拖动播放头 · 拖动片段主体可整体移动 ·
拖动左右手柄可调整该侧边界 · 在空白轨道上双击可直接新建片段。所有编辑都会对齐到帧边界，
且边界会自动吸附到播放头与相邻片段的边缘。

---

## 项目结构

```text
SwiftCut/
├── swiftcut/
│   ├── core/
│   │   ├── ffmpeg_engine.py   # 查找二进制、探测媒体、构造命令、后台 QThread
│   │   └── frame_reader.py    # 逐帧精确读取 + 后台解码线程
│   ├── ui/
│   │   ├── main_window.py     # 三区工作台的组装与全部信号连接
│   │   ├── timeline.py        # 自绘的多片段可拖动时间轴控件
│   │   ├── widgets.py         # 可折叠卡片、视频画布、滑杆行
│   │   ├── i18n.py            # 翻译表与语言切换运行时
│   │   └── styles.py          # 深色 QSS 主题 + 颜色变量
│   └── assets/                # 程序图标
├── tests/
│   ├── test_engine.py         # 针对命令构造器的纯函数测试
│   ├── test_encoders.py       # 各编码器的参数、取值范围与封装格式
│   └── test_i18n.py           # 翻译表完整性检查
├── main.py                    # 程序入口
├── launcher.py                # 首次运行引导器（仅用标准库）
├── build_exe.py               # PyInstaller 构建：启动器或自包含程序
├── SwiftCut.bat               # 双击启动，无需构建
├── requirements.txt
├── README.md
└── README.zh-CN.md
```

---

## 实现原理

### 不在 Python 循环里做逐帧编码

导出过程中 Python 从不接触像素。每一项操作都由 `core/ffmpeg_engine.py` 中的小型
**纯函数**（`build_clip_task`、`build_concat_task`、`build_export_plan`）转换为
FFmpeg 参数列表，返回一个 `EncodeTask`。后台线程只负责执行这些任务并解析进度。
由于命令构造与执行彻底分离，整套命令逻辑无需启动任何进程即可单元测试——参见
`tests/test_engine.py`。

裁剪 + 变速 + 缩放 + 画质的组合会被合并为**每个片段一次** FFmpeg 调用：

```bash
ffmpeg -ss 12.400 -t 5.000 -i clip.mp4 \
       -vf "scale=-2:720,setpts=0.500000*PTS" -af "atempo=2" \
       -c:v libx264 -crf 23 -preset medium -pix_fmt yuv420p \
       -c:a aac -b:a 192k -movflags +faststart clip_01.mp4
```

`-ss` / `-t` 位于 `-i` **之前**，这样 FFmpeg 会在输入侧定位，解码的数据量大大减少。
`atempo` 只接受 0.5–2.0，因此 8× 会被拆解为 `atempo=2,atempo=2,atempo=2`
（见 `atempo_chain`）；`scale=-2:H` 在保持宽高比的同时保证宽度为偶数，以满足 `yuv420p`。

**拼接** 会先用完全相同的参数把每个片段编码为临时文件，再通过 concat 解复用器与
`-c copy` 合并——这是无损的流拷贝，而非二次编码。临时文件随后会被删除，失败时同样清理。

### 逐帧精确定位

`cv2.VideoCapture` 的 `POS_FRAMES` 定位在长 GOP 编码上只是近似值，这正是许多
逐帧工具会产生偏移的原因。`FrameReader` 的处理方式是：

* 小幅向前跳转直接顺序解码（比定位更划算）；
* 真正的定位会被**校验**——读回采集器的实际位置，再向前解码到精确目标帧；
* 若容器定位越过了目标，则带回退量重新定位，实在不行就回到开头顺序前进。

已通过随机跳转、连续 60 帧步进，以及最容易出现偏移的**逐帧后退**场景验证。

### 界面永不阻塞

解码在 `DecoderThread` 中进行（独立的 `QThread`，用条件变量响应定位/播放请求），
编码则在 `FFmpegWorker` / `ImageBatchWorker` 中进行。帧以深拷贝的 `QImage` 形式跨线程传递——
深拷贝至关重要，因为底层的 numpy 缓冲区会被下一次 `read()` 复用。进度来自 FFmpeg 的
`-progress pipe:1` 输出流，被解析为整个任务的 0–100 进度值；点击“取消”会终止正在运行的
子进程并删除未完成的输出文件。

### 界面语言

`swiftcut/ui/i18n.py` 中每种语言对应一份字典，通过稳定的语义键查找。界面控件在创建时
就登记到翻译表中，因此切换语言时可以就地重新应用全部文案，无需重启或重建布局。
下拉框中保存的是**与语言无关的数据值**（例如音频模式存的是 `resample`，
分辨率存的是 `720`），所以无论界面显示哪种语言，导出结果都完全一致。

---

## 已知限制

* **预览没有声音。** OpenCV 只解码视频，这是换取逐帧精确定位的代价。导出的文件会
  完整保留音频（并同步变速）。
* **导出需要 FFmpeg**；预览与截图则不需要。
* **PNG 的“质量”** 控制的是调色板量化，因为 PNG 本身是无损格式——这也是让 PNG
  明显变小的唯一方式。JPEG 与 WebP 则直接把该数值用作编码质量。
* 片段之间可以重叠；无论如何，导出时都会按起始时间排序。
* **SVT-AV1 尚未实测。** `libsvtav1` 的配置依据 FFmpeg 文档中的参数（数字形式的
  `-preset`、CRF 1–63）编写，但开发所用的 FFmpeg 版本不含 SVT-AV1，因此从未实际运行过。
* 处理日志与 FFmpeg 的输出始终为英文。

---

## 开发

```bash
pip install pytest
pytest -q            # 115 项测试，无需 FFmpeg，也无需图形界面
```

测试覆盖命令构造器、各编码器配置以及翻译表——全部是纯函数，运行时间远小于一秒，
既不需要 FFmpeg 也不需要显示服务器。

### 改用 PySide6

移植是机械式的：`PyQt6` → `PySide6`、`pyqtSignal` → `Signal`、`pyqtSlot` → `Slot`，
以及 `QAction` 与若干枚举的导入位置略有不同。核心模块只用到 Qt 的 `QThread` 与
`pyqtSignal`，因此大部分改动都集中在 `ui/` 目录。

---

## 许可证

MIT。
