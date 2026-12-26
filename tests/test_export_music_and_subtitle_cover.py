from __future__ import annotations

import json
from unittest.mock import patch

from icebearsub.pipeline import audio_timeline, manual_tools, render
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTrack,
)
from icebearsub.utils.audio import AudioSegment


# Kiểm tra _document_audio_clip_specs tôn trọng trạng thái tắt tiếng/ẩn track nhạc và danh sách clip nhạc đã cắt.
def test_document_audio_clip_specs_respects_mute_and_split_music(tmp_path):
    bgm = tmp_path / "bgm.mp3"
    bgm.write_bytes(b"mp3")
    doc = EditorDocument(
        video_id="v-smart",
        sequence=EditorSequence(duration_ms=10000),
        tracks=[
            EditorTrack(track_id="source-audio", kind="source_audio", name="Âm thanh nguồn", muted=True),
            EditorTrack(track_id="music", kind="music", name="Nhạc nền", visible=True, muted=False),
        ],
        assets=[EditorAsset(asset_id="bgm-1", kind="audio", path=str(bgm), duration_ms=3000)],
        clips=[
            EditorClip(clip_id="sa-1", track_id="source-audio", kind="audio", duration_ms=10000),
            EditorClip(clip_id="m-1", track_id="music", kind="audio", asset_id="bgm-1", start_ms=1000, duration_ms=2000),
            EditorClip(clip_id="m-2", track_id="music", kind="audio", asset_id="bgm-1", start_ms=5000, duration_ms=3000, muted=True),
        ],
    )
    source_enabled, source_specs, music_specs = manual_tools._document_audio_clip_specs(doc)
    assert source_enabled is False
    assert source_specs == []
    assert len(music_specs) == 1
    assert music_specs[0]["start_ms"] == 1000
    assert music_specs[0]["duration_ms"] == 2000

    # Khi tắt tiếng toàn bộ track nhạc -> danh sách music_specs rỗng.
    doc.tracks[1].muted = True
    _, _, muted_music_specs = manual_tools._document_audio_clip_specs(doc)
    assert muted_music_specs == []


# Kiểm tra xuất đoạn (range_ms) tự động quay vòng offset nhạc lặp theo độ dài file nhạc gốc trước khi gọi _decode_window.
def test_range_export_wraps_looped_music_offset_modulo_file_duration(tmp_path):
    bgm = tmp_path / "loop.wav"
    AudioSegment.silent(duration=3000, frame_rate=48000).set_channels(2).export(str(bgm), format="wav").close()
    segments_json = tmp_path / "segments.json"
    segments_json.write_text(json.dumps([]), encoding="utf-8")
    voice_dir = tmp_path / "voice"
    voice_dir.mkdir()
    out_wav = tmp_path / "range_mix.wav"

    captured_offsets: list[int] = []

    def fake_decode_window(path, start_ms, duration_ms, process_id, *, loop=False):
        captured_offsets.append(int(start_ms))
        return AudioSegment.silent(duration=int(duration_ms), frame_rate=48000).set_channels(2)

    with patch.object(audio_timeline, "_decode_window", side_effect=fake_decode_window):
        audio_timeline.build_audio_timeline(
            str(segments_json),
            str(voice_dir),
            "",
            str(out_wav),
            "test-range-loop",
            background_audio_path=None,
            require_voice_parts=False,
            timeline_duration_ms=12000,
            range_ms=(7500, 9500),
            background_music_clips=[{
                "path": str(bgm),
                "start_ms": 0,
                "duration_ms": 12000,
                "source_in_ms": 0,
                "volume_percent": 30,
                "loop": True,
                "fade_in_ms": 0,
                "fade_out_ms": 0,
            }],
        )

    assert captured_offsets == [1500]  # 7500 % 3000 == 1500


# Kiểm tra chế độ vá nền (patch) khi fallback sang làm mờ vẫn giữ static_mask, blur_strength và blur_radius.
def test_patch_fallback_to_blur_preserves_static_mask_and_blur_params():
    # Vùng che chiếm gần hết chiều cao (y=10, height=90 trên khung 100px) -> không đủ dải ảnh lân cận để vá.
    prefix = render._original_subtitle_removal_prefix(
        (10, 10, 100, 88),
        128,
        100,
        "patch",
        static_mask=True,
        blur_strength=160,
        blur_radius=45,
    )
    assert "alphamerge" in prefix
    assert "blend=all_expr" not in prefix
    assert "hypot(" in prefix  # blur_radius=45 phải được truyền vào mặt nạ bo góc.


# Kiểm tra _ordered_subtitle_removal_prefix căn chỉnh original_subtitle_intervals theo timeline_offset_seconds khi xuất đoạn.
def test_ordered_subtitle_removal_aligns_intervals_with_timeline_offset():
    payload = {
        "timeline_offset_seconds": 10.0,
        "treatment_layers": [
            {
                "primary": True,
                "mode": "blur",
                "region": {"x_percent": 15, "y_percent": 80, "width_percent": 70, "height_percent": 10},
                "start_ms": 0,
                "duration_ms": 20000,
            }
        ],
    }
    prefix = render._ordered_subtitle_removal_prefix(
        payload,
        1280,
        720,
        "blur",
        source_start_seconds=0.0,
        static_mask=True,
        source_duration_seconds=5.0,
        original_subtitle_intervals=[(11.0, 13.0)],
    )
    # 11.0 - 10.0 - 0.15 = 0.850 và 13.0 - 10.0 + 0.25 = 3.250 (nằm đúng trong cửa sổ 0..5s của đoạn xuất).
    assert "between(t,0.850,3.250)" in prefix


# Kiểm tra setMusicFade cập nhật fade_in_ms/fade_out_ms đúng cho từng clip hoặc toàn bộ nhạc nền và giới hạn theo độ dài clip.
def test_set_music_fade_updates_selected_or_all_music_clips_with_clamping():
    from types import SimpleNamespace

    from icebearsub.desktop.qml_controller import IcebearSubController

    doc = EditorDocument(
        video_id="v-fade",
        sequence=EditorSequence(duration_ms=8000),
        tracks=[EditorTrack(track_id="music", kind="music", name="Nhạc nền")],
        clips=[
            EditorClip(clip_id="m-1", track_id="music", kind="audio", start_ms=0, duration_ms=1500),
            EditorClip(clip_id="m-2", track_id="music", kind="audio", start_ms=3000, duration_ms=4000),
        ],
    )
    host = SimpleNamespace(
        _apply_editor_mutation=lambda _label, cb, merge_key="": (cb(doc) or True),
    )

    # Chỉnh riêng clip m-2.
    assert IcebearSubController.setMusicFade(host, "m-2", 800, 1200)
    assert (doc.clips[0].fade_in_ms, doc.clips[0].fade_out_ms) == (0, 0)
    assert (doc.clips[1].fade_in_ms, doc.clips[1].fade_out_ms) == (800, 1200)

    # Chỉnh toàn bộ nhạc nền với giá trị vượt độ dài m-1 -> tự giới hạn về 1500ms cho m-1.
    assert IcebearSubController.setMusicFade(host, "", 2500, 2000)
    assert (doc.clips[0].fade_in_ms, doc.clips[0].fade_out_ms) == (1500, 1500)
    assert (doc.clips[1].fade_in_ms, doc.clips[1].fade_out_ms) == (2500, 2000)
