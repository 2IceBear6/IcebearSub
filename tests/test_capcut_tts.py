"""Kiểm thử tích hợp giọng đọc Tiếng Việt CapCut TTS trong IcebearSub."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from icebearsub.core.capcut_voices import CAPCUT_VOICES, capcut_voice, unsupported_language_notice
from icebearsub.desktop.audio_preview_controller import AudioPreviewController
from icebearsub.desktop.presenters import voice_options_for_language
from icebearsub.desktop.qml_controller import IcebearSubController
from icebearsub.pipeline import capcut_tts_backend
from icebearsub.pipeline.tts import generate_single_voice, generate_voice_parts, resolve_tts_provider
from icebearsub.schemas.video import VideoConfig
from icebearsub.services.subtitle_language import compatible_manual_voice


# Kiểm tra danh mục giọng CapCut TTS chỉ chứa giọng nam tự tin Tiếng Việt hợp lệ.
def test_capcut_voice_catalog_and_validation():
    assert "vi" in CAPCUT_VOICES
    voice_type, resource_id = capcut_voice("BV075_streaming", "vi")
    assert voice_type == "BV075_streaming"
    assert resource_id == "7102355803792740865"

    assert unsupported_language_notice("vi") is None
    assert unsupported_language_notice("en") is not None

    with pytest.raises(ValueError):
        capcut_voice("BV075_streaming", "en")
    with pytest.raises(ValueError):
        capcut_voice("unknown_voice", "vi")


# Kiểm tra resolve_tts_provider và các hàm UI/schema nhận diện đúng provider capcut.
def test_capcut_provider_resolution_and_ui_options():
    assert resolve_tts_provider("capcut", "vi") == "capcut"
    with pytest.raises(ValueError):
        resolve_tts_provider("capcut", "en")

    options = voice_options_for_language("vi", "vi", "capcut")
    assert options == [
        {
            "voice": "BV075_streaming",
            "label": "Thanh niên tự tin · Nam",
            "category": "natural",
            "categoryLabel": "CapCut TTS",
        }
    ]
    assert voice_options_for_language("en", "vi", "capcut") == []

    assert IcebearSubController._normalized_tts_provider("vi", "capcut") == "capcut"
    meta = VideoConfig(
        tts_provider="capcut",
        tts_voice="BV075_streaming",
    )
    assert meta.tts_provider == "capcut"
    assert meta.tts_voice == "BV075_streaming"

    assert compatible_manual_voice("vi", "capcut", "BV075_streaming") == ("capcut", "BV075_streaming")
    fallback_provider, _ = compatible_manual_voice("en", "capcut", "BV075_streaming")
    assert fallback_provider == "omnivoice"


# Kiểm tra mẫu nghe thử đóng gói sẵn của giọng CapCut tồn tại và hợp lệ.
def test_capcut_packaged_voice_sample_exists():
    sample_path = AudioPreviewController._packaged_sample_path("capcut", "BV075_streaming", "vi")
    assert sample_path
    assert Path(sample_path).is_file()
    assert capcut_tts_backend.valid_audio(sample_path)


# Kiểm tra chia chunk văn bản dài và trích xuất speech_url từ payload trả về.
def test_capcut_chunking_and_payload_extraction():
    long_text = ("Đây là một câu kiểm tra độ dài văn bản tiếng Việt. " * 20).strip()
    chunks = capcut_tts_backend._chunks(long_text, max_chars=120)
    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)

    task_obj = {
        "payload": json.dumps(
            {
                "audio_subtitles": [
                    {"speech_url": "https://example.invalid/audio.mp3", "speaker_id": "BV075_streaming"}
                ]
            }
        )
    }
    assert capcut_tts_backend._extract_speech_url(task_obj) == "https://example.invalid/audio.mp3"


# Kiểm tra generate_voice_parts và generate_single_voice điều phối đúng tới backend CapCut.
def test_tts_dispatch_to_capcut_backend(tmp_path, monkeypatch):
    segments_path = tmp_path / "segments.json"
    segments_path.write_text(
        json.dumps([{"text": "Xin chào mọi người"}, {"text": "Hôm nay trời rất đẹp"}], ensure_ascii=False),
        encoding="utf-8",
    )
    parts_dir = tmp_path / "parts"

    monkeypatch.setattr("icebearsub.pipeline.tts.log_to_video", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("icebearsub.pipeline.capcut_tts_backend.check_cancellation", lambda _id: None)
    monkeypatch.setattr("icebearsub.pipeline.capcut_tts_backend.valid_audio", lambda p: Path(p).exists())

    synthesized = []

    async def fake_download(text, voice_type, resource_id, path: Path, _registry_id: str):
        synthesized.append((text, voice_type, resource_id, path.name))
        path.write_bytes(b"ID3" + b"\x00" * 600)

    monkeypatch.setattr(capcut_tts_backend, "_download", fake_download)

    progress_updates = []
    generate_voice_parts(
        str(segments_path),
        str(parts_dir),
        "BV075_streaming",
        "vid-1",
        progress_callback=lambda done, total: progress_updates.append((done, total)),
        provider="capcut",
        target_language="vi",
    )
    assert len(synthesized) == 2
    assert all(item[1] == "BV075_streaming" and item[2] == "7102355803792740865" for item in synthesized)
    assert (parts_dir / "voice_0001.mp3").is_file()
    assert (parts_dir / "voice_0002.mp3").is_file()
    assert progress_updates[-1] == (2, 2)

    single_out = tmp_path / "single.mp3"
    generate_single_voice(
        "Kiểm tra giọng đơn",
        str(single_out),
        "BV075_streaming",
        "vid-1",
        provider="capcut",
        target_language="vi",
    )
    assert single_out.is_file()
