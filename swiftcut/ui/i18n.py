"""Translations and the tiny runtime that serves them.

A deliberately small i18n layer: a dict per language, looked up by a stable
semantic key. No ``.ts``/``.qm`` files, no ``lupdate``/``lrelease`` build step -
adding a language means adding one dict below, which keeps the whole thing
inspectable in a single file.

Usage::

    from .i18n import tr
    button.setText(tr("btn.export"))
    label.setText(tr("seg.summary_n", count=3, duration="00:00:21.400"))

The chosen language is remembered in :class:`QSettings`, so it survives a
restart. Keys missing from a translation fall back to English, and keys missing
from English fall back to the key itself - a visible, harmless placeholder
rather than a crash.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from PyQt6.QtCore import QLocale, QSettings

#: ``(code, endonym)`` for every language SwiftCut ships. The name of each
#: language is written in that language, which is what users scan for.
LANGUAGES: List[Tuple[str, str]] = [
    ("en", "English"),
    ("zh_CN", "简体中文"),
]

DEFAULT_LANGUAGE = "en"

_SETTINGS_ORG = "SwiftCut"
_SETTINGS_APP = "SwiftCut"
_SETTINGS_KEY = "ui/language"


# --------------------------------------------------------------------------- #
# English (the source language - every other table is checked against this one)
# --------------------------------------------------------------------------- #

_EN: Dict[str, str] = {
    # -- menus ----------------------------------------------------------- #
    "menu.file": "&File",
    "menu.open_video": "&Open Video...",
    "menu.add_images": "Add &Images...",
    "menu.set_output": "Set Output &Folder...",
    "menu.export": "&Export",
    "menu.quit": "&Quit",
    "menu.play": "&Play",
    "menu.play_mode": "&Fullscreen Play Mode",
    "menu.play_settings": "Play Mode &Settings...",
    "menu.language": "&Language",
    "menu.help": "&Help",
    "menu.shortcuts": "Keyboard &Shortcuts",
    "menu.about": "&About SwiftCut",

    # -- file row -------------------------------------------------------- #
    "btn.open_video": "  Open Video",
    "btn.play_mode": "Play Mode",
    "tip.play_mode": "Watch in fullscreen Play Mode with audio (F)",
    "label.no_file": "No file loaded",
    "badge.ffmpeg": "FFmpeg  {version}",
    "badge.ffmpeg_missing": "FFmpeg  not found",
    "label.media_info": "{width}x{height}  -  {fps} fps  -  {frames} frames  -  {duration}",

    # -- transport ------------------------------------------------------- #
    "btn.play": "Play",
    "btn.play_rate": "Play {speed}x",
    "btn.pause": "Pause",
    "btn.save_frame": "  Save Frame",
    "tip.first_frame": "Jump to first frame (Home)",
    "tip.prev_frame": "Step back one frame (Left Arrow)",
    "tip.play": "Play / Pause (Space) - previews at the Speed Multiplier rate ({speed}x)",
    "tip.next_frame": "Step forward one frame (Right Arrow)",
    "tip.last_frame": "Jump to last frame (End)",
    "tip.save_frame": "Export the displayed frame as PNG/JPG (S)",
    "snapshot.png": "PNG (lossless)",
    "snapshot.jpg": "JPG (quality 95)",
    "label.frame_counter": "frame {index} / {total}",

    # -- canvas ---------------------------------------------------------- #
    "canvas.drop_title": "Drop a video here",
    "canvas.drop_sub": "or use  Open Video  -  mp4, mov, mkv, avi, webm",
    "canvas.loading": "Loading...",
    "canvas.open_failed": "Could not open this file",

    # -- segments -------------------------------------------------------- #
    "section.segments": "Segments",
    "seg.summary_none": "no segments - the whole clip will be exported",
    "seg.summary_n": "{count} segment(s)  -  {duration} selected",
    "btn.add_segment": "+ Add Segment at Playhead",
    "btn.set_in": "Set In",
    "btn.set_out": "Set Out",
    "btn.delete_segment": "Delete Selected",
    "btn.clear_segments": "Clear All",
    "tip.add_segment": "Add a 5 s segment starting at the playhead (A)",
    "tip.set_in": "Trim the selected segment's start to the playhead (I)",
    "tip.set_out": "Trim the selected segment's end to the playhead (O)",
    "tip.delete_segment": "Remove the selected segment (Del)",
    "tip.clear_segments": "Remove every segment",
    "timeline.empty": "Open a video to start marking segments",

    # -- speed card ------------------------------------------------------ #
    "card.speed": "Speed Multiplier",
    "label.custom": "Custom",
    "slider.playback_rate": "Playback rate",
    "tip.playback_rate": "{min}x to {max}x - drives both the preview and the export",
    "section.audio": "Audio",
    "audio.resample": "Resample (keep pitch)",
    "audio.mute": "Mute audio",
    "audio.pitch": "Shift pitch with speed",
    "tip.audio": ("Resample keeps voices natural at any speed (atempo).\n"
                  "Shift pitch gives the classic sped-up chipmunk effect."),
    "note.speed_idle": ("Drives both the preview and the export. Open a clip to "
                        "see the resulting duration."),
    "note.speed": "Preview and export both run at {speed}x - output duration {duration}.",

    # -- quality card ---------------------------------------------------- #
    "card.quality": "Compression & Quality",
    "tab.video": "Video",
    "tab.images": "Images",
    "label.resolution": "Resolution",
    "label.balance": "Balance",
    "label.codec": "Codec",
    "label.encoder": "Encoder speed",
    "slider.crf": "CRF quality  (lower = better)",
    "slider.qscale": "Quality q:v  (lower = better)",
    "tip.codec": ("Video format to encode to. Greyed-out entries are not in your "
                  "FFmpeg build."),
    "tip.encoder_speed": ("Faster settings finish sooner but make larger files at the "
                          "same quality."),
    "tip.speed_na": "This encoder has no speed setting.",
    "codec.unavailable": "not in this FFmpeg build",
    "speed.fastest": "fastest",
    "speed.balanced": "balanced",
    "speed.slowest": "smallest file",
    "codec.h264.note": "Plays on virtually everything - the safe default.",
    "codec.h265.note": ("About half the size of H.264 at similar quality, but slower to "
                        "encode and unsupported on some older devices and browsers."),
    "codec.vp9.note": "Royalty-free; ideal as WebM for the web.",
    "codec.av1_aom.note": ("Royalty-free and very efficient, but libaom is slow to "
                           "encode."),
    "codec.av1_svt.note": ("Royalty-free and very efficient; SVT-AV1 encodes far "
                           "faster than libaom."),
    "codec.mpeg4.note": ("Legacy MPEG-4 Part 2: large files and no speed setting - a "
                         "last-resort fallback."),
    "note.webm_audio": "WebM output uses Opus audio.",
    "res.original": "Original",
    "quality.web_fast": "Web Fast",
    "quality.balanced": "Balanced",
    "quality.archival": "Archival Quality",
    "quality.custom": "Custom",
    "quality.web_fast.note": "Smaller files, quick encode - good for sharing.",
    "quality.balanced.note": "Sensible default for most footage.",
    "quality.archival.note": "Near-transparent quality, large files.",
    "quality.custom.note": "Set quality and encoder speed yourself.",

    # -- images tab ------------------------------------------------------ #
    "btn.add_images": "Add Images",
    "btn.remove": "Remove",
    "btn.clear": "Clear",
    "label.convert_to": "Convert to",
    "label.max_width": "Max width",
    "img.keep_original": "Keep original",
    "slider.image_quality": "Target quality",
    "check.strip_metadata": "Strip metadata (EXIF, ICC)",
    "note.image_quality": ("PNG is lossless, so quality drives palette quantisation "
                           "there; JPEG and WebP use it as the encoder quality."),
    "btn.compress_images": "Compress Images",
    "tip.image_list": "Drop PNG / JPG / WebP files anywhere in the window",
    "spin.original": "Original",

    # -- export mode ----------------------------------------------------- #
    "card.export_mode": "Export Mode",
    "radio.separate": "Separate file per segment",
    "radio.merged": "Stitch segments into one file",
    "tip.separate": "clip_01.mp4, clip_02.mp4, ...",
    "tip.merged": "Each segment is encoded, then concatenated losslessly.",
    "label.container": "Container",
    "note.export_whole": "One file covering the whole clip.",
    "note.export_merged": "1 file, {count} segment(s) stitched together ({duration}).",
    "note.export_separate": "{count} file(s): clip_01 ... clip_{last}.",

    # -- output card ----------------------------------------------------- #
    "card.output": "Output",
    "section.destination": "Destination folder",
    "placeholder.output": "Choose an output folder...",
    "btn.browse": "Browse",
    "btn.export": "Export Video",
    "btn.reveal": "Open Output Folder",
    "tip.export": "Encode the current selection (Ctrl+E)",
    "tip.export_disabled": "FFmpeg is required to export video.",

    # -- console / status ------------------------------------------------ #
    "section.log": "Process Log",
    "btn.clear_log": "Clear",
    "status.ready": "Ready",
    "btn.cancel": "Cancel",
    "status.exporting": "Exporting ({count} task(s))",
    "status.compressing": "Compressing {count} image(s)",
    "status.saved": "Saved {name}",
    "status.wrote": "Wrote {name}",
    "status.cancelling": "Cancelling...",

    # -- dialogs --------------------------------------------------------- #
    "dlg.open_video": "Open video",
    "dlg.video_filter": "Video files ({patterns})",
    "dlg.all_files": "All files (*.*)",
    "dlg.add_images": "Add images",
    "dlg.image_filter": "Images ({patterns})",
    "dlg.choose_output": "Choose output folder",
    "dlg.ffmpeg_missing_title": "FFmpeg not found",
    "dlg.ffmpeg_missing_text": "SwiftCut needs FFmpeg to export video.",
    "dlg.ffmpeg_missing_info": ("{hint}\n\nYou can still open clips, step through "
                                "frames and save snapshots without it."),
    "dlg.file_missing_title": "File not found",
    "dlg.file_missing_text": "{path} does not exist.",
    "dlg.busy_title": "Busy",
    "dlg.busy_text": "Wait for the current job to finish first.",
    "dlg.no_frame_title": "No frame",
    "dlg.no_frame_text": "Open a video and pause on a frame first.",
    "dlg.snapshot_failed_title": "Snapshot failed",
    "dlg.snapshot_failed_text": "Could not write {path}",
    "dlg.no_output_title": "No output folder",
    "dlg.no_output_text": "Choose a destination folder first.",
    "dlg.no_images_title": "No images",
    "dlg.no_images_text": "Add some images to the batch first.",
    "dlg.nothing_export_title": "Nothing to export",
    "dlg.nothing_export_text": "Open a video first.",
    "dlg.nothing_export_empty": "No segments and no source duration.",
    "dlg.build_failed_title": "Could not build the export",
    "dlg.playback_error_title": "Playback error",
    "dlg.job_failed_title": "Job failed",
    "dlg.job_running_title": "Job running",
    "dlg.job_running_text": "An export is still running. Cancel it and quit?",
    "dlg.about_title": "About SwiftCut",
    "dlg.about_body": ("<b>SwiftCut</b><br>A fast, native desktop workbench for "
                       "trimming, speeding up and compressing video and images."
                       "<br><br>Built with PyQt6, OpenCV and FFmpeg.<br>"
                       "FFmpeg: {ffmpeg}<br>Python: {python}"),
    "dlg.shortcuts_title": "Keyboard shortcuts",
    "sc.play": "Play / Pause",
    "sc.step_frame": "Step one frame",
    "sc.step_10": "Step 10 frames",
    "sc.step_second": "Step one second",
    "sc.first_last": "First / last frame",
    "sc.save_frame": "Save the displayed frame",
    "sc.add_segment": "Add a segment at the playhead",
    "sc.set_in_out": "Set the selected segment's in / out",
    "sc.delete": "Delete the selected segment",
    "sc.open": "Open a video",
    "sc.export": "Export",
    "sc.play_mode": "Open fullscreen Play Mode",
    "sc.play_jump": "Play Mode: jump back / forward",
    "sc.play_hold_speed": "Play Mode: press and hold for speed",
    "sc.play_exit": "Play Mode: exit back to editor",

    # -- play mode ------------------------------------------------------- #
    "play.badge": "PLAY MODE",
    "play.settings": "Settings",
    "play.fullscreen": "Fullscreen",
    "play.windowed": "Windowed",
    "play.exit": "Exit",
    "play.tip_settings": "Configure jump seconds and hold-to-speed shortcuts",
    "play.tip_fullscreen": "Toggle fullscreen / windowed (F)",
    "play.tip_exit": "Exit Play Mode and return to editor (Esc)",
    "play.tip_jump_back": "Jump back {seconds} (Left Arrow)",
    "play.tip_jump_forward": "Jump forward {seconds} (Right Arrow)",
    "play.tip_speed": "Set normal playback speed",
    "play.tip_mute": "Mute / Unmute (M)",
    "play.speed_custom": "Custom speed...",
    "play.custom_speed_title": "Playback speed",
    "play.custom_speed_label": "Set playback speed ({min}x - {max}x):",
    "play.osd_hold": "{speed}  (holding {shortcut})",
    "play.osd_speed": "Speed {speed}",
    "play.osd_paused": "Paused",
    "play.osd_playing": "Playing",
    "play.osd_muted": "Muted",
    "play.osd_volume": "Volume {percent}%",
    "play.hint_jump": "Left/Right +/-{seconds}",
    "play.hint_hold": "Hold: {bindings}",
    "play.hint_no_shortcuts": "No hold-speed shortcuts configured",
    "play.vol_mute": "Mute",
    "play_dlg.title": "Play Mode Settings",
    "play_dlg.section_jump": "Arrow-key Jump",
    "play_dlg.jump_label": "Left / Right arrow jump:",
    "play_dlg.jump_note": ("Press Left or Right arrow in Play Mode to jump back or "
                           "forward by this many seconds."),
    "play_dlg.section_shortcuts": "Hold-to-Speed Shortcuts",
    "play_dlg.shortcuts_note": ("Press and hold a shortcut key while watching to "
                                "temporarily play at that speed; release the key to "
                                "return to normal speed. Reserved keys: Space, Left, "
                                "Right, Up, Down, M, F, Esc."),
    "play_dlg.col_key": "Shortcut",
    "play_dlg.col_speed": "Speed",
    "play_dlg.add": "+ Add Shortcut",
    "play_dlg.reset": "Reset Defaults",
    "play_dlg.remove_tip": "Remove this shortcut",
    "play_dlg.save": "Save",
    "play_dlg.cancel": "Cancel",
    "play_dlg.err_empty": "Row for {detail} has no shortcut key assigned.",
    "play_dlg.err_reserved": "{detail} is reserved for Play Mode controls.",
    "play_dlg.err_duplicate": "{detail} is assigned more than once.",

    # -- log lines ------------------------------------------------------- #
    "log.ready": "SwiftCut ready.",
    "log.using": "Using {path}",
    "log.encoder": "Video encoder: {name}",
    "log.encoder_fallback": "! libx264 is not in this FFmpeg build; defaulting to {encoder}.",
    "log.encoders_available": "Encoders available: {names}",
    "log.ffmpeg_missing": "! FFmpeg was not found - exporting is disabled.",
    "log.opened": "Opened {path}",
    "log.probe_failed": "! ffprobe: {error}",
    "log.decoder_error": "! Decoder: {error}",
    "log.only_first_video": "! Only the first of {count} videos was opened.",
    "log.output_folder": "Output folder: {path}",
    "log.added_images": "Added {count} image(s) to the batch queue",
    "log.added_segment": "Added segment #{index}",
    "log.deleted_segment": "Deleted segment",
    "log.cleared_segments": "Cleared all segments",
    "log.saved_frame": "Saved frame {index} -> {name} ({size})",
    "log.compressing": "Compressing {count} image(s) -> {folder}",
    "log.cancelling": "Cancelling...",
    "log.export": "Export: {plan} at {speed}x - {encoder}, quality {crf}, speed {preset}",
    "log.export_scaled": ", scaled to {height}p",
    "log.language": "Language: {name}",
    "log.play_mode_enter": "Entered Play Mode at {timecode}",
    "log.play_mode_exit": "Exited Play Mode at {timecode}",
    "log.play_error": "! Play Mode: {error}",
    "plan.whole_clip": "whole clip",
    "plan.segments": "{count} segment(s), {mode}",
    "plan.merged": "merged",
    "plan.separate": "separate files",
}


# --------------------------------------------------------------------------- #
# Simplified Chinese
# --------------------------------------------------------------------------- #

_ZH_CN: Dict[str, str] = {
    # -- menus ----------------------------------------------------------- #
    "menu.file": "文件(&F)",
    "menu.open_video": "打开视频(&O)...",
    "menu.add_images": "添加图片(&I)...",
    "menu.set_output": "设置输出文件夹(&F)...",
    "menu.export": "导出(&E)",
    "menu.quit": "退出(&Q)",
    "menu.play": "播放(&P)",
    "menu.play_mode": "全屏播放模式(&F)",
    "menu.play_settings": "播放模式设置(&S)...",
    "menu.language": "语言(&L)",
    "menu.help": "帮助(&H)",
    "menu.shortcuts": "键盘快捷键(&S)",
    "menu.about": "关于 SwiftCut(&A)",

    # -- file row -------------------------------------------------------- #
    "btn.open_video": "  打开视频",
    "btn.play_mode": "播放模式",
    "tip.play_mode": "以全屏播放模式观看视频（含音频，F）",
    "label.no_file": "未加载文件",
    "badge.ffmpeg": "FFmpeg  {version}",
    "badge.ffmpeg_missing": "FFmpeg  未找到",
    "label.media_info": "{width}x{height}  -  {fps} 帧/秒  -  共 {frames} 帧  -  {duration}",

    # -- transport ------------------------------------------------------- #
    "btn.play": "播放",
    "btn.play_rate": "播放 {speed}x",
    "btn.pause": "暂停",
    "btn.save_frame": "  保存帧",
    "tip.first_frame": "跳到第一帧（Home）",
    "tip.prev_frame": "后退一帧（左方向键）",
    "tip.play": "播放 / 暂停（空格）- 按速度倍率 {speed}x 预览",
    "tip.next_frame": "前进一帧（右方向键）",
    "tip.last_frame": "跳到最后一帧（End）",
    "tip.save_frame": "将当前画面导出为 PNG/JPG（S）",
    "snapshot.png": "PNG（无损）",
    "snapshot.jpg": "JPG（质量 95）",
    "label.frame_counter": "第 {index} 帧 / 共 {total}",

    # -- canvas ---------------------------------------------------------- #
    "canvas.drop_title": "将视频拖到这里",
    "canvas.drop_sub": "或点击  打开视频  -  mp4、mov、mkv、avi、webm",
    "canvas.loading": "正在加载...",
    "canvas.open_failed": "无法打开该文件",

    # -- segments -------------------------------------------------------- #
    "section.segments": "片段",
    "seg.summary_none": "暂无片段 - 将导出整段视频",
    "seg.summary_n": "已标记 {count} 个片段  -  共 {duration}",
    "btn.add_segment": "+ 在播放头处添加片段",
    "btn.set_in": "设为入点",
    "btn.set_out": "设为出点",
    "btn.delete_segment": "删除选中片段",
    "btn.clear_segments": "全部清除",
    "tip.add_segment": "从播放头开始添加一个 5 秒片段（A）",
    "tip.set_in": "将选中片段的起点设为播放头位置（I）",
    "tip.set_out": "将选中片段的终点设为播放头位置（O）",
    "tip.delete_segment": "删除当前选中的片段（Delete）",
    "tip.clear_segments": "删除所有片段",
    "timeline.empty": "打开视频后即可开始标记片段",

    # -- speed card ------------------------------------------------------ #
    "card.speed": "速度倍率",
    "label.custom": "自定义",
    "slider.playback_rate": "播放速率",
    "tip.playback_rate": "{min}x 到 {max}x - 同时作用于预览和导出",
    "section.audio": "音频",
    "audio.resample": "重采样（保持音调）",
    "audio.mute": "静音",
    "audio.pitch": "音调随速度变化",
    "tip.audio": ("重采样可在任意速度下保持人声自然（atempo）。\n"
                  "音调随速度变化则会产生经典的加速变声效果。"),
    "note.speed_idle": "同时作用于预览和导出。打开视频后可查看输出时长。",
    "note.speed": "预览与导出均为 {speed}x - 输出时长 {duration}。",

    # -- quality card ---------------------------------------------------- #
    "card.quality": "压缩与画质",
    "tab.video": "视频",
    "tab.images": "图片",
    "label.resolution": "分辨率",
    "label.balance": "画质预设",
    "label.codec": "视频编码",
    "label.encoder": "编码速度",
    "slider.crf": "CRF 画质（数值越低越好）",
    "slider.qscale": "画质 q:v（数值越低越好）",
    "tip.codec": "导出所用的视频编码格式。灰色选项表示当前 FFmpeg 不支持。",
    "tip.encoder_speed": "越快的设置编码越快，但在相同画质下文件越大。",
    "tip.speed_na": "该编码器没有速度选项。",
    "codec.unavailable": "当前 FFmpeg 不支持",
    "speed.fastest": "最快",
    "speed.balanced": "均衡",
    "speed.slowest": "文件最小",
    "codec.h264.note": "几乎所有设备都能播放——最稳妥的默认选择。",
    "codec.h265.note": "相同画质下体积约为 H.264 的一半，但编码更慢，部分老旧设备和浏览器无法播放。",
    "codec.vp9.note": "免专利费，适合以 WebM 格式用于网页。",
    "codec.av1_aom.note": "免专利费、压缩效率很高，但 libaom 编码较慢。",
    "codec.av1_svt.note": "免专利费、压缩效率很高；SVT-AV1 的编码速度远快于 libaom。",
    "codec.mpeg4.note": "旧式 MPEG-4 Part 2：文件较大且没有速度选项——仅作兜底。",
    "note.webm_audio": "WebM 输出将使用 Opus 音频。",
    "res.original": "原始分辨率",
    "quality.web_fast": "网络快速",
    "quality.balanced": "均衡",
    "quality.archival": "存档画质",
    "quality.custom": "自定义",
    "quality.web_fast.note": "文件更小、编码更快 - 适合分享传播。",
    "quality.balanced.note": "适用于大多数素材的稳妥默认值。",
    "quality.archival.note": "接近无损的画质，文件体积较大。",
    "quality.custom.note": "由你自行设定画质与编码速度。",

    # -- images tab ------------------------------------------------------ #
    "btn.add_images": "添加图片",
    "btn.remove": "移除",
    "btn.clear": "清空",
    "label.convert_to": "转换为",
    "label.max_width": "最大宽度",
    "img.keep_original": "保持原格式",
    "slider.image_quality": "目标质量",
    "check.strip_metadata": "移除元数据（EXIF、ICC）",
    "note.image_quality": ("PNG 为无损格式，此处的质量用于控制调色板量化；"
                           "JPEG 与 WebP 则直接作为编码质量。"),
    "btn.compress_images": "压缩图片",
    "tip.image_list": "可将 PNG / JPG / WebP 文件拖入窗口任意位置",
    "spin.original": "原始宽度",

    # -- export mode ----------------------------------------------------- #
    "card.export_mode": "导出模式",
    "radio.separate": "每个片段导出为单独文件",
    "radio.merged": "将所有片段拼接为一个文件",
    "tip.separate": "clip_01.mp4、clip_02.mp4 ...",
    "tip.merged": "先分别编码各片段，再无损拼接。",
    "label.container": "封装格式",
    "note.export_whole": "导出一个包含整段视频的文件。",
    "note.export_merged": "1 个文件，由 {count} 个片段拼接而成（{duration}）。",
    "note.export_separate": "{count} 个文件：clip_01 ... clip_{last}。",

    # -- output card ----------------------------------------------------- #
    "card.output": "输出",
    "section.destination": "输出文件夹",
    "placeholder.output": "请选择输出文件夹...",
    "btn.browse": "浏览",
    "btn.export": "导出视频",
    "btn.reveal": "打开输出文件夹",
    "tip.export": "按当前设置进行编码（Ctrl+E）",
    "tip.export_disabled": "导出视频需要 FFmpeg。",

    # -- console / status ------------------------------------------------ #
    "section.log": "处理日志",
    "btn.clear_log": "清空",
    "status.ready": "就绪",
    "btn.cancel": "取消",
    "status.exporting": "正在导出（共 {count} 项任务）",
    "status.compressing": "正在压缩 {count} 张图片",
    "status.saved": "已保存 {name}",
    "status.wrote": "已写入 {name}",
    "status.cancelling": "正在取消...",

    # -- dialogs --------------------------------------------------------- #
    "dlg.open_video": "打开视频",
    "dlg.video_filter": "视频文件 ({patterns})",
    "dlg.all_files": "所有文件 (*.*)",
    "dlg.add_images": "添加图片",
    "dlg.image_filter": "图片 ({patterns})",
    "dlg.choose_output": "选择输出文件夹",
    "dlg.ffmpeg_missing_title": "未找到 FFmpeg",
    "dlg.ffmpeg_missing_text": "SwiftCut 需要 FFmpeg 才能导出视频。",
    "dlg.ffmpeg_missing_info": "{hint}\n\n即使没有 FFmpeg，你仍然可以打开视频、逐帧浏览并保存截图。",
    "dlg.file_missing_title": "文件不存在",
    "dlg.file_missing_text": "{path} 不存在。",
    "dlg.busy_title": "正忙",
    "dlg.busy_text": "请先等待当前任务完成。",
    "dlg.no_frame_title": "没有可保存的画面",
    "dlg.no_frame_text": "请先打开视频并停在某一帧上。",
    "dlg.snapshot_failed_title": "保存截图失败",
    "dlg.snapshot_failed_text": "无法写入 {path}",
    "dlg.no_output_title": "未设置输出文件夹",
    "dlg.no_output_text": "请先选择输出文件夹。",
    "dlg.no_images_title": "没有图片",
    "dlg.no_images_text": "请先添加需要压缩的图片。",
    "dlg.nothing_export_title": "没有可导出的内容",
    "dlg.nothing_export_text": "请先打开一个视频。",
    "dlg.nothing_export_empty": "既没有片段，也没有有效的时长。",
    "dlg.build_failed_title": "无法生成导出任务",
    "dlg.playback_error_title": "播放出错",
    "dlg.job_failed_title": "任务失败",
    "dlg.job_running_title": "任务进行中",
    "dlg.job_running_text": "导出仍在进行，是否取消并退出？",
    "dlg.about_title": "关于 SwiftCut",
    "dlg.about_body": ("<b>SwiftCut</b><br>一款快速的本地桌面工具，用于视频与图片的"
                       "裁剪、变速和压缩。<br><br>基于 PyQt6、OpenCV 与 FFmpeg 构建。<br>"
                       "FFmpeg：{ffmpeg}<br>Python：{python}"),
    "dlg.shortcuts_title": "键盘快捷键",
    "sc.play": "播放 / 暂停",
    "sc.step_frame": "前进 / 后退一帧",
    "sc.step_10": "前进 / 后退 10 帧",
    "sc.step_second": "前进 / 后退一秒",
    "sc.first_last": "第一帧 / 最后一帧",
    "sc.save_frame": "保存当前画面",
    "sc.add_segment": "在播放头处添加片段",
    "sc.set_in_out": "设置选中片段的入点 / 出点",
    "sc.delete": "删除选中的片段",
    "sc.open": "打开视频",
    "sc.export": "导出",
    "sc.play_mode": "打开全屏播放模式",
    "sc.play_jump": "播放模式：快退 / 快进指定秒数",
    "sc.play_hold_speed": "播放模式：按住临时变速播放",
    "sc.play_exit": "播放模式：退出并返回编辑",

    # -- play mode ------------------------------------------------------- #
    "play.badge": "播放模式",
    "play.settings": "设置",
    "play.fullscreen": "全屏",
    "play.windowed": "窗口",
    "play.exit": "退出",
    "play.tip_settings": "配置方向键跳转秒数与按住变速快捷键",
    "play.tip_fullscreen": "切换全屏 / 窗口模式（F）",
    "play.tip_exit": "退出播放模式并返回编辑界面（Esc）",
    "play.tip_jump_back": "后退 {seconds}（左方向键）",
    "play.tip_jump_forward": "前进 {seconds}（右方向键）",
    "play.tip_speed": "设置常规播放速度",
    "play.tip_mute": "静音 / 取消静音（M）",
    "play.speed_custom": "自定义速度...",
    "play.custom_speed_title": "播放速度",
    "play.custom_speed_label": "设置播放速度（{min}x - {max}x）：",
    "play.osd_hold": "{speed}（按住 {shortcut}）",
    "play.osd_speed": "速度 {speed}",
    "play.osd_paused": "已暂停",
    "play.osd_playing": "正在播放",
    "play.osd_muted": "已静音",
    "play.osd_volume": "音量 {percent}%",
    "play.hint_jump": "左右方向键 +/-{seconds}",
    "play.hint_hold": "按住变速：{bindings}",
    "play.hint_no_shortcuts": "未配置按住变速快捷键",
    "play.vol_mute": "静音",
    "play_dlg.title": "播放模式设置",
    "play_dlg.section_jump": "方向键跳转",
    "play_dlg.jump_label": "左 / 右方向键跳转秒数：",
    "play_dlg.jump_note": "在播放模式下按左/右方向键，将后退或前进对应的秒数。",
    "play_dlg.section_shortcuts": "按住变速快捷键",
    "play_dlg.shortcuts_note": ("观看时按住对应快捷键即可临时以该倍率播放，松开后自动"
                                "恢复原速度。保留键：Space、Left、Right、Up、Down、M、F、Esc。"),
    "play_dlg.col_key": "快捷键",
    "play_dlg.col_speed": "播放倍率",
    "play_dlg.add": "+ 添加快捷键",
    "play_dlg.reset": "恢复默认",
    "play_dlg.remove_tip": "删除此快捷键",
    "play_dlg.save": "保存",
    "play_dlg.cancel": "取消",
    "play_dlg.err_empty": "倍率为 {detail} 的行尚未设置快捷键。",
    "play_dlg.err_reserved": "{detail} 为播放模式保留按键，无法绑定。",
    "play_dlg.err_duplicate": "{detail} 被重复绑定了多次。",

    # -- log lines ------------------------------------------------------- #
    "log.ready": "SwiftCut 已就绪。",
    "log.using": "正在使用 {path}",
    "log.encoder": "视频编码器：{name}",
    "log.encoder_fallback": "! 当前 FFmpeg 不含 libx264，默认改用 {encoder}。",
    "log.encoders_available": "可用编码器：{names}",
    "log.ffmpeg_missing": "! 未找到 FFmpeg - 导出功能已禁用。",
    "log.opened": "已打开 {path}",
    "log.probe_failed": "! ffprobe：{error}",
    "log.decoder_error": "! 解码器：{error}",
    "log.only_first_video": "! {count} 个视频中仅打开了第一个。",
    "log.output_folder": "输出文件夹：{path}",
    "log.added_images": "已添加 {count} 张图片到压缩队列",
    "log.added_segment": "已添加片段 #{index}",
    "log.deleted_segment": "已删除片段",
    "log.cleared_segments": "已清除所有片段",
    "log.saved_frame": "已保存第 {index} 帧 -> {name}（{size}）",
    "log.compressing": "正在压缩 {count} 张图片 -> {folder}",
    "log.cancelling": "正在取消...",
    "log.export": "导出：{plan}，速度 {speed}x - {encoder}，画质 {crf}，编码速度 {preset}",
    "log.export_scaled": "，缩放至 {height}p",
    "log.language": "界面语言：{name}",
    "log.play_mode_enter": "已进入播放模式（{timecode}）",
    "log.play_mode_exit": "已退出播放模式（{timecode}）",
    "log.play_error": "! 播放模式：{error}",
    "plan.whole_clip": "整段视频",
    "plan.segments": "{count} 个片段，{mode}",
    "plan.merged": "拼接为一个文件",
    "plan.separate": "分别导出",
}


STRINGS: Dict[str, Dict[str, str]] = {
    "en": _EN,
    "zh_CN": _ZH_CN,
}

_current = DEFAULT_LANGUAGE


# --------------------------------------------------------------------------- #
# Runtime
# --------------------------------------------------------------------------- #


def tr(key: str, **fmt) -> str:
    """Translate *key* into the active language, formatting with *fmt*.

    Falls back to English, then to the key itself, so a missing string is a
    visible placeholder rather than an exception.
    """
    table = STRINGS.get(_current, _EN)
    text = table.get(key)
    if text is None:
        text = _EN.get(key, key)
    if not fmt:
        return text
    try:
        return text.format(**fmt)
    except (KeyError, IndexError, ValueError):
        # A malformed placeholder must never take the window down.
        return text


def current_language() -> str:
    return _current


def language_name(code: str) -> str:
    for candidate, name in LANGUAGES:
        if candidate == code:
            return name
    return code


def available_languages() -> List[Tuple[str, str]]:
    return list(LANGUAGES)


def set_language(code: str, remember: bool = True) -> bool:
    """Switch the active language. Returns ``True`` if it actually changed."""
    global _current
    if code not in STRINGS:
        return False
    changed = code != _current
    _current = code
    if remember:
        save_language(code)
    return changed


def detect_system_language() -> str:
    """Best matching shipped language for the machine's locale."""
    try:
        name = QLocale.system().name()          # e.g. 'zh_CN', 'en_GB'
    except Exception:
        return DEFAULT_LANGUAGE
    if name in STRINGS:
        return name
    prefix = name.split("_")[0]
    if prefix == "zh":                          # zh_TW/zh_HK also get Chinese
        return "zh_CN"
    for code in STRINGS:
        if code.split("_")[0] == prefix:
            return code
    return DEFAULT_LANGUAGE


def load_language() -> str:
    """The remembered language, or the system's, falling back to English."""
    try:
        stored = QSettings(_SETTINGS_ORG, _SETTINGS_APP).value(_SETTINGS_KEY, "")
    except Exception:
        stored = ""
    if stored and str(stored) in STRINGS:
        return str(stored)
    return detect_system_language()


def save_language(code: str) -> None:
    try:
        QSettings(_SETTINGS_ORG, _SETTINGS_APP).setValue(_SETTINGS_KEY, code)
    except Exception:
        pass                                    # a read-only registry is survivable


def init_language() -> str:
    """Apply the remembered/detected language at startup; returns its code."""
    code = load_language()
    set_language(code, remember=False)
    return code


def missing_keys(code: str) -> List[str]:
    """Keys present in English but absent from *code* - used by the tests."""
    table = STRINGS.get(code, {})
    return sorted(k for k in _EN if k not in table)
