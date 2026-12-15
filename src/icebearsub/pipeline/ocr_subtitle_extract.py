"""Trích xuất phụ đề trực tiếp từ chữ in trên video (Hardsub OCR) và gộp với ASR."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from icebearsub.pipeline.process_registry import check_cancellation, communicate_process
from icebearsub.pipeline.subtitle_ocr import (
    OCR_FRAME_MAX_WIDTH,
    OCR_SAMPLE_TIMEOUT_SECONDS,
    _is_meaningful,
    _ocr_engine,
    detect_original_subtitle_region,
)
from icebearsub.pipeline.timing_contract import TIMING_SOURCE
from icebearsub.services.video_store import log_to_video
from icebearsub.utils.atomic_file import atomic_json
from icebearsub.utils.ffmpeg import get_video_dimensions, get_video_duration

DEFAULT_OCR_SAMPLE_FPS = 3.0
MAX_OCR_SAMPLE_FRAMES = 3600
MIN_OCR_TEXT_CONFIDENCE = 0.60
MIN_SEGMENT_DURATION_SECONDS = 0.25
FUZZY_MATCH_THRESHOLD = 0.80

_HAN_RE = re.compile(r"[\u3400-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_COMPARE_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)


# Chuẩn hóa chuỗi để so sánh độ giống nhau giữa các frame OCR liên tiếp.
def _normalise_for_compare(text: str) -> str:
    return _COMPARE_STRIP_RE.sub("", str(text or "").casefold())


# Kiểm tra hai đoạn text OCR có thuộc cùng một câu phụ đề hay không.
def _texts_match(left: str, right: str, threshold: float = FUZZY_MATCH_THRESHOLD) -> bool:
    norm_left = _normalise_for_compare(left)
    norm_right = _normalise_for_compare(right)
    if not norm_left or not norm_right:
        return False
    if norm_left == norm_right:
        return True
    return SequenceMatcher(None, norm_left, norm_right).ratio() >= threshold


# Nhận diện ngôn ngữ chủ đạo của một đoạn phụ đề OCR (ưu tiên Trung/Anh/Nhật/Hàn).
def _detect_ocr_language(text: str) -> str:
    value = str(text or "")
    if _KANA_RE.search(value):
        return "ja"
    if _HANGUL_RE.search(value):
        return "ko"
    if _HAN_RE.search(value):
        return "zh"
    return "en"


# Chọn câu đại diện sạch và xuất hiện nhiều nhất trong một cụm frame giống nhau.
def _pick_representative_text(texts: list[str]) -> str:
    counts = Counter(item.strip() for item in texts if item and item.strip())
    if not counts:
        return ""
    best_text, _ = max(counts.items(), key=lambda pair: (pair[1], len(pair[0])))
    return best_text


# Gom danh sách (thời điểm, text) theo từng frame thành các đoạn phụ đề có start/end.
def group_ocr_observations(
    observations: list[tuple[float, str]],
    frame_interval: float,
    *,
    duration: float | None = None,
) -> list[dict]:
    if not observations or frame_interval <= 0:
        return []

    groups: list[dict] = []
    for timestamp, raw_text in sorted(observations, key=lambda item: item[0]):
        text = str(raw_text or "").strip()
        if not text or not _is_meaningful(text):
            continue
        if groups and (timestamp - groups[-1]["last_ts"]) <= frame_interval * 1.6 and _texts_match(groups[-1]["texts"][-1], text):
            groups[-1]["last_ts"] = timestamp
            groups[-1]["texts"].append(text)
        else:
            groups.append({"start": timestamp, "last_ts": timestamp, "texts": [text]})

    segments: list[dict] = []
    for group in groups:
        chosen = _pick_representative_text(group["texts"])
        if not chosen:
            continue
        start = max(0.0, float(group["start"]))
        end = float(group["last_ts"]) + frame_interval
        if duration is not None and duration > 0:
            end = min(float(duration), end)
        if segments and start - segments[-1]["end"] <= 0.30 and _texts_match(segments[-1]["text"], chosen, threshold=0.85):
            segments[-1]["end"] = max(segments[-1]["end"], end)
            if len(chosen) > len(segments[-1]["text"]):
                segments[-1]["text"] = chosen
            continue
        if end - start < MIN_SEGMENT_DURATION_SECONDS:
            continue
        segments.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": chosen,
                "language": _detect_ocr_language(chosen),
                "language_confidence": 0.9,
                "timing_source": TIMING_SOURCE,
            }
        )
    return segments


# Gộp kết quả OCR (lấy chữ làm chính) với ASR (căn timing và lấp đoạn thiếu hardsub).
def merge_ocr_with_asr(
    ocr_segments: list[dict],
    asr_segments: list[dict],
    *,
    timing_snap_seconds: float = 0.60,
    min_asr_gap_coverage: float = 0.25,
) -> list[dict]:
    if not ocr_segments:
        return [dict(item) for item in asr_segments]
    if not asr_segments:
        return [dict(item) for item in ocr_segments]

    ordered_ocr = sorted((dict(item) for item in ocr_segments), key=lambda item: (float(item["start"]), float(item["end"])))
    ordered_asr = sorted((dict(item) for item in asr_segments), key=lambda item: (float(item["start"]), float(item["end"])))

    refined_ocr: list[dict] = []
    for idx, ocr in enumerate(ordered_ocr):
        o_start = float(ocr["start"])
        o_end = float(ocr["end"])
        prev_end = float(ordered_ocr[idx - 1]["end"]) if idx > 0 else 0.0
        next_start = float(ordered_ocr[idx + 1]["start"]) if idx + 1 < len(ordered_ocr) else float("inf")

        overlapping_asr = [
            asr
            for asr in ordered_asr
            if min(o_end + 0.35, float(asr["end"])) > max(o_start - 0.35, float(asr["start"]))
        ]
        if overlapping_asr:
            first_asr_start = float(overlapping_asr[0]["start"])
            last_asr_end = float(overlapping_asr[-1]["end"])
            if abs(first_asr_start - o_start) <= timing_snap_seconds and first_asr_start >= prev_end:
                o_start = first_asr_start
            if abs(last_asr_end - o_end) <= timing_snap_seconds and last_asr_end <= next_start:
                o_end = last_asr_end
        if o_end - o_start >= MIN_SEGMENT_DURATION_SECONDS:
            refined_ocr.append(
                {
                    **ocr,
                    "start": round(max(0.0, o_start), 3),
                    "end": round(max(o_start + MIN_SEGMENT_DURATION_SECONDS, o_end), 3),
                    "timing_source": TIMING_SOURCE,
                }
            )

    gap_asr: list[dict] = []
    for asr in ordered_asr:
        a_start = float(asr["start"])
        a_end = float(asr["end"])
        a_dur = max(0.01, a_end - a_start)
        overlap = sum(
            max(0.0, min(a_end, float(ocr["end"])) - max(a_start, float(ocr["start"])))
            for ocr in refined_ocr
        )
        if overlap / a_dur < min_asr_gap_coverage and a_dur >= MIN_SEGMENT_DURATION_SECONDS:
            gap_asr.append({**asr, "timing_source": TIMING_SOURCE})

    combined = sorted(refined_ocr + gap_asr, key=lambda item: (float(item["start"]), float(item["end"])))
    normalized: list[dict] = []
    for item in combined:
        start = float(item["start"])
        end = float(item["end"])
        if normalized and start < float(normalized[-1]["end"]):
            start = float(normalized[-1]["end"])
        if end - start < MIN_SEGMENT_DURATION_SECONDS:
            continue
        normalized.append({**item, "start": round(start, 3), "end": round(end, 3)})
    return normalized


# Đọc và ghép các dòng chữ OCR nhận diện được trong một frame đã crop.
def _read_frame_text(frame_path: Path) -> str:
    output = _ocr_engine()(str(frame_path))
    boxes = getattr(output, "boxes", None)
    texts = getattr(output, "txts", None)
    scores = getattr(output, "scores", None)
    boxes = [] if boxes is None else boxes
    texts = [] if texts is None else texts
    scores = [] if scores is None else scores
    items: list[tuple[float, float, float, str]] = []
    for box, text, score in zip(boxes, texts, scores):
        try:
            conf = float(score)
        except (TypeError, ValueError):
            continue
        value = str(text or "").strip()
        if conf < MIN_OCR_TEXT_CONFIDENCE or not _is_meaningful(value):
            continue
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            cy = (min(ys) + max(ys)) / 2.0
            cx = min(xs)
            height = max(1.0, max(ys) - min(ys))
        except (TypeError, ValueError, IndexError):
            continue
        items.append((cy, cx, height, value))
    if not items:
        return ""
    items.sort(key=lambda row: (row[0], row[1]))
    lines: list[list[tuple[float, float, float, str]]] = []
    for item in items:
        if lines:
            avg_y = sum(entry[0] for entry in lines[-1]) / len(lines[-1])
            avg_h = sum(entry[2] for entry in lines[-1]) / len(lines[-1])
            if abs(item[0] - avg_y) <= avg_h * 0.6:
                lines[-1].append(item)
                continue
        lines.append([item])
    rendered_lines = [
        " ".join(entry[3] for entry in sorted(line, key=lambda entry: entry[1]))
        for line in lines
    ]
    return " ".join(part for part in rendered_lines if part).strip()


# Tính bộ lọc crop/scale của FFmpeg từ tọa độ phần trăm vùng quét OCR.
def _ffmpeg_crop_scale_filter(
    source_width: int,
    source_height: int,
    region: dict | None,
) -> str:
    if region and float(region.get("width_percent", 0) or 0) > 0 and float(region.get("height_percent", 0) or 0) > 0:
        pad = 1.5
        x_pct = max(0.0, float(region["x_percent"]) - pad)
        y_pct = max(0.0, float(region["y_percent"]) - pad)
        right_pct = min(100.0, float(region["x_percent"]) + float(region["width_percent"]) + pad)
        bottom_pct = min(100.0, float(region["y_percent"]) + float(region["height_percent"]) + pad)
        crop_x = max(0, int(round(source_width * x_pct / 100.0)))
        crop_y = max(0, int(round(source_height * y_pct / 100.0)))
        crop_w = max(16, int(round(source_width * (right_pct - x_pct) / 100.0)))
        crop_h = max(16, int(round(source_height * (bottom_pct - y_pct) / 100.0)))
        crop_w = min(source_width - crop_x, crop_w)
        crop_h = min(source_height - crop_y, crop_h)
        crop_w -= crop_w % 2
        crop_h -= crop_h % 2
        target_w = min(crop_w, OCR_FRAME_MAX_WIDTH)
        target_w -= target_w % 2
        scale_part = f",scale={max(2, target_w)}:-2" if target_w < crop_w else ""
        return f"crop={max(2, crop_w)}:{max(2, crop_h)}:{crop_x}:{crop_y}{scale_part}"
    target_w = min(source_width, OCR_FRAME_MAX_WIDTH)
    target_w -= target_w % 2
    return f"scale={max(2, target_w)}:-2"


# Trích xuất phụ đề trực tiếp từ video bằng OCR trên vùng đã chọn hoặc tự động phát hiện.
def extract_subtitles_via_ocr(
    video_path: str,
    output_json_path: str,
    video_id: str,
    *,
    temp_dir: str | None = None,
    region: dict | None = None,
    sample_fps: float = DEFAULT_OCR_SAMPLE_FPS,
    progress_callback: Callable[[str, str], None] | None = None,
) -> tuple[list[dict], str]:
    check_cancellation(video_id)
    duration = get_video_duration(video_path)
    source_width, source_height = get_video_dimensions(video_path)
    if duration <= 0 or source_width <= 0 or source_height <= 0:
        raise RuntimeError("Unable to inspect source video for OCR subtitle extraction.")

    work_dir = temp_dir or str(Path(output_json_path).parent)
    Path(work_dir).mkdir(parents=True, exist_ok=True)

    active_region = region if region and float(region.get("width_percent", 0) or 0) > 0 else None
    if active_region is None:
        if progress_callback:
            progress_callback("detecting_region", "Detecting burned-in subtitle region for OCR")
        active_region = detect_original_subtitle_region(video_path, work_dir, video_id)
        if active_region:
            log_to_video(video_id, "OCR subtitle scan using auto-detected subtitle region.", component="OCR")
        else:
            log_to_video(video_id, "No fixed subtitle region detected; scanning full video frame with OCR.", component="OCR")

    effective_fps = min(float(sample_fps), MAX_OCR_SAMPLE_FRAMES / max(1.0, duration))
    effective_fps = max(0.5, effective_fps)
    frame_interval = 1.0 / effective_fps
    vf_filter = f"fps={effective_fps:.6f},{_ffmpeg_crop_scale_filter(source_width, source_height, active_region)}"

    started = time.monotonic()
    if progress_callback:
        progress_callback("sampling_frames", "Sampling video frames for OCR subtitle extraction")
    log_to_video(video_id, f"Extracting OCR subtitles at {effective_fps:.2f} fps.", component="OCR")

    observations: list[tuple[float, str]] = []
    with tempfile.TemporaryDirectory(prefix="ocr-sub-extract-", dir=work_dir) as frame_dir:
        command = [
            "ffmpeg", "-y", "-loglevel", "error", "-i", video_path,
            "-an", "-vf", vf_filter, "-q:v", "4",
            str(Path(frame_dir) / "frame-%06d.jpg"),
        ]
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        _stdout, stderr = communicate_process(
            video_id,
            process,
            label="OCR subtitle sampling",
            timeout_seconds=OCR_SAMPLE_TIMEOUT_SECONDS,
        )
        check_cancellation(video_id)
        if process.returncode != 0:
            raise RuntimeError(f"Unable to sample frames for OCR subtitle extraction: {stderr[-500:]}")

        frame_paths = sorted(Path(frame_dir).glob("frame-*.jpg"))
        if not frame_paths:
            raise RuntimeError("OCR subtitle scan did not produce any video frames.")

        total = len(frame_paths)
        update_step = max(1, total // 20)
        prev_digest: bytes | None = None
        prev_text = ""
        reused = 0
        for idx, frame_path in enumerate(frame_paths):
            check_cancellation(video_id)
            with frame_path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
            if digest == prev_digest:
                text = prev_text
                reused += 1
            else:
                text = _read_frame_text(frame_path)
                prev_digest = digest
                prev_text = text
            timestamp = idx * frame_interval
            if text:
                observations.append((timestamp, text))
            if progress_callback and (idx + 1 == total or (idx + 1) % update_step == 0):
                progress_callback("ocr_scanning", f"Scanning OCR subtitles ({idx + 1}/{total})")

        if reused:
            log_to_video(video_id, f"OCR subtitle scan skipped {reused} duplicate frames.", component="OCR")

    segments = group_ocr_observations(observations, frame_interval, duration=duration)
    if not segments:
        raise RuntimeError("OCR did not detect any readable subtitles in the selected region.")

    lang_counts = Counter(seg.get("language", "en") for seg in segments)
    primary_language = lang_counts.most_common(1)[0][0]
    atomic_json(output_json_path, segments, indent=2)
    elapsed = time.monotonic() - started
    log_to_video(
        video_id,
        f"Extracted {len(segments)} OCR subtitle segments ({primary_language}) in {elapsed:.1f}s.",
        component="OCR",
    )
    if progress_callback:
        progress_callback("saved", f"Prepared {len(segments)} OCR subtitle sentences")
    return segments, primary_language

