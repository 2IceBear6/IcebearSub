from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from icebearsub.desktop.manual_edit_history import AppEditHistory
from icebearsub.desktop.manual_editor_document_model import ManualEditorDocumentModel
from icebearsub.desktop.qml_controller import IcebearSubController
from icebearsub.pipeline.audio_timeline import build_audio_timeline
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTrack,
)
from icebearsub.schemas.video import SubtitleStyle
from icebearsub.services import editor_documents, video_store
from icebearsub.utils.audio import AudioSegment


# Tạo đối tượng host giả lập cho IcebearSubController để kiểm thử thao tác cắt/xóa trên mọi track.
def _make_host(video, model: ManualEditorDocumentModel):
    history = AppEditHistory()
    history.select_context(f"video:{video.video_id}")

    def set_payload(_video_id: str, payload: dict) -> bool:
        model.set_document(editor_documents.restore(video, payload))
        return True

    host = SimpleNamespace(
        _manual_editor_document=model,
        _manual_edit_history=history,
        _selected_video_snapshot=video,
        _processing_queue=SimpleNamespace(contains=lambda _vid: False),
        _editor_video=lambda: video,
        _sync_subtitle_model_from_editor_document=lambda _doc: None,
        _set_editor_document_payload=set_payload,
        _editor_track_locked=IcebearSubController._editor_track_locked,
        _split_media_clip=IcebearSubController._split_media_clip,
        _split_subtitle_text=IcebearSubController._split_subtitle_text,
        _split_subtitle_clip_in_document=IcebearSubController._split_subtitle_clip_in_document,
        _refresh_source_sequence=IcebearSubController._refresh_source_sequence,
    )
    host._apply_editor_mutation = lambda label, cb, merge_key="": IcebearSubController._apply_editor_mutation(
        host, label, cb, merge_key=merge_key
    )
    return host


# Kiểm tra cắt liên tiếp và xóa trên cả 4 loại: video nguồn, nhạc nền/âm thanh, phụ đề và giọng đọc.
def test_split_and_delete_video_music_subtitle_and_voice(tmp_path, monkeypatch):
    video_dir = tmp_path / "video-split"
    (video_dir / "input").mkdir(parents=True)
    source_video = video_dir / "input" / "source.mp4"
    source_video.write_bytes(b"mp4")
    music_file = video_dir / "input" / "bgm.mp3"
    music_file.write_bytes(b"mp3")
    voice_file = video_dir / "input" / "voice1.mp3"
    voice_file.write_bytes(b"mp3")

    video = SimpleNamespace(
        video_id="manual-split-all",
        original_filename="source.mp4",
        project_type="manual",
        subtitle_style=SubtitleStyle(),
        files={"video_input": str(source_video), "background_music": str(music_file)},
        video_width=1920,
        video_height=1080,
        original_video_volume=60,
        background_music_volume=30,
        tts_volume=100,
        editor_document_schema_version=0,
        editor_document_revision=0,
        editor_document_path="",
    )
    monkeypatch.setattr(video_store, "get_video_dir", lambda _vid: str(video_dir))
    monkeypatch.setattr(video_store, "get_video", lambda _vid: video)
    monkeypatch.setattr(video_store, "update_video", lambda _vid, **_kw: video)
    monkeypatch.setattr(editor_documents, "get_video_duration", lambda _path: 10.0)
    monkeypatch.setattr(
        editor_documents,
        "_published_voice_sources",
        lambda _video: (
            {"resolved_outputs": {"clip_1": str(voice_file)}},
            [{"segment_id": "seg1", "text": "Xin chào tất cả mọi người hôm nay", "start": 0.0, "end": 4.0}],
        ),
    )
    monkeypatch.setattr(
        editor_documents,
        "_legacy_segments",
        lambda _video: [{"segment_id": "seg1", "text": "Xin chào tất cả mọi người hôm nay", "start": 0.0, "end": 4.0}],
    )

    document = EditorDocument(
        video_id=video.video_id,
        sequence=EditorSequence(duration_ms=10000, source_asset_id="source"),
        tracks=[
            EditorTrack(track_id="source-video", kind="source_video", name="Video nguồn", order=0),
            EditorTrack(track_id="subtitles", kind="subtitle", name="Phụ đề", order=10),
            EditorTrack(track_id="voice", kind="voice", name="Giọng đọc", order=30),
            EditorTrack(track_id="source-audio", kind="source_audio", name="Âm thanh nguồn", order=40),
            EditorTrack(track_id="music", kind="music", name="Nhạc nền", order=50),
        ],
        assets=[
            EditorAsset(asset_id="source", kind="source", path=str(source_video), duration_ms=10000),
            EditorAsset(asset_id="background-music", kind="audio", path=str(music_file), duration_ms=3000),
            EditorAsset(asset_id="v1", kind="audio", path=str(voice_file), duration_ms=4000),
        ],
        clips=[
            EditorClip(
                clip_id="source-1", track_id="source-video", kind="source_video",
                asset_id="source", start_ms=0, duration_ms=10000, source_out_ms=10000,
            ),
            EditorClip(
                clip_id="source-audio-1", track_id="source-audio", kind="audio",
                asset_id="source", start_ms=0, duration_ms=10000, source_out_ms=10000,
                metadata={"follow_source": True},
            ),
            EditorClip(
                clip_id="music-1", track_id="music", kind="audio",
                asset_id="background-music", start_ms=0, duration_ms=10000, source_out_ms=10000, loop=True,
            ),
            EditorClip(
                clip_id="subtitle-seg1", track_id="subtitles", kind="subtitle",
                segment_id="seg1", name="Xin chào tất cả mọi người hôm nay",
                start_ms=0, duration_ms=5000, source_out_ms=5000,
            ),
            EditorClip(
                clip_id="voice-seg1", track_id="voice", kind="voice",
                segment_id="seg1", asset_id="v1", name="Xin chào tất cả mọi người hôm nay",
                start_ms=0, duration_ms=4000, source_out_ms=4000, enabled=True,
                metadata={"state": "ready"},
            ),
        ],
    )
    editor_documents.save(video, document, bump_revision=False)

    model = ManualEditorDocumentModel()
    model.load(video)
    host = _make_host(video, model)

    # 1. Cắt VIDEO nguồn 2 lần liên tiếp ngay cả khi vẫn đang chọn clip đầu tiên (source-1).
    assert IcebearSubController.splitClip(host, "source-1", 3000, "")
    assert IcebearSubController.splitClip(host, "source-1", 6000, "")
    source_clips = sorted(
        (c for c in model.document_object.clips if c.track_id == "source-video"),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms) for c in source_clips] == [(0, 3000), (3000, 3000), (6000, 4000)]
    assert len(model.document_object.sequence.edit_decisions) == 3

    # Xóa đoạn video ở giữa -> còn 2 đoạn hợp lệ (0..3000 và 6000..10000).
    assert IcebearSubController.removeClips(host, [source_clips[1].clip_id], False)
    remaining_sources = sorted(
        (c for c in model.document_object.clips if c.track_id == "source-video"),
        key=lambda c: c.start_ms,
    )
    assert len(remaining_sources) == 2

    # Kéo đoạn video thứ 2 (6000..10000) sát về đoạn đầu (2500 -> tự gắn sát 3000, không chồng lấn).
    assert IcebearSubController.moveClip(host, remaining_sources[1].clip_id, 2500, "source-video")
    moved_sources = sorted(
        (c for c in model.document_object.clips if c.track_id == "source-video"),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms) for c in moved_sources] == [(0, 3000), (3000, 4000)]
    assert [d.sequence_start_ms for d in model.document_object.sequence.edit_decisions] == [0, 3000]

    # 2. Cắt NHẠC nền đang loop (file dài 3000ms) tại 4500ms và 7500ms -> source_in_ms phải quay vòng % 3000.
    assert IcebearSubController.splitClip(host, "music-1", 4500, "")
    assert IcebearSubController.splitClip(host, "music-1", 7500, "")
    music_clips = sorted(
        (c for c in model.document_object.clips if c.track_id == "music"),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms) for c in music_clips] == [(0, 4500), (4500, 3000), (7500, 2500)]
    assert music_clips[1].source_in_ms == 1500  # 4500 % 3000
    assert music_clips[2].source_in_ms == 1500  # (1500 + 3000) % 3000

    # 3. Cắt ÂM THANH NGUỒN 2 lần liên tiếp.
    assert IcebearSubController.splitClip(host, "source-audio-1", 2000, "")
    assert IcebearSubController.splitClip(host, "source-audio-1", 5000, "")
    src_audio_clips = sorted(
        (c for c in model.document_object.clips if c.track_id == "source-audio"),
        key=lambda c: c.start_ms,
    )
    assert len(src_audio_clips) == 3

    # 4. Cắt PHỤ ĐỀ qua splitClip (bằng phím S / nút Chia) 2 lần liên tiếp.
    assert IcebearSubController.splitClip(host, "subtitle-seg1", 2500, "")
    assert IcebearSubController.splitClip(host, "subtitle-seg1", 3800, "")
    sub_clips = sorted(
        (c for c in model.document_object.clips if c.track_id == "subtitles"),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms) for c in sub_clips] == [(0, 2500), (2500, 1300), (3800, 1200)]

    # Xóa câu phụ đề mới tạo (chưa có giọng) -> dọn luôn clip giọng stale đi kèm.
    stale_seg_id = sub_clips[1].segment_id
    assert IcebearSubController.removeClips(host, [sub_clips[1].clip_id], False)
    assert not any(c.segment_id == stale_seg_id for c in model.document_object.clips)

    # 5. Cắt GIỌNG ĐỌC đã tạo qua splitClip 2 lần liên tiếp -> giữ đúng source_in_ms và split_voice=True.
    assert IcebearSubController.splitClip(host, "voice-seg1", 1500, "")
    assert IcebearSubController.splitClip(host, "voice-seg1", 2800, "")
    ready_voices = sorted(
        (c for c in model.document_object.clips if c.track_id == "voice" and c.enabled),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms) for c in ready_voices] == [
        (0, 1500, 0),
        (1500, 1300, 1500),
        (2800, 1200, 2800),
    ]
    assert all(c.metadata.get("split_voice") is True for c in ready_voices)

    model.close()


# Kiểm tra build_audio_timeline cắt đúng lát âm thanh giọng đọc theo _voice_source_in_ms / _voice_source_duration_ms.
def test_build_audio_timeline_slices_split_voice_without_speedup(tmp_path):
    voice_parts = tmp_path / "voice_parts"
    voice_parts.mkdir()
    # Tạo tệp giọng mẫu dài 2000ms (1000ms đầu có sóng lớn, 1000ms sau im lặng/nhỏ).
    tone_loud = AudioSegment.silent(duration=1000, frame_rate=48000).set_channels(2)
    # Gán biên độ rõ ràng vào nửa đầu để phân biệt nửa đầu và nửa sau.
    raw_loud = bytes([0x00, 0x30] * (len(tone_loud.raw_data) // 2))
    loud_half = tone_loud._spawn(raw_loud)
    quiet_half = AudioSegment.silent(duration=1000, frame_rate=48000).set_channels(2)
    full_voice = loud_half + quiet_half
    (voice_parts / "voice_0001.mp3").write_bytes(b"")
    full_voice.export(str(voice_parts / "voice_0001.mp3"), format="wav").close()

    segments_path = tmp_path / "segments.json"
    segments_path.write_text(
        json.dumps([
            {
                "segment_id": "v-half",
                "text": "nửa đầu",
                "start": 0.5,
                "end": 1.0,
                "_voice_enabled": True,
                "_voice_source_in_ms": 0,
                "_voice_source_duration_ms": 500,
                "fit_voice_to_timing": False,
            }
        ]),
        encoding="utf-8",
    )
    output_wav = tmp_path / "mix.wav"
    build_audio_timeline(
        str(segments_path),
        str(voice_parts),
        "",
        str(output_wav),
        "test-voice-slice",
        background_audio_path=None,
        timeline_duration_ms=2000,
    )
    assert output_wav.is_file() and output_wav.stat().st_size > 0
    mixed = AudioSegment.from_file(str(output_wav))
    # Đoạn 500ms..1000ms phải có âm thanh, còn đoạn 1100ms..1900ms phải im lặng (không tràn qua 1000ms).
    assert mixed[550:950].rms > 100
    assert mixed[1100:1900].rms == 0


# Kiểm tra hành vi cắt kiểu CapCut: không chọn clip thì cắt tất cả các lớp dưới đầu phát, chọn nhiều clip thì cắt đúng các clip đó, và bảo toàn mảnh giọng đọc sau sync/reconcile.
def test_capcut_split_all_and_preserve_split_voice_across_sync(tmp_path, monkeypatch):
    video_dir = tmp_path / "video-capcut-split"
    (video_dir / "input").mkdir(parents=True)
    source_video = video_dir / "input" / "source.mp4"
    source_video.write_bytes(b"mp4")
    music_file = video_dir / "input" / "bgm.mp3"
    music_file.write_bytes(b"mp3")
    voice_file = video_dir / "input" / "voice1.mp3"
    voice_file.write_bytes(b"mp3")

    video = SimpleNamespace(
        video_id="manual-capcut-split",
        original_filename="source.mp4",
        project_type="manual",
        subtitle_style=SubtitleStyle(),
        files={"video_input": str(source_video), "background_music": str(music_file)},
        active_artifacts={"tts_manifest": "sig-1"},
        video_width=1920,
        video_height=1080,
        original_video_volume=60,
        background_music_volume=30,
        tts_volume=100,
        editor_document_schema_version=0,
        editor_document_revision=0,
        editor_document_path="",
    )
    monkeypatch.setattr(video_store, "get_video_dir", lambda _vid: str(video_dir))
    monkeypatch.setattr(video_store, "get_video", lambda _vid: video)
    monkeypatch.setattr(video_store, "update_video", lambda _vid, **_kw: video)
    monkeypatch.setattr(editor_documents, "get_video_duration", lambda _path: 10.0)
    monkeypatch.setattr(
        editor_documents,
        "_published_voice_sources",
        lambda _video: (
            {"resolved_outputs": {"clip_1": str(voice_file)}},
            [{"segment_id": "seg1", "text": "Xin chào các bạn hôm nay", "start": 0.0, "end": 6.0}],
        ),
    )
    monkeypatch.setattr(
        editor_documents,
        "_legacy_segments",
        lambda _video: [{"segment_id": "seg1", "text": "Xin chào các bạn hôm nay", "start": 0.0, "end": 6.0}],
    )

    document = EditorDocument(
        video_id=video.video_id,
        sequence=EditorSequence(duration_ms=10000, source_asset_id="source"),
        tracks=[
            EditorTrack(track_id="source-video", kind="source_video", name="Video nguồn", order=0),
            EditorTrack(track_id="subtitles", kind="subtitle", name="Phụ đề", order=10),
            EditorTrack(track_id="voice", kind="voice", name="Giọng đọc", order=30),
            EditorTrack(track_id="source-audio", kind="source_audio", name="Âm thanh nguồn", order=40),
            EditorTrack(track_id="music", kind="music", name="Nhạc nền", order=50),
        ],
        assets=[
            EditorAsset(asset_id="source", kind="source", path=str(source_video), duration_ms=10000),
            EditorAsset(asset_id="background-music", kind="audio", path=str(music_file), duration_ms=10000),
            EditorAsset(asset_id="v1", kind="audio", path=str(voice_file), duration_ms=6000),
        ],
        clips=[
            EditorClip(
                clip_id="source-1", track_id="source-video", kind="source_video",
                asset_id="source", start_ms=0, duration_ms=10000, source_out_ms=10000,
            ),
            EditorClip(
                clip_id="source-audio-1", track_id="source-audio", kind="audio",
                asset_id="source", start_ms=0, duration_ms=10000, source_out_ms=10000,
                metadata={"follow_source": True},
            ),
            EditorClip(
                clip_id="music-1", track_id="music", kind="audio",
                asset_id="background-music", start_ms=0, duration_ms=10000, source_out_ms=10000, loop=True,
            ),
            EditorClip(
                clip_id="subtitle-seg1", track_id="subtitles", kind="subtitle",
                segment_id="seg1", name="Xin chào các bạn hôm nay",
                start_ms=0, duration_ms=6000, source_out_ms=6000,
            ),
            EditorClip(
                clip_id="voice-seg1", track_id="voice", kind="voice",
                segment_id="seg1", asset_id="v1", name="Xin chào các bạn hôm nay",
                start_ms=0, duration_ms=6000, source_out_ms=6000, enabled=True,
                metadata={"state": "ready"},
            ),
        ],
    )
    editor_documents.save(video, document, bump_revision=False)

    model = ManualEditorDocumentModel()
    model.load(video)
    host = _make_host(video, model)

    # 1. Không chọn clip nào -> cắt tất cả các track đang nằm dưới đầu phát tại 3000ms (video, âm thanh nguồn, nhạc nền, giọng đọc, phụ đề).
    assert IcebearSubController.splitAtPlayhead(host, [], 3000, "") is True
    doc = model.document_object
    assert len([c for c in doc.clips if c.track_id == "source-video"]) == 2
    assert len([c for c in doc.clips if c.track_id == "source-audio"]) == 2
    assert len([c for c in doc.clips if c.track_id == "music"]) == 2
    assert len([c for c in doc.clips if c.track_id == "subtitles"]) == 2
    ready_voices = sorted(
        (c for c in doc.clips if c.track_id == "voice" and c.enabled),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms) for c in ready_voices] == [
        (0, 3000, 0),
        (3000, 3000, 3000),
    ]

    # 2. Reconcile và sync phụ đề KHÔNG được xóa mất hay đánh dấu stale mảnh giọng đọc thứ 2 đã cắt.
    reconciled = editor_documents._reconcile_media_assets(
        video,
        doc,
        subtitle_segments=[{"segment_id": "seg1", "text": "Xin chào các bạn hôm nay", "start": 0.0, "end": 6.0}],
    )
    reconciled_voices = sorted(
        (c for c in reconciled.clips if c.track_id == "voice" and c.enabled),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms) for c in reconciled_voices] == [
        (0, 3000, 0),
        (3000, 3000, 3000),
    ]

    synced = editor_documents.sync_subtitle_clips(
        video,
        [{"segment_id": "seg1", "text": "Xin chào các bạn hôm nay", "start": 0.0, "end": 6.0}],
    )
    synced_voices = sorted(
        (c for c in synced.clips if c.track_id == "voice" and c.enabled),
        key=lambda c: c.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms) for c in synced_voices] == [
        (0, 3000, 0),
        (3000, 3000, 3000),
    ]

    # 3. Chọn riêng 1 clip rồi cắt -> tự động chuyển selection sang mảnh bên phải mới tạo.
    music_clips = sorted((c for c in model.document_object.clips if c.track_id == "music"), key=lambda c: c.start_ms)
    second_music_id = music_clips[1].clip_id
    model.selectClip(second_music_id, False)
    assert IcebearSubController.splitAtPlayhead(host, [second_music_id], 7000, "") is True
    assert len(model.selectedClipIds) == 1
    assert model.selectedClipIds[0] != second_music_id
    assert model.selectedClip["start_ms"] == 7000

    # 4. Chọn nhiều clip cùng lúc (Ctrl+Click) -> chỉ cắt đúng các clip đang chọn.
    video_right = sorted((c for c in model.document_object.clips if c.track_id == "source-video"), key=lambda c: c.start_ms)[1]
    audio_right = sorted((c for c in model.document_object.clips if c.track_id == "source-audio"), key=lambda c: c.start_ms)[1]
    music_count_before = len([c for c in model.document_object.clips if c.track_id == "music"])
    assert IcebearSubController.splitAtPlayhead(host, [video_right.clip_id, audio_right.clip_id], 5000, "") is True
    assert len([c for c in model.document_object.clips if c.track_id == "source-video"]) == 3
    assert len([c for c in model.document_object.clips if c.track_id == "source-audio"]) == 3
    assert len([c for c in model.document_object.clips if c.track_id == "music"]) == music_count_before

    model.close()
