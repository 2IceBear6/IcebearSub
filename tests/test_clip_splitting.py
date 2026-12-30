"""Kiểm thử chức năng cắt độc lập cho kết quả, video nguồn, âm thanh nguồn và nhạc nền."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from PySide6.QtCore import QObject, QPoint, Property, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest

from icebearsub.desktop.manual_preview_audio_controller import IndexedAudioTracks, mix_frames
from icebearsub.desktop.qml_controller import IcebearSubController
from icebearsub.pipeline.audio_timeline import build_audio_timeline
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTrack,
    SourceEditDecision,
)
from icebearsub.services import editor_documents, result_segments
from icebearsub.utils.audio import AudioSegment


# Tạo tài liệu biên tập mẫu đầy đủ các track kết quả, video nguồn, âm thanh nguồn, nhạc nền và phụ đề.
def _make_full_document() -> EditorDocument:
    document = EditorDocument(
        video_id="split-test",
        sequence=EditorSequence(
            duration_ms=6000,
            edit_decisions=[
                SourceEditDecision(
                    decision_id="decision-source-1",
                    source_start_ms=0,
                    source_end_ms=6000,
                    sequence_start_ms=0,
                )
            ],
        ),
        tracks=[
            EditorTrack(track_id="source-video", kind="source_video", name="Video nguồn", order=0),
            EditorTrack(track_id="subtitles", kind="subtitle", name="Phụ đề", order=10),
            EditorTrack(track_id="source-audio", kind="source_audio", name="Âm thanh nguồn", order=40),
            EditorTrack(track_id="music", kind="music", name="Nhạc nền", order=50),
        ],
        assets=[
            EditorAsset(asset_id="source", kind="source", name="input.mp4", path="input.mp4", duration_ms=6000),
            EditorAsset(asset_id="background-music", kind="audio", name="bgm.mp3", path="bgm.mp3", duration_ms=6000),
        ],
        clips=[
            EditorClip(
                clip_id="source-1",
                track_id="source-video",
                kind="source_video",
                asset_id="source",
                name="input.mp4",
                start_ms=0,
                duration_ms=6000,
                source_in_ms=0,
                source_out_ms=6000,
            ),
            EditorClip(
                clip_id="subtitle-1",
                track_id="subtitles",
                kind="subtitle",
                segment_id="seg-1",
                name="Xin chào",
                start_ms=0,
                duration_ms=6000,
                source_out_ms=6000,
            ),
            EditorClip(
                clip_id="source-audio-1",
                track_id="source-audio",
                kind="audio",
                asset_id="source",
                name="Âm thanh nguồn",
                start_ms=0,
                duration_ms=6000,
                source_in_ms=0,
                source_out_ms=6000,
                fade_in_ms=300,
                fade_out_ms=400,
                metadata={"follow_source": True},
            ),
            EditorClip(
                clip_id="music-1",
                track_id="music",
                kind="audio",
                asset_id="background-music",
                name="Nhạc nền",
                start_ms=0,
                duration_ms=6000,
                source_in_ms=0,
                source_out_ms=6000,
                loop=True,
                volume_percent=40,
                fade_in_ms=250,
                fade_out_ms=350,
            ),
        ],
    )
    result_segments.ensure(document)
    return document


# Tạo host giả lập controller cho các lệnh chỉnh sửa tài liệu trong unit test.
def _host_for(document: EditorDocument):
    host = SimpleNamespace(
        _manual_editor_document=SimpleNamespace(document_object=document, clearSelection=Mock()),
        _editor_track_locked=lambda *_args: False,
        _refresh_source_sequence=IcebearSubController._refresh_source_sequence,
        _split_media_clip=IcebearSubController._split_media_clip,
    )

    # Áp dụng phép biến đổi lên document và trả về True khi có thay đổi thực sự.
    def mutate(_label, callback, **_kwargs):
        before = document.model_dump()
        callback(document)
        changed = before != document.model_dump()
        if changed:
            document.revision += 1
        return changed

    host._apply_editor_mutation = mutate
    return host


# Kiểm tra cắt video nguồn chỉ tách đúng clip video nguồn, không cắt các track khác và cho phép xóa đoạn đã tách.
def test_split_source_video_only_cuts_selected_video_clip():
    document = _make_full_document()
    host = _host_for(document)
    before_result = [c.model_dump() for c in document.clips if c.track_id == "result"]
    before_audio = [c.model_dump() for c in document.clips if c.track_id == "source-audio"]
    before_music = [c.model_dump() for c in document.clips if c.track_id == "music"]

    assert IcebearSubController.splitClip(host, "source-1", 2500, "") is True

    source_clips = sorted(
        (c for c in document.clips if c.track_id == "source-video"),
        key=lambda item: item.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms, c.source_out_ms) for c in source_clips] == [
        (0, 2500, 0, 2500),
        (2500, 3500, 2500, 6000),
    ]
    assert [(d.sequence_start_ms, d.source_start_ms, d.source_end_ms) for d in document.sequence.edit_decisions] == [
        (0, 0, 2500),
        (2500, 2500, 6000),
    ]
    assert [c.model_dump() for c in document.clips if c.track_id == "result"] == before_result
    assert [c.model_dump() for c in document.clips if c.track_id == "source-audio"] == before_audio
    assert [c.model_dump() for c in document.clips if c.track_id == "music"] == before_music

    # Xóa một đoạn video nguồn đã cắt (non-ripple) phải thành công và không xóa đoạn cuối cùng.
    second_id = source_clips[1].clip_id
    assert IcebearSubController.removeClips(host, [second_id], False) is True
    remaining = [c for c in document.clips if c.track_id == "source-video"]
    assert len(remaining) == 1
    assert remaining[0].clip_id == "source-1"
    assert IcebearSubController.removeClips(host, ["source-1"], False) is False


# Kiểm tra cắt âm thanh nguồn chỉ tách đúng clip âm thanh nguồn, tắt follow_source và không ảnh hưởng track khác.
def test_split_source_audio_only_cuts_selected_audio_clip():
    document = _make_full_document()
    host = _host_for(document)
    before_video = [c.model_dump() for c in document.clips if c.track_id == "source-video"]
    before_music = [c.model_dump() for c in document.clips if c.track_id == "music"]
    before_result = [c.model_dump() for c in document.clips if c.track_id == "result"]

    assert IcebearSubController.splitClip(host, "source-audio-1", 2000, "") is True

    audio_clips = sorted(
        (c for c in document.clips if c.track_id == "source-audio"),
        key=lambda item: item.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms, c.source_out_ms) for c in audio_clips] == [
        (0, 2000, 0, 2000),
        (2000, 4000, 2000, 6000),
    ]
    assert audio_clips[0].fade_in_ms == 300 and audio_clips[0].fade_out_ms == 0
    assert audio_clips[1].fade_in_ms == 0 and audio_clips[1].fade_out_ms == 400
    assert all(c.metadata.get("follow_source") is False for c in audio_clips)

    # Làm mới sequence video nguồn không được ghi đè lại các đoạn âm thanh nguồn đã cắt.
    IcebearSubController._refresh_source_sequence(document)
    audio_clips_after = sorted(
        (c for c in document.clips if c.track_id == "source-audio"),
        key=lambda item: item.start_ms,
    )
    assert [(c.start_ms, c.duration_ms) for c in audio_clips_after] == [(0, 2000), (2000, 4000)]

    assert [c.model_dump() for c in document.clips if c.track_id == "source-video"] == before_video
    assert [c.model_dump() for c in document.clips if c.track_id == "music"] == before_music
    assert [c.model_dump() for c in document.clips if c.track_id == "result"] == before_result


# Kiểm tra cắt nhạc nền chỉ tách đúng clip nhạc nền và bảo toàn toàn bộ các đoạn khi đối chiếu tài nguyên.
def test_split_music_only_cuts_selected_music_clip_and_survives_reconcile(tmp_path):
    document = _make_full_document()
    bgm_file = tmp_path / "bgm.mp3"
    bgm_file.write_bytes(b"fake-bgm-data")
    host = _host_for(document)
    before_video = [c.model_dump() for c in document.clips if c.track_id == "source-video"]
    before_audio = [c.model_dump() for c in document.clips if c.track_id == "source-audio"]
    before_result = [c.model_dump() for c in document.clips if c.track_id == "result"]

    assert IcebearSubController.splitClip(host, "music-1", 3000, "") is True

    music_clips = sorted(
        (c for c in document.clips if c.track_id == "music"),
        key=lambda item: item.start_ms,
    )
    assert [(c.start_ms, c.duration_ms, c.source_in_ms, c.source_out_ms) for c in music_clips] == [
        (0, 3000, 0, 3000),
        (3000, 3000, 3000, 6000),
    ]
    assert music_clips[0].fade_in_ms == 250 and music_clips[0].fade_out_ms == 0
    assert music_clips[1].fade_in_ms == 0 and music_clips[1].fade_out_ms == 350
    assert all(c.loop is True and c.volume_percent == 40 for c in music_clips)
    assert [c.model_dump() for c in document.clips if c.track_id == "source-video"] == before_video
    assert [c.model_dump() for c in document.clips if c.track_id == "source-audio"] == before_audio
    assert [c.model_dump() for c in document.clips if c.track_id == "result"] == before_result

    video = SimpleNamespace(
        video_id="split-test",
        files={"background_music": str(bgm_file)},
        active_artifacts={},
        background_music_loop=True,
        background_music_volume=40,
    )
    reconciled = editor_documents._reconcile_media_assets(video, document, subtitle_segments=[])
    reconciled_music = [c for c in reconciled.clips if c.track_id == "music"]
    assert len(reconciled_music) == 2


# Kiểm tra cắt tuyệt đối không rơi sang clip khác khi vị trí phát nằm ngoài đoạn đang chọn hoặc chọn track không hỗ trợ.
def test_split_clip_never_cuts_unselected_clip():
    document = _make_full_document()
    music = editor_documents.clip_by_id(document, "music-1")
    music.start_ms = 2000
    music.duration_ms = 4000
    host = _host_for(document)
    snapshot = document.model_dump()

    # Đang chọn music-1 (2000..6000ms) nhưng playhead ở 1000ms: không được cắt result-1 hay source-1.
    assert IcebearSubController.splitClip(host, "music-1", 1000, "") is False
    assert document.model_dump() == snapshot

    # Đang chọn phụ đề: chỉ cắt phụ đề, không được cắt nhầm video/âm thanh/nhạc/kết quả.
    assert IcebearSubController.splitClip(host, "subtitle-1", 3000, "") is True
    assert len([c for c in document.clips if c.track_id == "subtitles"]) == 2
    assert len([c for c in document.clips if c.track_id == "music"]) == 1
    assert len([c for c in document.clips if c.track_id == "result"]) == 1
    assert len([c for c in document.clips if c.track_id == "source-video"]) == 1

    # Chọn header track nhạc nền ở mốc 3500ms: chỉ cắt đúng nhạc nền.
    assert IcebearSubController.splitClip(host, "", 3500, "music") is True
    assert len([c for c in document.clips if c.track_id == "music"]) == 2
    assert len([c for c in document.clips if c.track_id == "result"]) == 1
    assert len([c for c in document.clips if c.track_id == "source-video"]) == 1


# Kiểm tra bộ trộn âm thanh xem trước hỗ trợ source_offset và nhiều đoạn cắt liền mạch kể cả khi bật lặp.
def test_preview_audio_mixer_respects_source_offset_and_loop():
    samples = np.array([[i * 100, i * 100] for i in range(10)], dtype=np.int16)
    tracks = IndexedAudioTracks([
        {
            "id": "music:left",
            "kind": "music",
            "start": 0,
            "source_offset": 0,
            "duration_frames": 4,
            "loop": True,
            "gain": 1.0,
            "samples": samples,
        },
        {
            "id": "music:right",
            "kind": "music",
            "start": 6,
            "source_offset": 8,
            "duration_frames": 4,
            "loop": True,
            "gain": 1.0,
            "samples": samples,
        },
    ])
    volumes = {"source": 1.0, "voice": 1.0, "music": 1.0, "overlay": 1.0}
    mixed_bytes = mix_frames(tracks, 0, 12, volumes)
    mixed = np.frombuffer(mixed_bytes, dtype=np.int16).reshape(-1, 2)
    # 0..3 phát mẫu 0..300; 4..5 im lặng (đoạn đã xóa); 6..9 lặp từ offset 8 -> 800,900,0,100; 10..11 im lặng.
    expected = [0, 100, 200, 300, 0, 0, 800, 900, 0, 100, 0, 0]
    assert mixed[:, 0].tolist() == expected


# Kiểm tra xuất audio timeline trộn chính xác nhiều đoạn âm thanh nguồn và nhạc nền sau khi cắt và xóa bớt một đoạn.
def test_build_audio_timeline_mixes_multiple_split_audio_and_music_clips(tmp_path, monkeypatch):
    # Tạo tệp âm thanh 48kHz stereo liên tục dài 2 giây (mẫu != 0).
    raw_frames = (np.ones((48000 * 2, 2), dtype=np.int16) * 8000).tobytes()
    tone = AudioSegment(data=raw_frames, sample_width=2, frame_rate=48000, channels=2)
    source_wav = tmp_path / "source.wav"
    music_wav = tmp_path / "music.wav"
    tone.export(source_wav, format="wav").close()
    tone.export(music_wav, format="wav").close()

    segments_json = tmp_path / "segments.json"
    segments_json.write_text("[]", encoding="utf-8")
    output_wav = tmp_path / "out.wav"

    monkeypatch.setattr("icebearsub.pipeline.audio_timeline.get_video_duration", lambda _path: 2.0)
    monkeypatch.setattr("icebearsub.pipeline.audio_timeline.log_to_video", lambda *_args, **_kwargs: None)

    build_audio_timeline(
        str(segments_json),
        str(tmp_path),
        str(source_wav),
        str(output_wav),
        "split-mix-test",
        background_audio_path=str(source_wav),
        require_voice_parts=False,
        require_background_audio=False,
        timeline_duration_ms=2000,
        source_audio_clips=[
            {"start_ms": 0, "duration_ms": 500, "source_in_ms": 0, "volume_percent": 100, "fade_in_ms": 0, "fade_out_ms": 0},
        ],
        background_music_clips=[
            {"path": str(music_wav), "start_ms": 1200, "duration_ms": 600, "source_in_ms": 1200, "volume_percent": 100, "loop": True, "fade_in_ms": 0, "fade_out_ms": 0},
        ],
    )

    mixed = AudioSegment.from_file(output_wav)
    # 0..500ms có âm thanh nguồn, 600..1100ms im lặng, 1200..1800ms có nhạc nền.
    assert mixed[100:400].rms > 1000
    assert mixed[650:1050].rms < 10
    assert mixed[1300:1700].rms > 1000


# Kiểm tra giao diện SubtitleTimeline chọn clip video nguồn không làm nhảy vị trí phát về đầu video.
def test_timeline_clicking_source_video_clip_does_not_reset_playhead():
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()

    class MockController(QObject):
        @Property("QVariantMap", constant=True)
        def manualEditorDocumentModel(self):
            return {"selectedTrackId": ""}

    controller = MockController()
    engine.rootContext().setContextProperty("AppController", controller)
    qml_dir = Path(__file__).parents[1] / "src/icebearsub/desktop/qml"
    component = QQmlComponent(engine)
    component.setData(
        f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_dir.as_uri()}"
ApplicationWindow {{
    width: 900; height: 360; visible: true
    property var selectedCalls: []
    property var seekCalls: []
    SubtitleTimeline {{
        id: timeline
        anchors.fill: parent
        duration: 10
        position: 5
        editorTracks: [
            {{track_id: "result", kind: "result", name: "Kết quả", visible: true}},
            {{track_id: "source-video", kind: "source_video", name: "Video nguồn", visible: true}},
            {{track_id: "source-audio", kind: "source_audio", name: "Âm thanh nguồn", visible: true}},
            {{track_id: "music", kind: "music", name: "Nhạc nền", visible: true}}
        ]
        editorClips: [
            {{clip_id: "result-1", track_id: "result", kind: "result", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "source-1", track_id: "source-video", kind: "source_video", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "source-audio-1", track_id: "source-audio", kind: "audio", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "music-1", track_id: "music", kind: "audio", enabled: true, start_ms: 0, duration_ms: 10000}}
        ]
        onClipSelected: function(clipId, additive) {{
            selectedCalls = selectedCalls.concat([clipId]);
        }}
        onSeekRequested: function(seconds) {{
            seekCalls = seekCalls.concat([seconds]);
        }}
    }}
}}'''.encode(),
        QUrl(),
    )
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        QTest.qWait(100)
        # Tìm tọa độ dọc của track video nguồn để click chính xác vào clip source-1.
        def visual_child(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = visual_child(child, name)
                if found is not None:
                    return found
            return None

        source_header = visual_child(window.contentItem(), "timelineSourceHeader")
        assert source_header is not None
        scene_pos = source_header.mapToScene(QPoint(0, int(source_header.height() / 2)))
        QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(300, int(scene_pos.y())))
        QTest.qWait(50)
        selected_calls = window.property("selectedCalls")
        seek_calls = window.property("seekCalls")
        if hasattr(selected_calls, "toVariant"):
            selected_calls = selected_calls.toVariant()
        if hasattr(seek_calls, "toVariant"):
            seek_calls = seek_calls.toVariant()
        assert "source-1" in list(selected_calls or [])
        assert list(seek_calls or []) == []
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()


# Kiểm tra cắt kiểu CapCut (không chọn clip) chỉ cắt các lớp media và không cắt track Kết quả, đồng thời ẩn track Kết quả và OCR trên timeline.
def test_capcut_split_ignores_hidden_result_track_and_timeline_hides_result_and_ocr():
    document = _make_full_document()
    host = _host_for(document)
    before_result = [c.model_dump() for c in document.clips if c.track_id == "result"]

    assert IcebearSubController.splitAtPlayhead(host, [], 2500, "") is True
    assert len([c for c in document.clips if c.track_id == "source-video"]) == 2
    assert len([c for c in document.clips if c.track_id == "source-audio"]) == 2
    assert len([c for c in document.clips if c.track_id == "music"]) == 2
    assert len([c for c in document.clips if c.track_id == "subtitles"]) == 2
    assert [c.model_dump() for c in document.clips if c.track_id == "result"] == before_result

    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("AppController", QObject())
    qml_dir = Path(__file__).resolve().parents[1] / "src/icebearsub/desktop/qml"
    component = QQmlComponent(engine)
    component.setData(
        f'''import QtQuick
import QtQuick.Controls.Basic
import "{qml_dir.as_uri()}"
ApplicationWindow {{
    width: 900; height: 320; visible: true
    SubtitleTimeline {{
        anchors.fill: parent
        duration: 10; position: 2
        editorTracks: [
            {{track_id: "result", kind: "result", name: "Kết quả", visible: true}},
            {{track_id: "ocr-source", kind: "ocr", name: "Vùng nhận diện", visible: true}},
            {{track_id: "source-video", kind: "source_video", name: "Video nguồn", visible: true}},
            {{track_id: "source-audio", kind: "source_audio", name: "Âm thanh nguồn", visible: true}}
        ]
        editorClips: [
            {{clip_id: "result-1", track_id: "result", kind: "result", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "ocr-source-region", track_id: "ocr-source", kind: "ocr", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "source-1", track_id: "source-video", kind: "source_video", enabled: true, start_ms: 0, duration_ms: 10000}},
            {{clip_id: "source-audio-1", track_id: "source-audio", kind: "audio", enabled: true, start_ms: 0, duration_ms: 10000}}
        ]
    }}
}}'''.encode(),
        QUrl(),
    )
    assert component.isReady(), [error.toString() for error in component.errors()]
    window = component.create()
    assert window is not None
    try:
        QTest.qWait(100)

        # Tìm phần tử QML con theo objectName trong cây giao diện.
        def visual_child(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = visual_child(child, name)
                if found is not None:
                    return found
            return None

        assert visual_child(window.contentItem(), "timelineTrack-result") is None
        assert visual_child(window.contentItem(), "timelineTrack-ocr-source") is None
        assert visual_child(window.contentItem(), "timelineSourceHeader") is not None
        assert visual_child(window.contentItem(), "timelineTrack-source-audio") is not None
    finally:
        window.close()
        window.deleteLater()
        engine.deleteLater()
        app.processEvents()
