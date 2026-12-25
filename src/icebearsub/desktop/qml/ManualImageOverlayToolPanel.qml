pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    id: panel

    property var inspector
    property var controller: AppController
    spacing: Theme.space12

    readonly property var imageClips: controller.manualEditorDocumentModel.imageOverlayClips || []
    readonly property var rawSelectedClip: controller.manualEditorDocumentModel.selectedClip || ({})
    readonly property var selectedClip: String(rawSelectedClip.track_id || "") === "overlays"
        && String(rawSelectedClip.kind || "") === "image"
        && String(rawSelectedClip.clip_id || "") !== "watermark-1"
        ? rawSelectedClip
        : (imageClips.length > 0 ? imageClips[0] : ({}))
    readonly property string selectedClipId: String(selectedClip.clip_id || "")
    readonly property bool hasSelection: selectedClipId.length > 0
    readonly property var transformData: selectedClip.transform || ({})
    readonly property var adjustmentsData: selectedClip.image_adjustments || ({})
    readonly property bool editable: Boolean(inspector && inspector.editable && !inspector.taskQueued)

    // Định dạng mili-giây thành chuỗi phút:giây ngắn gọn.
    function formatMs(ms) {
        const total = Math.max(0, Math.round(Number(ms || 0) / 1000));
        const minutes = Math.floor(total / 60);
        const seconds = total % 60;
        return minutes + ":" + (seconds < 10 ? "0" : "") + seconds;
    }

    StudioButton {
        objectName: "addOverlayImageButton"
        Layout.fillWidth: true
        text: qsTr("Thêm ảnh vào video")
        iconName: "add"
        variant: "primary"
        enabled: panel.editable
        onClicked: {
            const path = panel.controller.chooseOverlayImage();
            if (path.length > 0) {
                const startMs = Math.round(Number(panel.inspector ? panel.inspector.playheadSeconds : 0) * 1000);
                panel.controller.addOverlay("image", path, startMs);
            }
        }
    }

    Text {
        Layout.fillWidth: true
        visible: panel.imageClips.length === 0
        text: qsTr("Chưa có ảnh ghép nào. Bấm \"Thêm ảnh vào video\" để chèn ảnh PNG/JPG/WebP tại vị trí phát hiện tại.")
        color: Theme.textMuted
        font.family: Theme.fontFamily
        font.pixelSize: TypeScale.metadata
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: panel.imageClips.length > 0
        spacing: Theme.space4

        SettingLabel {
            Layout.fillWidth: true
            text: qsTr("Danh sách ảnh (%1)").arg(panel.imageClips.length)
        }

        Repeater {
            model: panel.imageClips
            delegate: Rectangle {
                id: clipRow
                required property var modelData
                readonly property string rowClipId: String(modelData.clip_id || "")
                readonly property bool isSelected: rowClipId === panel.selectedClipId
                Layout.fillWidth: true
                implicitHeight: 44
                radius: Theme.radiusTiny
                color: isSelected ? Theme.sidebarSelected : Theme.surfaceMuted
                border.width: isSelected ? 1 : 0
                border.color: Theme.focus

                MouseArea {
                    anchors.fill: parent
                    onClicked: {
                        panel.controller.manualEditorDocumentModel.selectClip(clipRow.rowClipId, false);
                        if (panel.inspector)
                            panel.inspector.editorSeekRequested(Number(clipRow.modelData.start_ms || 0) / 1000);
                    }
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.space4
                    spacing: Theme.space8

                    Rectangle {
                        Layout.preferredWidth: 32
                        Layout.preferredHeight: 32
                        radius: Theme.radiusTiny
                        color: Theme.codeSurface
                        clip: true

                        Image {
                            anchors.fill: parent
                            source: String(clipRow.modelData.asset_source_url || "")
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            mipmap: true
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 1
                        Text {
                            Layout.fillWidth: true
                            text: String(clipRow.modelData.name || qsTr("Ảnh ghép"))
                            color: Boolean(clipRow.modelData.enabled) ? Theme.text : Theme.textDisabled
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.control
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            text: panel.formatMs(clipRow.modelData.start_ms) + " – "
                                + panel.formatMs(Number(clipRow.modelData.start_ms || 0)
                                    + Number(clipRow.modelData.duration_ms || 0))
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.metadata
                        }
                    }

                    StudioIconButton {
                        controlSize: 26
                        iconName: Boolean(clipRow.modelData.enabled) ? "show" : "hide"
                        enabled: panel.editable
                        toolTipText: Boolean(clipRow.modelData.enabled) ? qsTr("Ẩn ảnh") : qsTr("Hiện ảnh")
                        onClicked: panel.controller.updateImageOverlayStyle(
                            clipRow.rowClipId, { "enabled": !Boolean(clipRow.modelData.enabled) }, true)
                    }

                    StudioIconButton {
                        controlSize: 26
                        iconName: "delete"
                        enabled: panel.editable
                        toolTipText: qsTr("Xóa ảnh")
                        onClicked: panel.controller.removeClips([clipRow.rowClipId], false)
                    }
                }
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        visible: panel.hasSelection
        color: Theme.divider
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: panel.hasSelection
        spacing: Theme.space8

        Flow {
            Layout.fillWidth: true
            spacing: Theme.space8

            StudioButton {
                objectName: "openImageCropEditButton"
                text: qsTr("Cắt & chỉnh ảnh")
                variant: "secondary"
                enabled: panel.editable
                onClicked: cropDialogLoader.invoke("openForClip", [panel.selectedClip])
            }
            StudioButton {
                text: qsTr("Đổi ảnh")
                variant: "secondary"
                enabled: panel.editable
                onClicked: {
                    const path = panel.controller.chooseOverlayImage();
                    if (path.length > 0)
                        panel.controller.replaceOverlayAsset(panel.selectedClipId, path);
                }
            }
            StudioButton {
                text: qsTr("Nhân bản")
                variant: "secondary"
                enabled: panel.editable
                onClicked: panel.controller.duplicateClip(panel.selectedClipId)
            }
            StudioButton {
                text: qsTr("Căn giữa")
                variant: "secondary"
                enabled: panel.editable
                onClicked: panel.controller.updateClipTransform(
                    panel.selectedClipId, { "position_x_percent": 50, "position_y_percent": 50 }, true)
            }
            StudioButton {
                text: qsTr("Lên lớp")
                variant: "secondary"
                enabled: panel.editable && panel.imageClips.length > 1
                onClicked: panel.controller.reorderOverlayClip(panel.selectedClipId, "up")
            }
            StudioButton {
                text: qsTr("Xuống lớp")
                variant: "secondary"
                enabled: panel.editable && panel.imageClips.length > 1
                onClicked: panel.controller.reorderOverlayClip(panel.selectedClipId, "down")
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Kích thước") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 10; to: 400; stepSize: 1; suffix: "%"
                value: Number(panel.transformData.scale_x_percent || 100)
                onPreviewed: function(v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "scale_x_percent": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "scale_x_percent": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Xoay") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: -180; to: 180; stepSize: 1; suffix: "°"
                value: Number(panel.transformData.rotation_degrees || 0)
                onPreviewed: function(v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "rotation_degrees": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "rotation_degrees": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Độ mờ") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 100; stepSize: 1; suffix: "%"
                value: Number(panel.transformData.opacity_percent === undefined ? 100 : panel.transformData.opacity_percent)
                onPreviewed: function(v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "opacity_percent": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateClipTransform(panel.selectedClipId, { "opacity_percent": Math.round(v) }, true);
                }
            }
        }

        SegmentedControl {
            Layout.fillWidth: true
            enabled: panel.editable
            options: [
                { "label": qsTr("Chữ nhật"), "value": "rect" },
                { "label": qsTr("Hình tròn"), "value": "circle" }
            ]
            currentValue: String(panel.adjustmentsData.mask_shape || "rect")
            onActivated: function(value) {
                panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "mask_shape": String(value) }, true);
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: String(panel.adjustmentsData.mask_shape || "rect") === "rect"
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Bo góc") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 100; stepSize: 1; suffix: "%"
                value: Number(panel.selectedClip.corner_radius || 0)
                onPreviewed: function(v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "corner_radius": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "corner_radius": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Viền") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 100; stepSize: 1; suffix: "%"
                value: Number(panel.selectedClip.border_width || 0)
                onPreviewed: function(v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "border_width": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "border_width": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: Number(panel.selectedClip.border_width || 0) > 0
            spacing: Theme.space8
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Màu viền") }
            Repeater {
                model: ["#FFFFFF", "#000000", "#FFEF00", "#FF4D4F", "#38BDF8", "#22C55E"]
                delegate: Rectangle {
                    id: borderSwatch
                    required property string modelData
                    width: 20
                    height: 20
                    radius: 10
                    color: modelData
                    border.width: String(panel.adjustmentsData.border_color || "#FFFFFF").toUpperCase() === modelData ? 2 : 1
                    border.color: String(panel.adjustmentsData.border_color || "#FFFFFF").toUpperCase() === modelData
                        ? Theme.focus : Theme.divider
                    MouseArea {
                        anchors.fill: parent
                        enabled: panel.editable
                        cursorShape: Qt.PointingHandCursor
                        onClicked: panel.controller.updateImageOverlayStyle(
                            panel.selectedClipId, { "border_color": borderSwatch.modelData }, true)
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Đổ bóng") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 100; stepSize: 1; suffix: "%"
                value: Number(panel.selectedClip.shadow_strength || 0)
                onPreviewed: function(v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "shadow_strength": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "shadow_strength": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Hiện dần") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 3000; stepSize: 100; suffix: " ms"
                value: Number(panel.selectedClip.fade_in_ms || 0)
                onPreviewed: function(v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "fade_in_ms": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "fade_in_ms": Math.round(v) }, true);
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            SettingLabel { Layout.preferredWidth: 84; text: qsTr("Mờ dần") }
            ValueSlider {
                Layout.fillWidth: true
                enabled: panel.editable
                from: 0; to: 3000; stepSize: 100; suffix: " ms"
                value: Number(panel.selectedClip.fade_out_ms || 0)
                onPreviewed: function(v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "fade_out_ms": Math.round(v) }, false);
                }
                onCommitted: function(_b, v) {
                    panel.controller.updateImageOverlayStyle(panel.selectedClipId, { "fade_out_ms": Math.round(v) }, true);
                }
            }
        }

        StudioButton {
            Layout.fillWidth: true
            text: qsTr("Đặt lại mặc định")
            variant: "secondary"
            enabled: panel.editable
            onClicked: panel.controller.resetImageOverlay(panel.selectedClipId, "all")
        }
    }

    LazyDialogLoader {
        id: cropDialogLoader
        sourceComponent: Component {
            ImageCropEditDialog {
                onApplied: function(clipId, transformPatch, stylePatch) {
                    panel.controller.updateClipTransform(clipId, transformPatch, true);
                    panel.controller.updateImageOverlayStyle(clipId, stylePatch, true);
                }
                onClosed: cropDialogLoader.release()
            }
        }
    }
}
