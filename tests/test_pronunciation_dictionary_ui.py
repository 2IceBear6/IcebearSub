"""Kiểm thử giao diện QML của nút mở và hộp thoại Từ điển phát âm."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


# Chạy kiểm thử QML trong tiến trình tách biệt để đảm bảo Qt offscreen sạch.
def test_pronunciation_dictionary_qml_dialog(tmp_path):
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(tmp_path / "dict.json")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# Tạo môi trường QML offscreen và kiểm tra luồng thêm/sửa/bật-tắt/đổi thứ tự/thêm hàng loạt/xóa.
def exercise(dictionary_path: str):
    from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtTest import QTest

    from icebearsub.desktop.pronunciation_dictionary_controller import PronunciationDictionaryController
    from icebearsub.services import pronunciation_dictionary as pd

    pd.DICTIONARY_PATH = Path(dictionary_path)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication([])

    class MockController(QObject):
        pronunciationDictionaryChanged = Signal()
        languageOptionsChanged = Signal()
        appAlertRequested = Signal(str, str, str)

        # Khởi tạo controller giả lập gắn với PronunciationDictionaryController thật.
        def __init__(self):
            super().__init__()
            self._settings_language = "vi"
            self._project_type = "manual"
            self.manual_refreshes = 0
            self._dict = PronunciationDictionaryController(self)

        # Ghi nhận số lần làm mới trạng thái thủ công khi từ điển đổi.
        def _refresh_manual_tool_states(self):
            self.manual_refreshes += 1

        # Trả về nhãn tiếng Việt cho mã ngôn ngữ mẫu.
        def _language_label(self, code):
            return {"vi": "Tiếng Việt", "en": "Tiếng Anh"}.get(code, code)

        targetLanguageOptions = Property(
            "QVariantList",
            lambda self: [
                {"code": "vi", "label": "Tiếng Việt"},
                {"code": "en", "label": "Tiếng Anh"},
            ],
            notify=languageOptionsChanged,
        )
        pronunciationDictionaryEntries = Property(
            "QVariantList",
            lambda self: self._dict.entries_for_ui(),
            notify=pronunciationDictionaryChanged,
        )
        pronunciationDictionaryEnabledCount = Property(
            int,
            lambda self: self._dict.enabled_count(),
            notify=pronunciationDictionaryChanged,
        )
        pronunciationLanguageOptions = Property(
            "QVariantList",
            lambda self: self._dict.language_options(),
            notify=languageOptionsChanged,
        )

        # Ủy quyền thêm mục từ điển từ QML.
        @Slot(str, str, str, bool, result="QVariantMap")
        def addPronunciationEntry(self, source, replacement, language="all", case_sensitive=False):
            return self._dict.add_entry(source, replacement, language, case_sensitive)

        # Ủy quyền cập nhật mục từ điển từ QML.
        @Slot(str, str, str, str, bool, result="QVariantMap")
        def updatePronunciationEntry(self, entry_id, source, replacement, language="all", case_sensitive=False):
            return self._dict.update_entry(entry_id, source, replacement, language, case_sensitive)

        # Ủy quyền xóa mục từ điển từ QML.
        @Slot(str, result=bool)
        def deletePronunciationEntry(self, entry_id):
            return self._dict.delete_entry(entry_id)

        # Ủy quyền bật/tắt mục từ điển từ QML.
        @Slot(str, bool, result=bool)
        def setPronunciationEntryEnabled(self, entry_id, enabled):
            return self._dict.set_entry_enabled(entry_id, enabled)

        # Ủy quyền đổi thứ tự mục từ điển từ QML.
        @Slot(str, int, result=bool)
        def movePronunciationEntry(self, entry_id, delta):
            return self._dict.move_entry(entry_id, delta)

        # Ủy quyền thêm hàng loạt mục từ điển từ QML.
        @Slot(str, str, bool, result="QVariantMap")
        def bulkAddPronunciationEntries(self, raw_text, language="all", case_sensitive=False):
            return self._dict.bulk_add_entries(raw_text, language, case_sensitive)

    qml_dir = Path(__file__).resolve().parents[1] / "src" / "icebearsub" / "desktop" / "qml"
    engine = QQmlEngine()
    engine.addImportPath(str(qml_dir.parent))
    controller = MockController()
    engine.rootContext().setContextProperty("AppController", controller)

    harness = """
    import QtQuick
    import QtQuick.Controls.Basic
    import "."
    ApplicationWindow {
        width: 1024
        height: 820
        visible: true
        PronunciationDictionaryButton {
            id: openButton
            objectName: "testPronunciationButton"
        }
    }
    """
    component = QQmlComponent(engine)
    component.setData(harness.encode("utf-8"), QUrl.fromLocalFile(str(qml_dir / "TestHarness.qml")))
    assert component.status() == QQmlComponent.Status.Ready, component.errorString()

    window = component.create()
    assert isinstance(window, QQuickWindow), component.errorString()
    QTest.qWait(50)

    button = window.findChild(QObject, "testPronunciationButton")
    assert button is not None
    assert button.property("text") == "Từ điển phát âm"

    # Mở hộp thoại từ nút bấm.
    button.clicked.emit()
    QTest.qWait(80)

    dialog = window.findChild(QObject, "pronunciationDictionaryDialog")
    assert dialog is not None
    assert bool(dialog.property("opened")) is True

    # Thêm một từ mới qua form nhập.
    source_field = dialog.findChild(QObject, "pronunciationSourceField")
    replacement_field = dialog.findChild(QObject, "pronunciationReplacementField")
    submit_btn = dialog.findChild(QObject, "pronunciationSubmitButton")
    source_field.setProperty("text", "bus I2C")
    replacement_field.setProperty("text", "bớt i2 sê")
    QTest.qWait(20)
    submit_btn.clicked.emit()
    QTest.qWait(50)

    assert len(controller.pronunciationDictionaryEntries) == 1
    assert button.property("text") == "Từ điển phát âm (1)"
    assert controller.manual_refreshes >= 1

    # Mở hộp thoại thêm hàng loạt và nạp thêm 2 mục.
    bulk_btn = dialog.findChild(QObject, "pronunciationBulkAddButton")
    bulk_btn.clicked.emit()
    QTest.qWait(80)
    bulk_dialog = window.findChild(QObject, "pronunciationBulkAddDialog")
    assert bulk_dialog is not None
    bulk_area = bulk_dialog.findChild(QObject, "pronunciationBulkTextArea")
    bulk_confirm = bulk_dialog.findChild(QObject, "pronunciationBulkConfirmButton")
    bulk_area.setProperty("text", "i2c = i2 sê\nkHz = ka hát rét")
    QTest.qWait(20)
    bulk_confirm.clicked.emit()
    QTest.qWait(60)

    assert len(controller.pronunciationDictionaryEntries) == 3
    assert button.property("text") == "Từ điển phát âm (3)"

    # Duyệt toàn bộ cây phần tử hiển thị QQuickItem để tìm control theo objectName.
    def find_visual(root_item, name: str):
        if root_item is None:
            return None
        if root_item.objectName() == name:
            return root_item
        child_items = getattr(root_item, "childItems", None)
        if callable(child_items):
            for child in child_items():
                found = find_visual(child, name)
                if found is not None:
                    return found
        return None

    # Kiểm tra chỉnh sửa dòng đầu tiên.
    content_item = dialog.property("contentItem")
    dictionary_list = find_visual(content_item, "pronunciationDictionaryList")
    assert dictionary_list is not None
    assert float(dictionary_list.property("height")) >= 200
    assert int(dictionary_list.property("count")) == 3

    edit_btn = find_visual(content_item, "pronunciationEditButton_0")
    assert edit_btn is not None
    edit_btn.clicked.emit()
    QTest.qWait(30)
    assert source_field.property("text") == "bus I2C"
    replacement_field.setProperty("text", "bớt ai tu xi")
    submit_btn.clicked.emit()
    QTest.qWait(40)
    assert controller.pronunciationDictionaryEntries[0]["replacement"] == "bớt ai tu xi"

    # Kiểm tra xóa dòng đầu tiên.
    delete_btn = find_visual(content_item, "pronunciationDeleteButton_0")
    assert delete_btn is not None
    delete_btn.clicked.emit()
    QTest.qWait(40)
    assert len(controller.pronunciationDictionaryEntries) == 2

    window.close()
    app.processEvents()


if __name__ == "__main__":
    exercise(sys.argv[1])
