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
    assert result == "你好世界"


# Kiểm tra ghép box cùng dòng giữ khoảng trắng cho Latin và giữ nguyên câu 1 chữ Hán.
def test_cjk_line_joining_and_single_hanzi_retention(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import numpy as np

    from icebearsub.pipeline import ocr_subtitle_extract

    fake_en = SimpleNamespace(
        boxes=np.array([
            [[10.0, 20.0], [80.0, 20.0], [80.0, 45.0], [10.0, 45.0]],
            [[90.0, 22.0], [170.0, 22.0], [170.0, 46.0], [90.0, 46.0]],
        ]),
        txts=("Hello", "world"),
        scores=np.array([0.95, 0.94]),
    )
    monkeypatch.setattr(ocr_subtitle_extract, "_ocr_engine", lambda: (lambda _p: fake_en))
    assert ocr_subtitle_extract._read_frame_text(tmp_path / "en.jpg") == "Hello world"

    segments = ocr_subtitle_extract.group_ocr_observations(
        [(0.0, "好"), (0.5, "好"), (1.0, "好")],
        frame_interval=0.5,
        duration=2.0,
    )
    assert len(segments) == 1
    assert segments[0]["text"] == "好"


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


# Kiểm tra bộ lọc ngưỡng sáng brightness_threshold tô đen nền tối và giữ lại chữ sáng.
def test_apply_brightness_threshold_blacks_out_dark_pixels():
    import numpy as np
    from icebearsub.pipeline.ocr_subtitle_extract import apply_brightness_threshold

    frame = np.zeros((40, 80, 3), dtype=np.uint8)
    frame[:, :] = (40, 40, 40)  # nền tối
    frame[10:25, 20:60] = (240, 240, 240)  # chữ trắng sáng
    filtered = apply_brightness_threshold(frame, 180)
    assert int(filtered[0, 0].sum()) == 0
    assert int(filtered[15, 30].min()) == 240


# Kiểm tra phát hiện frame trống và tính tương đồng SSIM bỏ qua frame trùng lặp.
def test_empty_frame_and_ssim_similarity():
    import numpy as np
    from icebearsub.pipeline.ocr_subtitle_extract import compute_ssim, frames_are_similar, is_empty_frame

    empty = np.zeros((60, 120), dtype=np.uint8)
    assert is_empty_frame(empty, brightness_threshold=180) is True

    frame_a = np.zeros((60, 120), dtype=np.uint8)
    frame_a[20:40, 20:100] = 230
    assert is_empty_frame(frame_a, brightness_threshold=180) is False

    frame_b = frame_a.copy()
    frame_b[0, 0] = 30  # nhiễu rất nhỏ ở góc
    assert compute_ssim(frame_a, frame_b) > 0.95
    assert frames_are_similar(frame_a, frame_b, ssim_threshold=92) is True

    frame_c = np.zeros((60, 120), dtype=np.uint8)
    frame_c[10:50, 10:110] = 230
    assert frames_are_similar(frame_a, frame_c, ssim_threshold=92) is False


# Kiểm tra biểu quyết trọng số độ tin cậy chọn câu đọc sạch thay vì câu nhiễu độ tin cậy thấp.
def test_group_ocr_observations_confidence_weighted_voting():
    from icebearsub.pipeline.ocr_subtitle_extract import group_ocr_observations

    observations = [
        (0.0, "你好世", 0.62),
        (0.3, "你好世界", 0.96),
        (0.6, "你好世界", 0.95),
    ]
    segments = group_ocr_observations(observations, frame_interval=0.3, duration=2.0)
    assert len(segments) == 1
    assert segments[0]["text"] == "你好世界"


# Kiểm tra end-to-end VideOCR đọc trực tiếp bằng OpenCV trên video thật và bỏ qua frame giống nhau nhờ SSIM.
def test_extract_subtitles_via_ocr_in_ram_with_ssim_skipping(monkeypatch, tmp_path):
    import subprocess
    from types import SimpleNamespace
    import numpy as np
    from icebearsub.pipeline import ocr_subtitle_extract
    from icebearsub.utils.ffmpeg import _binary

    video_path = tmp_path / "sample.mp4"
    subprocess.run(
        [
            _binary("ffmpeg"), "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=2.0:size=320x180:rate=10",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video_path),
        ],
        check=True,
    )

    ocr_calls = {"count": 0}

    def fake_engine():
        def run(img):
            assert isinstance(img, np.ndarray)
            ocr_calls["count"] += 1
            return SimpleNamespace(
                boxes=np.array([[[10.0, 10.0], [200.0, 10.0], [200.0, 40.0], [10.0, 40.0]]]),
                txts=("测试字幕",),
                scores=np.array([0.95]),
            )
        return run

    monkeypatch.setattr(ocr_subtitle_extract, "_ocr_engine", fake_engine)
    out_json = tmp_path / "ocr.json"
    segments, lang = ocr_subtitle_extract.extract_subtitles_via_ocr(
        str(video_path),
        str(out_json),
        "test-vid",
        temp_dir=str(tmp_path),
        region={"x_percent": 10, "y_percent": 75, "width_percent": 80, "height_percent": 20},
        sample_fps=3.0,
        ssim_threshold=92,
    )
    assert lang == "zh"
    assert len(segments) >= 1
    assert segments[0]["text"] == "测试字幕"
    assert ocr_calls["count"] >= 1


# Kiểm tra schema VideoConfig lưu và kiểm tra hợp lệ các ngưỡng VideOCR.
def test_video_config_videocr_thresholds():
    cfg = VideoConfig(ocr_brightness_threshold=190, ocr_ssim_threshold=94)
    assert cfg.ocr_brightness_threshold == 190
    assert cfg.ocr_ssim_threshold == 94


# Kiểm tra quét phụ đề OCR giữ nguyên độ phân giải ROI từ 1280px trở lên thay vì ép xuống 720px.
def test_ocr_extraction_preserves_high_res_roi(monkeypatch, tmp_path):
    import subprocess
    from types import SimpleNamespace

    import numpy as np

    from icebearsub.pipeline import ocr_subtitle_extract
    from icebearsub.utils.ffmpeg import _binary

    assert ocr_subtitle_extract.OCR_EXTRACT_MAX_WIDTH >= 1280

    region = {"x_percent": 10, "y_percent": 80, "width_percent": 80, "height_percent": 12}
    vf_1080p = _ffmpeg_crop_scale_filter(1920, 1080, region)
    assert ",scale=" not in vf_1080p

    vf_4k = _ffmpeg_crop_scale_filter(3840, 2160, region)
    assert f",scale={ocr_subtitle_extract.OCR_EXTRACT_MAX_WIDTH}:-2" in vf_4k

    video_path = tmp_path / "hd_sample.mp4"
    subprocess.run(
        [
            _binary("ffmpeg"), "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=1.0:size=1280x720:rate=5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video_path),
        ],
        check=True,
    )

    seen_widths: list[int] = []

    def fake_engine():
        def run(img):
            assert isinstance(img, np.ndarray)
            seen_widths.append(int(img.shape[1]))
            return SimpleNamespace(
                boxes=np.array([[[10.0, 10.0], [200.0, 10.0], [200.0, 40.0], [10.0, 40.0]]]),
                txts=("高清字幕",),
                scores=np.array([0.96]),
            )
        return run

    monkeypatch.setattr(ocr_subtitle_extract, "_ocr_engine", fake_engine)
    out_json = tmp_path / "hd_ocr.json"
    segments, lang = ocr_subtitle_extract.extract_subtitles_via_ocr(
        str(video_path),
        str(out_json),
        "test-hd-vid",
        temp_dir=str(tmp_path),
        region={"x_percent": 0, "y_percent": 75, "width_percent": 100, "height_percent": 20},
        sample_fps=2.0,
    )
    assert lang == "zh"
    assert len(segments) >= 1
    assert seen_widths and min(seen_widths) == 1280


# Kiểm tra detect_original_subtitle_region fallback về xử lý cục bộ khi engine ngoài báo sai kích thước file OCR.
def test_detect_original_subtitle_region_falls_back_on_model_size_mismatch(monkeypatch, tmp_path):
    from icebearsub.pipeline import manual_tools, subtitle_ocr
    from icebearsub.services import external_tasks

    def fake_run_external_task(*_args, **_kwargs):
        raise RuntimeError("subtitle OCR file is missing or has the wrong size: subtitle-rec.onnx")

    expected_region = {"x_percent": 10.0, "y_percent": 80.0, "width_percent": 80.0, "height_percent": 12.0}

    def fake_local_detect(video_path, temp_dir, video_id, **_kwargs):
        assert video_path == "dummy.mp4"
        assert video_id == "vid-1"
        return expected_region

    monkeypatch.setattr(external_tasks, "run_external_task", fake_run_external_task)
    monkeypatch.setattr(subtitle_ocr, "detect_original_subtitle_region", fake_local_detect)

    region = manual_tools.detect_original_subtitle_region("dummy.mp4", str(tmp_path), "vid-1")
    assert region == expected_region


# Kiểm tra _ocr_engine tự động tải cập nhật model OCR khi gặp ModelIntegrityError (ví dụ vừa update app từ 1.1.1 lên 1.1.2).
def test_ocr_engine_auto_updates_outdated_models(monkeypatch, tmp_path):
    from icebearsub.core.model_integrity import ModelIntegrityError
    from icebearsub.pipeline import ocr_runtime, subtitle_ocr
    from icebearsub.services import model_bootstrap

    subtitle_ocr._ocr_engine.cache_clear()
    monkeypatch.setattr(subtitle_ocr, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(subtitle_ocr, "_bundled_ocr_dir", lambda: tmp_path / "no-bundled")

    state = {"installed": False}

    def fake_verify(ocr_dir):
        if ocr_dir == tmp_path / "no-bundled":
            raise FileNotFoundError("no bundled dir")
        assert ocr_dir == tmp_path / "subtitle-ocr"
        if not state["installed"]:
            raise ModelIntegrityError("subtitle OCR file is missing or has the wrong size")
        return ocr_dir

    def fake_install(root, assets, *, progress, verify_complete=None):
        assert root == tmp_path
        assert all(asset.component == "subtitle-ocr" for asset in assets)
        state["installed"] = True
        if verify_complete is not None:
            verify_complete(root)
        return root / "subtitle-ocr"

    monkeypatch.setattr(subtitle_ocr, "verify_subtitle_ocr_models", fake_verify)
    monkeypatch.setattr(model_bootstrap, "install_model_assets", fake_install)
    monkeypatch.setattr(ocr_runtime, "SubtitleOCRRuntime", lambda model_dir: ("runtime", model_dir))

    try:
        engine = subtitle_ocr._ocr_engine()
        assert state["installed"] is True
        assert engine == ("runtime", tmp_path / "subtitle-ocr")
    finally:
        subtitle_ocr._ocr_engine.cache_clear()
