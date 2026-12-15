"""Kiểm thử kế hoạch đồng bộ thông minh 3 tầng và dựng video/audio làm chậm bằng FFmpeg."""

import subprocess

from icebearsub.pipeline.voice_sync import (
    map_intervals,
    map_time,
    plan_smart_sync,
    render_time_stretched_audio,
    render_time_stretched_video,
)
from icebearsub.schemas.video import VideoConfig
from icebearsub.utils.ffmpeg import _binary, get_video_duration


# Kiểm tra tầng 1 (mượn khoảng lặng) và tầng 2 (tua nhẹ <= 1.2x) không cần làm chậm video.
def test_plan_smart_sync_tier1_and_tier2_avoid_video_slowdown():
    segments = [
        {"start": 1.0, "end": 2.0, "text": "Câu 1"},
        {"start": 4.0, "end": 5.0, "text": "Câu 2"},
    ]
    # Câu 1 dài 2.2s nhưng mượn được khoảng lặng tới 3.88s (2.88s khả dụng) → không cần chậm video.
    # Câu 2 dài 1.15s trong khung 1.0s (cuối video là 5.0s) → tua 1.15x <= 1.2x → không cần chậm video.
    plan = plan_smart_sync(segments, [2200, 1150], video_duration_s=5.0)
    assert plan.has_video_slowdown is False
    assert abs(plan.total_output_duration_s - 5.0) < 0.01
    assert plan.mapped_segments[0]["start"] == 1.0
    assert plan.mapped_segments[0]["end"] >= 3.19
    assert plan.mapped_segments[1]["start"] == 4.0


# Kiểm tra tầng 3: giọng vượt quá cả tầng 1 & 2 sẽ làm chậm đúng đoạn video và dịch mốc câu sau.
def test_plan_smart_sync_tier3_slows_video_and_shifts_following_timestamps():
    segments = [
        {"start": 1.0, "end": 2.0, "text": "Câu quá dài"},
        {"start": 2.1, "end": 3.5, "text": "Câu kế tiếp"},
    ]
    # Câu 1 chỉ có 1.0s khả dụng, giọng dài 2.4s → tại 1.2x cần 2.0s → làm chậm video đoạn [1.0, 2.0] xuống 0.5x.
    plan = plan_smart_sync(segments, [2400, 1000], video_duration_s=5.0)
    assert plan.has_video_slowdown is True
    assert abs(plan.total_output_duration_s - 6.0) < 0.02
    assert plan.mapped_segments[0]["start"] == 1.0
    assert abs(plan.mapped_segments[0]["end"] - 3.0) < 0.02
    assert abs(plan.mapped_segments[1]["start"] - 3.1) < 0.02
    mapped_ocr = map_intervals([(1.0, 2.0), (2.1, 3.5)], plan)
    assert abs(mapped_ocr[0][1] - 3.0) < 0.02
    assert abs(mapped_ocr[1][0] - 3.1) < 0.02


# Kiểm tra FFmpeg thực tế kéo chậm video và âm thanh nền khớp thời lượng kế hoạch.
def test_render_time_stretched_video_and_audio_with_ffmpeg(tmp_path):
    src_video = tmp_path / "src.mp4"
    src_audio = tmp_path / "src.wav"
    subprocess.run(
        [
            _binary("ffmpeg"), "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=3.0:size=160x120:rate=15",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_video),
        ],
        check=True,
    )
    subprocess.run(
        [
            _binary("ffmpeg"), "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3.0",
            "-ar", "48000", "-ac", "2", str(src_audio),
        ],
        check=True,
    )
    plan = plan_smart_sync(
        [{"start": 0.5, "end": 1.5, "text": "Dài"}, {"start": 1.6, "end": 2.8, "text": "Tiếp"}],
        [2400, 900],
        video_duration_s=3.0,
    )
    assert plan.has_video_slowdown is True
    out_video = tmp_path / "out.mp4"
    out_audio = tmp_path / "out.wav"
    render_time_stretched_video(str(src_video), str(out_video), plan, "test-vid")
    render_time_stretched_audio(str(src_audio), str(out_audio), plan, "test-vid")
    assert out_video.is_file() and out_video.stat().st_size > 0
    assert out_audio.is_file() and out_audio.stat().st_size > 0
    assert abs(get_video_duration(str(out_video)) - plan.total_output_duration_s) < 0.25


# Kiểm tra schema VideoConfig chấp nhận chế độ voice_sync_mode.
def test_video_config_voice_sync_mode():
    cfg = VideoConfig(voice_sync_mode="smart_slowdown")
    assert cfg.voice_sync_mode == "smart_slowdown"
