"""The retained preview optimisation must not enable GPU encoders or alter cache keys."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from icebearsub.desktop.editor_preview_controller import EditorPreviewController
from icebearsub.pipeline import render
from icebearsub.schemas.video import CropSettings, SubtitleStyle, VideoConfig, VideoInfo
from icebearsub.utils import ffmpeg


@pytest.mark.parametrize("device", ["cpu", "gpu"])
def test_preview_request_keeps_existing_cpu_cache_contract_for_either_app_device(tmp_path, device):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source")
    video = VideoInfo(video_id="owner", original_filename="source.mp4", status="manual_ready",
        created_at="2026-11-13", updated_at="2026-11-13", **VideoConfig(project_type="manual").model_dump())
    host = SimpleNamespace(_selected_video=lambda: video, _resolve_video_file=lambda *_: str(source),
        _settings_processing_device=device, manualPreviewAudio=object(), editorPreviewChanged=Mock())
    controller = EditorPreviewController(host)
    with (patch.object(controller, "_ocr_region", return_value={}),
          patch.object(controller, "_source_subtitle_intervals", return_value=[]),
          patch.object(controller, "_manual_voice_artifact", return_value=None),
          patch.object(controller, "_restore_manual_disk_cache"),
          patch("icebearsub.services.video_store.get_video_dir", return_value=str(tmp_path)),
          patch("icebearsub.services.ocr_layers.render_region", return_value={}),
          patch("icebearsub.services.editor_documents.load", return_value=None),
          patch("icebearsub.desktop.editor_preview_controller.threading.Thread") as worker):
        assert controller.request("[]", 0)
    captured = worker.call_args.kwargs["args"][3]
    assert "preview_gpu" not in captured
    assert "preview_gpu" not in controller._base_visual_cache_payload(captured)


# Kiểm tra preview ưu tiên bộ mã hóa phần cứng (NVENC/QSV/AMF) khi có và tự lùi về libx264 superfast khi chỉ có CPU.
def test_real_preview_uses_preferred_encoder_and_falls_back_to_cpu(tmp_path, monkeypatch):
    source, voice, subtitles, output = [tmp_path / name for name in
        ("source.mp4", "voice.wav", "captions.srt", "preview.mp4")]
    subprocess.run([ffmpeg._binary("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=s=320x180:r=10:d=1", "-c:v", "libx264", "-preset", "ultrafast", str(source)],
        check=True, capture_output=True, timeout=30)
    EditorPreviewController._write_silent_wav(voice, 1)
    EditorPreviewController._write_window_srt(subtitles, [], 0, 1)
    monkeypatch.setattr(render, "preferred_video_encoder", lambda _q=23: ("libx264", ["-preset", "veryfast", "-crf", "25"]))
    monkeypatch.setattr(render, "log_to_video", Mock())
    commands = []
    launch = subprocess.Popen
    def capture(command, **kwargs):
        commands.append(command)
        return launch(command, **kwargs)
    monkeypatch.setattr(subprocess, "Popen", capture)
    render.render_video(str(source), str(voice), str(subtitles), str(output), "keep_ratio",
        SubtitleStyle(), CropSettings(), "cpu-preview-fixture", compatibility_preview=True)
    encodes = [command for command in commands if "-c:v" in command]
    assert len(encodes) == 1
    assert encodes[0][encodes[0].index("-c:v") + 1] == "libx264"
    assert encodes[0][encodes[0].index("-preset") + 1] == "superfast"
    duration, streams = ffmpeg.inspect_preview_media(str(output))
    assert duration >= .9 and {"video", "audio"}.issubset(streams)
    assert not list(tmp_path.glob(".render-*.mp4"))


# Kiểm tra cắt liền kề không tạo edit thừa và phát trực tiếp EDL không cần chạy FFmpeg khi cắt/xóa đoạn.
def test_contiguous_splits_and_native_edl_preview_avoid_ffmpeg(tmp_path):
    from icebearsub.pipeline.sequence_compiler import has_source_edits
    from icebearsub.schemas.editor import EditorDocument, EditorSequence, SourceEditDecision

    doc = EditorDocument(
        video_id="edl-test",
        sequence=EditorSequence(
            duration_ms=6000,
            edit_decisions=[
                SourceEditDecision(decision_id="d1", source_start_ms=0, source_end_ms=2500, sequence_start_ms=0),
                SourceEditDecision(decision_id="d2", source_start_ms=2500, source_end_ms=6000, sequence_start_ms=2500),
            ],
        ),
    )
    assert has_source_edits(doc) is False
    assert EditorPreviewController._contiguous_source_window(doc.sequence.model_dump()) == (0.0, 6.0)

    source = tmp_path / "source.mp4"
    source.write_bytes(b"source-video")
    video = VideoInfo(
        video_id="edl-video",
        original_filename="source.mp4",
        status="manual_ready",
        created_at="2026-12-30",
        updated_at="2026-12-30",
        **VideoConfig(project_type="manual").model_dump(),
    )
    host = SimpleNamespace(editorPreviewChanged=Mock())
    controller = EditorPreviewController(host)
    controller._generation = 1
    controller._video_id = video.video_id
    controller._request_fingerprint = "fp-edl"
    controller._active_process_id = "proc-edl"

    settings = {
        "video_id": video.video_id,
        "source_path": str(source),
        "source_identity": {"path": str(source), "size": 12, "mtime_ns": 1},
        "independent_manual_preview": True,
        "voice_sync_mode": "speed_up_voice",
        "output_format": "keep_ratio",
        "crop": CropSettings().model_dump(),
        "remove_original_subtitles": False,
        "ocr_region": {},
        "removal_mode": "blur",
        "original_subtitle_blur_strength": 100,
        "original_subtitle_blur_radius": 0,
        "original_subtitle_intervals": [],
        "segments": [],
        "subtitle_style": SubtitleStyle().model_dump(),
        "subtitle_layout_override": False,
        "watermark_text": "",
        "watermark_scale_percent": 100,
        "audio_inputs": {},
        "voice_state": {},
        "tts_provider": "edge",
        "tts_voice": "",
        "target_language": "vi",
        "speaker_mode": "single",
        "original_video_volume": 100,
        "background_music_volume": 30,
        "tts_volume": 100,
        "preview_encoding": "v1",
        "request_fingerprint": "fp-edl",
        "editor_sequence": {
            "duration_ms": 4000,
            "source_asset_id": "source",
            "edit_decisions": [
                {"decision_id": "d1", "source_start_ms": 0, "source_end_ms": 2000, "sequence_start_ms": 0},
                {"decision_id": "d2", "source_start_ms": 4000, "source_end_ms": 6000, "sequence_start_ms": 2000},
            ],
        },
    }
    with (
        patch.object(EditorPreviewController, "_can_reuse_native_source", return_value=True),
        patch.object(controller, "_materialize_preview_sequence", side_effect=AssertionError("Must not materialize")),
        patch.object(controller, "_render_proxy_layer", side_effect=AssertionError("Must not render proxy")),
        patch("icebearsub.services.video_store.get_video", return_value=video),
        patch("icebearsub.services.manual_artifacts.register_existing"),
        patch("icebearsub.services.manual_artifacts.pin"),
    ):
        controller._render_current(1, "proc-edl", video, settings, tmp_path)

    assert controller.uses_sequence_timeline is False
    assert controller.duration_seconds == 4.0
    assert controller.base_source.endswith("source.mp4")


# Kiểm tra khi bật hiệu ứng (làm mờ nền 9:16 / che phụ đề), cắt hoặc xóa đoạn tái sử dụng proxy đã tạo mà không chạy lại FFmpeg.
def test_treated_base_proxy_reuses_cache_across_cuts_without_ffmpeg(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source-video")
    video = VideoInfo(
        video_id="treated-edl",
        original_filename="source.mp4",
        status="manual_ready",
        created_at="2026-12-30",
        updated_at="2026-12-30",
        **VideoConfig(project_type="manual").model_dump(),
    )
    host = SimpleNamespace(editorPreviewChanged=Mock())
    controller = EditorPreviewController(host)
    controller._generation = 1
    controller._video_id = video.video_id
    controller._request_fingerprint = "fp-treated-cut"
    controller._active_process_id = "proc-treated"

    settings = {
        "video_id": video.video_id,
        "source_path": str(source),
        "source_identity": {"path": str(source), "size": 12, "mtime_ns": 1},
        "independent_manual_preview": True,
        "voice_sync_mode": "speed_up_voice",
        "output_format": "blur_background_9_16",
        "crop": CropSettings().model_dump(),
        "remove_original_subtitles": True,
        "ocr_region": {"x_percent": 10, "y_percent": 75, "width_percent": 80, "height_percent": 12},
        "removal_mode": "blur",
        "original_subtitle_blur_strength": 100,
        "original_subtitle_blur_radius": 0,
        "original_subtitle_intervals": [],
        "segments": [],
        "subtitle_style": SubtitleStyle().model_dump(),
        "subtitle_layout_override": False,
        "watermark_text": "",
        "watermark_scale_percent": 100,
        "audio_inputs": {},
        "voice_state": {},
        "tts_provider": "edge",
        "tts_voice": "",
        "target_language": "vi",
        "speaker_mode": "single",
        "original_video_volume": 100,
        "background_music_volume": 30,
        "tts_volume": 100,
        "preview_encoding": "v1",
        "request_fingerprint": "fp-treated-cut",
        "editor_sequence": {
            "duration_ms": 4000,
            "source_asset_id": "source",
            "edit_decisions": [
                {"decision_id": "d1", "source_start_ms": 0, "source_end_ms": 2000, "sequence_start_ms": 0},
                {"decision_id": "d2", "source_start_ms": 4000, "source_end_ms": 6000, "sequence_start_ms": 2000},
            ],
        },
    }
    effects_sig = controller._source_effects_key(settings)[:20]
    cached_dir = tmp_path / f"base-{effects_sig}"
    cached_dir.mkdir(parents=True, exist_ok=True)
    cached_mp4 = cached_dir / "preview.mp4"
    cached_mp4.write_bytes(b"cached-treated-proxy")
    cached_marker = cached_dir / "preview.complete.json"
    controller._write_completion_marker(cached_marker, cached_mp4, 6.0)

    with (
        patch.object(controller, "_source_duration", return_value=6.0),
        patch.object(controller, "_preview_cache_is_complete", return_value=True),
        patch.object(controller, "_materialize_preview_sequence", side_effect=AssertionError("Must not materialize")),
        patch.object(controller, "_render_proxy_layer", side_effect=AssertionError("Must not render proxy")),
        patch("icebearsub.services.video_store.get_video", return_value=video),
        patch("icebearsub.services.manual_artifacts.register_existing"),
        patch("icebearsub.services.manual_artifacts.pin"),
    ):
        controller._render_current(1, "proc-treated", video, settings, tmp_path)

    assert controller.uses_sequence_timeline is False
    assert controller.duration_seconds == 4.0
    assert controller.base_source.endswith("preview.mp4")
