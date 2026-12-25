pragma ComponentBehavior: Bound

import QtQuick
import QtMultimedia
import "."
import "TimelineViewport.js" as TimelineViewport

Item {
    id: root

    property rect videoRect: Qt.rect(0, 0, 0, 0)
    property var overlays: []
    property var selectedClipIds: []
    property real timeSeconds: 0
    property bool playing: false
    property bool interactive: true
    // Only the currently visible result surface may own video decoders.  The
    // compare view and fullscreen view both instantiate this component, so
    // using visibility alone would leave duplicate MediaPlayer instances
    // alive underneath a popup.
    property bool mediaActive: true
    readonly property bool liveMediaActive: mediaActive && visible

    signal clipSelected(string clipId)
    signal transformChanged(string clipId, var patch, bool commit)

    property bool snapVerticalVisible: false
    property bool snapHorizontalVisible: false

    function syncOverlays() {
        const entries = [];
        for (let index = 0; index < overlays.length; ++index) {
            const clipId = String(overlays[index].clip_id || "");
            if (clipId !== "watermark-1")
                entries.push({entryKey: clipId, entryIndex: index});
        }
        TimelineViewport.sync(visibleOverlays, entries);
    }
    onOverlaysChanged: syncOverlays()
    Component.onCompleted: syncOverlays()
    ListModel { id: visibleOverlays }

    Item {
        id: canvas
        x: root.videoRect.x
        y: root.videoRect.y
        width: root.videoRect.width
        height: root.videoRect.height

        // Đường gióng căn giữa dọc và ngang khi kéo ảnh gần tâm khung hình.
        Rectangle {
            visible: root.snapVerticalVisible
            x: canvas.width / 2
            y: 0
            width: 1
            height: canvas.height
            color: Theme.focus
            opacity: 0.85
            z: 20
        }
        Rectangle {
            visible: root.snapHorizontalVisible
            x: 0
            y: canvas.height / 2
            width: canvas.width
            height: 1
            color: Theme.focus
            opacity: 0.85
            z: 20
        }

        Repeater {
            model: visibleOverlays

            delegate: Item {
                id: overlay
                required property int entryIndex
                readonly property var modelData: root.overlays[entryIndex] || ({})
                readonly property string clipId: String(modelData.clip_id || "")
                objectName: "editorOverlay-" + clipId
                readonly property var transformData: modelData.transform || ({})
                readonly property bool selected: root.selectedClipIds.indexOf(clipId) >= 0
                readonly property bool imageEditable: String(modelData.kind || "") === "image" && clipId !== "watermark-1"
                readonly property Item loadedItem: contentLoader.item as Item
                property bool draggingMove: false
                property bool draggingScale: false
                property bool draggingRotate: false
                property real draftPosX: Number(transformData.position_x_percent === undefined ? 50 : transformData.position_x_percent)
                property real draftPosY: Number(transformData.position_y_percent === undefined ? 50 : transformData.position_y_percent)
                property real draftScaleX: Number(transformData.scale_x_percent || 100)
                property real draftScaleY: Number(transformData.scale_y_percent || 100)
                property real draftRotation: Number(transformData.rotation_degrees || 0)
                readonly property real effectivePosX: draggingMove
                    ? draftPosX : Number(transformData.position_x_percent === undefined ? 50 : transformData.position_x_percent)
                readonly property real effectivePosY: draggingMove
                    ? draftPosY : Number(transformData.position_y_percent === undefined ? 50 : transformData.position_y_percent)
                readonly property real effectiveScaleX: draggingScale
                    ? draftScaleX : Number(transformData.scale_x_percent || 100)
                readonly property real effectiveScaleY: draggingScale
                    ? draftScaleY : Number(transformData.scale_y_percent || 100)
                readonly property real effectiveRotation: draggingRotate
                    ? draftRotation : Number(transformData.rotation_degrees || 0)
                readonly property real cropLeft: Math.max(0, Math.min(95,
                    Number(transformData.crop_left_percent || 0)))
                readonly property real cropRight: Math.max(0, Math.min(95 - cropLeft,
                    Number(transformData.crop_right_percent || 0)))
                readonly property real cropTop: Math.max(0, Math.min(95,
                    Number(transformData.crop_top_percent || 0)))
                readonly property real cropBottom: Math.max(0, Math.min(95 - cropTop,
                    Number(transformData.crop_bottom_percent || 0)))
                readonly property real cropWidthRatio: Math.max(0.05,
                    (100 - cropLeft - cropRight) / 100)
                readonly property real cropHeightRatio: Math.max(0.05,
                    (100 - cropTop - cropBottom) / 100)
                width: Math.max(28, loadedItem ? loadedItem.implicitWidth : 120)
                height: Math.max(24, loadedItem ? loadedItem.implicitHeight : 68)
                x: canvas.width * effectivePosX / 100 - width / 2
                y: canvas.height * effectivePosY / 100 - height / 2
                rotation: effectiveRotation
                opacity: Math.max(0, Math.min(1, Number(
                    transformData.opacity_percent === undefined
                        ? 100 : transformData.opacity_percent) / 100))
                z: selected ? 10 : entryIndex
                transformOrigin: Item.Center
                transform: Scale {
                    origin.x: overlay.width / 2
                    origin.y: overlay.height / 2
                    xScale: Math.max(0.01, overlay.effectiveScaleX / 100)
                    yScale: Math.max(0.01, overlay.effectiveScaleY / 100)
                }

                Loader {
                    id: contentLoader
                    anchors.centerIn: parent
                    sourceComponent: String(overlay.modelData.kind || "") === "text"
                        ? textComponent : String(overlay.modelData.kind || "") === "image"
                            ? imageComponent : videoComponent
                }

                Component {
                    id: textComponent
                    Item {
                        id: textOverlay
                        readonly property var styleData: overlay.modelData.style || ({})
                        readonly property bool subtitle: String(styleData.target_type || "") === "subtitle"
                        readonly property var captionFont: subtitle
                            ? AppController.subtitleFontSpecForStyle(String(overlay.modelData.name || ""), AppController.manualVoiceLanguage, String(styleData.font_family || "Bangers"))
                            : ({})
                        readonly property var spriteData: overlay.modelData.sprite || ({})
                        readonly property bool hasSprite: String(spriteData.sourceUrl || "").length > 0
                        readonly property real referenceScale: canvas.height / Math.max(1,
                            Number(overlay.modelData.referenceHeight || 1080))
                        readonly property real displayFontSize: Math.max(6,
                            Number(styleData.font_size || 60)
                            * referenceScale)
                        readonly property real padding: Math.max(0,
                            Number(styleData.background_padding || 0)
                            * referenceScale)
                        implicitWidth: hasSprite
                            ? Math.max(1, Number(spriteData.width || 1) * referenceScale)
                            : Math.max(80, canvas.width
                                * Number(styleData.max_width_percent || 72) / 100)
                        implicitHeight: hasSprite
                            ? Math.max(1, Number(spriteData.height || 1) * referenceScale)
                            : overlayText.contentHeight + 2 * padding
                        width: implicitWidth
                        height: implicitHeight

                        Image {
                            anchors.fill: parent
                            visible: textOverlay.hasSprite
                            source: textOverlay.spriteData.sourceUrl || ""
                            sourceSize: Qt.size(
                                Number(textOverlay.spriteData.width || 1),
                                Number(textOverlay.spriteData.height || 1))
                            fillMode: Image.Stretch
                            asynchronous: true
                            mipmap: true
                        }

                        Rectangle {
                            anchors.fill: parent
                            visible: !textOverlay.hasSprite
                                && Number(textOverlay.styleData.background_opacity_percent || 0) > 0
                            color: String(textOverlay.styleData.background_color || "#000000")
                            opacity: Number(textOverlay.styleData.background_opacity_percent || 0) / 100
                            radius: Number(textOverlay.styleData.background_radius || 0)
                                * canvas.height / Math.max(1,
                                    Number(overlay.modelData.referenceHeight || 1080))
                        }

                        Text {
                            id: overlayText
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: textOverlay.padding
                            anchors.rightMargin: textOverlay.padding
                            text: String(overlay.modelData.name || "")
                            visible: !textOverlay.hasSprite
                            color: String(textOverlay.styleData.text_color || "#FFFFFF")
                            font.family: textOverlay.subtitle ? String(textOverlay.captionFont.family)
                                : String(textOverlay.styleData.font_family || "Bangers")
                            font.pixelSize: textOverlay.displayFontSize
                                * (textOverlay.subtitle ? Number(textOverlay.captionFont.scale || 1) : 1)
                            font.weight: textOverlay.subtitle
                                ? Math.max(Number(textOverlay.captionFont.weight || 400), Number(textOverlay.styleData.font_weight || 400))
                                : Number(textOverlay.styleData.font_weight || 400)
                            font.italic: Boolean(textOverlay.styleData.italic)
                            font.capitalization: Boolean(textOverlay.styleData.uppercase)
                                ? Font.AllUppercase : Font.MixedCase
                            font.letterSpacing: Number(textOverlay.styleData.letter_spacing || 0)
                                * canvas.height / Math.max(1,
                                    Number(overlay.modelData.referenceHeight || 1080))
                            lineHeightMode: Text.ProportionalHeight
                            lineHeight: Number(textOverlay.styleData.line_spacing || 1)
                            horizontalAlignment: String(textOverlay.styleData.alignment || "center") === "left"
                                ? Text.AlignLeft
                                : String(textOverlay.styleData.alignment || "center") === "right"
                                    ? Text.AlignRight : Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            wrapMode: Text.Wrap
                            maximumLineCount: Number(textOverlay.styleData.max_lines || 20)
                            elide: Text.ElideNone
                            style: Number(textOverlay.styleData.outline_width || 0) > 0
                                ? Text.Outline : Text.Normal
                            styleColor: String(textOverlay.styleData.outline_color || "#000000")
                            textFormat: Text.PlainText
                        }
                    }
                }

                Component {
                    id: imageComponent
                    Item {
                        id: imageOverlay
                        readonly property var imgSprite: overlay.modelData.imageSprite || ({})
                        readonly property bool hasImgSprite: String(imgSprite.sourceUrl || "").length > 0
                        readonly property real spriteW: Math.max(1, Number(imgSprite.width || 1))
                        readonly property real spriteH: Math.max(1, Number(imgSprite.height || 1))
                        readonly property real contentW: Math.max(1, Number(imgSprite.contentWidth || spriteW))
                        readonly property real padRatio: hasImgSprite ? (spriteW / contentW) : 1.0
                        implicitWidth: Math.max(24, canvas.width * 0.20 * padRatio)
                        implicitHeight: hasImgSprite
                            ? implicitWidth * (spriteH / spriteW)
                            : implicitWidth * (overlayImage.sourceSize.height > 0
                                ? overlayImage.sourceSize.height
                                    / Math.max(1, overlayImage.sourceSize.width)
                                    * overlay.cropHeightRatio / overlay.cropWidthRatio
                                : overlay.cropHeightRatio / overlay.cropWidthRatio)
                        width: implicitWidth
                        height: implicitHeight

                        Image {
                            id: overlayImage
                            anchors.fill: parent
                            source: imageOverlay.hasImgSprite
                                ? imageOverlay.imgSprite.sourceUrl
                                : (overlay.modelData.asset ? overlay.modelData.asset.sourceUrl : "")
                            fillMode: Image.PreserveAspectFit
                            sourceClipRect: !imageOverlay.hasImgSprite && sourceSize.width > 0 && sourceSize.height > 0
                                ? Qt.rect(
                                    sourceSize.width * overlay.cropLeft / 100,
                                    sourceSize.height * overlay.cropTop / 100,
                                    sourceSize.width * overlay.cropWidthRatio,
                                    sourceSize.height * overlay.cropHeightRatio)
                                : Qt.rect(0, 0, 0, 0)
                            asynchronous: true
                            mipmap: true
                        }
                    }
                }

                Component {
                    id: videoComponent
                    Item {
                        id: videoOverlay
                        readonly property var assetData: overlay.modelData.asset || ({})
                        readonly property real sourceAspect: Number(assetData.width || 0) > 0
                            && Number(assetData.height || 0) > 0
                            ? Number(assetData.height) / Number(assetData.width) : 9 / 16
                        implicitWidth: Math.max(120, canvas.width * 0.28)
                        implicitHeight: implicitWidth * sourceAspect
                            * overlay.cropHeightRatio / overlay.cropWidthRatio
                        width: implicitWidth
                        height: implicitHeight
                        clip: true

                        readonly property int sourceInMs: Number(
                            overlay.modelData.source_in_ms || 0)
                        readonly property int sourceOutMs: Number(
                            overlay.modelData.source_out_ms || 0)
                        readonly property int sourceDurationMs: Math.max(0,
                            sourceOutMs - sourceInMs)

                        function desiredPositionMs() {
                            let localMs = Math.max(0,
                                root.timeSeconds * 1000
                                - Number(overlay.modelData.start_ms || 0));
                            if (Boolean(overlay.modelData.loop)
                                    && sourceDurationMs > 0)
                                localMs %= sourceDurationMs;
                            else if (sourceDurationMs > 0)
                                localMs = Math.min(localMs, sourceDurationMs);
                            return sourceInMs + localMs;
                        }

                        function synchronize(force) {
                            if (!root.liveMediaActive || !overlayVideoPlayer.seekable)
                                return;
                            const desired = desiredPositionMs();
                            if (force || Math.abs(overlayVideoPlayer.position - desired) > 140)
                                overlayVideoPlayer.position = desired;
                        }

                        VideoOutput {
                            id: overlayVideoOutput
                            x: -videoOverlay.width * overlay.cropLeft
                                / 100 / overlay.cropWidthRatio
                            y: -videoOverlay.height * overlay.cropTop
                                / 100 / overlay.cropHeightRatio
                            width: videoOverlay.width / overlay.cropWidthRatio
                            height: videoOverlay.height / overlay.cropHeightRatio
                            fillMode: VideoOutput.PreserveAspectFit
                        }
                        MediaPlayer {
                            id: overlayVideoPlayer
                            source: root.liveMediaActive && overlay.modelData.asset
                                ? overlay.modelData.asset.sourceUrl : ""
                            videoOutput: overlayVideoOutput
                            audioOutput: null
                            loops: overlay.modelData.loop ? MediaPlayer.Infinite : 1
                            onMediaStatusChanged: {
                                if (mediaStatus === MediaPlayer.LoadedMedia
                                        || mediaStatus === MediaPlayer.BufferedMedia) {
                                    videoOverlay.synchronize(true);
                                    if (root.liveMediaActive && root.playing)
                                        play();
                                }
                            }
                        }
                        Connections {
                            target: root
                            function onPlayingChanged() {
                                if (!root.liveMediaActive) {
                                    overlayVideoPlayer.stop();
                                } else if (root.playing) {
                                    videoOverlay.synchronize(true);
                                    overlayVideoPlayer.play();
                                } else {
                                    overlayVideoPlayer.pause();
                                    videoOverlay.synchronize(true);
                                }
                            }
                            function onTimeSecondsChanged() {
                                videoOverlay.synchronize(!root.playing);
                            }
                            function onLiveMediaActiveChanged() {
                                if (!root.liveMediaActive)
                                    overlayVideoPlayer.stop();
                                else
                                    videoOverlay.synchronize(true);
                            }
                        }
                        Component.onDestruction: overlayVideoPlayer.stop()
                    }
                }

                Rectangle {
                    id: selectionBox
                    anchors.fill: parent
                    anchors.margins: -4
                    color: "transparent"
                    border.width: overlay.selected ? 1.5 : 0
                    border.color: Theme.focus
                    radius: Theme.radiusTiny
                }

                MouseArea {
                    id: moveArea
                    anchors.fill: parent
                    anchors.margins: -6
                    enabled: root.interactive
                    hoverEnabled: true
                    cursorShape: overlay.imageEditable
                        ? (pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor)
                        : Qt.PointingHandCursor
                    preventStealing: true
                    property point pressPoint: Qt.point(0, 0)
                    property real startPosX: 50
                    property real startPosY: 50
                    property bool moved: false
                    onPressed: function(mouse) {
                        root.clipSelected(overlay.clipId);
                        if (!overlay.imageEditable)
                            return;
                        pressPoint = mapToItem(canvas, mouse.x, mouse.y);
                        startPosX = Number(overlay.transformData.position_x_percent === undefined
                            ? 50 : overlay.transformData.position_x_percent);
                        startPosY = Number(overlay.transformData.position_y_percent === undefined
                            ? 50 : overlay.transformData.position_y_percent);
                        overlay.draftPosX = startPosX;
                        overlay.draftPosY = startPosY;
                        moved = false;
                    }
                    onPositionChanged: function(mouse) {
                        if (!pressed || !overlay.imageEditable)
                            return;
                        const pt = mapToItem(canvas, mouse.x, mouse.y);
                        const dx = pt.x - pressPoint.x;
                        const dy = pt.y - pressPoint.y;
                        if (!moved && Math.hypot(dx, dy) < 4)
                            return;
                        moved = true;
                        overlay.draggingMove = true;
                        let nextX = Math.max(-100, Math.min(200, startPosX + dx / Math.max(1, canvas.width) * 100));
                        let nextY = Math.max(-100, Math.min(200, startPosY + dy / Math.max(1, canvas.height) * 100));
                        const snapX = Math.abs(nextX - 50) <= 1.5;
                        const snapY = Math.abs(nextY - 50) <= 1.5;
                        if (snapX) nextX = 50;
                        if (snapY) nextY = 50;
                        root.snapVerticalVisible = snapX;
                        root.snapHorizontalVisible = snapY;
                        overlay.draftPosX = nextX;
                        overlay.draftPosY = nextY;
                    }
                    onReleased: {
                        root.snapVerticalVisible = false;
                        root.snapHorizontalVisible = false;
                        if (moved && overlay.imageEditable) {
                            root.transformChanged(overlay.clipId, {
                                "position_x_percent": Number(overlay.draftPosX.toFixed(2)),
                                "position_y_percent": Number(overlay.draftPosY.toFixed(2))
                            }, true);
                        }
                        overlay.draggingMove = false;
                        moved = false;
                    }
                    onCanceled: {
                        root.snapVerticalVisible = false;
                        root.snapHorizontalVisible = false;
                        overlay.draggingMove = false;
                        moved = false;
                    }
                }

                // 4 tay cầm góc giúp phóng to/thu nhỏ trực tiếp clip ảnh đang chọn trên canvas.
                Repeater {
                    model: overlay.selected && overlay.imageEditable && root.interactive ? [
                        { "hx": -1, "hy": -1 },
                        { "hx": 1, "hy": -1 },
                        { "hx": -1, "hy": 1 },
                        { "hx": 1, "hy": 1 }
                    ] : []
                    delegate: CornerScaleHandle {
                        required property var modelData
                        selectionItem: selectionBox
                        coordinateItem: canvas
                        horizontalDirection: Number(modelData.hx)
                        verticalDirection: Number(modelData.hy)
                        currentValue: overlay.effectiveScaleX
                        minimumValue: 10
                        maximumValue: 400
                        objectNamePrefix: "imageOverlayScaleHandle_" + overlay.clipId
                        scaleReferenceExtent: Math.max(overlay.width, overlay.height) * (overlay.effectiveScaleX / 100)
                        onResizeStarted: function(value) {
                            overlay.draftScaleX = value;
                            overlay.draftScaleY = value;
                            overlay.draggingScale = true;
                        }
                        onValuePreviewed: function(value) {
                            overlay.draftScaleX = Math.round(value);
                            overlay.draftScaleY = Math.round(value);
                        }
                        onValueCommitted: function(_before, afterValue) {
                            overlay.draggingScale = false;
                            const rounded = Math.round(afterValue);
                            root.transformChanged(overlay.clipId, {
                                "scale_x_percent": rounded,
                                "scale_y_percent": rounded
                            }, true);
                        }
                    }
                }

                // Tay cầm xoay nằm phía trên đỉnh khung chọn ảnh.
                Item {
                    visible: overlay.selected && overlay.imageEditable && root.interactive
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: -30
                    width: 20
                    height: 28
                    z: 6

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 12
                        width: 1.5
                        height: 14
                        color: Theme.focus
                    }
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 0
                        width: 12
                        height: 12
                        radius: 6
                        color: Theme.focus
                        border.width: 2
                        border.color: Theme.surface
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        preventStealing: true
                        onPressed: {
                            overlay.draftRotation = Number(overlay.transformData.rotation_degrees || 0);
                            overlay.draggingRotate = true;
                        }
                        onPositionChanged: function(mouse) {
                            if (!pressed)
                                return;
                            const pt = mapToItem(canvas, mouse.x, mouse.y);
                            const cx = canvas.width * overlay.effectivePosX / 100;
                            const cy = canvas.height * overlay.effectivePosY / 100;
                            let angle = Math.atan2(pt.y - cy, pt.x - cx) * 180 / Math.PI + 90;
                            while (angle > 180) angle -= 360;
                            while (angle < -180) angle += 360;
                            if (mouse.modifiers & Qt.ShiftModifier)
                                angle = Math.round(angle / 15) * 15;
                            overlay.draftRotation = Math.round(angle);
                        }
                        onReleased: {
                            overlay.draggingRotate = false;
                            root.transformChanged(overlay.clipId, {
                                "rotation_degrees": Math.round(overlay.draftRotation)
                            }, true);
                        }
                        onCanceled: overlay.draggingRotate = false
                    }
                }
            }
        }
    }
}
