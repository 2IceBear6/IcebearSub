pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

AppDialog {
    id: root

    title: qsTr("Cắt & chỉnh sửa ảnh")
    modal: true
    preferredWidth: 760
    maximumWidth: 880
    maximumHeight: 680

    property string clipId: ""
    property url imageSource: ""
    property int sourceWidth: 1
    property int sourceHeight: 1

    property real cropLeft: 0
    property real cropRight: 0
    property real cropTop: 0
    property real cropBottom: 0
    property string aspectPreset: "free"
    property string maskShape: "rect"
    property real cornerRadius: 0
    property real rotationDegrees: 0
    property bool flipX: false
    property bool flipY: false
    property real brightness: 0
    property real contrast: 0
    property real saturation: 0

    signal applied(string clipId, var transformPatch, var stylePatch)

    // Mở hộp thoại và nạp toàn bộ thông số cắt, biến đổi và chỉnh màu từ clip ảnh đang chọn.
    function openForClip(clip) {
        if (!clip || !clip.clip_id)
            return;
        const transform = clip.transform || ({});
        const adjustments = clip.image_adjustments || ({});
        clipId = String(clip.clip_id || "");
        imageSource = String(clip.asset_source_url || "");
        sourceWidth = Math.max(1, Number(clip.asset_width || 1));
        sourceHeight = Math.max(1, Number(clip.asset_height || 1));
        cropLeft = Number(transform.crop_left_percent || 0);
        cropRight = Number(transform.crop_right_percent || 0);
        cropTop = Number(transform.crop_top_percent || 0);
        cropBottom = Number(transform.crop_bottom_percent || 0);
        rotationDegrees = Number(transform.rotation_degrees || 0);
        maskShape = String(adjustments.mask_shape || "rect");
        cornerRadius = Number(clip.corner_radius || 0);
        flipX = Boolean(adjustments.flip_x);
        flipY = Boolean(adjustments.flip_y);
        brightness = Number(adjustments.brightness || 0);
        contrast = Number(adjustments.contrast || 0);
        saturation = Number(adjustments.saturation || 0);
        aspectPreset = "free";
        open();
    }

    // Áp dụng nhanh tỷ lệ cắt khung (1:1, 4:3, 16:9, 9:16) căn giữa trên ảnh gốc.
    function applyAspectPreset(preset) {
        aspectPreset = preset;
        if (preset === "free")
            return;
        const ratios = { "1:1": 1.0, "4:3": 4.0 / 3.0, "16:9": 16.0 / 9.0, "9:16": 9.0 / 16.0 };
        const targetRatio = ratios[preset];
        if (!targetRatio)
            return;
        const imgW = previewImage.paintedWidth > 0 ? previewImage.paintedWidth : sourceWidth;
        const imgH = previewImage.paintedHeight > 0 ? previewImage.paintedHeight : sourceHeight;
        const currentRatio = imgW / Math.max(1, imgH);
        if (currentRatio > targetRatio) {
            const desiredW = imgH * targetRatio;
            const marginPct = Math.max(0, Math.min(45, ((imgW - desiredW) / 2.0) / imgW * 100.0));
            cropLeft = marginPct;
            cropRight = marginPct;
            cropTop = 0;
            cropBottom = 0;
        } else {
            const desiredH = imgW / targetRatio;
            const marginPct = Math.max(0, Math.min(45, ((imgH - desiredH) / 2.0) / imgH * 100.0));
            cropLeft = 0;
            cropRight = 0;
            cropTop = marginPct;
            cropBottom = marginPct;
        }
    }

    // Đặt lại vùng cắt và các thông số chỉnh màu trong hộp thoại về mặc định.
    function resetDraft() {
        cropLeft = 0;
        cropRight = 0;
        cropTop = 0;
        cropBottom = 0;
        aspectPreset = "free";
        maskShape = "rect";
        cornerRadius = 0;
        rotationDegrees = 0;
        flipX = false;
        flipY = false;
        brightness = 0;
        contrast = 0;
        saturation = 0;
    }

    // Giới hạn giá trị trong khoảng [lower, upper].
    function clamp(value, lower, upper) {
        return Math.max(lower, Math.min(upper, value));
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: Theme.space12

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 380
            spacing: Theme.space12

            Rectangle {
                id: stageBox
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.codeSurface
                radius: Theme.radiusSmall
                border.width: 1
                border.color: Theme.divider
                clip: true

                Image {
                    id: previewImage
                    anchors.fill: parent
                    anchors.margins: Theme.space16
                    source: root.imageSource
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                    mipmap: true
                    mirror: root.flipX
                    mirrorVertically: root.flipY
                }

                Item {
                    id: imageBounds
                    readonly property real paintedW: Math.max(1, previewImage.paintedWidth)
                    readonly property real paintedH: Math.max(1, previewImage.paintedHeight)
                    x: previewImage.x + (previewImage.width - paintedW) / 2
                    y: previewImage.y + (previewImage.height - paintedH) / 2
                    width: paintedW
                    height: paintedH
                    visible: previewImage.status === Image.Ready

                    readonly property real cropX: width * root.cropLeft / 100
                    readonly property real cropY: height * root.cropTop / 100
                    readonly property real cropW: Math.max(16, width * (100 - root.cropLeft - root.cropRight) / 100)
                    readonly property real cropH: Math.max(16, height * (100 - root.cropTop - root.cropBottom) / 100)

                    // Vùng tối mờ bên ngoài khung cắt.
                    Rectangle { x: 0; y: 0; width: imageBounds.width; height: imageBounds.cropY; color: "#99000000" }
                    Rectangle { x: 0; y: imageBounds.cropY + imageBounds.cropH; width: imageBounds.width; height: Math.max(0, imageBounds.height - (imageBounds.cropY + imageBounds.cropH)); color: "#99000000" }
                    Rectangle { x: 0; y: imageBounds.cropY; width: imageBounds.cropX; height: imageBounds.cropH; color: "#99000000" }
                    Rectangle { x: imageBounds.cropX + imageBounds.cropW; y: imageBounds.cropY; width: Math.max(0, imageBounds.width - (imageBounds.cropX + imageBounds.cropW)); height: imageBounds.cropH; color: "#99000000" }

                    Rectangle {
                        id: cropFrame
                        objectName: "imageCropDialogFrame"
                        x: imageBounds.cropX
                        y: imageBounds.cropY
                        width: imageBounds.cropW
                        height: imageBounds.cropH
                        color: "transparent"
                        border.width: 2
                        border.color: Theme.focus
                        radius: root.maskShape === "circle"
                            ? Math.min(width, height) / 2
                            : Math.min(width, height) / 2 * root.cornerRadius / 100

                        // Lưới 1/3 hỗ trợ căn bố cục khi cắt ảnh.
                        Rectangle { x: parent.width / 3; y: 0; width: 1; height: parent.height; color: "#55FFFFFF" }
                        Rectangle { x: parent.width * 2 / 3; y: 0; width: 1; height: parent.height; color: "#55FFFFFF" }
                        Rectangle { x: 0; y: parent.height / 3; width: parent.width; height: 1; color: "#55FFFFFF" }
                        Rectangle { x: 0; y: parent.height * 2 / 3; width: parent.width; height: 1; color: "#55FFFFFF" }

                        // Kéo toàn bộ khung cắt để di chuyển vùng chọn.
                        MouseArea {
                            anchors.fill: parent
                            anchors.margins: 10
                            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                            property point startPos: Qt.point(0, 0)
                            property real startLeft: 0
                            property real startRight: 0
                            property real startTop: 0
                            property real startBottom: 0
                            onPressed: function(mouse) {
                                startPos = mapToItem(imageBounds, mouse.x, mouse.y);
                                startLeft = root.cropLeft;
                                startRight = root.cropRight;
                                startTop = root.cropTop;
                                startBottom = root.cropBottom;
                            }
                            onPositionChanged: function(mouse) {
                                if (!pressed)
                                    return;
                                const pt = mapToItem(imageBounds, mouse.x, mouse.y);
                                const dxPct = (pt.x - startPos.x) / imageBounds.width * 100;
                                const dyPct = (pt.y - startPos.y) / imageBounds.height * 100;
                                const spanX = 100 - startLeft - startRight;
                                const spanY = 100 - startTop - startBottom;
                                const nextLeft = root.clamp(startLeft + dxPct, 0, 100 - spanX);
                                const nextTop = root.clamp(startTop + dyPct, 0, 100 - spanY);
                                root.cropLeft = nextLeft;
                                root.cropRight = Math.max(0, 100 - spanX - nextLeft);
                                root.cropTop = nextTop;
                                root.cropBottom = Math.max(0, 100 - spanY - nextTop);
                            }
                        }

                        // 4 tay cầm góc để kéo thay đổi kích thước khung cắt.
                        Repeater {
                            model: [
                                { "hx": -1, "hy": -1 },
                                { "hx": 1, "hy": -1 },
                                { "hx": -1, "hy": 1 },
                                { "hx": 1, "hy": 1 }
                            ]
                            delegate: Item {
                                id: cornerHandle
                                required property var modelData
                                readonly property int hx: Number(modelData.hx)
                                readonly property int hy: Number(modelData.hy)
                                width: 20
                                height: 20
                                x: hx < 0 ? -width / 2 : cropFrame.width - width / 2
                                y: hy < 0 ? -height / 2 : cropFrame.height - height / 2
                                z: 5

                                Rectangle {
                                    anchors.centerIn: parent
                                    width: 10
                                    height: 10
                                    radius: 2
                                    color: Theme.focus
                                    border.width: 2
                                    border.color: Theme.surface
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: cornerHandle.hx === cornerHandle.hy
                                        ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor
                                    onPositionChanged: function(mouse) {
                                        if (!pressed)
                                            return;
                                        const pt = mapToItem(imageBounds, mouse.x, mouse.y);
                                        const xPct = root.clamp(pt.x / imageBounds.width * 100, 0, 100);
                                        const yPct = root.clamp(pt.y / imageBounds.height * 100, 0, 100);
                                        root.aspectPreset = "free";
                                        if (cornerHandle.hx < 0)
                                            root.cropLeft = root.clamp(xPct, 0, 95 - root.cropRight);
                                        else
                                            root.cropRight = root.clamp(100 - xPct, 0, 95 - root.cropLeft);
                                        if (cornerHandle.hy < 0)
                                            root.cropTop = root.clamp(yPct, 0, 95 - root.cropBottom);
                                        else
                                            root.cropBottom = root.clamp(100 - yPct, 0, 95 - root.cropTop);
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Flickable {
                Layout.preferredWidth: 250
                Layout.fillHeight: true
                contentWidth: width
                contentHeight: controlsColumn.implicitHeight
                clip: true

                ColumnLayout {
                    id: controlsColumn
                    width: parent.width
                    spacing: Theme.space12

                    SettingLabel {
                        Layout.fillWidth: true
                        text: qsTr("Tỷ lệ cắt")
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Theme.space8
                        Repeater {
                            model: [
                                { "label": qsTr("Tự do"), "value": "free" },
                                { "label": "1:1", "value": "1:1" },
                                { "label": "4:3", "value": "4:3" },
                                { "label": "16:9", "value": "16:9" },
                                { "label": "9:16", "value": "9:16" }
                            ]
                            delegate: StudioButton {
                                required property var modelData
                                text: String(modelData.label)
                                variant: root.aspectPreset === String(modelData.value) ? "primary" : "secondary"
                                onClicked: root.applyAspectPreset(String(modelData.value))
                            }
                        }
                    }

                    SettingLabel {
                        Layout.fillWidth: true
                        text: qsTr("Hình dạng khung")
                    }
                    SegmentedControl {
                        Layout.fillWidth: true
                        options: [
                            { "label": qsTr("Chữ nhật"), "value": "rect" },
                            { "label": qsTr("Hình tròn"), "value": "circle" }
                        ]
                        currentValue: root.maskShape
                        onActivated: function(value) { root.maskShape = String(value); }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: root.maskShape === "rect"
                        SettingLabel { Layout.preferredWidth: 80; text: qsTr("Bo góc") }
                        ValueSlider {
                            Layout.fillWidth: true
                            from: 0; to: 100; stepSize: 1; suffix: "%"
                            value: root.cornerRadius
                            onPreviewed: function(v) { root.cornerRadius = Math.round(v); }
                            onCommitted: function(_b, v) { root.cornerRadius = Math.round(v); }
                        }
                    }

                    SettingLabel {
                        Layout.fillWidth: true
                        text: qsTr("Xoay & lật")
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Theme.space8
                        StudioButton {
                            text: qsTr("Xoay 90°")
                            variant: "secondary"
                            onClicked: root.rotationDegrees = ((root.rotationDegrees + 90 + 180) % 360) - 180
                        }
                        StudioButton {
                            text: qsTr("Lật ngang")
                            variant: root.flipX ? "primary" : "secondary"
                            onClicked: root.flipX = !root.flipX
                        }
                        StudioButton {
                            text: qsTr("Lật dọc")
                            variant: root.flipY ? "primary" : "secondary"
                            onClicked: root.flipY = !root.flipY
                        }
                    }

                    SettingLabel {
                        Layout.fillWidth: true
                        text: qsTr("Chỉnh màu sắc")
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        SettingLabel { Layout.preferredWidth: 80; text: qsTr("Độ sáng") }
                        ValueSlider {
                            Layout.fillWidth: true
                            from: -100; to: 100; stepSize: 1; suffix: "%"
                            value: root.brightness
                            onPreviewed: function(v) { root.brightness = Math.round(v); }
                            onCommitted: function(_b, v) { root.brightness = Math.round(v); }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        SettingLabel { Layout.preferredWidth: 80; text: qsTr("Tương phản") }
                        ValueSlider {
                            Layout.fillWidth: true
                            from: -100; to: 100; stepSize: 1; suffix: "%"
                            value: root.contrast
                            onPreviewed: function(v) { root.contrast = Math.round(v); }
                            onCommitted: function(_b, v) { root.contrast = Math.round(v); }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        SettingLabel { Layout.preferredWidth: 80; text: qsTr("Bão hòa") }
                        ValueSlider {
                            Layout.fillWidth: true
                            from: -100; to: 100; stepSize: 1; suffix: "%"
                            value: root.saturation
                            onPreviewed: function(v) { root.saturation = Math.round(v); }
                            onCommitted: function(_b, v) { root.saturation = Math.round(v); }
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8

            StudioButton {
                text: qsTr("Đặt lại")
                variant: "secondary"
                onClicked: root.resetDraft()
            }
            Item { Layout.fillWidth: true }
            StudioButton {
                text: qsTr("Hủy")
                variant: "secondary"
                onClicked: root.close()
            }
            StudioButton {
                objectName: "imageCropDialogApplyButton"
                text: qsTr("Áp dụng")
                variant: "primary"
                onClicked: {
                    root.applied(
                        root.clipId,
                        {
                            "crop_left_percent": Number(root.cropLeft.toFixed(2)),
                            "crop_right_percent": Number(root.cropRight.toFixed(2)),
                            "crop_top_percent": Number(root.cropTop.toFixed(2)),
                            "crop_bottom_percent": Number(root.cropBottom.toFixed(2)),
                            "rotation_degrees": Math.round(root.rotationDegrees)
                        },
                        {
                            "mask_shape": root.maskShape,
                            "corner_radius": Math.round(root.cornerRadius),
                            "flip_x": root.flipX,
                            "flip_y": root.flipY,
                            "brightness": Math.round(root.brightness),
                            "contrast": Math.round(root.contrast),
                            "saturation": Math.round(root.saturation)
                        }
                    );
                    root.close();
                }
            }
        }
    }
}
