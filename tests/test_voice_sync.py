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

    preview_video = tmp_path / "preview.mp4"
    render_time_stretched_video(str(src_video), str(preview_video), plan, "test-vid", preview_mode=True)
    assert preview_video.is_file() and preview_video.stat().st_size > 0
    assert abs(get_video_duration(str(preview_video)) - plan.total_output_duration_s) < 0.25


# Kiểm tra schema VideoConfig chấp nhận chế độ voice_sync_mode.
def test_video_config_voice_sync_mode():
    cfg = VideoConfig(voice_sync_mode="smart_slowdown")
    assert cfg.voice_sync_mode == "smart_slowdown"


# Kiểm tra tác vụ gộp _run_prepare chạy separation -> recognition -> publish phụ đề gốc -> image mà không chạy translation/voice/audio/export để khách kiểm tra và sửa phụ đề trước khi dịch.
def test_manual_run_prepare_executes_full_pipeline_except_export(monkeypatch):
    from types import SimpleNamespace
    from icebearsub.pipeline import manual_tools

    calls = []
    fake_video = SimpleNamespace(
        video_id="vid-1",
        enable_audio_separation=True,
        remove_original_subtitles=True,
    )
    monkeypatch.setattr(manual_tools.video_store, "get_video", lambda _vid: fake_video)
    monkeypatch.setattr(manual_tools, "_run_separation", lambda _v, _r: calls.append("separation"))
    monkeypatch.setattr(manual_tools, "_run_recognition", lambda _v, _r: calls.append("recognition"))
    monkeypatch.setattr(manual_tools, "recognition_signature", lambda _v: "rec-sig-1")
    monkeypatch.setattr(
        manual_tools.manual_artifacts,
        "resolve",
        lambda _vid, kind, _sig: {"resolved_outputs": {"segments": "source-segments.json"}}
        if kind == "recognition"
        else None,
    )
    monkeypatch.setattr(
        manual_tools,
        "_replace_subtitles_from_recognition",
        lambda _vid, path: calls.append(f"publish:{path}"),
    )
    monkeypatch.setattr(manual_tools, "_run_translation", lambda _v, _r: calls.append("translation"))
    monkeypatch.setattr(manual_tools, "_run_image", lambda _v, _r: calls.append("image"))
    monkeypatch.setattr(manual_tools, "_run_voice", lambda _v, _r: calls.append("voice"))
    monkeypatch.setattr(manual_tools, "_run_audio", lambda _v, _r: calls.append("audio"))
    monkeypatch.setattr(manual_tools, "_run_export", lambda _v, _r: calls.append("export"))

    progress_updates = []
    reporter = SimpleNamespace(update=lambda p, s, d="", c=0, t=0: progress_updates.append((p, s)))
    manual_tools._run_prepare(fake_video, reporter)
    assert calls == ["separation", "recognition", "publish:source-segments.json", "image"]
    assert "translation" not in calls
    assert "voice" not in calls
    assert "audio" not in calls
    assert "export" not in calls


# Kiểm tra câu thoại dài trên khung sub rất ngắn (0.35s) vẫn giữ tốc độ giọng <= 1.2x nhờ làm chậm video sâu hơn 0.5x.
def test_plan_smart_sync_caps_voice_speed_at_1_2x_for_very_short_slots():
    segments = [{"start": 1.0, "end": 1.35, "text": "Câu rất dài trên khung rất ngắn"}]
    plan = plan_smart_sync(segments, [2520], video_duration_s=2.0)
    assert plan.has_video_slowdown is True
    mapped_slot_s = plan.mapped_segments[0]["end"] - plan.mapped_segments[0]["start"]
    assert 2.52 / mapped_slot_s <= 1.21


# Kiểm tra resolve_manual_smart_sync chỉ kích hoạt khi chọn smart_slowdown và trả về kế hoạch giãn khung kèm signature ổn định.
def test_resolve_manual_smart_sync_for_preview(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from icebearsub.pipeline import voice_sync
    from icebearsub.services import manual_artifacts

    parts_dir = tmp_path / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text("{}", encoding="utf-8")

    segments = [{"start": 1.0, "end": 1.35, "text": "Câu dài"}]
    monkeypatch.setattr(
        manual_artifacts,
        "peek_active",
        lambda _v, kind: (
            {"signature": "voice-sig-1", "resolved_outputs": {"manifest": str(manifest_file)}}
            if kind == "tts_manifest"
            else None
        ),
    )
    monkeypatch.setattr(voice_sync, "measure_trimmed_voice_durations_ms", lambda _s, _d: [2520])

    speed_up_video = SimpleNamespace(video_id="v1", voice_sync_mode="speed_up_voice")
    assert voice_sync.resolve_manual_smart_sync(speed_up_video, segments, source_duration_s=2.0) is None

    slow_video = SimpleNamespace(video_id="v1", voice_sync_mode="smart_slowdown")
    resolved = voice_sync.resolve_manual_smart_sync(slow_video, segments, source_duration_s=2.0)
    assert resolved is not None
    assert resolved.plan.has_video_slowdown is True
    assert len(resolved.signature) == 20
    assert (resolved.plan.mapped_segments[0]["end"] - resolved.plan.mapped_segments[0]["start"]) >= 2.09


# Kiểm tra previewSmartSyncSegments và previewSmartSyncTimelineClips ánh xạ đúng cả phụ đề lẫn clip timeline sang trục thời gian làm chậm.
def test_preview_smart_sync_maps_segments_and_timeline_clips(monkeypatch):
    from types import SimpleNamespace
    from icebearsub.desktop.qml_controller import IcebearSubController
    from icebearsub.pipeline.voice_sync import plan_smart_sync

    segments = [
        {"segment_id": "seg-1", "start": 1.0, "end": 1.35, "text": "Câu dài"},
        {"segment_id": "seg-2", "start": 1.5, "end": 2.0, "text": "Câu sau"},
    ]
    plan = plan_smart_sync(segments, [2520, 400], video_duration_s=3.0)
    assert plan.has_video_slowdown is True

    fake_video = SimpleNamespace(video_id="v1", voice_sync_mode="smart_slowdown")
    fake_host = SimpleNamespace(
        _selected_video=lambda: fake_video,
        _cached_smart_sync_plan=lambda _v, _s: plan,
    )

    mapped_segs = IcebearSubController.previewSmartSyncSegments(fake_host, segments)
    assert len(mapped_segs) == 2
    assert mapped_segs[0]["end"] - mapped_segs[0]["start"] >= 2.09
    assert mapped_segs[1]["start"] > 2.2

    clips = [
        {"clip_id": "v", "track_id": "source-video", "kind": "source_video", "start_ms": 0, "duration_ms": 3000},
        {"clip_id": "a", "track_id": "source-audio", "kind": "audio", "start_ms": 0, "duration_ms": 3000},
        {"clip_id": "r1", "track_id": "result", "kind": "result", "start_ms": 0, "duration_ms": 1500},
        {"clip_id": "r2", "track_id": "result", "kind": "result", "start_ms": 1500, "duration_ms": 1500},
        {"clip_id": "ocr1", "track_id": "ocr-source", "kind": "ocr", "start_ms": 0, "duration_ms": 3000},
        {"clip_id": "m1", "track_id": "music", "kind": "audio", "start_ms": 0, "duration_ms": 3000},
        {"clip_id": "s1", "track_id": "subtitles", "kind": "subtitle", "segment_id": "seg-1", "start_ms": 1000, "duration_ms": 350},
        {"clip_id": "v1", "track_id": "voice", "kind": "voice", "segment_id": "seg-1", "start_ms": 1000, "duration_ms": 350},
    ]
    mapped_clips = IcebearSubController.previewSmartSyncTimelineClips(fake_host, clips, segments)
    by_id = {item["clip_id"]: item for item in mapped_clips}
    expected_total_ms = int(round(plan.total_output_duration_s * 1000))
    assert abs(by_id["v"]["duration_ms"] - expected_total_ms) <= 2
    assert abs(by_id["a"]["duration_ms"] - expected_total_ms) <= 2
    assert abs(by_id["ocr1"]["duration_ms"] - expected_total_ms) <= 2
    assert abs(by_id["m1"]["duration_ms"] - expected_total_ms) <= 2
    assert abs((by_id["r2"]["start_ms"] + by_id["r2"]["duration_ms"]) - expected_total_ms) <= 2
    assert by_id["s1"]["duration_ms"] >= 2090
    assert by_id["v1"]["duration_ms"] >= 2090


# Kiểm tra unmap_time là hàm ngược chính xác của map_time và map_editor_document tránh cắt cụt video khi export.
def test_unmap_time_and_map_editor_document_prevent_truncation():
    from icebearsub.pipeline.sequence_compiler import has_source_edits
    from icebearsub.pipeline.voice_sync import map_editor_document, unmap_time
    from icebearsub.schemas.editor import (
        EditorClip,
        EditorDocument,
        EditorSequence,
        EditorTrack,
        SourceEditDecision,
    )

    segments = [
        {"segment_id": "seg-1", "start": 1.0, "end": 1.35, "text": "Câu dài"},
        {"segment_id": "seg-2", "start": 1.5, "end": 2.8, "text": "Câu sau"},
    ]
    plan = plan_smart_sync(segments, [2520, 900], video_duration_s=3.0)
    assert plan.has_video_slowdown is True

    for src_t in (0.0, 0.5, 1.0, 1.2, 1.35, 1.5, 2.2, 3.0):
        out_t = map_time(src_t, plan)
        assert abs(unmap_time(out_t, plan) - src_t) < 1e-4

    # Giả lập document có sequence.duration_ms lệch source_end_ms > 1ms (gây has_source_edits == True).
    document = EditorDocument(
        video_id="v1",
        sequence=EditorSequence(
            duration_ms=3050,
            edit_decisions=[
                SourceEditDecision(
                    decision_id="source-decision-1",
                    source_start_ms=0,
                    source_end_ms=3000,
                    sequence_start_ms=0,
                )
            ],
        ),
        tracks=[
            EditorTrack(track_id="result", kind="result", name="Kết quả"),
            EditorTrack(track_id="ocr-source", kind="ocr", name="Vùng nhận diện"),
            EditorTrack(track_id="music", kind="music", name="Nhạc nền"),
        ],
        clips=[
            EditorClip(clip_id="result-1", track_id="result", kind="result", start_ms=0, duration_ms=3000),
            EditorClip(clip_id="ocr-source-region", track_id="ocr-source", kind="ocr", start_ms=0, duration_ms=3000),
            EditorClip(clip_id="music-1", track_id="music", kind="audio", start_ms=0, duration_ms=3000),
        ],
    )
    assert has_source_edits(document) is True
    mapped_doc = map_editor_document(document, plan)
    assert has_source_edits(mapped_doc) is False
    expected_ms = int(round(plan.total_output_duration_s * 1000))
    assert mapped_doc.sequence.duration_ms == expected_ms
    for clip in mapped_doc.clips:
        assert abs(clip.start_ms + clip.duration_ms - expected_ms) <= 2


# Kiểm tra result_segments.ranges_for_video mở rộng đoạn kết quả cuối cùng tới hết thời lượng video đã làm chậm.
def test_result_segments_ranges_for_video_uses_smart_slowdown_duration(monkeypatch):
    from types import SimpleNamespace
    from icebearsub.pipeline import voice_sync
    from icebearsub.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTrack
    from icebearsub.services import result_segments

    segments = [
        {"segment_id": "seg-1", "start": 1.0, "end": 1.35, "text": "Câu dài"},
        {"segment_id": "seg-2", "start": 1.5, "end": 2.8, "text": "Câu sau"},
    ]
    plan = plan_smart_sync(segments, [2520, 900], video_duration_s=3.0)
    expected_ms = int(round(plan.total_output_duration_s * 1000))

    document = EditorDocument(
        video_id="v1",
        sequence=EditorSequence(duration_ms=3000),
        tracks=[EditorTrack(track_id="result", kind="result", name="Kết quả")],
        clips=[
            EditorClip(clip_id="result-1", track_id="result", kind="result", start_ms=0, duration_ms=1000),
            EditorClip(clip_id="result-2", track_id="result", kind="result", start_ms=1000, duration_ms=2000),
        ],
    )
    video = SimpleNamespace(video_id="v1", voice_sync_mode="smart_slowdown")
    monkeypatch.setattr(
        voice_sync,
        "resolve_video_smart_sync",
        lambda _v: voice_sync.ManualSmartSync(plan=plan, signature="sig123"),
    )

    mapped_ranges = result_segments.ranges_for_video(video, document)
    assert len(mapped_ranges) == 2
    assert mapped_ranges[0]["startMs"] == 0
    assert mapped_ranges[1]["endMs"] == expected_ms
    assert mapped_ranges[1]["endMs"] > 3000


# Kiểm tra splitResultClip quy đổi ngược tọa độ trên timeline đã làm chậm để tách được đoạn ở phần đuôi.
def test_split_result_clip_unmaps_smart_slowdown_timeline_position():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from icebearsub.desktop.qml_controller import IcebearSubController
    from icebearsub.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTrack
    from icebearsub.services import result_segments

    segments = [
        {"segment_id": "seg-1", "start": 1.0, "end": 1.35, "text": "Câu dài"},
        {"segment_id": "seg-2", "start": 1.5, "end": 2.8, "text": "Câu sau"},
    ]
    plan = plan_smart_sync(segments, [2520, 900], video_duration_s=3.0)
    assert plan.total_output_duration_s > 4.5

    document = EditorDocument(
        video_id="v1",
        sequence=EditorSequence(duration_ms=3000),
        tracks=[EditorTrack(track_id="result", kind="result", name="Kết quả")],
        clips=[EditorClip(clip_id="result-1", track_id="result", kind="result", start_ms=0, duration_ms=3000)],
    )
    fake_video = SimpleNamespace(video_id="v1", voice_sync_mode="smart_slowdown")

    class FakeHost:
        _manual_editor_document = SimpleNamespace(document_object=document, clearSelection=Mock())
        _editor_preview = SimpleNamespace(duration_seconds=plan.total_output_duration_s)
        _manual_subtitles = SimpleNamespace(displaySegments=segments)

        def _selected_video(self):
            return fake_video

        def _cached_smart_sync_plan(self, _v, _s):
            return plan

        def _editor_track_locked(self, *_args):
            return False

        def _unmap_timeline_ms(self, time_ms, doc=None):
            return IcebearSubController._unmap_timeline_ms(self, time_ms, doc)

        def _apply_editor_mutation(self, _label, callback, **_kwargs):
            before = document.model_dump()
            callback(document)
            return before != document.model_dump()

    host = FakeHost()
    # Vị trí 4000ms nằm ngoài thời lượng gốc 3000ms nhưng nằm trong thời lượng đã kéo chậm (> 4500ms).
    assert IcebearSubController.splitResultClip(host, "result-1", 4000) is True
    ranges = result_segments.ranges(document)
    assert len(ranges) == 2
    assert 0 < ranges[0]["endMs"] < 3000
    assert ranges[1]["endMs"] == 3000


# Kiểm tra bake smart_slowdown 1 lần sau khi tạo giọng đọc: tắt ánh xạ động về sau và khôi phục nguyên bản khi đổi chế độ.
def test_bake_and_restore_manual_smart_sync_runs_once_and_disables_dynamic_remapping(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock
    from icebearsub.pipeline import manual_tools, voice_sync
    from icebearsub.schemas.editor import EditorAsset, EditorClip, EditorDocument, EditorSequence, EditorTrack

    orig_video = tmp_path / "orig.mp4"
    orig_video.write_bytes(b"orig-video")
    orig_bg = tmp_path / "orig_bg.wav"
    orig_bg.write_bytes(b"orig-bg")
    parts_dir = tmp_path / "parts"
    parts_dir.mkdir()

    segments = [
        {"segment_id": "seg-1", "start": 1.0, "end": 1.35, "text": "Câu dài ban đầu"},
        {"segment_id": "seg-2", "start": 1.5, "end": 2.8, "text": "Câu sau"},
    ]
    stored_video = SimpleNamespace(
        video_id="v-bake",
        project_type="manual",
        voice_sync_mode="smart_slowdown",
        duration=3.0,
        files={"video_input": str(orig_video)},
    )
    stored_doc = EditorDocument(
        video_id="v-bake",
        sequence=EditorSequence(duration_ms=3000),
        assets=[EditorAsset(asset_id="source", kind="source", path=str(orig_video), duration_ms=3000)],
        tracks=[
            EditorTrack(track_id="source-video", kind="source_video", name="Video nguồn"),
            EditorTrack(track_id="source-audio", kind="source_audio", name="Âm thanh nguồn"),
            EditorTrack(track_id="subtitles", kind="subtitle", name="Phụ đề"),
        ],
        clips=[
            EditorClip(clip_id="src-1", track_id="source-video", kind="source_video", asset_id="source", start_ms=0, duration_ms=3000, source_out_ms=3000),
            EditorClip(clip_id="aud-1", track_id="source-audio", kind="audio", asset_id="source", start_ms=0, duration_ms=3000, source_out_ms=3000),
            EditorClip(clip_id="sub-1", track_id="subtitles", kind="subtitle", segment_id="seg-1", name="Câu dài ban đầu", start_ms=1000, duration_ms=350),
        ],
    )
    published_subs: list[list[dict]] = []

    # Cập nhật trạng thái video giả lập trong bộ nhớ.
    def fake_update_video(_vid, **kwargs):
        for k, v in kwargs.items():
            setattr(stored_video, k, v)

    # Giả lập ghi tệp video làm chậm vào đường dẫn đầu ra.
    def fake_render_video(_src, out_path, _plan, _vid, **_kw):
        Path(out_path).write_bytes(b"baked-video")
        return out_path

    # Giả lập ghi tệp âm thanh nền làm chậm vào đường dẫn đầu ra.
    def fake_render_audio(_src, out_path, _plan, _vid):
        Path(out_path).write_bytes(b"baked-audio")
        return out_path

    # Lưu đè tài liệu editor giả lập.
    def fake_save_doc(_video, doc):
        nonlocal stored_doc
        stored_doc = doc
        return doc

    # Biến đổi tài liệu editor giả lập.
    def fake_mutate_doc(_video, cb):
        cb(stored_doc)
        return stored_doc, {}, {}

    monkeypatch.setattr(manual_tools.video_store, "get_video", lambda _vid: stored_video)
    monkeypatch.setattr(manual_tools.video_store, "get_video_dir", lambda _vid: str(tmp_path))
    monkeypatch.setattr(manual_tools.video_store, "update_video", fake_update_video)
    monkeypatch.setattr(manual_tools.video_store, "log_to_video", Mock())
    monkeypatch.setattr(manual_tools, "_audio_background", lambda v, validate=True, ignore_baked=False: (
        (str(v.files["smart_sync_audio"]), "smart-sync-baked", [])
        if (not ignore_baked and voice_sync.is_smart_sync_baked(v) and v.files.get("smart_sync_audio"))
        else (str(orig_bg), "orig-bg", [])
    ))
    monkeypatch.setattr(manual_tools, "publish_edited_subtitles", lambda _vid, segs: published_subs.append(list(segs)))
    monkeypatch.setattr(manual_tools, "_load_segments", lambda _v, validate=True: published_subs[-1] if published_subs else segments)
    monkeypatch.setattr(manual_tools.editor_documents, "ensure", lambda _v: stored_doc)
    monkeypatch.setattr(manual_tools.editor_documents, "load", lambda _vid: stored_doc)
    monkeypatch.setattr(manual_tools.editor_documents, "save", fake_save_doc)
    monkeypatch.setattr(manual_tools.editor_documents, "mutate", fake_mutate_doc)
    monkeypatch.setattr(voice_sync, "measure_trimmed_voice_durations_ms", lambda _s, _d: [2520, 900])
    monkeypatch.setattr(voice_sync, "render_time_stretched_video", fake_render_video)
    monkeypatch.setattr(voice_sync, "render_time_stretched_audio", fake_render_audio)
    monkeypatch.setattr("icebearsub.utils.ffmpeg.get_video_duration", lambda p: 3.0 if "orig" in str(p) else 4.5)

    reporter = Mock()
    manual_tools._bake_manual_smart_sync(stored_video, segments, str(parts_dir), reporter)

    assert voice_sync.is_smart_sync_baked(stored_video) is True
    assert stored_video.files["smart_sync_original_video_input"] == str(orig_video)
    assert stored_video.files["video_input"].endswith("smart_sync_video.mp4")
    assert stored_video.duration > 3.5
    assert stored_doc.assets[0].path.endswith("smart_sync_video.mp4")
    # Sau khi bake, resolve_manual_smart_sync & resolve_video_smart_sync phải trả về None (không chạy lại nữa).
    assert voice_sync.resolve_manual_smart_sync(stored_video, segments, source_duration_s=3.0) is None
    assert voice_sync.resolve_video_smart_sync(stored_video) is None

    # Giả lập người dùng sửa chữ sau khi bake rồi chuyển về speed_up_voice: khôi phục video & mốc gốc, giữ chữ đã sửa.
    published_subs[-1][0]["text"] = "Câu dài đã sửa chữ"
    assert manual_tools.restore_smart_sync_original_media("v-bake") is True
    assert voice_sync.is_smart_sync_baked(stored_video) is False
    assert stored_video.files["video_input"] == str(orig_video)
    assert stored_doc.assets[0].path == str(orig_video)
    assert published_subs[-1][0]["start"] == 1.0
    assert published_subs[-1][0]["text"] == "Câu dài đã sửa chữ"
