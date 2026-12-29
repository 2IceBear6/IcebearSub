pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property var inspector
    spacing: Theme.space8

    Text {
        Layout.fillWidth: true
        visible: root.inspector.hasPublishedVoice && !root.inspector.hasCurrentCache("voice")
        text: String(root.inspector.toolState.voiceNotice || "")
        color: Theme.warning
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.metadata
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }

    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Đồng bộ giọng & video")
        helpText: qsTr("Tua nhanh giọng giữ nguyên tốc độ video. Kết hợp thông minh: mượn khoảng lặng → tua nhẹ ≤ 1.2x → làm chậm video phần còn dư khi xuất.")
    }
    AppComboBox {
        objectName: "manualVoiceSyncModeCombo"
        Layout.fillWidth: true
        enabled: root.inspector.editable && !root.inspector.taskQueued
        textRole: "label"
        valueRole: "value"
        model: AppController.voiceSyncModeOptions
        currentIndex: AppController.voiceSyncModeIndex
        onActivated: {
            AppController.voiceSyncMode = currentValue;
            root.inspector.scheduleSave();
        }
    }

    PronunciationDictionaryButton {
        objectName: "manualVoicePronunciationButton"
        Layout.fillWidth: true
        enabled: !root.inspector.taskQueued
    }

    StudioButton {
        Layout.fillWidth: true
        visible: !root.inspector.hasPublishedVoice
        text: qsTr("Tạo giọng")
        iconName: "volume"
        variant: "primary"
        enabled: root.inspector.editable && !root.inspector.taskQueued && root.inspector.toolState.canRun
        onClicked: root.inspector.openVoiceDialog()
    }

    StudioButton {
        Layout.fillWidth: true
        visible: root.inspector.hasPublishedVoice
        text: qsTr("Đổi hoặc tạo lại giọng")
        iconName: "edit"
        variant: "primary"
        enabled: root.inspector.editable && !root.inspector.taskQueued
        onClicked: root.inspector.openVoiceDialog()
    }
}
