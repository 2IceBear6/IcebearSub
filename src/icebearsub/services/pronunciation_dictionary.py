"""Lưu trữ và áp dụng từ điển phát âm cho quá trình tạo giọng đọc (TTS)."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import Iterable

from icebearsub.config import RUNTIME_DATA_DIR
from icebearsub.utils.atomic_file import atomic_json


DICTIONARY_PATH = Path(RUNTIME_DATA_DIR) / "pronunciation-dictionary.json"
_DICTIONARY_LOCK = threading.RLock()
_BULK_SEPARATORS = ("=>", "->", "=", "\t")


# Kiểm tra xem ký tự có phải ký tự từ (chữ cái Unicode, số hoặc gạch dưới) hay không.
def _is_word_char(char: str) -> bool:
    return bool(char) and (char.isalnum() or char == "_")


# Chuẩn hóa mã ngôn ngữ về dạng chữ thường hoặc 'all'.
def _normalize_language(language: str | None) -> str:
    code = str(language or "all").strip().lower()
    return code if code else "all"


# Chuẩn hóa một mục từ điển và trả về None nếu dữ liệu không hợp lệ.
def _normalize_entry(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    source = unicodedata.normalize("NFC", str(raw.get("source") or "").strip())
    replacement = unicodedata.normalize("NFC", str(raw.get("replacement") or "").strip())
    if not source or not replacement:
        return None
    entry_id = str(raw.get("id") or "").strip() or uuid.uuid4().hex
    return {
        "id": entry_id,
        "source": source,
        "replacement": replacement,
        "language": _normalize_language(raw.get("language")),
        "case_sensitive": bool(raw.get("case_sensitive", False)),
        "enabled": bool(raw.get("enabled", True)),
    }


# Xác định đường dẫn file lưu từ điển phát âm.
def _resolve_path(path: str | Path | None = None) -> Path:
    return Path(path) if path is not None else DICTIONARY_PATH


# Đọc danh sách từ điển phát âm từ ổ đĩa, trả về danh sách rỗng nếu chưa có hoặc lỗi định dạng.
def load_entries(path: str | Path | None = None) -> list[dict]:
    target = _resolve_path(path)
    with _DICTIONARY_LOCK:
        try:
            with open(target, "r", encoding="utf-8") as stream:
                payload = json.load(stream)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []
    raw_items = payload.get("entries") if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list):
        return []
    normalized: list[dict] = []
    seen_ids: set[str] = set()
    for item in raw_items:
        entry = _normalize_entry(item)
        if entry is None:
            continue
        if entry["id"] in seen_ids:
            entry["id"] = uuid.uuid4().hex
        seen_ids.add(entry["id"])
        normalized.append(entry)
    return normalized


# Lưu toàn bộ danh sách từ điển phát âm một cách an toàn (atomic write).
def save_entries(entries: Iterable[dict], path: str | Path | None = None) -> list[dict]:
    target = _resolve_path(path)
    normalized: list[dict] = []
    seen_ids: set[str] = set()
    for item in entries:
        entry = _normalize_entry(item)
        if entry is None:
            continue
        if entry["id"] in seen_ids:
            entry["id"] = uuid.uuid4().hex
        seen_ids.add(entry["id"])
        normalized.append(entry)
    with _DICTIONARY_LOCK:
        atomic_json(target, {"version": 1, "entries": normalized}, indent=2, ensure_ascii=False)
    return normalized


# Thêm một mục mới vào từ điển phát âm và lưu xuống ổ đĩa.
def add_entry(
    source: str,
    replacement: str,
    *,
    language: str = "all",
    case_sensitive: bool = False,
    enabled: bool = True,
    path: str | Path | None = None,
) -> tuple[dict, list[dict]]:
    entry = _normalize_entry({
        "id": uuid.uuid4().hex,
        "source": source,
        "replacement": replacement,
        "language": language,
        "case_sensitive": case_sensitive,
        "enabled": enabled,
    })
    if entry is None:
        raise ValueError("Từ gốc và cách đọc không được để trống.")
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        entries.append(entry)
        saved = save_entries(entries, path)
    return entry, saved


# Cập nhật nội dung một mục từ điển theo id và lưu xuống ổ đĩa.
def update_entry(
    entry_id: str,
    source: str,
    replacement: str,
    *,
    language: str = "all",
    case_sensitive: bool = False,
    path: str | Path | None = None,
) -> tuple[dict, list[dict]]:
    target_id = str(entry_id or "").strip()
    if not target_id:
        raise ValueError("Thiếu mã mục từ điển cần cập nhật.")
    updated_fields = _normalize_entry({
        "id": target_id,
        "source": source,
        "replacement": replacement,
        "language": language,
        "case_sensitive": case_sensitive,
        "enabled": True,
    })
    if updated_fields is None:
        raise ValueError("Từ gốc và cách đọc không được để trống.")
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        updated: dict | None = None
        for index, item in enumerate(entries):
            if item["id"] == target_id:
                updated = {**updated_fields, "enabled": item["enabled"]}
                entries[index] = updated
                break
        if updated is None:
            raise KeyError(f"Không tìm thấy mục từ điển: {target_id}")
        saved = save_entries(entries, path)
    return updated, saved


# Xóa một mục khỏi từ điển phát âm theo id.
def delete_entry(entry_id: str, path: str | Path | None = None) -> list[dict]:
    target_id = str(entry_id or "").strip()
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        filtered = [item for item in entries if item["id"] != target_id]
        if len(filtered) == len(entries):
            return entries
        return save_entries(filtered, path)


# Bật hoặc tắt áp dụng cho một mục từ điển theo id.
def set_entry_enabled(entry_id: str, enabled: bool, path: str | Path | None = None) -> list[dict]:
    target_id = str(entry_id or "").strip()
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        changed = False
        for item in entries:
            if item["id"] == target_id:
                desired = bool(enabled)
                if item["enabled"] != desired:
                    item["enabled"] = desired
                    changed = True
                break
        if not changed:
            return entries
        return save_entries(entries, path)


# Di chuyển thứ tự ưu tiên của một mục lên (delta < 0) hoặc xuống (delta > 0).
def move_entry(entry_id: str, delta: int, path: str | Path | None = None) -> list[dict]:
    target_id = str(entry_id or "").strip()
    step = int(delta)
    if step == 0:
        return load_entries(path)
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        current_index = next((idx for idx, item in enumerate(entries) if item["id"] == target_id), None)
        if current_index is None:
            return entries
        new_index = max(0, min(len(entries) - 1, current_index + step))
        if new_index == current_index:
            return entries
        item = entries.pop(current_index)
        entries.insert(new_index, item)
        return save_entries(entries, path)


# Phân tích văn bản nhập hàng loạt thành danh sách cặp (từ gốc, đọc thành) và các dòng lỗi.
def parse_bulk_entries(raw_text: str) -> tuple[list[tuple[str, str]], list[int]]:
    pairs: list[tuple[str, str]] = []
    invalid_lines: list[int] = []
    for line_number, raw_line in enumerate(str(raw_text or "").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        matched = False
        for separator in _BULK_SEPARATORS:
            if separator in line:
                left, right = line.split(separator, 1)
                source = unicodedata.normalize("NFC", left.strip())
                replacement = unicodedata.normalize("NFC", right.strip())
                if source and replacement:
                    pairs.append((source, replacement))
                    matched = True
                break
        if not matched:
            invalid_lines.append(line_number)
    return pairs, invalid_lines


# Thêm nhiều mục từ điển cùng lúc từ văn bản nhiều dòng, bỏ qua mục trùng lặp.
def bulk_add_entries(
    raw_text: str,
    *,
    language: str = "all",
    case_sensitive: bool = False,
    path: str | Path | None = None,
) -> dict:
    pairs, invalid_lines = parse_bulk_entries(raw_text)
    normalized_language = _normalize_language(language)
    normalized_case = bool(case_sensitive)
    with _DICTIONARY_LOCK:
        entries = load_entries(path)
        existing_keys = {
            (
                item["source"] if item["case_sensitive"] else item["source"].casefold(),
                item["language"],
                item["case_sensitive"],
            )
            for item in entries
        }
        added = 0
        skipped = 0
        for source, replacement in pairs:
            key = (
                source if normalized_case else source.casefold(),
                normalized_language,
                normalized_case,
            )
            if key in existing_keys:
                skipped += 1
                continue
            existing_keys.add(key)
            entries.append({
                "id": uuid.uuid4().hex,
                "source": source,
                "replacement": replacement,
                "language": normalized_language,
                "case_sensitive": normalized_case,
                "enabled": True,
            })
            added += 1
        saved = save_entries(entries, path) if added else entries
    return {
        "added": added,
        "skipped": skipped,
        "invalidLines": invalid_lines,
        "entries": saved,
    }


# Lọc danh sách các mục từ điển đang bật và áp dụng được cho ngôn ngữ mục tiêu.
def active_entries_for_language(
    language: str | None = "all",
    entries: Iterable[dict] | None = None,
    *,
    path: str | Path | None = None,
) -> list[dict]:
    target_language = _normalize_language(language)
    source_entries = load_entries(path) if entries is None else [
        normalized for item in entries if (normalized := _normalize_entry(item)) is not None
    ]
    result: list[dict] = []
    for item in source_entries:
        if not item["enabled"]:
            continue
        if target_language == "all" or item["language"] == "all" or item["language"] == target_language:
            result.append(item)
    return result


# Tạo chữ ký bất biến đại diện cho tập quy tắc phát âm đang bật theo ngôn ngữ (dùng cho cache).
def dictionary_fingerprint(
    language: str | None = "all",
    entries: Iterable[dict] | None = None,
    *,
    path: str | Path | None = None,
) -> tuple:
    active = active_entries_for_language(language, entries, path=path)
    return tuple(
        (item["source"], item["replacement"], item["language"], item["case_sensitive"])
        for item in active
    )


# Xây dựng biểu thức chính quy cho một quy tắc phát âm có xét ranh giới từ và hoa/thường.
def _entry_pattern(entry: dict) -> str:
    source = entry["source"]
    escaped = re.escape(source)
    prefix = r"(?<!\w)" if _is_word_char(source[0]) else ""
    suffix = r"(?!\w)" if _is_word_char(source[-1]) else ""
    flag = "" if entry["case_sensitive"] else "i"
    return f"(?{flag}:{prefix}{escaped}{suffix})"


# Áp dụng từ điển phát âm lên văn bản TTS theo đúng thứ tự ưu tiên mà không làm hỏng từ chứa chuỗi con.
def apply_pronunciation_dictionary(
    text: str,
    language: str | None = "all",
    entries: Iterable[dict] | None = None,
    *,
    path: str | Path | None = None,
) -> str:
    if not text:
        return ""
    active = active_entries_for_language(language, entries, path=path)
    if not active:
        return text
    normalized_text = unicodedata.normalize("NFC", text)
    patterns = [f"({_entry_pattern(entry)})" for entry in active]
    replacements = [entry["replacement"] for entry in active]
    combined = re.compile("|".join(patterns))
    return combined.sub(lambda match: replacements[(match.lastindex or 1) - 1], normalized_text)

