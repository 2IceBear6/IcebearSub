import gc
import tempfile
import tracemalloc
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QGuiApplication

from icebearsub.desktop.manual_preview_audio_controller import (
    RATE,
    ManualPreviewAudioController,
    apply_source_decisions,
    mix_frames,
)


def test_seven_minute_audio_uses_disk_cache_without_full_pcm_allocation():
    app = QGuiApplication.instance() or QGuiApplication([])
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "seven-minutes.wav"
        one_second = np.full((RATE, 2), 1200, dtype="<i2").tobytes()
        with wave.open(str(path), "wb") as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(RATE)
            for _ in range(420):
                output.writeframesraw(one_second)
        audio = ManualPreviewAudioController()
        try:
            tracemalloc.start()
            samples = audio._decode(path)
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            assert isinstance(samples, np.memmap)
            assert len(samples) == RATE * 420
            assert peak < 8 * 1024**2
            assert audio._decode(path) is samples
            mapped = apply_source_decisions(samples, [{
                "source_start_ms": 0, "source_end_ms": 420_000, "sequence_start_ms": 0,
            }])
            assert np.shares_memory(mapped, samples)
            pcm = mix_frames([{"id": "source", "kind": "source", "start": 0, "samples": mapped}],
                             RATE * 419, 1920, {"source": 1.0})
            assert len(pcm) == 1920 * 4
            assert np.frombuffer(pcm, dtype="<i2")[0] == 1200
            cache_root = Path(audio._pcm_directory.name)
            del mapped, samples
        finally:
            audio.close()
            gc.collect()
            app.processEvents()
        assert not cache_root.exists()


def test_audio_preparing_state_is_generation_safe_and_blocks_silent_playback():
    app = QGuiApplication.instance() or QGuiApplication([])
    audio = ManualPreviewAudioController()
    video = SimpleNamespace(video_id="video", project_type="manual", enable_audio_separation=False, files={})
    try:
        with patch("icebearsub.services.editor_documents.load", return_value=None), \
                patch("icebearsub.pipeline.manual_tools.published_voice_record", return_value=None), \
                patch.object(audio._executor, "submit"):
            audio.request(video, [])
        generation = audio._generation
        assert audio.busy and audio.progress == 0
        audio.synchronize(12, True, False)
        assert not audio._playing and not audio._timer.isActive()
        audio._accept_progress((generation, .4))
        audio._accept_progress((generation, .2))
        assert audio.progress == .4
        audio._accept((generation - 1, [], ""))
        assert audio.busy
        audio._accept((generation, [], ""))
        assert not audio.busy and audio.progress == 1
        audio.release()
        assert not audio.busy and audio.progress == 0
    finally:
        audio.close()
        app.processEvents()


def test_multi_clip_source_mapping_uses_disk_allocator_and_retains_gaps():
    app = QGuiApplication.instance() or QGuiApplication([])
    audio = ManualPreviewAudioController()
    source = np.full((RATE * 4, 2), 1500, dtype="<i2")
    try:
        mapped = apply_source_decisions(source, [
            {"source_start_ms": 1000, "source_end_ms": 2000, "sequence_start_ms": 0},
            {"source_start_ms": 3000, "source_end_ms": 4000, "sequence_start_ms": 2000},
        ], allocate=audio._allocate_pcm)
        assert isinstance(mapped, np.memmap)
        assert len(mapped) == RATE * 3
        assert np.all(mapped[:RATE] == 1500)
        assert np.all(mapped[RATE:RATE * 2] == 0)
        assert np.all(mapped[RATE * 2:] == 1500)
        del mapped
    finally:
        audio.close()
        gc.collect()
        app.processEvents()


# Kiểm tra sửa chữ phụ đề và chỉnh âm lượng/fade/mute/ducking/vị trí clip cập nhật trực tiếp trong RAM mà không chạy lại prepare() 0-100%.
def test_subtitle_text_and_realtime_mix_edits_skip_full_audio_reload():
    from icebearsub.schemas.editor import EditorClip, EditorDocument, EditorSequence, EditorTrack

    app = QGuiApplication.instance() or QGuiApplication([])
    audio = ManualPreviewAudioController()
    video = SimpleNamespace(
        video_id="video-instant",
        project_type="manual",
        enable_audio_separation=False,
        voice_sync_mode="speed_up_voice",
        original_video_volume=60,
        tts_volume=100,
        background_music_volume=30,
        files={},
        active_artifacts={},
    )
    document = EditorDocument(
        video_id="video-instant",
        sequence=EditorSequence(duration_ms=5000),
        tracks=[
            EditorTrack(track_id="subtitles", kind="subtitle", name="Sub", order=0),
            EditorTrack(track_id="voice", kind="voice", name="Voice", order=1),
            EditorTrack(track_id="music", kind="music", name="Music", order=2),
        ],
        clips=[
            EditorClip(clip_id="sub-1", track_id="subtitles", kind="subtitle", segment_id="s1",
                       name="Chữ ban đầu", start_ms=0, duration_ms=2000),
            EditorClip(clip_id="voice-1", track_id="voice", kind="voice", segment_id="s1",
                       name="Chữ ban đầu", start_ms=0, duration_ms=2000, enabled=True, volume_percent=100),
            EditorClip(clip_id="music-1", track_id="music", kind="audio",
                       name="Nhạc", start_ms=0, duration_ms=5000, enabled=True, volume_percent=30),
        ],
    )
    voice_record = {"signature": "voice-sig-1", "resolved_outputs": {}}
    dummy_samples = np.full((RATE * 2, 2), 1000, dtype="<i2")
    try:
        with patch("icebearsub.services.editor_documents.load", side_effect=lambda _vid: document), \
                patch("icebearsub.services.editor_documents.ensure", side_effect=lambda _v: document), \
                patch("icebearsub.pipeline.manual_tools.published_voice_record", return_value=voice_record), \
                patch.object(audio._executor, "submit") as submit:
            # Lần đầu cần chuẩn bị PCM.
            audio.request(video, [{"segment_id": "s1", "text": "Chữ ban đầu", "start": 0.0, "end": 2.0}])
            assert submit.call_count == 1
            audio._accept((audio._generation, [
                {"id": "s1", "clip_id": "voice-1", "kind": "voice", "start": 0,
                 "duration_frames": RATE * 2, "gain": 1.0, "fade_in_frames": 0, "fade_out_frames": 0,
                 "samples": dummy_samples},
                {"id": "music:music-1", "clip_id": "music-1", "kind": "music", "start": 0,
                 "duration_frames": RATE * 5, "gain": 1.0, "fade_in_frames": 0, "fade_out_frames": 0,
                 "samples": dummy_samples},
            ], ""))
            assert not audio.busy

            # 1. Sửa chữ phụ đề: không chạy lại prepare().
            document.clips[0].name = "Chữ đã sửa mới"
            audio.request(video, [{"segment_id": "s1", "text": "Chữ đã sửa mới", "start": 0.0, "end": 2.0}])
            assert submit.call_count == 1
            assert not audio.busy

            # 2. Chỉnh âm lượng, fade, ducking và kéo vị trí nhạc nền: cập nhật tức thì trong RAM.
            document.clips[2].volume_percent = 60
            document.clips[2].fade_in_ms = 250
            document.clips[2].start_ms = 500
            document.audio_ducking_enabled = True
            document.audio_ducking_reduction_db = -12
            audio.request(video, [{"segment_id": "s1", "text": "Chữ đã sửa mới", "start": 0.0, "end": 2.0}])
            assert submit.call_count == 1
            assert not audio.busy
            music_track = next(t for t in audio._tracks if t["clip_id"] == "music-1")
            assert music_track["gain"] == 60 / 30
            assert music_track["fade_in_frames"] == int(250 * RATE / 1000)
            assert music_track["start"] == int(500 * RATE / 1000)
            assert music_track.get("duck_ranges")

            # 3. Tắt tiếng clip nhạc nền: cập nhật _muted_ids tức thì không load lại.
            document.clips[2].muted = True
            audio.request(video, [{"segment_id": "s1", "text": "Chữ đã sửa mới", "start": 0.0, "end": 2.0}])
            assert submit.call_count == 1
            assert "music:music-1" in audio._muted_ids
            assert not audio.busy
    finally:
        audio.close()
        app.processEvents()
