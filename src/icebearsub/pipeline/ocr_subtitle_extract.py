"""Trích xuất phụ đề trực tiếp từ video theo thuật toán VideOCR (ROI trên RAM, lọc sáng, SSIM, gom câu theo độ tương đồng & trọng số tin cậy) và gộp với ASR."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
import re
import time

import cv2
import numpy as np

from icebearsub.pipeline.process_registry import check_cancellation
from icebearsub.pipeline.subtitle_ocr import (
    _ocr_engine,
    detect_original_subtitle_region,
)
from icebearsub.pipeline.timing_contract import TIMING_SOURCE
from icebearsub.services.video_store import log_to_video
from icebearsub.utils.atomic_file import atomic_json
from icebearsub.utils.ffmpeg import get_video_dimensions, get_video_duration

DEFAULT_OCR_SAMPLE_FPS = 3.0
MAX_OCR_SAMPLE_FRAMES = 3600
OCR_EXTRACT_MAX_WIDTH = 1920
DEFAULT_CONF_THRESHOLD = 0.60
DEFAULT_SIM_THRESHOLD = 80
DEFAULT_SSIM_THRESHOLD = 92
DEFAULT_BRIGHTNESS_THRESHOLD = 0
DEFAULT_MAX_MERGE_GAP_SECONDS = 0.30
MIN_SEGMENT_DURATION_SECONDS = 0.25

_SSIM_C1 = (0.01 * 255.0) ** 2
_SSIM_C2 = (0.03 * 255.0) ** 2
_SSIM_COMPARE_MAX_WIDTH = 360

_HAN_RE = re.compile(r"[\u3400-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_COMPARE_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)


# Kiểm tra đoạn text OCR có ý nghĩa (chấp nhận từ 1 chữ CJK trở lên, hoặc từ 2 ký tự chữ/số trở lên với Latin).
def _is_meaningful_subtitle_text(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    if _CJK_CHAR_RE.search(value):
        return True
    return sum(character.isalnum() for character in value) >= 2


# Ghép các box chữ trên cùng một dòng: không chèn khoảng trắng giữa ký tự CJK, chỉ chèn khi nối chữ/số Latin.
def _join_line_boxes(parts: list[str]) -> str:
    joined = ""
    for raw in parts:
        piece = str(raw or "").strip()
        if not piece:
            continue
        if not joined:
            joined = piece
            continue
        prev_ch = joined[-1]
        next_ch = piece[0]
        if prev_ch.isascii() and prev_ch.isalnum() and next_ch.isascii() and next_ch.isalnum():
            joined += " " + piece
        else:
            joined += piece
    return joined


# Chuẩn hóa chuỗi để so sánh độ giống nhau giữa các frame OCR liên tiếp.
def _normalise_for_compare(text: str) -> str:
    return _COMPARE_STRIP_RE.sub("", str(text or "").casefold())


# Tính tỷ lệ tương đồng chuỗi (0..100) theo kiểu VideOCR sim_threshold.
def _text_similarity_percent(left: str, right: str) -> float:
    norm_left = _normalise_for_compare(left)
    norm_right = _normalise_for_compare(right)
    if not norm_left or not norm_right:
        return 0.0
    if norm_left == norm_right:
        return 100.0
    return SequenceMatcher(None, norm_left, norm_right).ratio() * 100.0


# Kiểm tra hai đoạn text OCR có thuộc cùng một câu phụ đề hay không.
def _texts_match(left: str, right: str, sim_threshold: float = DEFAULT_SIM_THRESHOLD) -> bool:
    return _text_similarity_percent(left, right) >= float(sim_threshold)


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


# Chọn câu đại diện tốt nhất trong cụm bằng biểu quyết có trọng số độ tin cậy (confidence-weighted voting).
def _pick_representative_text(entries: list[tuple[str, float]]) -> tuple[str, float]:
    score_sum: dict[str, float] = defaultdict(float)
    counts: Counter[str] = Counter()
    for raw_text, conf in entries:
        cleaned = str(raw_text or "").strip()
        if not cleaned:
            continue
        weight = max(0.05, float(conf))
        score_sum[cleaned] += weight
        counts[cleaned] += 1
    if not score_sum:
        return "", 0.0
    best_text = max(score_sum.keys(), key=lambda txt: (score_sum[txt], counts[txt], len(txt)))
    avg_conf = min(1.0, score_sum[best_text] / max(1, counts[best_text]))
    return best_text, round(avg_conf, 3)


# Áp dụng lọc ngưỡng độ sáng (brightness_threshold của VideOCR): tô đen mọi pixel tối hơn ngưỡng.
def apply_brightness_threshold(bgr_frame: np.ndarray, brightness_threshold: int) -> np.ndarray:
    threshold = max(0, min(255, int(brightness_threshold or 0)))
    if threshold <= 0:
        return bgr_frame
    gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
    mask = gray >= threshold
    filtered = np.zeros_like(bgr_frame)
    filtered[mask] = bgr_frame[mask]
    return filtered


# Chuyển frame ROI sang ảnh xám thu nhỏ để so sánh SSIM nhanh và ổn định.
def _to_compare_gray(bgr_frame: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    if width > _SSIM_COMPARE_MAX_WIDTH:
        new_h = max(8, round(height * _SSIM_COMPARE_MAX_WIDTH / width))
        gray = cv2.resize(gray, (_SSIM_COMPARE_MAX_WIDTH, new_h), interpolation=cv2.INTER_AREA)
    return gray


# Kiểm tra frame ROI có trống (đen hoàn toàn hoặc gần như đồng màu) để bỏ qua OCR.
def is_empty_frame(gray_frame: np.ndarray, *, brightness_threshold: int = 0) -> bool:
    if gray_frame.size == 0:
        return True
    if int(brightness_threshold or 0) > 0:
        bright_pixels = int(np.count_nonzero(gray_frame > 0))
        return bright_pixels < max(16, int(gray_frame.size * 0.002))
    return float(gray_frame.std()) < 2.0


# Tính chỉ số tương đồng cấu trúc SSIM (0.0 .. 1.0) giữa hai ảnh xám cùng kích thước.
def compute_ssim(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    if gray_a.shape != gray_b.shape or gray_a.size == 0:
        return 0.0
    img1 = gray_a.astype(np.float64)
    img2 = gray_b.astype(np.float64)
    ksize = (11, 11) if min(gray_a.shape[:2]) >= 11 else (3, 3)
    mu1 = cv2.GaussianBlur(img1, ksize, 1.5)
    mu2 = cv2.GaussianBlur(img2, ksize, 1.5)
    mu1_sq = mu1 * mu1
    mu2_sq = mu2 * mu2
    mu1_mu2 = mu1 * mu2
    sigma1_sq = cv2.GaussianBlur(img1 * img1, ksize, 1.5) - mu1_sq
    sigma2_sq = cv2.GaussianBlur(img2 * img2, ksize, 1.5) - mu2_sq
    sigma12 = cv2.GaussianBlur(img1 * img2, ksize, 1.5) - mu1_mu2
    numerator = (2.0 * mu1_mu2 + _SSIM_C1) * (2.0 * sigma12 + _SSIM_C2)
    denominator = (mu1_sq + mu2_sq + _SSIM_C1) * (sigma1_sq + sigma2_sq + _SSIM_C2)
    ssim_map = numerator / np.maximum(denominator, 1e-12)
    return float(np.clip(ssim_map.mean(), 0.0, 1.0))


# Kiểm tra hai frame liên tiếp có giống nhau vượt ngưỡng SSIM/pixel để bỏ qua suy luận OCR.
def frames_are_similar(
    prev_gray: np.ndarray | None,
    curr_gray: np.ndarray,
    *,
    ssim_threshold: int = DEFAULT_SSIM_THRESHOLD,
    brightness_threshold: int = 0,
) -> bool:
    if prev_gray is None or prev_gray.shape != curr_gray.shape:
        return False
    if np.array_equal(prev_gray, curr_gray):
        return True
    threshold_ratio = max(0.50, min(0.999, float(ssim_threshold) / 100.0))
    if compute_ssim(prev_gray, curr_gray) >= threshold_ratio:
        return True
    if int(brightness_threshold or 0) > 0:
        diff_pixels = int(np.count_nonzero(cv2.absdiff(prev_gray, curr_gray) > 25))
        if diff_pixels <= max(24, int(curr_gray.size * 0.004)):
            return True
    return False


# Tính tọa độ pixel cắt vùng ROI (có nới nhẹ 1.5% viền) trên khung hình nguồn.
def _crop_bounds(source_width: int, source_height: int, region: dict | None) -> tuple[int, int, int, int]:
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
        return crop_x, crop_y, max(2, crop_w), max(2, crop_h)
    return 0, 0, source_width, source_height


# Tính bộ lọc crop/scale của FFmpeg từ tọa độ phần trăm vùng quét OCR (giữ tương thích test/fallback).
def _ffmpeg_crop_scale_filter(
    source_width: int,
    source_height: int,
    region: dict | None,
) -> str:
    if region and float(region.get("width_percent", 0) or 0) > 0 and float(region.get("height_percent", 0) or 0) > 0:
        crop_x, crop_y, crop_w, crop_h = _crop_bounds(source_width, source_height, region)
        crop_w -= crop_w % 2
        crop_h -= crop_h % 2
        target_w = min(crop_w, OCR_EXTRACT_MAX_WIDTH)
        target_w -= target_w % 2
        scale_part = f",scale={max(2, target_w)}:-2" if target_w < crop_w else ""
        return f"crop={max(2, crop_w)}:{max(2, crop_h)}:{crop_x}:{crop_y}{scale_part}"
    target_w = min(source_width, OCR_EXTRACT_MAX_WIDTH)
    target_w -= target_w % 2
    return f"scale={max(2, target_w)}:-2"


# Gom danh sách quan sát theo từng frame thành các đoạn phụ đề có start/end theo chuẩn VideOCR.
def group_ocr_observations(
    observations: list[tuple[float, str]] | list[tuple[float, str, float]],
    frame_interval: float,
    *,
    duration: float | None = None,
    sim_threshold: float = DEFAULT_SIM_THRESHOLD,
    max_merge_gap: float = DEFAULT_MAX_MERGE_GAP_SECONDS,
    min_sub_duration: float = MIN_SEGMENT_DURATION_SECONDS,
) -> list[dict]:
    if not observations or frame_interval <= 0:
        return []

    normalized_obs: list[tuple[float, str, float]] = []
    for row in observations:
        if len(row) >= 3:
            normalized_obs.append((float(row[0]), str(row[1] or ""), float(row[2])))
        else:
            normalized_obs.append((float(row[0]), str(row[1] or ""), 0.9))

    groups: list[dict] = []
    for timestamp, raw_text, conf in sorted(normalized_obs, key=lambda item: item[0]):
        text = raw_text.strip()
        if not text or not _is_meaningful_subtitle_text(text):
            continue
        if (
            groups
            and (timestamp - groups[-1]["last_ts"]) <= frame_interval * 1.65
            and _texts_match(groups[-1]["entries"][-1][0], text, sim_threshold=sim_threshold)
        ):
            groups[-1]["last_ts"] = timestamp
            groups[-1]["entries"].append((text, conf))
        else:
            groups.append({"start": timestamp, "last_ts": timestamp, "entries": [(text, conf)]})

    segments: list[dict] = []
    merge_sim = max(85.0, float(sim_threshold))
    for group in groups:
        chosen, chosen_conf = _pick_representative_text(group["entries"])
        if not chosen:
            continue
        start = max(0.0, float(group["start"]))
        end = float(group["last_ts"]) + frame_interval
        if duration is not None and duration > 0:
            end = min(float(duration), end)
        if segments and start - segments[-1]["end"] <= max_merge_gap and _texts_match(
            segments[-1]["text"], chosen, sim_threshold=merge_sim
        ):
            segments[-1]["end"] = round(max(segments[-1]["end"], end), 3)
            if chosen_conf > float(segments[-1].get("language_confidence", 0.0)):
                segments[-1]["text"] = chosen
                segments[-1]["language_confidence"] = chosen_conf
            continue
        if end - start < min_sub_duration:
            continue
        segments.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": chosen,
                "language": _detect_ocr_language(chosen),
                "language_confidence": chosen_conf,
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


# Đọc và ghép các dòng chữ OCR cùng điểm tin cậy trung bình từ ảnh mảng NumPy hoặc đường dẫn file.
def _read_frame_text_and_confidence(
    frame_input: Path | str | np.ndarray,
    *,
    conf_threshold: float = DEFAULT_CONF_THRESHOLD,
) -> tuple[str, float]:
    target = str(frame_input) if isinstance(frame_input, Path) else frame_input
    output = _ocr_engine()(target)
    boxes = getattr(output, "boxes", None)
    texts = getattr(output, "txts", None)
    scores = getattr(output, "scores", None)
    boxes = [] if boxes is None else boxes
    texts = [] if texts is None else texts
    scores = [] if scores is None else scores
    items: list[tuple[float, float, float, str, float]] = []
    for box, text, score in zip(boxes, texts, scores):
        try:
            conf = float(score)
        except (TypeError, ValueError):
            continue
        value = str(text or "").strip()
        if conf < conf_threshold or not _is_meaningful_subtitle_text(value):
            continue
        try:
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
            cy = (min(ys) + max(ys)) / 2.0
            cx = min(xs)
            height = max(1.0, max(ys) - min(ys))
        except (TypeError, ValueError, IndexError):
            continue
        items.append((cy, cx, height, value, conf))
    if not items:
        return "", 0.0
    items.sort(key=lambda row: (row[0], row[1]))
    lines: list[list[tuple[float, float, float, str, float]]] = []
    for item in items:
        if lines:
            avg_y = sum(entry[0] for entry in lines[-1]) / len(lines[-1])
            avg_h = sum(entry[2] for entry in lines[-1]) / len(lines[-1])
            if abs(item[0] - avg_y) <= avg_h * 0.6:
                lines[-1].append(item)
                continue
        lines.append([item])
    rendered_lines = [
        _join_line_boxes([entry[3] for entry in sorted(line, key=lambda entry: entry[1])])
        for line in lines
    ]
    avg_conf = sum(entry[4] for entry in items) / len(items)
    return " ".join(part for part in rendered_lines if part).strip(), round(avg_conf, 3)


# Đọc text OCR từ một frame (giữ hàm đơn giản cho caller/unit test).
def _read_frame_text(frame_path: Path | str | np.ndarray) -> str:
    text, _ = _read_frame_text_and_confidence(frame_path)
    return text


# Trích xuất phụ đề trực tiếp từ video theo thuật toán VideOCR (ROI trên RAM + lọc sáng + SSIM).
def extract_subtitles_via_ocr(
    video_path: str,
    output_json_path: str,
    video_id: str,
    *,
    temp_dir: str | None = None,
    region: dict | None = None,
    sample_fps: float = DEFAULT_OCR_SAMPLE_FPS,
    brightness_threshold: int = DEFAULT_BRIGHTNESS_THRESHOLD,
    ssim_threshold: int = DEFAULT_SSIM_THRESHOLD,
    sim_threshold: int = DEFAULT_SIM_THRESHOLD,
    conf_threshold: float = DEFAULT_CONF_THRESHOLD,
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
            log_to_video(video_id, "VideOCR subtitle scan using auto-detected subtitle region.", component="OCR")
        else:
            log_to_video(video_id, "No fixed subtitle region detected; scanning full video frame.", component="OCR")

    crop_x, crop_y, crop_w, crop_h = _crop_bounds(source_width, source_height, active_region)
    effective_fps = max(0.5, min(float(sample_fps), MAX_OCR_SAMPLE_FRAMES / max(1.0, duration)))
    started = time.monotonic()

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open source video for VideOCR scan: {video_path}")

    observations: list[tuple[float, str, float]] = []
    total_sampled = 0
    skipped_empty = 0
    skipped_ssim = 0
    inferred_frames = 0
    try:
        video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if video_fps <= 0.1 or video_fps > 240.0:
            video_fps = 30.0
        total_video_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or round(duration * video_fps))
        frame_step = max(1, int(round(video_fps / effective_fps)))
        frame_interval = frame_step / video_fps
        expected_samples = max(1, (max(1, total_video_frames) + frame_step - 1) // frame_step)
        update_step = max(1, expected_samples // 20)

        log_to_video(
            video_id,
            f"VideOCR scan started: step={frame_step} ({video_fps / frame_step:.2f} fps), "
            f"ssim={ssim_threshold}%, brightness={brightness_threshold}, crop={crop_w}x{crop_h}.",
            component="OCR",
        )
        if progress_callback:
            progress_callback("ocr_scanning", f"Scanning OCR subtitles (0/{expected_samples})")

        prev_gray: np.ndarray | None = None
        prev_text = ""
        prev_conf = 0.0
        frame_idx = 0

        while True:
            check_cancellation(video_id)
            if frame_idx % frame_step != 0:
                if not cap.grab():
                    break
                frame_idx += 1
                continue

            ok, frame = cap.read()
            if not ok or frame is None:
                break
            timestamp = frame_idx / video_fps
            frame_idx += 1
            total_sampled += 1

            roi = frame[crop_y : crop_y + crop_h, crop_x : crop_x + crop_w]
            if roi.size == 0:
                continue
            if roi.shape[1] > OCR_EXTRACT_MAX_WIDTH:
                new_h = max(2, round(roi.shape[0] * OCR_EXTRACT_MAX_WIDTH / roi.shape[1]))
                roi = cv2.resize(roi, (OCR_EXTRACT_MAX_WIDTH, new_h), interpolation=cv2.INTER_AREA)

            processed = apply_brightness_threshold(roi, brightness_threshold)
            curr_gray = _to_compare_gray(processed)

            if is_empty_frame(curr_gray, brightness_threshold=brightness_threshold):
                skipped_empty += 1
                prev_gray = curr_gray
                prev_text = ""
                prev_conf = 0.0
            elif frames_are_similar(
                prev_gray,
                curr_gray,
                ssim_threshold=ssim_threshold,
                brightness_threshold=brightness_threshold,
            ):
                skipped_ssim += 1
                if prev_text:
                    observations.append((timestamp, prev_text, prev_conf))
            else:
                text, conf = _read_frame_text_and_confidence(processed, conf_threshold=conf_threshold)
                inferred_frames += 1
                prev_gray = curr_gray
                prev_text = text
                prev_conf = conf
                if text:
                    observations.append((timestamp, text, conf))

            if progress_callback and (total_sampled % update_step == 0):
                progress_callback("ocr_scanning", f"Scanning OCR subtitles ({total_sampled}/{expected_samples})")
    finally:
        cap.release()

    if total_sampled == 0:
        raise RuntimeError("VideOCR scan did not read any video frames.")

    log_to_video(
        video_id,
        f"VideOCR frame filter: sampled={total_sampled}, ocr_runs={inferred_frames}, "
        f"skipped_ssim={skipped_ssim}, skipped_empty={skipped_empty}.",
        component="OCR",
    )

    segments = group_ocr_observations(
        observations,
        frame_interval,
        duration=duration,
        sim_threshold=sim_threshold,
    )
    if not segments:
        raise RuntimeError("OCR did not detect any readable subtitles in the selected region.")

    lang_counts = Counter(seg.get("language", "en") for seg in segments)
    primary_language = lang_counts.most_common(1)[0][0]
    atomic_json(output_json_path, segments, indent=2)
    elapsed = time.monotonic() - started
    log_to_video(
        video_id,
        f"Extracted {len(segments)} VideOCR subtitle segments ({primary_language}) in {elapsed:.1f}s.",
        component="OCR",
    )
    if progress_callback:
        progress_callback("saved", f"Prepared {len(segments)} OCR subtitle sentences")
    return segments, primary_language
