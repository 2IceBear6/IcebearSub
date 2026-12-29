"""Kiểm thử dịch vụ từ điển phát âm, tích hợp TTS và vô hiệu hóa cache giọng đọc."""

from __future__ import annotations

from types import SimpleNamespace

from icebearsub.pipeline import manual_tools, process_video
from icebearsub.pipeline.tts import preprocess_text_for_tts
from icebearsub.services import pronunciation_dictionary as pd


# Kiểm tra thao tác thêm, sửa, bật/tắt, đổi thứ tự và xóa mục từ điển trên ổ đĩa.
def test_dictionary_crud_and_persistence(tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"

    first, entries = pd.add_entry("bus I2C", "bớt i2 sê", language="all", case_sensitive=False, path=store)
    second, entries = pd.add_entry("i2c", "i2 sê", language="vi", case_sensitive=True, path=store)
    assert [item["source"] for item in entries] == ["bus I2C", "i2c"]

    # Di chuyển mục thứ hai lên vị trí đầu tiên.
    entries = pd.move_entry(second["id"], -1, path=store)
    assert [item["source"] for item in entries] == ["i2c", "bus I2C"]

    # Tắt mục đầu tiên và kiểm tra lọc theo ngôn ngữ.
    entries = pd.set_entry_enabled(second["id"], False, path=store)
    assert entries[0]["enabled"] is False
    assert [item["source"] for item in pd.active_entries_for_language("vi", path=store)] == ["bus I2C"]

    # Cập nhật nội dung mục đầu tiên.
    updated, entries = pd.update_entry(
        first["id"],
        "bus I2C",
        "bớt ai tu xi",
        language="vi",
        case_sensitive=True,
        path=store,
    )
    assert updated["replacement"] == "bớt ai tu xi"
    assert updated["language"] == "vi"
    assert updated["case_sensitive"] is True

    # Xóa mục và xác nhận đọc lại từ đĩa khớp hoàn toàn.
    entries = pd.delete_entry(second["id"], path=store)
    reloaded = pd.load_entries(path=store)
    assert len(reloaded) == 1
    assert reloaded[0]["id"] == first["id"]


# Kiểm tra khôi phục an toàn khi file từ điển bị hỏng định dạng JSON.
def test_dictionary_corrupt_file_returns_empty(tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"
    store.write_text("{broken json", encoding="utf-8")
    assert pd.load_entries(path=store) == []


# Kiểm tra thứ tự ưu tiên, ranh giới từ, phân biệt hoa/thường và không thay thế chồng chéo.
def test_apply_pronunciation_dictionary_matching_rules():
    entries = [
        {"id": "1", "source": "bus I2C", "replacement": "bớt i2 sê", "language": "all", "case_sensitive": False, "enabled": True},
        {"id": "2", "source": "i2c", "replacement": "i2 sê", "language": "all", "case_sensitive": False, "enabled": True},
        {"id": "3", "source": "AI", "replacement": "ây ai", "language": "vi", "case_sensitive": True, "enabled": True},
        {"id": "4", "source": "kHz", "replacement": "ka hát rét", "language": "all", "case_sensitive": False, "enabled": True},
        {"id": "5", "source": "C++", "replacement": "xê cộng cộng", "language": "vi", "case_sensitive": True, "enabled": True},
        {"id": "6", "source": "SCL", "replacement": "ét sê lờ", "language": "en", "case_sensitive": True, "enabled": True},
        {"id": "7", "source": "disabled", "replacement": "không dùng", "language": "all", "case_sensitive": False, "enabled": False},
    ]

    # Cụm dài bus I2C đứng trên được ưu tiên trước i2c.
    assert pd.apply_pronunciation_dictionary("Kết nối bus I2C và i2c ở 400 kHz", "vi", entries) == (
        "Kết nối bớt i2 sê và i2 sê ở 400 ka hát rét"
    )

    # Ranh giới từ + Match Case: AI khớp độc lập, không phá hỏng 'tài', 'email', 'ai' viết thường.
    assert pd.apply_pronunciation_dictionary("Dùng AI giúp tài khoản email ai cũng thích", "vi", entries) == (
        "Dùng ây ai giúp tài khoản email ai cũng thích"
    )

    # Ký tự đặc biệt (C++) và lọc ngôn ngữ (SCL chỉ bật cho en, không áp dụng cho vi).
    assert pd.apply_pronunciation_dictionary("Lập trình C++ với chân SCL disabled", "vi", entries) == (
        "Lập trình xê cộng cộng với chân SCL disabled"
    )
    assert pd.apply_pronunciation_dictionary("Pin SCL", "en", entries) == "Pin ét sê lờ"


# Kiểm tra không xảy ra thay thế dây chuyền lên kết quả vừa được phiên âm.
def test_apply_pronunciation_dictionary_single_pass_no_chaining():
    entries = [
        {"id": "1", "source": "AI", "replacement": "ây ai", "language": "all", "case_sensitive": True, "enabled": True},
        {"id": "2", "source": "ai", "replacement": "người nào", "language": "all", "case_sensitive": False, "enabled": True},
    ]
    assert pd.apply_pronunciation_dictionary("AI và ai", "vi", entries) == "ây ai và người nào"


# Kiểm tra thêm hàng loạt với nhiều dấu phân cách, bỏ qua trùng lặp và báo dòng lỗi.
def test_bulk_add_entries(tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"
    raw = "\n".join([
        "# ghi chú",
        "AI = ây ai",
        "kHz => ka hát rét",
        "SCL -> ét sê lờ",
        "IIC\tyi yi si",
        "AI = trùng lặp",
        "dòng không có dấu phân cách",
    ])
    result = pd.bulk_add_entries(raw, language="vi", case_sensitive=False, path=store)
    assert result["added"] == 4
    assert result["skipped"] == 1
    assert result["invalidLines"] == [7]
    assert [item["source"] for item in result["entries"]] == ["AI", "kHz", "SCL", "IIC"]


# Kiểm tra preprocess_text_for_tts áp dụng từ điển khi truyền ngôn ngữ nhưng không làm thay đổi chuỗi nguồn.
def test_preprocess_text_for_tts_uses_dictionary(monkeypatch, tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"
    monkeypatch.setattr(pd, "DICTIONARY_PATH", store)
    pd.add_entry("AI", "ây ai", language="vi", case_sensitive=True, path=store)

    original = "Công nghệ AI rất mạnh"
    assert preprocess_text_for_tts(original, language="vi") == "Công nghệ ây ai rất mạnh."
    assert original == "Công nghệ AI rất mạnh"


# Kiểm tra chữ ký cache từng câu ở chế độ Thủ công chỉ đổi ở câu bị ảnh hưởng bởi từ điển.
def test_manual_voice_clip_signatures_invalidate_only_affected_segments(monkeypatch, tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"
    monkeypatch.setattr(pd, "DICTIONARY_PATH", store)

    video = SimpleNamespace(
        video_id="vid-1",
        target_language="vi",
        tts_provider="edge",
        tts_voice="vi-VN-HoaiMyNeural",
        speaker_mode="single",
        files={},
    )
    segments = [
        {"segment_id": "s1", "start": 0.0, "end": 2.0, "text": "Xin chào thế giới"},
        {"segment_id": "s2", "start": 2.0, "end": 4.0, "text": "Kết nối bus I2C nhanh"},
    ]

    before = manual_tools._voice_clip_signatures(video, segments)
    pd.add_entry("bus I2C", "bớt i2 sê", language="vi", case_sensitive=False, path=store)
    after = manual_tools._voice_clip_signatures(video, segments)

    assert before[0] == after[0]
    assert before[1] != after[1]


# Kiểm tra chữ ký checkpoint chế độ Tự động đổi khi thêm quy tắc khớp ngôn ngữ và giữ nguyên khi tắt.
def test_auto_voice_checkpoint_signature_tracks_active_dictionary(monkeypatch, tmp_path):
    store = tmp_path / "pronunciation-dictionary.json"
    monkeypatch.setattr(pd, "DICTIONARY_PATH", store)

    video = SimpleNamespace(
        video_id="vid-2",
        target_language="vi",
        tts_provider="edge",
        tts_voice="vi-VN-HoaiMyNeural",
        speaker_mode="single",
        files={},
    )
    sig_empty = process_video._voice_checkpoint_signature(video, ("transcript", 1, 1))

    entry, _ = pd.add_entry("kHz", "ka hát rét", language="vi", case_sensitive=False, path=store)
    sig_enabled = process_video._voice_checkpoint_signature(video, ("transcript", 1, 1))
    assert sig_enabled != sig_empty

    pd.set_entry_enabled(entry["id"], False, path=store)
    sig_disabled = process_video._voice_checkpoint_signature(video, ("transcript", 1, 1))
    assert sig_disabled == sig_empty

