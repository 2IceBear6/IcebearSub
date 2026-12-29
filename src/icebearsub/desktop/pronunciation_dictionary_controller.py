"""Controller quản lý từ điển phát âm kết nối giữa service và giao diện QML."""

from __future__ import annotations

from icebearsub.services import pronunciation_dictionary


class PronunciationDictionaryController:
    # Khởi tạo controller từ điển phát âm gắn với IcebearSubController chính.
    def __init__(self, host):
        self._host = host
        self._entries: list[dict] | None = None

    # Nạp hoặc lấy danh sách từ điển phát âm đang lưu trong bộ nhớ.
    def _ensure_loaded(self) -> list[dict]:
        if self._entries is None:
            self._entries = pronunciation_dictionary.load_entries()
        return self._entries

    # Trả về nhãn hiển thị cho mã ngôn ngữ ('all' hoặc mã ngôn ngữ mục tiêu).
    def _language_label(self, code: str) -> str:
        normalized = str(code or "all").strip().lower() or "all"
        if normalized == "all":
            ui_lang = str(getattr(self._host, "_settings_language", "vi") or "vi")
            return "All languages" if ui_lang == "en" else "Tất cả ngôn ngữ"
        resolver = getattr(self._host, "_language_label", None)
        if callable(resolver):
            return str(resolver(normalized))
        return normalized

    # Phát tín hiệu cập nhật UI và làm mới trạng thái cache giọng đọc thủ công khi từ điển thay đổi.
    def _notify_changed(self) -> None:
        signal = getattr(self._host, "pronunciationDictionaryChanged", None)
        if signal is not None:
            signal.emit()
        refresh_manual = getattr(self._host, "_refresh_manual_tool_states", None)
        if callable(refresh_manual) and getattr(self._host, "_project_type", "") == "manual":
            refresh_manual()

    # Trả về danh sách mục từ điển đã định dạng sẵn để QML hiển thị trực tiếp.
    def entries_for_ui(self) -> list[dict]:
        entries = self._ensure_loaded()
        return [
            {
                "id": item["id"],
                "source": item["source"],
                "replacement": item["replacement"],
                "language": item["language"],
                "languageLabel": self._language_label(item["language"]),
                "caseSensitive": bool(item["case_sensitive"]),
                "enabled": bool(item["enabled"]),
            }
            for item in entries
        ]

    # Đếm số mục từ điển đang được bật áp dụng.
    def enabled_count(self) -> int:
        return sum(1 for item in self._ensure_loaded() if item.get("enabled", True))

    # Trả về danh sách lựa chọn ngôn ngữ gồm 'Tất cả ngôn ngữ' và các ngôn ngữ mục tiêu.
    def language_options(self) -> list[dict]:
        options = [{"code": "all", "label": self._language_label("all")}]
        target_options = getattr(self._host, "targetLanguageOptions", []) or []
        for item in target_options:
            if isinstance(item, dict) and item.get("code"):
                options.append({
                    "code": str(item["code"]),
                    "label": str(item.get("label") or item["code"]),
                })
        return options

    # Thêm một mục mới vào từ điển phát âm và thông báo cập nhật giao diện.
    def add_entry(
        self,
        source: str,
        replacement: str,
        language: str = "all",
        case_sensitive: bool = False,
    ) -> dict:
        try:
            entry, saved = pronunciation_dictionary.add_entry(
                source,
                replacement,
                language=language,
                case_sensitive=bool(case_sensitive),
            )
        except (ValueError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        self._entries = saved
        self._notify_changed()
        return {"ok": True, "id": entry["id"], "error": ""}

    # Cập nhật thông tin một mục từ điển đang có và thông báo cập nhật giao diện.
    def update_entry(
        self,
        entry_id: str,
        source: str,
        replacement: str,
        language: str = "all",
        case_sensitive: bool = False,
    ) -> dict:
        try:
            entry, saved = pronunciation_dictionary.update_entry(
                entry_id,
                source,
                replacement,
                language=language,
                case_sensitive=bool(case_sensitive),
            )
        except (ValueError, KeyError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        self._entries = saved
        self._notify_changed()
        return {"ok": True, "id": entry["id"], "error": ""}

    # Xóa một mục khỏi từ điển phát âm theo mã id.
    def delete_entry(self, entry_id: str) -> bool:
        try:
            saved = pronunciation_dictionary.delete_entry(entry_id)
        except OSError as exc:
            self._host.appAlertRequested.emit("Không xóa được mục từ điển", str(exc), "warning")
            return False
        self._entries = saved
        self._notify_changed()
        return True

    # Bật hoặc tắt áp dụng một mục từ điển theo mã id.
    def set_entry_enabled(self, entry_id: str, enabled: bool) -> bool:
        try:
            saved = pronunciation_dictionary.set_entry_enabled(entry_id, bool(enabled))
        except OSError as exc:
            self._host.appAlertRequested.emit("Không lưu được từ điển", str(exc), "warning")
            return False
        self._entries = saved
        self._notify_changed()
        return True

    # Thay đổi thứ tự ưu tiên của một mục từ điển lên hoặc xuống.
    def move_entry(self, entry_id: str, delta: int) -> bool:
        try:
            saved = pronunciation_dictionary.move_entry(entry_id, int(delta))
        except OSError as exc:
            self._host.appAlertRequested.emit("Không sắp xếp được từ điển", str(exc), "warning")
            return False
        self._entries = saved
        self._notify_changed()
        return True

    # Thêm hàng loạt nhiều mục từ điển từ chuỗi nhiều dòng và trả về thống kê kết quả.
    def bulk_add_entries(
        self,
        raw_text: str,
        language: str = "all",
        case_sensitive: bool = False,
    ) -> dict:
        try:
            result = pronunciation_dictionary.bulk_add_entries(
                raw_text,
                language=language,
                case_sensitive=bool(case_sensitive),
            )
        except OSError as exc:
            return {"ok": False, "added": 0, "skipped": 0, "invalidLines": [], "error": str(exc)}
        self._entries = result["entries"]
        if result["added"] > 0:
            self._notify_changed()
        return {
            "ok": True,
            "added": int(result["added"]),
            "skipped": int(result["skipped"]),
            "invalidLines": list(result["invalidLines"]),
            "error": "",
        }

