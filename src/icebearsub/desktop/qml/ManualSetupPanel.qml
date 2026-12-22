pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    signal requestUrlImport()
    signal requestDownloadProjectImport()
    signal prepareRequested()
    spacing: Theme.space12

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true

        GridLayout {
            anchors.fill: parent
            columns: root.width >= 980 ? 2 : 1
            columnSpacing: Theme.space12
            rowSpacing: Theme.space12

            SourceMediaPanel {
                Layout.row: root.width >= 980 ? 0 : 1
                Layout.column: 0
                Layout.fillWidth: true
                Layout.fillHeight: false
                Layout.minimumWidth: root.width >= 980 ? 280 : 0
                Layout.preferredWidth: root.width >= 980 ? 320 : 600
                Layout.maximumWidth: root.width >= 980 ? 400 : 16777215
                Layout.alignment: Qt.AlignTop
                compact: true
                onRequestUrlImport: root.requestUrlImport()
                onRequestDownloadProjectImport: root.requestDownloadProjectImport()
            }

            DubbingSetupPanel {
                Layout.row: 0
                Layout.column: root.width >= 980 ? 1 : 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: root.width >= 980 ? 600 : 0
                Layout.preferredWidth: root.width >= 980 ? 1000 : 600
                showTranslationSettings: false
                showVoiceSettings: false
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: 56
        radius: Theme.radiusSmall
        color: Theme.surface
        border.width: 1
        border.color: Theme.outline

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Theme.space16
            anchors.rightMargin: Theme.space16
            spacing: Theme.space12

            Text {
                Layout.fillWidth: true
                text: AppController.isSelectedVideoProcessing || AppController.isSelectedVideoQueued
                    ? ((AppController.selectedStageLabel || qsTr("Đang xử lý…")) + " · " + Math.round(Number(AppController.selectedProgress || 0)) + "%")
                    : AppController.selectedStatus === "failed"
                        ? (AppController.selectedFailureTitle || qsTr("Xử lý thất bại"))
                        : qsTr("Chọn tùy chọn lấy phụ đề và che chữ rồi bấm Lấy phụ đề để kiểm tra trước khi dịch")
                color: AppController.selectedStatus === "failed" ? Theme.danger : Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: TypeScale.body
                elide: Text.ElideRight
                textFormat: Text.PlainText
            }

            AppProgressBar {
                objectName: "manualSetupProgressBar"
                visible: AppController.isSelectedVideoProcessing || AppController.isSelectedVideoQueued
                Layout.preferredWidth: 240
                value: Math.max(0, Math.min(1, Number(AppController.selectedProgress || 0) / 100))
            }

            StudioButton {
                visible: AppController.isSelectedVideoProcessing || AppController.isSelectedVideoQueued
                text: qsTr("Dừng")
                variant: "secondary"
                onClicked: AppController.pauseSelectedVideo()
            }

            StudioButton {
                objectName: "manualSetupTranslateButton"
                visible: !AppController.isSelectedVideoProcessing && !AppController.isSelectedVideoQueued
                text: qsTr("Lấy phụ đề")
                iconName: "play"
                variant: "primary"
                enabled: AppController.hasSelectedVideo && !AppController.mediaImportBusy
                onClicked: root.prepareRequested()
            }
        }
    }
}

