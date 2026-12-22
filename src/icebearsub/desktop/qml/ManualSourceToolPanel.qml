pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property var inspector
    readonly property bool appliedAudioSeparation: AppController.enableAudioSeparation
    property bool draftAudioSeparation: appliedAudioSeparation
    onAppliedAudioSeparationChanged: draftAudioSeparation = appliedAudioSeparation
    spacing: Theme.space8

    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Video nguồn")
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space4
        StudioButton {
            Layout.fillWidth: true
            text: qsTr("Từ tệp")
            iconName: "folder"
            variant: "secondary"
            enabled: root.inspector.editable && !root.inspector.taskQueued
            onClicked: AppController.browseVideo()
        }
        StudioButton {
            Layout.fillWidth: true
            text: qsTr("Từ liên kết")
            iconName: "link"
            variant: "secondary"
            enabled: root.inspector.editable && !root.inspector.taskQueued
            onClicked: root.inspector.sourceLinkRequested()
        }
    }
    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Âm thanh")
    }
    SegmentedControl {
        Layout.fillWidth: true
        enabled: root.inspector.editable && !root.inspector.taskQueued
        currentValue: root.draftAudioSeparation ? "separated" : "original"
        options: [
            { "label": qsTr("Giữ âm thanh gốc"), "value": "original" },
            { "label": qsTr("Tách giọng"), "value": "separated" }
        ]
        onActivated: function(value) {
            root.draftAudioSeparation = value === "separated";
        }
    }
    StudioButton {
        Layout.fillWidth: true
        visible: root.draftAudioSeparation !== root.appliedAudioSeparation
        text: qsTr("Áp dụng nguồn âm thanh")
        variant: "primary"
        enabled: root.inspector.editable && !root.inspector.taskQueued
        onClicked: {
            AppController.enableAudioSeparation = root.draftAudioSeparation;
            root.inspector.scheduleSave();
        }
    }
    DeferredActionButton {
        Layout.fillWidth: true
        visible: root.appliedAudioSeparation && root.draftAudioSeparation
        objectName: "manualSeparateVoiceButton"
        readyText: root.inspector.toolState.cacheHit
            ? qsTr("Tách lại giọng") : qsTr("Chạy tách giọng")
        iconName: "volume"
        variant: "primary"
        actionEnabled: root.inspector.editable && !root.inspector.taskQueued && root.inspector.toolState.canRun
        actionContext: ({videoId: AppController.selectedVideoId})
        onExecute: context => {
            if (!context || context.videoId !== AppController.selectedVideoId)
                return;
            root.inspector.saveNow();
            AppController.runManualTool("separation");
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.topMargin: Theme.space4
        Layout.bottomMargin: Theme.space4
        Layout.preferredHeight: 1
        color: Theme.divider
    }

    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Nguồn lấy phụ đề")
        helpText: qsTr("Âm thanh dùng Whisper; OCR quét chữ in trên video; Kết hợp ưu tiên chữ OCR và lấp đoạn thiếu bằng âm thanh.")
    }
    AppComboBox {
        Layout.fillWidth: true
        enabled: root.inspector.editable && !AppController.manualHasImportedSrt
        textRole: "label"
        valueRole: "value"
        model: AppController.subtitleExtractionModeOptions
        currentIndex: AppController.subtitleExtractionModeIndex
        onActivated: {
            AppController.subtitleExtractionMode = currentValue;
            root.inspector.scheduleSave();
        }
    }
    StudioButton {
        Layout.fillWidth: true
        visible: AppController.subtitleExtractionMode !== "asr" && !AppController.manualHasImportedSrt
        enabled: root.inspector.editable
        text: qsTr("Chọn vùng quét OCR")
        onClicked: manualOcrScanDialogLoader.invoke("openForSource", [
            AppController.sourceCoverPreviewMedia(AppController.selectedVideoId),
            AppController.ocrSubtitleRegionOverride])
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: AppController.subtitleExtractionMode !== "asr" && !AppController.manualHasImportedSrt
        spacing: Theme.space4
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            SettingLabel {
                Layout.preferredWidth: 108
                text: qsTr("Lọc nền tối")
                helpText: qsTr("Tô đen pixel tối hơn ngưỡng (0 = tắt, ~180–220 cho chữ trắng trên nền rối).")
            }
            ValueSlider {
                objectName: "manualOcrBrightnessSlider"
                Layout.fillWidth: true
                enabled: root.inspector.editable
                from: 0
                to: 255
                stepSize: 5
                value: AppController.ocrBrightnessThreshold
                onPreviewed: function(v) { AppController.ocrBrightnessThreshold = Math.round(v) }
                onCommitted: function(_before, v) {
                    AppController.ocrBrightnessThreshold = Math.round(v);
                    root.inspector.scheduleSave();
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            SettingLabel {
                Layout.preferredWidth: 108
                text: qsTr("Lọc trùng SSIM")
                helpText: qsTr("Bỏ qua frame có độ giống nhau vượt ngưỡng để tăng tốc độ quét OCR (70% – 99%).")
            }
            ValueSlider {
                objectName: "manualOcrSsimSlider"
                Layout.fillWidth: true
                enabled: root.inspector.editable
                from: 70
                to: 99
                stepSize: 1
                suffix: "%"
                value: AppController.ocrSsimThreshold
                onPreviewed: function(v) { AppController.ocrSsimThreshold = Math.round(v) }
                onCommitted: function(_before, v) {
                    AppController.ocrSsimThreshold = Math.round(v);
                    root.inspector.scheduleSave();
                }
            }
        }
    }
    SettingLabel {
        Layout.fillWidth: true
        text: qsTr("Model nhận dạng")
        helpText: qsTr("Turbo cần GPU. Small dùng ít bộ nhớ hơn và hỗ trợ CPU.")
    }
    AppComboBox {
        Layout.fillWidth: true
        enabled: root.inspector.editable && !AppController.manualHasImportedSrt && AppController.subtitleExtractionMode !== "ocr"
        textRole: "label"
        valueRole: "value"
        model: AppController.speechRecognitionModelOptions
        currentIndex: AppController.speechRecognitionModelIndex
        onActivated: {
            AppController.speechRecognitionModel = currentValue;
            root.inspector.scheduleSave();
        }
    }
    Text {
        Layout.fillWidth: true
        text: AppController.manualHasImportedSrt ? qsTr("Nguồn nhận dạng: SRT đã nhập") : AppController.enableAudioSeparation
            ? qsTr("Nguồn nhận dạng: track giọng đã tách")
            : qsTr("Nguồn nhận dạng: âm thanh gốc")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.metadata
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    DeferredActionButton {
        Layout.fillWidth: true
        visible: !AppController.manualHasImportedSrt
        objectName: "manualRecognizeButton"
        readyText: root.inspector.toolState.recognitionReady
            ? qsTr("Nhận dạng lại") : qsTr("Nhận dạng")
        iconName: "play"
        variant: "primary"
        actionEnabled: root.inspector.editable && !root.inspector.taskQueued
            && (!AppController.enableAudioSeparation || root.inspector.toolState.cacheHit)
        actionContext: ({videoId: AppController.selectedVideoId})
        onExecute: context => {
            if (!context || context.videoId !== AppController.selectedVideoId)
                return;
            root.inspector.saveNow();
            AppController.runManualTool("recognition");
        }
    }
    LazyDialogLoader {
        id: manualOcrScanDialogLoader
        sourceComponent: Component {
            SourceCoverDialog {
                toolTitle: qsTr("Chọn vùng quét OCR")
                saveHandler: function(region) {
                    return AppController.saveOcrSubtitleRegion(media.videoId, media.projectKey, media.sourceKey, region);
                }
                onClosed: manualOcrScanDialogLoader.release()
            }
        }
    }
}
