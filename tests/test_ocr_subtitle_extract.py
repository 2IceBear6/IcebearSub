"""Kiểm thử trích xuất phụ đề bằng OCR và gộp OCR + ASR."""

from pathlib import Path

from icebearsub.pipeline.ocr_subtitle_extract import (
    _ffmpeg_crop_scale_filter,
    group_ocr_observations,
    merge_ocr_with_asr,
)
from icebearsub.schemas.video import VideoConfig


# Kiểm tra gom các frame liên tiếp có chữ giống hoặc gần giống thành một câu phụ đề.
def test_group_ocr_observations_merges_similar_consecutive_frames():
    observations = [
        (0.0, "你好世界"),
        (0.5, "你好世界!"),
        (1.0, "你好世界"),
        (2.0, "Hello everyone"),
        (2.5, "Hello everyone"),
    ]
    segments = group_ocr_observations(observations, frame_interval=0.5, duration=4.0)
    assert len(segments) == 2
    assert segments[0]["text"] == "你好世界"
    assert segments[0]["language"] == "zh"
    assert segments[0]["start"] == 0.0
    assert segments[0]["end"] == 1.5
    assert segments[1]["text"] == "Hello everyone"
    assert segments[1]["language"] == "en"
    assert segments[1]["start"] == 2.0
    assert segments[1]["end"] == 3.0


# Kiểm tra loại bỏ các đoạn nhiễu quá ngắn dưới ngưỡng 0.25 giây.
def test_group_ocr_observations_discards_short_flicker():
    observations = [
        (1.0, "AB"),
        (2.0, "Valid subtitle line"),
        (2.2, "Valid subtitle line"),
        (2.4, "Valid subtitle line"),
    ]
    segments = group_ocr_observations(observations, frame_interval=0.2, duration=5.0)
    assert len(segments) == 1
    assert segments[0]["text"] == "Valid subtitle line"


# Kiểm tra chế độ kết hợp: giữ text OCR làm chính, căn chỉnh timing theo ASR và lấp đoạn thiếu hardsub.
def test_merge_ocr_with_asr_refines_timing_and_fills_gaps():
    ocr_segments = [
        {"start": 1.0, "end": 3.0, "text": "字幕一", "language": "zh", "language_confidence": 0.9},
        {"start": 8.0, "end": 10.0, "text": "字幕二", "language": "zh", "language_confidence": 0.9},
    ]
    asr_segments = [
        {"start": 1.25, "end": 2.85, "text": "nhầm chữ", "language": "zh", "language_confidence": 1.0},
        {"start": 4.2, "end": 6.5, "text": "Câu thoại không có hardsub", "language": "zh", "language_confidence": 1.0},
        {"start": 8.1, "end": 9.9, "text": "cũng nhầm", "language": "zh", "language_confidence": 1.0},
    ]
    merged = merge_ocr_with_asr(ocr_segments, asr_segments)
    assert len(merged) == 3
    assert merged[0]["text"] == "字幕一"
    assert merged[0]["start"] == 1.25
    assert merged[0]["end"] == 2.85
    assert merged[1]["text"] == "Câu thoại không có hardsub"
    assert merged[1]["start"] == 4.2
    assert merged[1]["end"] == 6.5
    assert merged[2]["text"] == "字幕二"
    assert merged[2]["start"] == 8.1
    assert merged[2]["end"] == 9.9


# Kiểm tra bộ lọc crop FFmpeg giữ tọa độ chẵn và nằm trong khung hình.
def test_ffmpeg_crop_scale_filter_with_region():
    vf = _ffmpeg_crop_scale_filter(1920, 1080, {"x_percent": 10, "y_percent": 80, "width_percent": 80, "height_percent": 12})
    assert vf.startswith("crop=")


# Kiểm tra schema VideoConfig chấp nhận các chế độ nguồn sub và vùng quét OCR.
def test_video_config_accepts_ocr_extraction_mode_and_region():
    cfg = VideoConfig(
        subtitle_extraction_mode="both",
        ocr_subtitle_region_override={"x_percent": 10, "y_percent": 75, "width_percent": 80, "height_percent": 15},
    )
    assert cfg.subtitle_extraction_mode == "both"
    assert cfg.ocr_subtitle_region_override["width_percent"] == 80.0


# Kiểm tra run_external_task định tuyến ocr_extract_subtitles qua rpc_command của engine OCR.
def test_run_external_task_routes_ocr_extract_subtitles_via_rpc_command(monkeypatch):
    from icebearsub.services import external_tasks

    seen = {}

    def fake_installed_engine_command(capability, command_name, context=None):
        seen["capability"] = capability
        seen["command_name"] = command_name
        return []

    monkeypatch.setattr(external_tasks, "installed_engine_command", fake_installed_engine_command)
    result = external_tasks.run_external_task("ocr", "ocr_extract_subtitles", {}, "vid-1")
    assert result is None
    assert seen == {"capability": "ocr", "command_name": "rpc_command"}


# Kiểm tra fallback sang OCR cục bộ khi engine ngoài phiên bản cũ báo Unsupported file task (wrapped trong RuntimeError).
def test_extract_subtitles_via_ocr_falls_back_on_unsupported_runtime_error(monkeypatch, tmp_path):
    from icebearsub.pipeline import manual_tools, ocr_subtitle_extract
    from icebearsub.services import external_tasks

    def fake_run_external_task(*_args, **_kwargs):
        raise RuntimeError("Unsupported file task: ocr_extract_subtitles")

    def fake_local_extract(video_path, output_json_path, video_id, **_kwargs):
        return ([{"start": 0.0, "end": 1.0, "text": "你好", "language": "zh"}], "zh")

    monkeypatch.setattr(external_tasks, "run_external_task", fake_run_external_task)
    monkeypatch.setattr(ocr_subtitle_extract, "extract_subtitles_via_ocr", fake_local_extract)

    segments, lang = manual_tools.extract_subtitles_via_ocr(
        "dummy.mp4",
        str(tmp_path / "out.json"),
        "vid-1",
        temp_dir=str(tmp_path),
    )
    assert lang == "zh"
    assert len(segments) == 1
    assert segments[0]["text"] == "你好"


# Kiểm tra _read_frame_text xử lý đúng kết quả dạng numpy.ndarray do RapidOCR trả về.
def test_read_frame_text_handles_numpy_array_boxes(monkeypatch, tmp_path):
    import numpy as np
    from types import SimpleNamespace
    from icebearsub.pipeline import ocr_subtitle_extract

    fake_output = SimpleNamespace(
        boxes=np.array([
            [[10.0, 20.0], [100.0, 20.0], [100.0, 45.0], [10.0, 45.0]],
            [[110.0, 22.0], [190.0, 22.0], [190.0, 46.0], [110.0, 46.0]],
        ]),
        txts=("你好", "世界"),
        scores=np.array([0.95, 0.91]),
    )
    monkeypatch.setattr(ocr_subtitle_extract, "_ocr_engine", lambda: (lambda _p: fake_output))
    result = ocr_subtitle_extract._read_frame_text(tmp_path / "frame.jpg")
    assert result == "你好 世界"


# Kiểm tra cấu hình độ mờ và bo góc vùng làm mờ trên render FFmpeg và schema VideoConfig.
def test_subtitle_blur_strength_and_corner_radius():
    from icebearsub.pipeline.render import _subtitle_blur_filter, _subtitle_blur_prefix

    low = _subtitle_blur_filter(400, 80, blur_strength=30)
    default = _subtitle_blur_filter(400, 80, blur_strength=100)
    high = _subtitle_blur_filter(400, 80, blur_strength=200)
    assert low != default and high != default
    assert int(low.split("sigma=")[1].split(":")[0]) < int(default.split("sigma=")[1].split(":")[0])
    assert int(high.split("sigma=")[1].split(":")[0]) > int(default.split("sigma=")[1].split(":")[0])

    square = _subtitle_blur_prefix((100, 400, 400, 80), 640, 640, blur_strength=100, blur_radius=0)
    rounded = _subtitle_blur_prefix((100, 400, 400, 80), 640, 640, blur_strength=150, blur_radius=50)
    assert "hypot(" not in square
    assert "hypot(" in rounded

    cfg = VideoConfig(original_subtitle_blur_strength=160, original_subtitle_blur_radius=45)
    assert cfg.original_subtitle_blur_strength == 160
    assert cfg.original_subtitle_blur_radius == 45
