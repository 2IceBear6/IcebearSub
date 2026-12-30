"""Đồng bộ thông minh 3 tầng giữa giọng lồng tiếng và video (mượn khoảng lặng → tua nhẹ ≤ 1.2x → làm chậm video)."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from icebearsub.config import MEDIA_PROCESS_TIMEOUT_SECONDS
from icebearsub.pipeline.audio_timeline import _atempo_filters, trim_silence
from icebearsub.pipeline.process_registry import check_cancellation, communicate_process
from icebearsub.services.video_store import log_to_video
from icebearsub.utils.audio import AudioSegment
from icebearsub.utils.ffmpeg import _binary

GAP_BUFFER_SECONDS = 0.12
MAX_SMART_VOICE_SPEED = 1.20
MIN_SMART_VIDEO_SPEED = 0.15
_MIN_INTERVAL_SECONDS = 0.01


@dataclass(frozen=True)
class TimeStretchSegment:
    source_start_s: float
    source_end_s: float
    output_start_s: float
    output_end_s: float
    speed: float  # source_dur / output_dur; 1.0 = giữ nguyên, < 1.0 = làm chậm


@dataclass(frozen=True)
class SyncPlan:
    timeline_segments: list[TimeStretchSegment]
    mapped_segments: list[dict]
    total_output_duration_s: float
    has_video_slowdown: bool


@dataclass(frozen=True)
class ManualSmartSync:
    plan: SyncPlan
    signature: str


# Kiểm tra video đã được đóng băng (bake) tệp làm chậm smart_slowdown vào dự án hay chưa.
def is_smart_sync_baked(video) -> bool:
    files = getattr(video, "files", None) or {}
    if not files.get("smart_sync_baked"):
        return False
    baked_video = str(files.get("smart_sync_video") or "")
    return bool(baked_video and os.path.isfile(baked_video))


# Tính toán kế hoạch đồng bộ thông minh cho dự án thủ công dựa trên voice đang kích hoạt.
def resolve_manual_smart_sync(
    video,
    segments: list[dict],
    *,
    source_duration_s: float = 0.0,
    source_path: str = "",
) -> ManualSmartSync | None:
    if (
        getattr(video, "voice_sync_mode", "speed_up_voice") != "smart_slowdown"
        or is_smart_sync_baked(video)
        or not segments
    ):
        return None
    from icebearsub.services import manual_artifacts
    from icebearsub.utils.ffmpeg import get_video_duration

    active_voice = manual_artifacts.peek_active(video, "tts_manifest")
    if not active_voice:
        return None
    manifest_path = str((active_voice.get("resolved_outputs") or {}).get("manifest") or "")
    if not manifest_path:
        return None
    parts_dir = Path(manifest_path).parent / "parts"
    if not parts_dir.is_dir():
        return None
    duration_s = float(source_duration_s or 0.0)
    if duration_s <= 0.0 and source_path and os.path.isfile(source_path):
        duration_s = get_video_duration(source_path)
    if duration_s <= 0.0:
        return None
    durations = measure_trimmed_voice_durations_ms(segments, str(parts_dir))
    if not any(item is not None and item > 0 for item in durations):
        return None
    plan = plan_smart_sync(segments, durations, duration_s)
    sig_payload = (
        f"{active_voice.get('signature', '')}:{MAX_SMART_VOICE_SPEED}:{MIN_SMART_VIDEO_SPEED}:"
        f"{duration_s:.3f}:{len(segments)}:cfr-v2"
    )
    signature = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:20]
    return ManualSmartSync(plan=plan, signature=signature)


# Lấy kế hoạch đồng bộ thông minh hiện hành của một video thủ công (tự nạp phụ đề và video nguồn).
def resolve_video_smart_sync(video) -> ManualSmartSync | None:
    if not video or getattr(video, "voice_sync_mode", "speed_up_voice") != "smart_slowdown" or is_smart_sync_baked(video):
        return None
    from icebearsub.pipeline import manual_tools

    try:
        segments = manual_tools._load_segments(video, validate=False)
        source_path = manual_tools._video_input(video)
    except (FileNotFoundError, OSError, RuntimeError, TypeError, ValueError):
        return None
    if not segments or not source_path:
        return None
    return resolve_manual_smart_sync(video, segments, source_path=source_path)


# Đo thời lượng thực tế (sau khi cắt khoảng lặng đầu/cuối) của từng file giọng đọc TTS.
def measure_trimmed_voice_durations_ms(segments: list[dict], voice_parts_dir: str) -> list[int | None]:
    durations: list[int | None] = []
    for idx, seg in enumerate(segments, 1):
        if not bool(seg.get("_voice_enabled", True)):
            durations.append(None)
            continue
        part_path = os.path.join(voice_parts_dir, f"voice_{idx:04d}.mp3")
        if not os.path.isfile(part_path) or os.path.getsize(part_path) <= 0:
            durations.append(None)
            continue
        clip = trim_silence(AudioSegment.from_file(part_path))
        durations.append(max(1, len(clip)))
    return durations


# Lập kế hoạch đồng bộ 3 tầng: mượn khoảng lặng → tua nhẹ giọng ≤ 1.2x → làm chậm video phần còn dư.
def plan_smart_sync(
    segments: list[dict],
    voice_durations_ms: list[int | None],
    video_duration_s: float,
    *,
    gap_buffer_s: float = GAP_BUFFER_SECONDS,
    max_voice_speed: float = MAX_SMART_VOICE_SPEED,
    min_video_speed: float = MIN_SMART_VIDEO_SPEED,
) -> SyncPlan:
    duration_s = max(0.0, float(video_duration_s))
    if duration_s <= 0 or not segments:
        base = [TimeStretchSegment(0.0, duration_s, 0.0, duration_s, 1.0)] if duration_s > 0 else []
        return SyncPlan(base, [dict(item) for item in segments], duration_s, False)

    # Bước 1: Tính vùng khung thời gian khả dụng (tầng 1 mượn khoảng lặng) và đoạn cần làm chậm video (tầng 3).
    slowdown_windows: list[tuple[float, float, float]] = []
    borrowed_ends: list[float] = []
    cursor_limit = 0.0

    for idx, seg in enumerate(segments):
        seg_start = max(cursor_limit, min(duration_s, float(seg.get("start", 0.0) or 0.0)))
        seg_end = max(seg_start, min(duration_s, float(seg.get("end", seg_start) or seg_start)))
        next_start = (
            min(duration_s, float(segments[idx + 1].get("start", duration_s) or duration_s))
            if idx + 1 < len(segments)
            else duration_s
        )
        # Tầng 1: cho phép mượn khoảng lặng trước câu kế tiếp (chừa đệm gap_buffer_s).
        max_borrow = next_start - gap_buffer_s if idx + 1 < len(segments) else duration_s
        borrowable_end = max(seg_end, min(duration_s, max_borrow))
        voice_ms = voice_durations_ms[idx] if idx < len(voice_durations_ms) else None
        if voice_ms is None or voice_ms <= 0 or borrowable_end <= seg_start + _MIN_INTERVAL_SECONDS:
            borrowed_ends.append(seg_end)
            cursor_limit = max(cursor_limit, seg_end)
            continue

        voice_s = voice_ms / 1000.0
        available_s = borrowable_end - seg_start

        if voice_s <= available_s:
            # Vừa khít trong khung (kể cả sau khi mượn khoảng lặng) → không cần tua giọng hay làm chậm video.
            used_end = min(borrowable_end, max(seg_end, seg_start + voice_s))
            borrowed_ends.append(used_end)
            cursor_limit = max(cursor_limit, used_end)
            continue

        # Tầng 2: nếu tua nhẹ giọng <= max_voice_speed đã vừa khung thì không làm chậm video.
        if voice_s <= available_s * max_voice_speed:
            borrowed_ends.append(borrowable_end)
            cursor_limit = max(cursor_limit, borrowable_end)
            continue

        # Tầng 3: giọng vẫn dài hơn sau tầng 1 & 2 → làm chậm đoạn video [seg_start, borrowable_end].
        needed_output_s = voice_s / max_voice_speed
        video_speed = max(min_video_speed, min(1.0, available_s / needed_output_s))
        slowdown_windows.append((seg_start, borrowable_end, video_speed))
        borrowed_ends.append(borrowable_end)
        cursor_limit = max(cursor_limit, borrowable_end)

    # Bước 2: Ghép thành danh sách TimeStretchSegment phủ kín [0, duration_s].
    timeline_segments: list[TimeStretchSegment] = []
    src_cursor = 0.0
    out_cursor = 0.0

    for win_start, win_end, speed in slowdown_windows:
        if win_start > src_cursor + _MIN_INTERVAL_SECONDS:
            normal_dur = win_start - src_cursor
            timeline_segments.append(
                TimeStretchSegment(src_cursor, win_start, out_cursor, out_cursor + normal_dur, 1.0)
            )
            out_cursor += normal_dur
            src_cursor = win_start
        seg_start = max(src_cursor, win_start)
        if win_end > seg_start + _MIN_INTERVAL_SECONDS:
            src_dur = win_end - seg_start
            out_dur = src_dur / speed
            timeline_segments.append(
                TimeStretchSegment(seg_start, win_end, out_cursor, out_cursor + out_dur, speed)
            )
            out_cursor += out_dur
            src_cursor = win_end

    if duration_s > src_cursor + _MIN_INTERVAL_SECONDS:
        tail_dur = duration_s - src_cursor
        timeline_segments.append(
            TimeStretchSegment(src_cursor, duration_s, out_cursor, out_cursor + tail_dur, 1.0)
        )
        out_cursor += tail_dur
    elif not timeline_segments:
        timeline_segments.append(TimeStretchSegment(0.0, duration_s, 0.0, duration_s, 1.0))
        out_cursor = duration_s

    has_slowdown = any(seg.speed < 0.999 for seg in timeline_segments)
    preliminary_plan = SyncPlan(timeline_segments, [], round(out_cursor, 4), has_slowdown)

    # Bước 3: Ánh xạ toàn bộ câu phụ đề (start, end) sang hệ trục thời gian đầu ra.
    mapped_segments: list[dict] = []
    for idx, seg in enumerate(segments):
        src_start = max(0.0, min(duration_s, float(seg.get("start", 0.0) or 0.0)))
        src_end = max(src_start, min(duration_s, borrowed_ends[idx]))
        out_start = map_time(src_start, preliminary_plan)
        out_end = max(out_start + 0.05, map_time(src_end, preliminary_plan))
        mapped_segments.append(
            {
                **seg,
                "start": round(out_start, 3),
                "end": round(min(preliminary_plan.total_output_duration_s, out_end), 3),
            }
        )

    return SyncPlan(
        timeline_segments=timeline_segments,
        mapped_segments=mapped_segments,
        total_output_duration_s=round(out_cursor, 4),
        has_video_slowdown=has_slowdown,
    )


# Ánh xạ một mốc thời gian nguồn (giây) sang mốc thời gian tương ứng trên video đã kéo chậm.
def map_time(source_time_s: float, plan: SyncPlan) -> float:
    t = max(0.0, float(source_time_s))
    if not plan.timeline_segments:
        return t
    for seg in plan.timeline_segments:
        if t <= seg.source_end_s + 1e-6:
            offset = max(0.0, t - seg.source_start_s)
            return seg.output_start_s + (offset / seg.speed)
    return plan.total_output_duration_s


# Ánh xạ ngược một mốc thời gian trên trục đã kéo chậm (giây) về mốc thời gian gốc của tài liệu.
def unmap_time(output_time_s: float, plan: SyncPlan) -> float:
    t = max(0.0, float(output_time_s))
    if not plan.timeline_segments:
        return t
    for seg in plan.timeline_segments:
        if t <= seg.output_end_s + 1e-6:
            offset = max(0.0, t - seg.output_start_s)
            return min(seg.source_end_s, seg.source_start_s + (offset * seg.speed))
    return plan.timeline_segments[-1].source_end_s


# Tạo bản sao EditorDocument đã ánh xạ sang trục thời gian kéo chậm để render không cắt cụt video.
def map_editor_document(document, plan: SyncPlan, *, baked_video_path: str = ""):
    if document is None or not plan.has_video_slowdown:
        return document
    from icebearsub.schemas.editor import SourceEditDecision

    mapped = document.model_copy(deep=True)
    total_ms = max(1, int(round(plan.total_output_duration_s * 1000)))
    mapped.sequence.duration_ms = total_ms
    # Video trung gian smart-sync đã là luồng hình ảnh liên tục trên trục thời gian mới.
    mapped.sequence.edit_decisions = [
        SourceEditDecision(
            decision_id="source-decision-1",
            source_start_ms=0,
            source_end_ms=total_ms,
            sequence_start_ms=0,
        )
    ]
    if baked_video_path:
        for asset in mapped.assets:
            if asset.asset_id == mapped.sequence.source_asset_id or asset.kind == "source":
                asset.path = baked_video_path
                asset.duration_ms = total_ms
                asset.fingerprint = ""
    mapped_by_id = {
        str(item.get("segment_id") or ""): item
        for item in plan.mapped_segments
        if isinstance(item, dict) and item.get("segment_id")
    }
    for clip in mapped.clips:
        if clip.track_id in {"subtitles", "voice"} and clip.segment_id in mapped_by_id:
            seg = mapped_by_id[clip.segment_id]
            start_ms = max(0, int(round(float(seg.get("start", 0.0) or 0.0) * 1000)))
            end_ms = max(start_ms + 50, int(round(float(seg.get("end", 0.0) or 0.0) * 1000)))
            clip.start_ms = start_ms
            clip.duration_ms = end_ms - start_ms
            if clip.source_out_ms:
                clip.source_out_ms = clip.source_in_ms + clip.duration_ms
        elif baked_video_path and clip.track_id in {"source-video", "source-audio"}:
            clip.start_ms = 0
            clip.duration_ms = total_ms
            clip.source_in_ms = 0
            clip.source_out_ms = total_ms
        elif (
            clip.track_id in {"source-video", "source-audio", "music", "result", "overlays"}
            or clip.kind in {"ocr", "result"}
        ):
            start_s = float(clip.start_ms) / 1000.0
            end_s = float(clip.start_ms + clip.duration_ms) / 1000.0
            new_start_ms = max(0, int(round(map_time(start_s, plan) * 1000)))
            new_end_ms = max(new_start_ms + 50, int(round(map_time(end_s, plan) * 1000)))
            clip.start_ms = new_start_ms
            clip.duration_ms = new_end_ms - new_start_ms
            if clip.source_out_ms:
                clip.source_out_ms = clip.source_in_ms + clip.duration_ms
    return mapped


# Ánh xạ danh sách khoảng thời gian hiển thị phụ đề gốc (cho OCR blur) theo kế hoạch làm chậm.
def map_intervals(intervals: list[tuple[float, float]] | None, plan: SyncPlan) -> list[tuple[float, float]]:
    if not intervals:
        return []
    mapped: list[tuple[float, float]] = []
    for start, end in intervals:
        new_start = round(map_time(start, plan), 3)
        new_end = round(map_time(end, plan), 3)
        if new_end > new_start + 0.01:
            mapped.append((new_start, new_end))
    return mapped


# Dùng FFmpeg dựng video trung gian đã làm chậm đúng các đoạn thoại cần thêm thời gian (xuất CFR mượt).
def render_time_stretched_video(
    video_path: str,
    output_path: str,
    plan: SyncPlan,
    video_id: str,
    *,
    preview_mode: bool = False,
) -> str:
    if not plan.has_video_slowdown:
        return video_path
    check_cancellation(video_id)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    labels: list[str] = []
    for idx, seg in enumerate(plan.timeline_segments):
        pts_scale = 1.0 / seg.speed
        label = f"[v{idx}]"
        parts.append(
            f"[0:v]trim=start={seg.source_start_s:.6f}:end={seg.source_end_s:.6f},"
            f"setpts=(PTS-STARTPTS)*{pts_scale:.6f}{label}"
        )
        labels.append(label)
    if preview_mode:
        post_chain = (
            "scale=w='min(1280,iw)':h='min(1280,ih)':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2,fps=30,format=yuv420p"
        )
    else:
        post_chain = "fps=30,format=yuv420p"
    filter_script = (
        ";\n".join(parts)
        + f";\n{''.join(labels)}concat=n={len(labels)}:v=1:a=0,{post_chain}[vout]\n"
    )

    handle, script_path = tempfile.mkstemp(prefix="sync-video-", suffix=".ffscript", dir=str(Path(output_path).parent))
    os.close(handle)
    try:
        Path(script_path).write_text(filter_script, encoding="utf-8")
        log_to_video(
            video_id,
            f"Applying smart video slowdown ({len(plan.timeline_segments)} segments -> "
            f"{plan.total_output_duration_s:.2f}s, preview={preview_mode}).",
            component="RENDER",
        )
        preset = "ultrafast" if preview_mode else "veryfast"
        crf = 23 if preview_mode else 16
        from icebearsub.utils.ffmpeg import mark_video_encoder_failed, preferred_video_encoder

        video_encoder, encoder_args = preferred_video_encoder(crf)
        if video_encoder == "h264_nvenc" and preview_mode:
            encoder_args = ["-preset", "p2", "-cq", str(crf)]
        elif video_encoder == "libx264":
            encoder_args = ["-preset", preset, "-crf", str(crf)]

        # Chạy lệnh FFmpeg kéo chậm video với bộ mã hóa phần cứng hoặc CPU được chọn.
        def _run_slowdown_encode(enc: str, enc_args: list[str]) -> tuple[int, str]:
            command = [
                _binary("ffmpeg"), "-y", "-v", "error", "-i", video_path,
                "-filter_complex_script", script_path,
                "-map", "[vout]", "-an",
                "-fps_mode", "cfr", "-r", "30",
                "-c:v", enc, *enc_args, "-pix_fmt", "yuv420p",
                output_path,
            ]
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _stdout, stderr = communicate_process(
                video_id, process, label="Smart video slowdown", timeout_seconds=MEDIA_PROCESS_TIMEOUT_SECONDS
            )
            check_cancellation(video_id)
            return process.returncode, stderr

        returncode, stderr = _run_slowdown_encode(video_encoder, encoder_args)
        if returncode != 0 and video_encoder != "libx264":
            mark_video_encoder_failed(video_encoder)
            log_to_video(
                video_id,
                f"Hardware encoder {video_encoder} failed during smart slowdown; retrying with libx264.",
                component="RENDER",
            )
            returncode, stderr = _run_slowdown_encode("libx264", ["-preset", preset, "-crf", str(crf)])
        if returncode != 0:
            raise RuntimeError(f"Smart video slowdown failed ({returncode}): {stderr[-900:]}")
        return output_path
    finally:
        try:
            os.remove(script_path)
        except FileNotFoundError:
            pass


# Dùng FFmpeg kéo chậm track âm thanh nền (no_vocals/gốc) đồng khớp với các đoạn video đã làm chậm.
def render_time_stretched_audio(
    audio_path: str,
    output_path: str,
    plan: SyncPlan,
    video_id: str,
) -> str:
    if not plan.has_video_slowdown or not audio_path or not os.path.isfile(audio_path):
        return audio_path
    check_cancellation(video_id)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    labels: list[str] = []
    for idx, seg in enumerate(plan.timeline_segments):
        label = f"[a{idx}]"
        tempo_part = f",{_atempo_filters(seg.speed)}" if seg.speed < 0.999 else ""
        parts.append(
            f"[0:a]atrim=start={seg.source_start_s:.6f}:end={seg.source_end_s:.6f},"
            f"asetpts=PTS-STARTPTS{tempo_part}{label}"
        )
        labels.append(label)
    filter_script = ";\n".join(parts) + f";\n{''.join(labels)}concat=n={len(labels)}:v=0:a=1[aout]\n"

    handle, script_path = tempfile.mkstemp(prefix="sync-audio-", suffix=".ffscript", dir=str(Path(output_path).parent))
    os.close(handle)
    try:
        Path(script_path).write_text(filter_script, encoding="utf-8")
        command = [
            _binary("ffmpeg"), "-y", "-v", "error", "-i", audio_path,
            "-filter_complex_script", script_path,
            "-map", "[aout]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le",
            output_path,
        ]
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        _stdout, stderr = communicate_process(
            video_id, process, label="Smart background audio slowdown", timeout_seconds=MEDIA_PROCESS_TIMEOUT_SECONDS
        )
        check_cancellation(video_id)
        if process.returncode != 0:
            raise RuntimeError(f"Smart background audio slowdown failed ({process.returncode}): {stderr[-900:]}")
        return output_path
    finally:
        try:
            os.remove(script_path)
        except FileNotFoundError:
            pass

