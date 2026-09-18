<div align="center">

<img src="swiftcut/assets/icon_128.png" width="96" alt="SwiftCut">

# SwiftCut

**A fast, native desktop workbench for trimming, retiming and compressing video and images.**

Frame-accurate preview · multi-segment cutting · FFmpeg-powered export · never blocks the UI

Python 3.10+ · PyQt6 · OpenCV · FFmpeg · MIT

</div>

---

## What it does

| | |
|---|---|
| **Speed control** | Presets (0.5× / 1× / 2× / 4× / 8×) plus a free 0.1×–10× slider and spin box. Audio can be resampled to keep its pitch natural, muted outright, or pitch-shifted with the speed for the classic sped-up effect. |
| **Video compression** | Resolution scaling (Original / 1080p / 720p / 480p), a CRF slider (18–32) and balance presets — *Web Fast*, *Balanced*, *Archival Quality* — plus direct control of the encoder preset. |
| **Image compression** | Batch-compress PNG / JPG / WebP with a quality target, max-width downscaling, metadata stripping and format conversion (e.g. bloated PNG → optimised WebP). |
| **Multi-segment trimming** | Mark any number of `[in, out]` ranges on one clip, drag their edges and bodies on an interactive timeline, then export each as its own `clip_01.mp4`, `clip_02.mp4`… **or** stitch them all into one file. |
| **Frame mode** | Step exactly one frame at a time with `←` / `→` (or the transport buttons), play/pause with `Space`, and export the displayed frame as a lossless PNG or a quality-95 JPG with an auto-generated `snapshot_00-01-24-12.png` timestamp name. |

Everything heavy runs on a background thread behind a live progress bar and a terminal-style log, so the window never freezes mid-encode.

---

## Layout

![The SwiftCut workspace on first launch](swiftcut/assets/screenshot.png)

A three-zone workspace, all on one screen — no modal dialogs between you and the
footage:

* **Top / centre — the stage.** Open button, drag-and-drop target and the video
  preview canvas, with transport controls directly beneath it: `|<`, `< 1f`,
  `Play`, `1f >`, `>|`, a millisecond timecode readout, the current frame
  counter, and a one-click frame export with a PNG/JPG picker.
* **Bottom — the timeline.** Every marked `[in, out]` range drawn as a coloured
  box with draggable edge handles, a ruler, and the playhead. Segment management
  sits right below it: *Add Segment at Playhead*, *Set In*, *Set Out*, *Delete
  Selected*, *Clear All*.
* **Right — settings cards.** Collapsible groups for Speed Multiplier,
  Compression & Quality (with separate **Video** and **Images** tabs), Export
  Mode and Output.
* **Status bar and process log.** The exact FFmpeg command for every task, the
  files it produced, a live progress bar and a Cancel button.

The header badge reports the detected FFmpeg build (green when found, red when
not), and the log records which binary and video encoder were selected.

---

## Install

### 1. Python dependencies

```bash
git clone <your-fork> SwiftCut
cd SwiftCut

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. FFmpeg (required for exporting)

FFmpeg is **not** a pip package — install the binary and make sure `ffmpeg` and
`ffprobe` are on your `PATH`:

| Platform | Command |
|---|---|
| Windows | `winget install Gyan.FFmpeg` *(or `choco install ffmpeg-full`)* |
| macOS | `brew install ffmpeg` |
| Debian / Ubuntu | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` |
| Arch | `sudo pacman -S ffmpeg` |

SwiftCut also looks in the usual Windows install locations (`C:\ffmpeg\bin`,
`%LOCALAPPDATA%\Programs\ffmpeg\bin`, Chocolatey, WinGet Links, Scoop shims)
when `PATH` has not been refreshed yet.

<details>
<summary><b>No winget, and no administrator rights?</b></summary>

Chocolatey needs elevation and winget is not on every machine. This installs
FFmpeg entirely inside your user profile — no admin prompt:

```powershell
$zip = "$env:TEMP\ffmpeg.zip"
$dest = "$env:LOCALAPPDATA\Programs\ffmpeg"

Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" `
                  -OutFile $zip -UseBasicParsing
Expand-Archive $zip "$env:TEMP\ffmpeg_extract" -Force
$inner = (Get-ChildItem "$env:TEMP\ffmpeg_extract" -Directory)[0].FullName
New-Item -ItemType Directory $dest -Force | Out-Null
Copy-Item "$inner\*" $dest -Recurse -Force

# Append to the *user* PATH (persistent, no admin needed)
$p = [Environment]::GetEnvironmentVariable('Path','User')
[Environment]::SetEnvironmentVariable('Path', "$p;$dest\bin", 'User')
```

Open a new terminal afterwards so `PATH` is picked up — though SwiftCut will
find it in that location even before you do.

</details>

If FFmpeg is missing, SwiftCut still opens — it says so in the header badge and
shows install instructions — and you can preview, step frames and save
snapshots. Only exporting is disabled.

> **Prefer a full build.** Minimal / LGPL FFmpeg builds ship without `libx264`.
> SwiftCut detects this, falls back to the best encoder your build has, maps the
> CRF slider onto `-q:v`, and says so in the log — but file sizes will be worse.

### 3. Run

```bash
python main.py                 # empty
python main.py clip.mp4        # open a clip straight away
python -m swiftcut             # equivalent
```

---

## Double-click to start

If you would rather not touch a terminal, SwiftCut ships a launcher that sets
everything up by itself the first time it runs.

### The zero-build option

Double-click **`SwiftCut.bat`**. That's it — no build step, nothing to install
first. On the very first run it finds your Python, creates a private `.venv`,
installs `requirements.txt`, offers to download FFmpeg if it is missing, and
starts the app, showing a small progress window throughout. Every later launch
skips all of that and opens the app directly, with no window flash.

### Building `SwiftCut.exe`

```bash
python build_exe.py                          # ~12 MB launcher (default)
python build_exe.py --bundled                # ~245 MB self-contained app
python build_exe.py --bundled --with-ffmpeg  # ~440 MB, FFmpeg included
```

| | `--launcher` (default) | `--bundled` |
|---|---|---|
| Size | ~12 MB | ~245 MB (~440 MB with FFmpeg) |
| Needs Python installed? | **Yes**, 3.10+ | **No** — nothing at all |
| First run | creates `.venv`, installs dependencies (~20 s) | starts immediately |
| Later runs | instant | instant |
| Picks up your code edits | **Yes** — it runs the source tree | No — rebuild to update |
| Best for | your own machine, developers | releasing to other people |

**Which one?** If the target PC has no Python, you need `--bundled` — the
launcher cannot bootstrap without an interpreter to bootstrap *from*. You still
build it on a machine that has Python, then copy the finished `dist/SwiftCut`
folder across.

`--with-ffmpeg` copies this machine's `ffmpeg.exe` and `ffprobe.exe` into the
build. A packaged app looks for those next to itself **before** consulting
`PATH`, so exporting works on a PC with nothing installed at all. Leave the flag
off to save ~195 MB, and the app will ask the user to install FFmpeg instead.

The launcher build writes a single `SwiftCut.exe` and copies it next to the
project. The bundled build produces a `dist/SwiftCut/` folder — ship the whole
folder; `SwiftCut.exe` inside it is the entry point. Add `--onefile` for one
portable file (slower to start, since it unpacks itself each time), or
`--console` to keep a terminal open for debugging.

Packaged builds have no console, so if something goes wrong run
`SwiftCut.exe --diagnostics`. It writes `swiftcut-diagnostics.txt` next to the
executable listing the detected FFmpeg, encoder, OpenCV and Qt versions.

> The launcher re-installs dependencies automatically whenever
> `requirements.txt` changes — it stores that file's hash in the venv — so
> pulling an update that adds a package just works. If the app fails to start it
> shows the actual error instead of silently doing nothing.

---

## Keyboard shortcuts

| Key | Action |
|---|---|
| `Space` | Play / pause |
| `←` / `→` | Step one frame back / forward |
| `Shift` + `←` / `→` | Step 10 frames |
| `Ctrl` + `←` / `→` | Step one second |
| `Home` / `End` | First / last frame |
| `S` | Save the displayed frame |
| `A` | Add a segment at the playhead |
| `I` / `O` | Set the selected segment's in / out point to the playhead |
| `Delete` | Delete the selected segment |
| `Ctrl` + `O` | Open a video |
| `Ctrl` + `E` | Export |

**Timeline mouse:** drag the empty track or the ruler to scrub · drag a
segment's body to move it · drag its left/right handle to trim that edge ·
double-click empty track to drop a new segment there. Every edit snaps to a
frame boundary, and edges magnet-snap to the playhead and to neighbouring
segment edges.

---

## Project layout

```text
SwiftCut/
├── swiftcut/
│   ├── core/
│   │   ├── ffmpeg_engine.py   # binary discovery, probing, command builders, QThread workers
│   │   └── frame_reader.py    # frame-exact reader + background decoder thread
│   ├── ui/
│   │   ├── main_window.py     # three-zone workspace assembly and all wiring
│   │   ├── timeline.py        # custom multi-segment draggable timeline widget
│   │   ├── widgets.py         # collapsible cards, video canvas, slider rows
│   │   └── styles.py          # dark QSS theme + colour tokens
│   └── assets/                # application icons
├── tests/
│   └── test_engine.py         # pure-function tests for the command builders
├── main.py                    # entrypoint
├── launcher.py                # first-run bootstrapper (stdlib only)
├── build_exe.py               # PyInstaller build: launcher or bundled app
├── SwiftCut.bat               # double-click launcher, no build needed
├── requirements.txt
└── README.md
```

---

## How it works

### Nothing is re-encoded in a Python loop

Python never touches pixels during an export. Every operation is expressed as
an FFmpeg argument list by a small **pure function** in `core/ffmpeg_engine.py`
(`build_clip_task`, `build_concat_task`, `build_export_plan`), which returns an
`EncodeTask`. The worker's only job is to run those tasks and parse progress.
Because command construction is separate from execution, the whole command
surface is unit-testable without launching a single process — see
`tests/test_engine.py`.

A trim + speed + scale + quality change collapses into **one** FFmpeg
invocation per segment:

```bash
ffmpeg -ss 12.400 -t 5.000 -i clip.mp4 \
       -vf "scale=-2:720,setpts=0.500000*PTS" -af "atempo=2" \
       -c:v libx264 -crf 23 -preset medium -pix_fmt yuv420p \
       -c:a aac -b:a 192k -movflags +faststart clip_01.mp4
```

`-ss` / `-t` sit **before** `-i` so FFmpeg seeks on the input side and decodes
far less of the file. `atempo` only accepts 0.5–2.0, so 8× is decomposed into
`atempo=2,atempo=2,atempo=2` (`atempo_chain`), and `scale=-2:H` keeps the aspect
ratio while guaranteeing an even width for `yuv420p`.

**Merging** encodes each segment to a temp part with identical settings, then
joins them with the concat demuxer and `-c copy` — a lossless stream copy, not a
second re-encode. Temp parts are deleted afterwards, including on failure.

### Frame-accurate stepping

`cv2.VideoCapture`'s `POS_FRAMES` seek is only approximate on long-GOP codecs,
which is what makes naive frame-steppers drift. `FrameReader` fixes this:

* short forward jumps decode sequentially (cheaper than seeking);
* real seeks are **verified** — the reader reads back the capture's actual
  position and decodes forward to the exact requested frame;
* if the container overshoots, it re-seeks with a backoff and, as a last
  resort, rewinds and walks forward.

Verified in testing across random access, 60 sequential steps, and single-frame
*backward* stepping — the case that drifts most often.

### The UI never blocks

Decoding runs in `DecoderThread` (its own `QThread` with a condition variable
servicing seek/play requests), and encoding runs in `FFmpegWorker` /
`ImageBatchWorker`. Frames cross the thread boundary as deep-copied `QImage`s —
copying matters, because the underlying numpy buffer is reused by the next
`read()`. Progress comes from FFmpeg's `-progress pipe:1` stream, parsed into a
0–100 value across the whole job, and `Cancel` terminates the running child
process and removes the partial output.

---

## Known limitations

* **The preview is silent.** OpenCV decodes video only, which is the price of
  exact frame stepping. Audio is fully preserved (and retimed) in exports.
* **Exporting needs FFmpeg**; previewing and snapshots do not.
* **PNG "quality"** drives palette quantisation, since PNG is lossless — that is
  the only way to make a PNG meaningfully smaller. JPEG and WebP use the value
  as true encoder quality.
* Segments may overlap if you drag them over each other; they are exported in
  start-time order regardless.

---

## Development

```bash
pip install pytest
pytest -q            # 43 tests, no FFmpeg or display required
```

The test suite covers the command builders and formatting helpers only — they
are pure, so they run in well under a second and need neither FFmpeg nor a
display server.

### Using PySide6 instead

The port is mechanical: `PyQt6` → `PySide6`, `pyqtSignal` → `Signal`,
`pyqtSlot` → `Slot`, and `QAction`/enum imports move slightly. The core modules
touch Qt only for `QThread`/`pyqtSignal`, so most of the change lands in `ui/`.

---

## License

MIT.
