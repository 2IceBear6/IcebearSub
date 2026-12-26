from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from icebearsub.desktop.manual_editor_document_model import ManualEditorDocumentModel
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTrack,
)
from icebearsub.services.desktop_videos import analyze_timeline_waveform


# Tạo tệp WAV mono 16-bit gồm nhiều đoạn với biên độ khác nhau (đoạn to, đoạn im lặng, đoạn nhỏ).
def _write_segmented_wav(path: Path, segments: list[tuple[float, float]], sample_rate: int = 8000) -> Path:
    frames = bytearray()
    for duration_s, amplitude in segments:
        count = int(round(duration_s * sample_rate))
        for i in range(count):
            sample = int(round(amplitude * 32767.0 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate)))
            sample = max(-32768, min(32767, sample))
            frames.extend(struct.pack("<h", sample))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))
    return path


# Kiểm tra analyze_timeline_waveform phân biệt rõ đoạn cao, đoạn thấp và trả về đúng 0.0 ở đoạn im lặng.
def test_analyze_timeline_waveform_distinguishes_loud_soft_and_silence(tmp_path):
    wav_path = _write_segmented_wav(
        tmp_path / "dynamics.wav",
        [
            (1.0, 0.85),  # 0..1s: âm lượng lớn
            (1.0, 0.0),   # 1..2s: im lặng hoàn toàn
            (1.0, 0.20),  # 2..3s: âm lượng nhỏ
        ],
    )
    result = analyze_timeline_waveform(str(wav_path), peaks_per_second=20)
    peaks = result["peaks"]
    assert 2800 <= result["durationMs"] <= 3200
    assert len(peaks) >= 50

    third = len(peaks) // 3
    loud_avg = sum(peaks[2 : third - 2]) / max(1, third - 4)
    silent_max = max(peaks[third + 2 : 2 * third - 2])
    soft_avg = sum(peaks[2 * third + 2 : -2]) / max(1, len(peaks) - 2 * third - 4)

    assert loud_avg > 0.75
    assert silent_max == 0.0
    assert 0.15 < soft_avg < loud_avg * 0.65


# Kiểm tra tệp hoàn toàn im lặng trả về toàn bộ 0.0 (không bị nâng giả lên 0.08 hay 1.0).
def test_analyze_timeline_waveform_pure_silence_is_zero(tmp_path):
    wav_path = _write_segmented_wav(tmp_path / "silent.wav", [(2.0, 0.0)])
    result = analyze_timeline_waveform(str(wav_path), peaks_per_second=20)
    assert result["durationMs"] > 0
    assert all(value == 0.0 for value in result["peaks"])


# Kiểm tra clipWaveformPeaks cắt đúng đoạn [source_in_ms, duration_ms] và lặp đúng khi loop=True.
def test_clip_waveform_peaks_slices_and_loops_accurately(tmp_path):
    wav_path = _write_segmented_wav(
        tmp_path / "bgm.wav",
        [(1.0, 0.9), (1.0, 0.0), (1.0, 0.25)],
    )
    analysis = analyze_timeline_waveform(str(wav_path), peaks_per_second=25)
    doc = EditorDocument(
        video_id="wave-slice",
        sequence=EditorSequence(duration_ms=6000),
        tracks=[EditorTrack(track_id="music", kind="music", name="Nhạc nền")],
        assets=[EditorAsset(asset_id="bgm", kind="audio", path=str(wav_path), fingerprint="fp-bgm", duration_ms=3000)],
        clips=[EditorClip(clip_id="m1", track_id="music", kind="audio", asset_id="bgm", duration_ms=3000)],
    )
    model = ManualEditorDocumentModel()
    model.set_document(doc)
    model._waveforms["fp-bgm"] = (analysis["peaks"], analysis["durationMs"])

    # Đoạn 0..1000ms (to), 1000..2000ms (im lặng), 2000..3000ms (nhỏ).
    part_loud = model.clipWaveformPeaks("bgm", 0, 1000, False, 10)
    part_silent = model.clipWaveformPeaks("bgm", 1000, 1000, False, 10)
    part_soft = model.clipWaveformPeaks("bgm", 2000, 1000, False, 10)
    assert sum(part_loud[1:-1]) / 8 > 0.75
    assert max(part_silent[1:-1]) == 0.0
    assert 0.15 < sum(part_soft[1:-1]) / 8 < 0.65

    # Khi loop=True cho clip dài 6000ms (2 vòng của 3000ms): cột ở 4500ms (giữa vòng 2, đoạn im lặng) phải là 0.0.
    looped = model.clipWaveformPeaks("bgm", 0, 6000, True, 60)
    assert len(looped) == 60
    assert max(looped[12:18]) == 0.0   # 1.2s..1.8s (im lặng vòng 1)
    assert max(looped[42:48]) == 0.0   # 4.2s..4.8s (im lặng vòng 2)
    assert sum(looped[32:38]) / 6 > 0.75  # 3.2s..3.8s (đoạn to vòng 2)

    model.close()

