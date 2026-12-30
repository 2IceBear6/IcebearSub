pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQml.Models
import "."
import "TimelineViewport.js" as TimelineViewport

Rectangle {
    id: root

    property var segments: []
    property int selectedIndex: -1
    property real duration: 1
    property real position: 0
    property url thumbnailSource: ""
    property real zoomFactor: 1
    property bool editingClip: false
    property bool managedScrubbing: false
    property bool snappingEnabled: true
    property real activeSnapGuideTime: -1
    property var editorTracks: []
    property var editorClips: []
    property var waveformModel: null
    readonly property int waveformRevision: waveformModel ? waveformModel.waveformRevision : 0
    readonly property bool sourceMoveEnabled: true
    readonly property bool sourceTrimEnabled: true
    property var selectedClipIds: []
    property var visibleSegments: []
    property var visibleTicks: []
    property real visibleStartSeconds: 0
    property real visibleEndSeconds: 1
    property real pendingZoomAnchorTime: 0
    property real pendingZoomAnchorX: 0
    property real wheelZoomFactor: 1
    property real wheelZoomAnchorX: 0

    signal segmentSelected(int index)
    signal segmentFocused(int index)
    signal seekRequested(real seconds)
    signal scrubStarted(real seconds)
    signal scrubMoved(real seconds)
    signal scrubFinished(real seconds)
    signal interactionDismissed()
    signal timingCommitted(int index, real start, real end)
    signal timingCommitResolution(int index, bool accepted)
    signal clipSelected(string clipId, bool additive)
    signal trackSelected(string trackId)
    signal trackStateRequested(string trackId, string propertyName, bool value)
    signal clipMoveCommitted(string clipId, int startMs, string trackId)
    signal clipTrimCommitted(string clipId, string edge, int timeMs)
    signal layerDeleteRequested(string trackId)
    signal resultSplitRequested(string clipId, int timeMs)
    signal resultDeleteRequested(string clipId)

    readonly property real trackLeft: 140
    readonly property real usableWidth: Math.max(1, timelineFlick.width - trackLeft - 8)
    readonly property real latestClipEnd: editorClips.reduce(function(latest, clip) {
        return Math.max(latest, (Number(clip.start_ms || 0)
            + Number(clip.duration_ms || 0)) / 1000);
    }, 0)
    readonly property real sourcePictureEnd: editorClips.reduce(function(latest, clip) {
        if (String(clip.track_id || "") !== "source-video")
            return latest;
        return Math.max(latest, (Number(clip.start_ms || 0)
            + Number(clip.duration_ms || 0)) / 1000);
    }, 0)
    // Leave a work area after the source so the last subtitle/audio layer can
    // be moved later without first shortening it. Extend again as edits grow.
    readonly property real timelineDuration: Math.max(duration, latestClipEnd)
        + Math.max(10, duration * 0.2)
    readonly property real fitPixelsPerSecond: usableWidth / Math.max(0.1, timelineDuration)
    readonly property real pixelsPerSecond: fitPixelsPerSecond * zoomFactor
    readonly property real trackWidth: Math.max(usableWidth, timelineDuration * pixelsPerSecond)
    // Vùng hút nam châm tính theo 14 pixel trên màn hình để luôn cảm nhận rõ ở mọi mức zoom (giống CapCut).
    readonly property real snapDistanceSeconds: Math.min(2.5, 14 / Math.max(0.5, pixelsPerSecond))
    readonly property var snapIndex: TimelineViewport.buildSnapIndex(segments, editorClips)
    readonly property real tickStep: TimelineViewport.tickInterval(pixelsPerSecond)
    readonly property var clipIndicesById: {
        const indices = {};
        for (let index = 0; index < editorClips.length; ++index)
            indices[String(editorClips[index].clip_id || "")] = index;
        return indices;
    }
    readonly property var indexedSegments: segments.map(function(segment, index) {
        return Object.assign({ "sourceIndex": index }, segment);
    })
    readonly property var subtitleIntervalIndex: TimelineViewport.buildIndex(indexedSegments, false)
    readonly property var clipIntervalIndices: {
        const indices = {};
        for (const trackId in clipsByTrack)
            indices[trackId] = TimelineViewport.buildIndex(clipsByTrack[trackId], true);
        return indices;
    }
    readonly property var clipsByTrack: {
        const groups = {};
        for (let index = 0; index < editorClips.length; ++index) {
            const clip = editorClips[index];
            const trackId = String(clip.track_id || "");
            if (!groups[trackId])
                groups[trackId] = [];
            groups[trackId].push(clip);
        }
        return groups;
    }
    readonly property real minimumSegmentDuration: 0.12
    // Ẩn các track phụ trợ (Kết quả, Vùng nhận diện OCR) khỏi timeline để trải nghiệm chỉnh sửa gọn như CapCut.
    readonly property var extraTracks: editorTracks.filter(function(track) {
        const trackId = String(track.track_id || "");
        const kind = String(track.kind || "");
        if (trackId === "source-video" || trackId === "subtitles" || trackId === "result" || kind === "ocr")
            return false;
        if (trackId === "overlays")
            return editorClips.some(function(clip) {
                return String(clip.track_id || "") === "overlays";
            });
        return true;
    })
    readonly property real resultTrackOffset: extraTracks.some(function(track) {
        return String(track.track_id || "") === "result";
    }) ? 36 : 0
    readonly property real trackCanvasHeight: trackY(extraTracks.length) + 8

    color: Theme.codeSurface
    radius: 0
    border.width: 0
    clip: true

    function clamp(value, lower, upper) {
        return Math.max(lower, Math.min(upper, value));
    }

    function trackY(index) {
        if (index < extraTracks.length
                && String(extraTracks[index].track_id || "") === "result")
            return 30;
        let top = 128 + resultTrackOffset;
        for (let trackIndex = 0; trackIndex < index; ++trackIndex) {
            const track = extraTracks[trackIndex];
            const trackId = String(track.track_id || "");
            if (trackId === "voice" || trackId === "result")
                continue;
            top += 36;
        }
        return top;
    }

    function trackById(trackId) {
        for (let index = 0; index < editorTracks.length; ++index) {
            if (String(editorTracks[index].track_id || "") === trackId)
                return editorTracks[index];
        }
        return ({ "track_id": trackId, "name": trackId,
            "kind": "overlay", "visible": true, "locked": false,
            "muted": false, "solo": false });
    }

    function formatShortTime(secondsValue) {
        const totalMs = Math.max(0, Math.round(Number(secondsValue || 0) * 1000));
        const minutes = Math.floor(totalMs / 60000);
        const seconds = Math.floor((totalMs % 60000) / 1000);
        const tenths = Math.floor((totalMs % 1000) / 100);
        return minutes > 0 ? String(minutes) + ":" + String(seconds).padStart(2, "0") + "." + String(tenths) : String(seconds) + "." + String(tenths) + "s";
    }

    function previousEnd(index) {
        return index > 0 ? Number(segments[index - 1].end || 0) : 0;
    }

    function nextStart(index) {
        return index + 1 < segments.length ? Number(segments[index + 1].start || timelineDuration) : timelineDuration;
    }

    function snapTime(value, index, includePrevious, includeNext) {
        if (!snappingEnabled)
            return value;
        // A short magnetic threshold is always active. It is intentionally
        // not exposed as a toolbar mode: editors should feel precise without
        // asking users to understand or manage another persistent setting.
        const trailing = [];
        if (includePrevious && index > 0)
            trailing.push(previousEnd(index));
        if (includeNext && index + 1 < segments.length)
            trailing.push(nextStart(index));
        return TimelineViewport.snap(snapIndex, value, snapDistanceSeconds,
            [0, duration, timelineDuration, position], trailing);
    }

    function snapTargets() {
        const targets = [0, duration, timelineDuration, position];
        for (let index = 0; index < segments.length; ++index) {
            targets.push(Number(segments[index].start || 0));
            targets.push(Number(segments[index].end || 0));
        }
        for (let index = 0; index < editorClips.length; ++index) {
            const clip = editorClips[index];
            const start = Number(clip.start_ms || 0) / 1000;
            targets.push(start);
            targets.push(start + Number(clip.duration_ms || 0) / 1000);
        }
        return targets;
    }

    // Tìm vị trí gắn tự động cho một mốc thời gian (loại trừ clip/phụ đề đang kéo) và cập nhật đường gióng.
    function snapEdge(value, excludeClipId, excludeSegmentIndex) {
        if (!snappingEnabled) {
            activeSnapGuideTime = -1;
            return value;
        }
        const skipSeg = excludeSegmentIndex === undefined ? -1 : Number(excludeSegmentIndex);
        const dynamic = [0, duration, timelineDuration, position];
        let best = value;
        let bestGap = snapDistanceSeconds;
        let matched = false;
        function consider(target) {
            const gap = Math.abs(value - target);
            if (gap <= bestGap) {
                bestGap = gap;
                best = target;
                matched = true;
            }
        }
        for (let i = 0; i < dynamic.length; ++i)
            consider(dynamic[i]);
        for (let i = 0; i < segments.length; ++i) {
            if (i === skipSeg)
                continue;
            consider(Number(segments[i].start || 0));
            consider(Number(segments[i].end || 0));
        }
        for (let i = 0; i < editorClips.length; ++i) {
            const c = editorClips[i];
            if (excludeClipId && String(c.clip_id || "") === excludeClipId)
                continue;
            const s = Number(c.start_ms || 0) / 1000;
            consider(s);
            consider(s + Number(c.duration_ms || 0) / 1000);
        }
        activeSnapGuideTime = matched ? best : -1;
        return best;
    }

    // Tự động gắn đầu phát (playhead) vào mép clip hoặc phụ đề gần nhất khi kéo chuột.
    function snapPlayhead(value) {
        if (!snappingEnabled) {
            activeSnapGuideTime = -1;
            return value;
        }
        let best = value;
        let bestGap = snapDistanceSeconds;
        let matched = false;
        function consider(target) {
            const gap = Math.abs(value - target);
            if (gap <= bestGap) {
                bestGap = gap;
                best = target;
                matched = true;
            }
        }
        consider(0);
        consider(duration);
        for (let i = 0; i < segments.length; ++i) {
            consider(Number(segments[i].start || 0));
            consider(Number(segments[i].end || 0));
        }
        for (let i = 0; i < editorClips.length; ++i) {
            const c = editorClips[i];
            const s = Number(c.start_ms || 0) / 1000;
            consider(s);
            consider(s + Number(c.duration_ms || 0) / 1000);
        }
        activeSnapGuideTime = matched ? best : -1;
        return best;
    }

    // Tự động gắn cả mép đầu lẫn mép cuối của đoạn đang kéo vào đầu phát hoặc mép clip khác.
    function snapClipRange(startSec, durationSec, excludeClipId, excludeSegmentIndex) {
        if (!snappingEnabled) {
            activeSnapGuideTime = -1;
            return Math.max(0, startSec);
        }
        const skipSeg = excludeSegmentIndex === undefined ? -1 : Number(excludeSegmentIndex);
        const dynamic = [0, duration, timelineDuration, position];
        let bestStart = startSec;
        let bestGap = snapDistanceSeconds;
        let guide = -1;
        function consider(target) {
            const gapStart = Math.abs(startSec - target);
            if (gapStart <= bestGap) {
                bestGap = gapStart;
                bestStart = target;
                guide = target;
            }
            const gapEnd = Math.abs((startSec + durationSec) - target);
            if (gapEnd < bestGap) {
                bestGap = gapEnd;
                bestStart = target - durationSec;
                guide = target;
            }
        }
        for (let i = 0; i < dynamic.length; ++i)
            consider(dynamic[i]);
        for (let i = 0; i < segments.length; ++i) {
            if (i === skipSeg)
                continue;
            consider(Number(segments[i].start || 0));
            consider(Number(segments[i].end || 0));
        }
        for (let i = 0; i < editorClips.length; ++i) {
            const c = editorClips[i];
            if (excludeClipId && String(c.clip_id || "") === excludeClipId)
                continue;
            const s = Number(c.start_ms || 0) / 1000;
            consider(s);
            consider(s + Number(c.duration_ms || 0) / 1000);
        }
        activeSnapGuideTime = guide;
        return Math.max(0, bestStart);
    }

    function snapAnyTime(value) {
        return snapEdge(value, "", -1);
    }

    function zoomAt(viewX, requestedFactor) {
        if (editingClip)
            return;
        const oldScale = Math.max(0.001, pixelsPerSecond);
        const anchorX = clamp(viewX, trackLeft, timelineFlick.width);
        const anchorTime = clamp((timelineFlick.contentX + anchorX - trackLeft) / oldScale, 0, timelineDuration);
        pendingZoomAnchorX = anchorX;
        pendingZoomAnchorTime = anchorTime;
        zoomFactor = clamp(requestedFactor, 1, 24);
        zoomPositionTimer.restart();
    }

    function zoomTimeline(multiplier) {
        // Use the same anchored zoom as the wheel, without editing clip time.
        wheelZoomTimer.stop();
        zoomAt(trackLeft + usableWidth / 2, zoomFactor * multiplier);
    }

    function queueWheelZoom(viewX, multiplier) {
        wheelZoomAnchorX = viewX;
        wheelZoomFactor = clamp((wheelZoomTimer.running ? wheelZoomFactor : zoomFactor) * multiplier, 1, 24);
        if (!wheelZoomTimer.running)
            wheelZoomTimer.start();
    }

    function panByPixels(delta) {
        timelineFlick.contentX = clamp(timelineFlick.contentX + delta, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
    }

    function ensurePositionVisible() {
        if (editingClip || zoomFactor <= 1 || timelineFlick.moving || timelineFlick.dragging)
            return;
        const playheadX = trackLeft + position * pixelsPerSecond;
        const leftBoundary = timelineFlick.contentX + trackLeft + 24;
        const rightBoundary = timelineFlick.contentX + timelineFlick.width - 32;
        if (playheadX < leftBoundary)
            timelineFlick.contentX = clamp(playheadX - trackLeft - 24, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
        else if (playheadX > rightBoundary)
            timelineFlick.contentX = clamp(playheadX - timelineFlick.width + 32, 0, Math.max(0, timelineFlick.contentWidth - timelineFlick.width));
    }

    function resolveTimingCommit(sourceIndex, accepted) {
        timingCommitResolution(sourceIndex, accepted);
        editingClip = false;
    }

    function refreshVisibleSegments() {
        if (editingClip)
            return;
        // Fit zoom for long videos is often below one pixel per second.
        // Keep that scale when converting the viewport back to media time.
        const buffer = Math.max(2, 160 / Math.max(0.001, pixelsPerSecond));
        const left = Math.max(0, (timelineFlick.contentX - trackLeft)
            / Math.max(0.001, pixelsPerSecond) - buffer);
        const right = (timelineFlick.contentX + timelineFlick.width - trackLeft)
            / Math.max(0.001, pixelsPerSecond) + buffer;
        visibleStartSeconds = left;
        visibleEndSeconds = right;
        const next = TimelineViewport.intersect(subtitleIntervalIndex, left, right);
        visibleSegments = next;
        TimelineViewport.sync(visibleSegmentModel, next.map(function(segment) {
            return { "entryKey": String(segment.sourceIndex), "entryIndex": segment.sourceIndex };
        }));
        TimelineViewport.sync(visibleSourceClipModel,
            TimelineViewport.intersect(clipIntervalIndices["source-video"], left, right).map(function(clip) {
                return {"entryKey": String(clip.clip_id), "entryIndex": root.clipIndicesById[String(clip.clip_id)]};
            }));
        const firstTick = Math.max(0, Math.floor(left / tickStep));
        const lastTick = Math.min(Math.ceil(timelineDuration / tickStep),
            Math.ceil(right / tickStep));
        const ticks = [];
        for (let index = firstTick; index <= lastTick; ++index)
            ticks.push(index);
        visibleTicks = ticks;
        TimelineViewport.sync(visibleTickModel, ticks.map(function(index) {
            return { "entryKey": String(index), "entryIndex": index };
        }));
    }

    function scheduleVisibleRefresh() {
        // Throttle, not debounce: continuous input must not postpone updates.
        if (!visibleRefreshTimer.running)
            visibleRefreshTimer.start();
    }

    onPositionChanged: ensurePositionVisible()
    onEditorClipsChanged: scheduleVisibleRefresh()
    onSegmentsChanged: {
        editingClip = false;
        scheduleVisibleRefresh();
    }
    onZoomFactorChanged: scheduleVisibleRefresh()
    onWidthChanged: scheduleVisibleRefresh()
    onDurationChanged: scheduleVisibleRefresh()
    onTimelineDurationChanged: scheduleVisibleRefresh()
    onEditingClipChanged: if (!editingClip) scheduleVisibleRefresh()
    Component.onCompleted: {
        syncTrackModel();
        scheduleVisibleRefresh();
    }
    onExtraTracksChanged: syncTrackModel()
    function syncTrackModel() {
        if (!layerTrackModel)
            return;
        TimelineViewport.sync(layerTrackModel, extraTracks.map(function(track, index) {
            return {entryKey: String(track.track_id || ""), entryIndex: index};
        }));
    }
    ListModel { id: layerTrackModel }

    ListModel { id: visibleSegmentModel }
    ListModel { id: visibleSourceClipModel }
    ListModel { id: visibleTickModel }

    Timer {
        id: visibleRefreshTimer
        interval: 16
        onTriggered: root.refreshVisibleSegments()
    }

    Timer {
        id: wheelZoomTimer
        interval: 16
        onTriggered: root.zoomAt(root.wheelZoomAnchorX, root.wheelZoomFactor)
    }

    Timer {
        id: zoomPositionTimer
        interval: 0
        repeat: false
        onTriggered: {
            const nextContentX = root.trackLeft
                + root.pendingZoomAnchorTime * root.pixelsPerSecond
                - root.pendingZoomAnchorX;
            timelineFlick.contentX = root.clamp(
                nextContentX,
                0,
                Math.max(0, timelineFlick.contentWidth - timelineFlick.width)
            );
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 0
        spacing: Theme.space4

        Flickable {
            id: timelineFlick
            objectName: "timelineViewport"
            onContentXChanged: root.scheduleVisibleRefresh()
            onWidthChanged: root.scheduleVisibleRefresh()
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: root.trackLeft + root.trackWidth + 8
            contentHeight: Math.max(height, root.trackCanvasHeight)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.AutoFlickDirection
            interactive: !root.editingClip

            // Pointer handlers participate in Qt Quick's grab negotiation, so
            // wheel zoom remains available above delegates without placing a
            // high-z MouseArea over the draggable clips.  That overlay was the
            // reason clips stopped moving/resizing after toolbar zoom.
            WheelHandler {
                id: timelineWheelHandler
                target: null
                blocking: true
                enabled: !root.editingClip
                onWheel: function (event) {
                    const angle = event.angleDelta.y !== 0 ? event.angleDelta.y : event.angleDelta.x;
                    const pixel = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.pixelDelta.x;
                    const delta = angle !== 0 ? angle : pixel;
                    if (delta === 0)
                        return;
                    if ((event.modifiers & Qt.ShiftModifier) === 0) {
                        const steps = angle !== 0 ? delta / 120 : delta / 80;
                        root.queueWheelZoom(event.x, Math.pow(1.2, steps));
                    } else if (root.zoomFactor > 1.001) {
                        root.panByPixels(-delta);
                    }
                    event.accepted = true;
                }
            }

            Item {
                id: timelineCanvas
                width: timelineFlick.contentWidth
                height: Math.max(timelineFlick.height, root.trackCanvasHeight)

                Rectangle {
                    x: timelineFlick.contentX
                    y: timelineFlick.contentY
                    width: timelineFlick.width
                    height: 28
                    z: 10
                    color: Theme.surface
                }

                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onClicked: function (mouse) {
                        if (mouse.x < root.trackLeft)
                            return;
                        if (AppController.manualEditorDocumentModel
                                && typeof AppController.manualEditorDocumentModel.clearSelection === "function")
                            AppController.manualEditorDocumentModel.clearSelection();
                        root.interactionDismissed();
                        root.seekRequested(root.clamp((mouse.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration));
                    }
                }

                Rectangle {
                    objectName: "timelineZoomControls"
                    x: timelineFlick.contentX
                    y: timelineFlick.contentY
                    width: root.trackLeft
                    height: 28
                    color: Theme.surface
                    z: 12

                    RowLayout {
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.space8
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.space4
                        StudioIconButton {
                            objectName: "timelineZoomOutButton"
                            controlSize: 28
                            iconName: "zoomOut"
                            toolTipText: qsTr("Thu nhỏ timeline")
                            enabled: !root.editingClip && root.zoomFactor > 1
                            onClicked: root.zoomTimeline(1 / 1.5)
                        }
                        StudioIconButton {
                            objectName: "timelineZoomInButton"
                            controlSize: 28
                            iconName: "zoomIn"
                            toolTipText: qsTr("Phóng to timeline")
                            enabled: !root.editingClip && root.zoomFactor < 24
                            onClicked: root.zoomTimeline(1.5)
                        }
                    }
                }

                Repeater {
                    model: visibleTickModel
                    delegate: Item {
                        id: tick
                        required property int entryIndex
                        readonly property int modelData: entryIndex
                        x: root.trackLeft + modelData * root.tickStep * root.pixelsPerSecond
                        y: timelineFlick.contentY
                        width: 1
                        height: 26
                        z: 11

                        Rectangle {
                            x: 0
                            y: 17
                            width: 1
                            height: tick.modelData % 2 === 0 ? 11 : 7
                            color: Theme.textSubtle
                        }

                        Text {
                            x: 5
                            y: 0
                            text: root.formatShortTime(tick.modelData * root.tickStep)
                            color: Theme.textSubtle
                            font.pixelSize: Theme.label
                        }
                    }
                }

                TrackHeader {
                    id: sourceTrackHeader
                    objectName: "timelineSourceHeader"
                    x: timelineFlick.contentX
                    y: 30 + root.resultTrackOffset
                    width: root.trackLeft - 4
                    height: 40
                    z: 8
                    readonly property var track: root.trackById("source-video")
                    title: String(track.name || qsTr("Video nguồn"))
                    kind: "source_video"
                    legacyReadOnly: true
                    trackVisible: Boolean(track.visible)
                    selected: String(AppController.manualEditorDocumentModel.selectedTrackId || "") === "source-video"
                    onSelectedRequested: root.trackSelected("source-video")
                    onVisibilityToggled: root.trackStateRequested("source-video", "visible", !trackVisible)
                }

                Repeater {
                    model: layerTrackModel

                    delegate: Item {
                        id: layerTrack
                        objectName: "timelineTrack-" + trackId
                        required property int index
                        required property int entryIndex
                        readonly property var modelData: root.extraTracks[entryIndex] || ({})
                        readonly property string trackId: String(modelData.track_id || "")
                        readonly property bool combinedVoice: trackId === "voice"
                        readonly property bool canEditClips: trackId !== "overlays"
                        readonly property bool canMoveClips: canEditClips && trackId !== "result"
                        readonly property var clips: TimelineViewport.intersect(root.clipIntervalIndices[trackId],
                            root.visibleStartSeconds, root.visibleEndSeconds)
                        readonly property var clipEntries: clips.map(function(clip) {
                                const key = String(clip.clip_id || "");
                                return { "entryKey": key, "entryIndex": root.clipIndicesById[key] };
                            }).filter(entry => entry.entryIndex !== undefined)
                        function syncClips() {
                            if (layerClipModel)
                                TimelineViewport.sync(layerClipModel, clipEntries);
                        }
                        onClipEntriesChanged: syncClips()
                        Component.onCompleted: syncClips()
                        ListModel { id: layerClipModel }
                        x: 0
                        y: combinedVoice ? 104 + root.resultTrackOffset : root.trackY(index)
                        width: root.trackLeft + root.trackWidth
                        height: combinedVoice ? 16 : 32
                        z: combinedVoice ? 6 : 0

                        TrackHeader {
                            visible: !layerTrack.combinedVoice
                            x: timelineFlick.contentX
                            width: root.trackLeft - 4
                            height: parent.height
                            z: 8
                            title: layerTrack.trackId === "overlays"
                                ? (layerTrack.clips.some(function(c) { return String(c.clip_id || "") !== "watermark-1"; })
                                    ? qsTr("Lớp phủ") : qsTr("Watermark"))
                                : I18n.progressDetail(String(layerTrack.modelData.name || ""))
                            legacyReadOnly: layerTrack.trackId === "result"
                            kind: String(layerTrack.modelData.kind || "")
                            removableLayer: kind === "ocr" && layerTrack.trackId !== "ocr-source"
                            onLayerDeleteRequested: root.layerDeleteRequested(layerTrack.trackId)
                            trackVisible: Boolean(layerTrack.modelData.visible)
                            muted: Boolean(layerTrack.modelData.muted)
                            selected: String(AppController.manualEditorDocumentModel.selectedTrackId || "")
                                === layerTrack.trackId
                            onSelectedRequested: root.trackSelected(layerTrack.trackId)
                            onVisibilityToggled: root.trackStateRequested(
                                layerTrack.trackId, "visible", !trackVisible)
                            onMuteToggled: root.trackStateRequested(
                                layerTrack.trackId, "muted", !muted)
                        }

                        Rectangle {
                            x: root.trackLeft
                            width: root.trackWidth
                            height: parent.height
                            color: layerTrack.combinedVoice ? "transparent" : Theme.input
                            border.width: layerTrack.combinedVoice ? 0 : 1
                            border.color: Theme.divider
                        }

                        Repeater {
                            visible: true
                            model: layerClipModel
                            delegate: Rectangle {
                                id: editorClip
                                required property int index
                                required property int entryIndex
                                readonly property var modelData: root.editorClips[entryIndex] || ({})
                                readonly property string clipId: String(modelData.clip_id || "")
                                readonly property bool isImageOverlay: layerTrack.trackId === "overlays"
                                    && String(modelData.kind || "") === "image"
                                    && clipId !== "watermark-1"
                                readonly property bool clipEditable: layerTrack.canEditClips || isImageOverlay
                                readonly property bool clipMovable: layerTrack.canMoveClips || isImageOverlay
                                readonly property bool selected: root.selectedClipIds.indexOf(clipId) >= 0
                                property int previewStartMs: Number(modelData.start_ms || 0)
                                property int previewDurationMs: Number(modelData.duration_ms || 0)
                                property int gestureStartMs: previewStartMs
                                property int gestureDurationMs: previewDurationMs
                                property real gesturePointerX: 0
                                property bool manipulating: false
                                readonly property int handleWidth: Math.min(6, Math.max(2, Math.floor(width / 4)))
                                x: root.trackLeft + previewStartMs / 1000 * root.pixelsPerSecond
                                y: layerTrack.combinedVoice ? 0 : 3
                                width: Math.max(8, previewDurationMs / 1000 * root.pixelsPerSecond - 1)
                                height: layerTrack.combinedVoice ? 16 : layerTrack.height - 6
                                radius: Theme.radiusTiny
                                color: String(modelData.kind || "") === "voice"
                                    ? Theme.successMuted
                                    : String(modelData.kind || "") === "audio"
                                        ? Theme.interactiveMuted : Theme.warningMuted
                                border.width: selected ? 2 : 1
                                border.color: selected ? Theme.focus
                                    : String(modelData.kind || "") === "voice"
                                        ? Theme.success : Theme.interactiveOutline
                                opacity: Boolean(modelData.enabled) && Boolean(layerTrack.modelData.visible) ? 1 : 0.45

                                onModelDataChanged: {
                                    if (!manipulating) {
                                        previewStartMs = Number(modelData.start_ms || 0)
                                        previewDurationMs = Number(modelData.duration_ms || 0)
                                    }
                                }

                                Image {
                                    id: clipThumb
                                    z: 1
                                    visible: editorClip.isImageOverlay && editorClip.width >= 36
                                        && String(editorClip.modelData.asset_source_url || "").length > 0
                                    anchors.left: parent.left
                                    anchors.leftMargin: 4
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: Math.max(16, parent.height - 4)
                                    height: Math.max(16, parent.height - 4)
                                    source: visible ? String(editorClip.modelData.asset_source_url || "") : ""
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    mipmap: true
                                }

                                Text {
                                    z: 1
                                    visible: !layerTrack.combinedVoice
                                    anchors.fill: parent
                                    anchors.leftMargin: clipThumb.visible ? clipThumb.width + 8 : Theme.space8
                                    anchors.rightMargin: Theme.space8
                                    text: layerTrack.trackId === "result"
                                        ? qsTr("Đoạn %1").arg(root.editorClips.filter(clip => String(clip.kind) === "result").findIndex(clip => String(clip.clip_id) === editorClip.clipId) + 1)
                                        : I18n.progressDetail(String(editorClip.modelData.name || ""))
                                    color: Theme.text
                                    font.family: Theme.fontFamily
                                    font.pixelSize: TypeScale.metadata
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                }

                                // Vẽ sóng âm kiểu CapCut: chỉ khởi tạo Canvas cho clip âm thanh/giọng đọc và gom vẽ khi zoom/cắt.
                                Loader {
                                    id: waveformLoader
                                    readonly property bool isAudioClip: String(editorClip.modelData.kind || "") === "audio"
                                        || String(editorClip.modelData.kind || "") === "voice"
                                    readonly property string assetId: String(editorClip.modelData.asset_id || "")
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.leftMargin: 1
                                    anchors.rightMargin: 1
                                    anchors.bottomMargin: 1
                                    height: Math.max(10, parent.height - 2)
                                    active: isAudioClip && assetId.length > 0 && editorClip.width >= 6
                                    visible: active
                                    sourceComponent: Canvas {
                                        id: waveformCanvas
                                        readonly property string assetId: waveformLoader.assetId
                                        readonly property int sourceInMs: Number(editorClip.modelData.source_in_ms || 0)
                                        readonly property int durationMs: Math.max(1, editorClip.previewDurationMs)
                                        readonly property bool loopAudio: Boolean(editorClip.modelData.loop)
                                        readonly property int fadeInMs: Number(editorClip.modelData.fade_in_ms || 0)
                                        readonly property int fadeOutMs: Number(editorClip.modelData.fade_out_ms || 0)
                                        readonly property bool clipMuted: Boolean(editorClip.modelData.muted)
                                            || Boolean(layerTrack.modelData.muted)
                                        readonly property int waveRev: root.waveformRevision
                                        readonly property int barCount: Math.max(16, Math.min(1200, Math.floor(width / 1.5)))
                                        opacity: clipMuted ? 0.22 : 1.0

                                        Timer {
                                            id: paintThrottle
                                            interval: 32
                                            repeat: false
                                            onTriggered: waveformCanvas.requestPaint()
                                        }

                                        onWaveRevChanged: paintThrottle.restart()
                                        onWidthChanged: paintThrottle.restart()
                                        onSourceInMsChanged: paintThrottle.restart()
                                        onDurationMsChanged: paintThrottle.restart()
                                        onLoopAudioChanged: paintThrottle.restart()
                                        onFadeInMsChanged: paintThrottle.restart()
                                        onFadeOutMsChanged: paintThrottle.restart()
                                        onClipMutedChanged: paintThrottle.restart()

                                        onPaint: {
                                            const ctx = getContext("2d");
                                            ctx.clearRect(0, 0, width, height);
                                            if (!root.waveformModel || assetId.length === 0 || width <= 0 || height <= 0)
                                                return;
                                            const peaks = root.waveformModel.clipWaveformPeaks(
                                                assetId, sourceInMs, durationMs, loopAudio, barCount);
                                            if (!peaks || peaks.length === 0)
                                                return;

                                            const count = peaks.length;
                                            const maxH = Math.max(4, height - 2);
                                            const baseColor = layerTrack.combinedVoice
                                                ? String(Theme.success) : "#38BDF8";

                                            // Tạo dải sóng đặc liên tục bám đáy kiểu CapCut.
                                            ctx.beginPath();
                                            ctx.moveTo(0, height);
                                            for (let i = 0; i < count; ++i) {
                                                const x = count > 1 ? (i / (count - 1)) * width : 0;
                                                let amp = Number(peaks[i] || 0);
                                                const tMs = ((i + 0.5) / count) * durationMs;
                                                if (fadeInMs > 0 && tMs < fadeInMs)
                                                    amp *= Math.max(0.0, tMs / fadeInMs);
                                                if (fadeOutMs > 0 && tMs > durationMs - fadeOutMs)
                                                    amp *= Math.max(0.0, (durationMs - tMs) / fadeOutMs);
                                                const y = amp <= 0.002 ? height : Math.max(1, height - amp * maxH);
                                                ctx.lineTo(x, y);
                                            }
                                            ctx.lineTo(width, height);
                                            ctx.closePath();

                                            ctx.fillStyle = baseColor;
                                            ctx.globalAlpha = layerTrack.combinedVoice ? 0.55 : 0.45;
                                            ctx.fill();

                                            // Viền sáng mảnh chạy dọc đỉnh sóng để nổi bật từng nhịp cao/thấp.
                                            ctx.beginPath();
                                            for (let i = 0; i < count; ++i) {
                                                const x = count > 1 ? (i / (count - 1)) * width : 0;
                                                let amp = Number(peaks[i] || 0);
                                                const tMs = ((i + 0.5) / count) * durationMs;
                                                if (fadeInMs > 0 && tMs < fadeInMs)
                                                    amp *= Math.max(0.0, tMs / fadeInMs);
                                                if (fadeOutMs > 0 && tMs > durationMs - fadeOutMs)
                                                    amp *= Math.max(0.0, (durationMs - tMs) / fadeOutMs);
                                                const y = amp <= 0.002 ? height : Math.max(1, height - amp * maxH);
                                                if (i === 0)
                                                    ctx.moveTo(x, y);
                                                else
                                                    ctx.lineTo(x, y);
                                            }
                                            ctx.strokeStyle = baseColor;
                                            ctx.lineWidth = 1.1;
                                            ctx.globalAlpha = layerTrack.combinedVoice ? 0.92 : 0.85;
                                            ctx.stroke();

                                            // Vẽ đường dốc fade in / fade out trực quan ở hai đầu clip nếu có cài đặt.
                                            if (fadeInMs > 0) {
                                                const fadeInW = Math.min(width, (fadeInMs / durationMs) * width);
                                                ctx.beginPath();
                                                ctx.moveTo(0, height);
                                                ctx.lineTo(fadeInW, 1);
                                                ctx.strokeStyle = "#FFFFFF";
                                                ctx.lineWidth = 1.2;
                                                ctx.globalAlpha = 0.7;
                                                ctx.stroke();
                                            }
                                            if (fadeOutMs > 0) {
                                                const fadeOutW = Math.min(width, (fadeOutMs / durationMs) * width);
                                                ctx.beginPath();
                                                ctx.moveTo(width - fadeOutW, 1);
                                                ctx.lineTo(width, height);
                                                ctx.strokeStyle = "#FFFFFF";
                                                ctx.lineWidth = 1.2;
                                                ctx.globalAlpha = 0.7;
                                                ctx.stroke();
                                            }
                                        }
                                    }
                                }

                                MouseArea {
                                    id: editorMoveArea
                                    anchors.fill: parent
                                    anchors.leftMargin: editorClip.handleWidth
                                    anchors.rightMargin: editorClip.handleWidth
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    cursorShape: !editorClip.clipEditable
                                        ? Qt.ForbiddenCursor : editorClip.clipMovable ? Qt.SizeAllCursor : Qt.PointingHandCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        root.clipSelected(editorClip.clipId,
                                            (mouse.modifiers & Qt.ControlModifier) !== 0);
                                        if (mouse.button === Qt.RightButton) {
                                            if (layerTrack.trackId === "result"
                                                    || layerTrack.trackId === "source-audio"
                                                    || layerTrack.trackId === "music"
                                                    || layerTrack.trackId === "voice"
                                                    || editorClip.isImageOverlay) {
                                                if (resultClipMenuLoader.status === Loader.Ready)
                                                    resultClipMenuLoader.item.popup();
                                                return;
                                            }
                                            if (String(layerTrack.modelData.kind || "") === "ocr")
                                                if (ocrClipMenuLoader.status === Loader.Ready)
                                                    ocrClipMenuLoader.item.popup();
                                            return;
                                        }
                                        if (!editorClip.clipMovable)
                                            return;
                                        editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                        editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                        editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        editorClip.manipulating = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed || !editorClip.manipulating || !editorClip.clipMovable)
                                            return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                            / root.pixelsPerSecond * 1000);
                                        const rawStartSec = Math.max(0, Math.min(
                                            root.timelineDuration - editorClip.gestureDurationMs / 1000,
                                            (editorClip.gestureStartMs + deltaMs) / 1000));
                                        const snappedSec = root.snapClipRange(
                                            rawStartSec,
                                            editorClip.gestureDurationMs / 1000,
                                            editorClip.clipId);
                                        editorClip.previewStartMs = Math.max(0, Math.min(
                                            Math.round(root.timelineDuration * 1000) - editorClip.gestureDurationMs,
                                            Math.round(snappedSec * 1000)));
                                    }
                                    onReleased: {
                                        root.activeSnapGuideTime = -1;
                                        if (editorClip.clipMovable && editorClip.manipulating) {
                                            root.clipMoveCommitted(editorClip.clipId,
                                                editorClip.previewStartMs,
                                                layerTrack.trackId);
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                        }
                                    }
                                    onCanceled: {
                                        root.activeSnapGuideTime = -1;
                                        editorClip.previewStartMs = Number(editorClip.modelData.start_ms || 0);
                                        editorClip.previewDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                        editorClip.manipulating = false;
                                        root.editingClip = false;
                                    }
                                }

                                Loader {
                                    id: resultClipMenuLoader
                                    active: layerTrack.trackId === "result"
                                        || layerTrack.trackId === "source-audio"
                                        || layerTrack.trackId === "music"
                                        || layerTrack.trackId === "voice"
                                        || editorClip.isImageOverlay
                                    sourceComponent: TopBarPopupMenu {
                                        menuContentWidth: 188
                                        AppMenuItem {
                                            text: qsTr("Chia tại vị trí phát")
                                            iconGlyph: IconCatalog.glyph("split")
                                            enabled: root.position * 1000 >= editorClip.previewStartMs + 80
                                                && root.position * 1000 <= editorClip.previewStartMs + editorClip.previewDurationMs - 80
                                            onTriggered: root.resultSplitRequested(editorClip.clipId, Math.round(root.position * 1000))
                                        }
                                        AppMenuItem {
                                            text: qsTr("Xóa đoạn")
                                            iconGlyph: IconCatalog.glyph("delete")
                                            onTriggered: root.resultDeleteRequested(editorClip.clipId)
                                        }
                                    }
                                }

                                Loader {
                                    id: ocrClipMenuLoader
                                    active: String(layerTrack.modelData.kind || "") === "ocr"
                                        && layerTrack.trackId !== "ocr-source"
                                    sourceComponent: TopBarPopupMenu {
                                        menuContentWidth: 188
                                        AppMenuItem {
                                            text: qsTr("Xóa lớp")
                                            iconGlyph: IconCatalog.glyph("delete")
                                            onTriggered: root.layerDeleteRequested(layerTrack.trackId)
                                        }
                                    }
                                }

                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: editorClip.handleWidth
                                    height: parent.height
                                    color: editorClip.clipEditable
                                        && (editorClip.selected || leftClipHandle.containsMouse)
                                        ? Theme.interactive : "transparent"
                                    MouseArea {
                                        id: leftClipHandle
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: !editorClip.clipEditable
                                            ? Qt.ForbiddenCursor : Qt.SizeHorCursor
                                        preventStealing: true
                                        onPressed: function(mouse) {
                                            root.clipSelected(editorClip.clipId,
                                                (mouse.modifiers & Qt.ControlModifier) !== 0);
                                            if (!editorClip.clipEditable) return;
                                            editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                            editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                            editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                            editorClip.manipulating = true;
                                            root.editingClip = true;
                                        }
                                        onPositionChanged: function(mouse) {
                                            if (!pressed || !editorClip.clipEditable) return;
                                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                            const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                                / root.pixelsPerSecond * 1000);
                                            const snappedMs = Math.round(root.snapEdge(
                                                (editorClip.gestureStartMs + deltaMs) / 1000,
                                                editorClip.clipId) * 1000);
                                            const nextStart = Math.max(0, Math.min(
                                                editorClip.gestureStartMs + editorClip.gestureDurationMs - 80,
                                                snappedMs));
                                            editorClip.previewStartMs = nextStart;
                                            editorClip.previewDurationMs = editorClip.gestureDurationMs
                                                - (nextStart - editorClip.gestureStartMs);
                                        }
                                        onReleased: {
                                            root.activeSnapGuideTime = -1;
                                            if (editorClip.clipEditable)
                                                root.clipTrimCommitted(editorClip.clipId, "left", editorClip.previewStartMs);
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                        }
                                    }
                                }

                                Rectangle {
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: editorClip.handleWidth
                                    height: parent.height
                                    color: editorClip.clipEditable
                                        && (editorClip.selected || rightClipHandle.containsMouse)
                                        ? Theme.interactive : "transparent"
                                    MouseArea {
                                        id: rightClipHandle
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: !editorClip.clipEditable
                                            ? Qt.ForbiddenCursor : Qt.SizeHorCursor
                                        preventStealing: true
                                        onPressed: function(mouse) {
                                            root.clipSelected(editorClip.clipId,
                                                (mouse.modifiers & Qt.ControlModifier) !== 0);
                                            if (!editorClip.clipEditable) return;
                                            editorClip.gestureStartMs = Number(editorClip.modelData.start_ms || 0);
                                            editorClip.gestureDurationMs = Number(editorClip.modelData.duration_ms || 0);
                                            editorClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                            editorClip.manipulating = true;
                                            root.editingClip = true;
                                        }
                                        onPositionChanged: function(mouse) {
                                            if (!pressed || !editorClip.clipEditable) return;
                                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                            const deltaMs = Math.round((point.x - editorClip.gesturePointerX)
                                                / root.pixelsPerSecond * 1000);
                                            const proposedEndSec = (editorClip.gestureStartMs + editorClip.gestureDurationMs + deltaMs) / 1000;
                                            const snappedEndMs = Math.round(root.snapEdge(proposedEndSec, editorClip.clipId) * 1000);
                                            editorClip.previewDurationMs = Math.max(80,
                                                snappedEndMs - editorClip.gestureStartMs);
                                        }
                                        onReleased: {
                                            root.activeSnapGuideTime = -1;
                                            if (editorClip.clipEditable)
                                                root.clipTrimCommitted(editorClip.clipId, "right",
                                                    editorClip.previewStartMs + editorClip.previewDurationMs);
                                            editorClip.manipulating = false;
                                            root.editingClip = false;
                                        }
                                    }
                                }

                            }
                        }
                    }
                }

                Rectangle {
                    id: videoTrack
                    x: root.trackLeft
                    y: 30 + root.resultTrackOffset
                    width: root.trackWidth
                    height: 40
                    color: Theme.input
                    border.width: 1
                    border.color: Theme.divider
                    clip: true

                    Repeater {
                        model: visibleSourceClipModel
                        delegate: Rectangle {
                            id: sourceClip
                            required property int entryIndex
                            readonly property var modelData: root.editorClips[entryIndex] || ({})
                            readonly property string clipId: String(modelData.clip_id || "")
                            readonly property bool selected: root.selectedClipIds.indexOf(clipId) >= 0
                            readonly property int handleWidth: Math.min(8, Math.max(3, Math.floor(width / 4)))
                            property int previewStartMs: Number(modelData.start_ms || 0)
                            property int previewDurationMs: Number(modelData.duration_ms || 0)
                            property int gestureStartMs: previewStartMs
                            property int gestureDurationMs: previewDurationMs
                            property real gesturePointerX: 0
                            property real gestureScale: 1
                            property bool moving: false
                            property bool trimming: false
                            x: previewStartMs / 1000 * root.pixelsPerSecond
                            y: 1
                            width: Math.max(8, previewDurationMs / 1000 * root.pixelsPerSecond - 1)
                            height: videoTrack.height - 2
                            radius: Theme.radiusTiny
                            clip: true
                            color: Theme.video
                            border.width: selected ? 2 : 1
                            border.color: selected ? Theme.focus : Theme.outlineStrong

                            Row {
                                anchors.fill: parent
                                anchors.margins: 1

                                Repeater {
                                    model: Math.max(1, Math.min(40, Math.ceil(sourceClip.width / 120)))

                                    delegate: Image {
                                        required property int index
                                        readonly property int tileCount: Math.max(1, Math.min(40, Math.ceil(sourceClip.width / 120)))
                                        width: sourceClip.width / tileCount
                                        height: sourceClip.height - 2
                                        source: root.thumbnailSource
                                        sourceSize.width: 240
                                        sourceSize.height: 96
                                        fillMode: Image.PreserveAspectCrop
                                        asynchronous: true
                                        opacity: status === Image.Ready ? 0.72 : 0
                                    }
                                }
                            }

                            onModelDataChanged: {
                                if (!trimming && !moving) {
                                    previewStartMs = Number(modelData.start_ms || 0)
                                    previewDurationMs = Number(modelData.duration_ms || 0)
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                anchors.leftMargin: sourceClip.handleWidth
                                anchors.rightMargin: sourceClip.handleWidth
                                id: sourceMoveArea
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                cursorShape: pressed && root.sourceMoveEnabled ? Qt.ClosedHandCursor
                                    : root.sourceMoveEnabled ? Qt.OpenHandCursor : Qt.PointingHandCursor
                                preventStealing: true
                                onPressed: function(mouse) {
                                    root.clipSelected(sourceClip.clipId,
                                        (mouse.modifiers & Qt.ControlModifier) !== 0);
                                    if (mouse.button === Qt.RightButton) {
                                        if (sourceClipMenuLoader.status === Loader.Ready)
                                            sourceClipMenuLoader.item.popup();
                                        return;
                                    }
                                    if (!root.sourceMoveEnabled)
                                        return;
                                    sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                    sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                    sourceClip.gestureScale = root.pixelsPerSecond;
                                    sourceClip.moving = true;
                                    root.editingClip = true;
                                }
                                onPositionChanged: function(mouse) {
                                    if (!pressed || !root.sourceMoveEnabled || !sourceClip.moving) return;
                                    const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                    const delta = (point.x - sourceClip.gesturePointerX) / sourceClip.gestureScale;
                                    const rawStart = Math.max(0, sourceClip.gestureStartMs / 1000 + delta);
                                    const snappedStart = root.snapClipRange(
                                        rawStart,
                                        sourceClip.gestureDurationMs / 1000,
                                        sourceClip.clipId);
                                    sourceClip.previewStartMs = Math.max(0, Math.round(snappedStart * 1000));
                                }
                                onReleased: {
                                    root.activeSnapGuideTime = -1;
                                    if (!root.sourceMoveEnabled || !sourceClip.moving)
                                        return;
                                    if (sourceClip.previewStartMs !== sourceClip.gestureStartMs)
                                        root.clipMoveCommitted(sourceClip.clipId, sourceClip.previewStartMs, "source-video");
                                    sourceClip.moving = false;
                                    root.editingClip = false;
                                    sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                    sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                }
                                onCanceled: {
                                    root.activeSnapGuideTime = -1;
                                    sourceClip.moving = false;
                                    root.editingClip = false;
                                    sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                    sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                }
                            }

                            Loader {
                                id: sourceClipMenuLoader
                                active: true
                                sourceComponent: TopBarPopupMenu {
                                    menuContentWidth: 188
                                    AppMenuItem {
                                        text: qsTr("Chia tại vị trí phát")
                                        iconGlyph: IconCatalog.glyph("split")
                                        enabled: root.position * 1000 >= sourceClip.previewStartMs + 80
                                            && root.position * 1000 <= sourceClip.previewStartMs + sourceClip.previewDurationMs - 80
                                        onTriggered: root.resultSplitRequested(sourceClip.clipId, Math.round(root.position * 1000))
                                    }
                                    AppMenuItem {
                                        text: qsTr("Xóa đoạn")
                                        iconGlyph: IconCatalog.glyph("delete")
                                        enabled: root.editorClips.filter(function(clip) {
                                            return String(clip.track_id || "") === "source-video" && Boolean(clip.enabled);
                                        }).length > 1
                                        onTriggered: root.resultDeleteRequested(sourceClip.clipId)
                                    }
                                }
                            }

                            Rectangle {
                                anchors.left: parent.left
                                visible: root.sourceTrimEnabled
                                width: sourceClip.handleWidth
                                height: parent.height
                                color: sourceClip.selected
                                    || sourceLeftHandle.containsMouse ? Theme.interactive : "transparent"
                                MouseArea {
                                    id: sourceLeftHandle
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.SizeHorCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        root.clipSelected(sourceClip.clipId,
                                            (mouse.modifiers & Qt.ControlModifier) !== 0);
                                        sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                        sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        sourceClip.gestureScale = root.pixelsPerSecond;
                                        sourceClip.trimming = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - sourceClip.gesturePointerX)
                                            / sourceClip.gestureScale * 1000);
                                        const earliest = Math.max(0, sourceClip.gestureStartMs
                                            - Number(sourceClip.modelData.source_in_ms || 0));
                                        const snapped = Math.round(root.snapAnyTime(
                                            (sourceClip.gestureStartMs + deltaMs) / 1000) * 1000);
                                        const nextStart = Math.max(earliest,
                                            Math.min(sourceClip.gestureStartMs
                                                + sourceClip.gestureDurationMs - 80,
                                                snapped));
                                        sourceClip.previewStartMs = nextStart;
                                        sourceClip.previewDurationMs = sourceClip.gestureDurationMs
                                            - (nextStart - sourceClip.gestureStartMs);
                                    }
                                    onReleased: {
                                        root.clipTrimCommitted(sourceClip.clipId, "left", sourceClip.previewStartMs);
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                    onCanceled: {
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                }
                            }

                            Rectangle {
                                anchors.right: parent.right
                                visible: root.sourceTrimEnabled
                                width: sourceClip.handleWidth
                                height: parent.height
                                color: sourceClip.selected
                                    || sourceRightHandle.containsMouse ? Theme.interactive : "transparent"
                                MouseArea {
                                    id: sourceRightHandle
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.SizeHorCursor
                                    preventStealing: true
                                    onPressed: function(mouse) {
                                        root.clipSelected(sourceClip.clipId,
                                            (mouse.modifiers & Qt.ControlModifier) !== 0);
                                        sourceClip.gestureStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.gestureDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                        sourceClip.gesturePointerX = mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                                        sourceClip.gestureScale = root.pixelsPerSecond;
                                        sourceClip.trimming = true;
                                        root.editingClip = true;
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return;
                                        const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                                        const deltaMs = Math.round((point.x - sourceClip.gesturePointerX)
                                            / sourceClip.gestureScale * 1000);
                                        const assetDuration = Number(sourceClip.modelData.asset_duration_ms || 0);
                                        const maximum = assetDuration > 0 ? Math.max(80,
                                            assetDuration - Number(sourceClip.modelData.source_in_ms || 0)) : sourceClip.gestureDurationMs;
                                        const end = Math.round(root.snapAnyTime((sourceClip.gestureStartMs
                                            + sourceClip.gestureDurationMs + deltaMs) / 1000) * 1000);
                                        sourceClip.previewDurationMs = Math.min(maximum,
                                            Math.max(80, end - sourceClip.gestureStartMs));
                                    }
                                    onReleased: {
                                        root.clipTrimCommitted(sourceClip.clipId, "right",
                                            sourceClip.previewStartMs + sourceClip.previewDurationMs);
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                    onCanceled: {
                                        sourceClip.trimming = false;
                                        root.editingClip = false;
                                        sourceClip.previewStartMs = Number(sourceClip.modelData.start_ms || 0);
                                        sourceClip.previewDurationMs = Number(sourceClip.modelData.duration_ms || 0);
                                    }
                                }
                            }
                        }
                    }
                }

                TrackHeader {
                    id: subtitleTrackHeader
                    x: timelineFlick.contentX
                    y: 74 + root.resultTrackOffset
                    width: root.trackLeft - 4
                    height: 50
                    z: 8
                    readonly property var track: root.trackById("subtitles")
                    title: qsTr("Phụ đề · Giọng đọc")
                    kind: "subtitle"
                    secondaryAudioTrack: true
                    secondaryMuted: Boolean(root.trackById("voice").muted)
                    trackVisible: Boolean(track.visible)
                    selected: ["subtitles", "voice"].indexOf(
                        String(AppController.manualEditorDocumentModel.selectedTrackId || "")) >= 0
                    onSelectedRequested: root.trackSelected("subtitles")
                    onVisibilityToggled: root.trackStateRequested("subtitles", "visible", !trackVisible)
                    onSecondaryMuteToggled: root.trackStateRequested("voice", "muted", !secondaryMuted)
                }

                Rectangle {
                    x: root.trackLeft
                    y: 74 + root.resultTrackOffset
                    width: root.trackWidth
                    height: 50
                    color: Theme.surface
                    border.width: 1
                    border.color: Theme.divider
                }

                Repeater {
                    id: clipRepeater
                    model: visibleSegmentModel

                    delegate: Rectangle {
                        id: clip
                        objectName: "subtitleTimelineClip-" + sourceIndex
                        required property int entryIndex
                        readonly property var modelData: root.segments[entryIndex] || ({})
                        readonly property int sourceIndex: entryIndex

                        property real previewStart: Number(modelData.start || 0)
                        property real previewEnd: Number(modelData.end || 0)
                        property real gestureStart: previewStart
                        property real gestureEnd: previewEnd
                        property real pointerStartX: 0
                        property bool editingTiming: false

                        x: root.trackLeft + previewStart * root.pixelsPerSecond
                        y: 78 + root.resultTrackOffset
                        width: Math.max(8, (previewEnd - previewStart) * root.pixelsPerSecond)
                        height: 24
                        visible: previewEnd >= Math.max(
                            0,
                            (timelineFlick.contentX - root.trackLeft)
                                / Math.max(0.001, root.pixelsPerSecond) - 2
                        ) && previewStart <= Math.min(
                            root.timelineDuration,
                            (timelineFlick.contentX + timelineFlick.width - root.trackLeft)
                                / Math.max(0.001, root.pixelsPerSecond) + 2
                        )
                        radius: Theme.radiusTiny
                        color: Theme.interactiveMuted
                        border.width: sourceIndex === root.selectedIndex ? 2 : 1
                        border.color: sourceIndex === root.selectedIndex ? Theme.focus : Theme.interactiveOutline
                        z: editingTiming || sourceIndex === root.selectedIndex ? 3 : 2
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Đoạn phụ đề") + " " + String(sourceIndex + 1)

                        onModelDataChanged: {
                            if (!editingTiming) {
                                previewStart = Number(modelData.start || 0);
                                previewEnd = Number(modelData.end || 0);
                            }
                        }

                        Keys.onReturnPressed: root.segmentSelected(sourceIndex)

                        function pointerInCanvas(area, mouse) {
                            return area.mapToItem(timelineCanvas, mouse.x, mouse.y).x;
                        }

                        function beginTiming(area, mouse) {
                            // Press selects the clip. Editing timing and editing
                            // text are separate actions; neither opens a dialog.
                            root.segmentFocused(sourceIndex);
                            gestureStart = Number(modelData.start || 0);
                            gestureEnd = Number(modelData.end || 0);
                            previewStart = gestureStart;
                            previewEnd = gestureEnd;
                            pointerStartX = pointerInCanvas(area, mouse);
                            editingTiming = true;
                            root.editingClip = true;
                        }

                        function cancelTiming() {
                            root.activeSnapGuideTime = -1;
                            previewStart = Number(modelData.start || 0);
                            previewEnd = Number(modelData.end || 0);
                            editingTiming = false;
                            root.editingClip = false;
                        }

                        function resolveCommit(accepted) {
                            if (!accepted) {
                                previewStart = Number(modelData.start || 0);
                                previewEnd = Number(modelData.end || 0);
                            }
                            editingTiming = false;
                            root.editingClip = false;
                        }

                        function commitTiming() {
                            root.activeSnapGuideTime = -1;
                            editingTiming = false;
                            root.editingClip = false;
                            const oldStart = Number(modelData.start || 0);
                            const oldEnd = Number(modelData.end || 0);
                            const timingChanged = Math.abs(previewStart - oldStart) > 0.0005
                                || Math.abs(previewEnd - oldEnd) > 0.0005;
                            if (timingChanged)
                                root.timingCommitted(sourceIndex, previewStart, previewEnd);
                            else
                                root.segmentSelected(sourceIndex);
                        }

                        Connections {
                            target: root

                            function onTimingCommitResolution(resolvedIndex, accepted) {
                                if (resolvedIndex === clip.sourceIndex)
                                    clip.resolveCommit(accepted);
                            }
                        }

                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: 3
                            radius: Theme.radiusTiny
                            color: "transparent"

                            Text {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.topMargin: 3
                                anchors.bottomMargin: 3
                                text: String(clip.modelData.text || "")
                                color: Theme.text
                                font.pixelSize: Theme.caption
                                wrapMode: Text.NoWrap
                                elide: Text.ElideRight
                                maximumLineCount: 1
                                visible: clip.width >= 34
                            }
                        }

                        MouseArea {
                            id: moveArea
                            anchors.fill: parent
                            anchors.leftMargin: 9
                            anchors.rightMargin: 9
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            cursorShape: Qt.SizeAllCursor
                            preventStealing: true

                            onPressed: function (mouse) {
                                if (mouse.button === Qt.RightButton) {
                                    root.segmentFocused(clip.sourceIndex);
                                    if (subtitleClipMenuLoader.status === Loader.Ready)
                                        subtitleClipMenuLoader.item.popup();
                                    return;
                                }
                                clip.beginTiming(moveArea, mouse);
                            }
                            onPositionChanged: function (mouse) {
                                if (!pressed || !clip.editingTiming)
                                    return;
                                const delta = (clip.pointerInCanvas(moveArea, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                const duration = clip.gestureEnd - clip.gestureStart;
                                const lower = 0;
                                const upper = Math.max(0, root.timelineDuration - duration);
                                const rawStart = root.clamp(clip.gestureStart + delta, lower, upper);
                                const subClipId = "subtitle-" + String(clip.modelData.segment_id || "");
                                const snappedStart = root.snapClipRange(rawStart, duration, subClipId, clip.sourceIndex);
                                clip.previewStart = root.clamp(snappedStart, lower, upper);
                                clip.previewEnd = clip.previewStart + duration;
                            }
                            onReleased: function (mouse) {
                                if (mouse.button === Qt.RightButton || !clip.editingTiming)
                                    return;
                                clip.commitTiming();
                            }
                            onCanceled: clip.cancelTiming()
                            onDoubleClicked: root.seekRequested(clip.previewStart)
                        }

                        Loader {
                            id: subtitleClipMenuLoader
                            active: true
                            sourceComponent: TopBarPopupMenu {
                                menuContentWidth: 188
                                AppMenuItem {
                                    text: qsTr("Chia tại vị trí phát")
                                    iconGlyph: IconCatalog.glyph("split")
                                    enabled: root.position >= clip.previewStart + 0.08
                                        && root.position <= clip.previewEnd - 0.08
                                    onTriggered: root.resultSplitRequested(
                                        "subtitle-" + String(clip.modelData.segment_id || ""),
                                        Math.round(root.position * 1000))
                                }
                                AppMenuItem {
                                    text: qsTr("Xóa đoạn")
                                    iconGlyph: IconCatalog.glyph("delete")
                                    onTriggered: root.resultDeleteRequested(
                                        "subtitle-" + String(clip.modelData.segment_id || ""))
                                }
                            }
                        }

                        Rectangle {
                            id: leftHandle
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || leftResize.containsMouse ? Theme.interactive : Theme.interactiveOutline

                            MouseArea {
                                id: leftResize
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.SizeHorCursor
                                preventStealing: true
                                onPressed: function (mouse) {
                                    clip.beginTiming(leftResize, mouse);
                                }
                                onPositionChanged: function (mouse) {
                                    if (!pressed)
                                        return;
                                    const delta = (clip.pointerInCanvas(leftResize, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                    const lower = root.previousEnd(clip.sourceIndex);
                                    const upper = clip.gestureEnd - root.minimumSegmentDuration;
                                    const proposed = root.clamp(clip.gestureStart + delta, lower, upper);
                                    const subClipId = "subtitle-" + String(clip.modelData.segment_id || "");
                                    clip.previewStart = root.clamp(root.snapEdge(proposed, subClipId, clip.sourceIndex), lower, upper);
                                }
                                onReleased: clip.commitTiming()
                                onCanceled: clip.cancelTiming()
                            }
                        }

                        Rectangle {
                            id: rightHandle
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: 9
                            radius: Theme.radiusTiny
                            color: clip.sourceIndex === root.selectedIndex || rightResize.containsMouse ? Theme.interactive : Theme.interactiveOutline

                            MouseArea {
                                id: rightResize
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.SizeHorCursor
                                preventStealing: true
                                onPressed: function (mouse) {
                                    clip.beginTiming(rightResize, mouse);
                                }
                                onPositionChanged: function (mouse) {
                                    if (!pressed)
                                        return;
                                    const delta = (clip.pointerInCanvas(rightResize, mouse) - clip.pointerStartX) / root.pixelsPerSecond;
                                    const lower = clip.gestureStart + root.minimumSegmentDuration;
                                    const upper = root.nextStart(clip.sourceIndex);
                                    const proposed = root.clamp(clip.gestureEnd + delta, lower, upper);
                                    const subClipId = "subtitle-" + String(clip.modelData.segment_id || "");
                                    clip.previewEnd = root.clamp(root.snapEdge(proposed, subClipId, clip.sourceIndex), lower, upper);
                                }
                                onReleased: clip.commitTiming()
                                onCanceled: clip.cancelTiming()
                            }
                        }
                    }
                }

                // Đường gióng dọc hiển thị trực quan vị trí tự động gắn khi đang kéo/trim clip hoặc đầu phát.
                Rectangle {
                    id: snapGuideLine
                    visible: root.snappingEnabled && root.editingClip && root.activeSnapGuideTime >= 0
                    x: root.trackLeft + root.activeSnapGuideTime * root.pixelsPerSecond
                    y: 16
                    width: 2
                    height: root.trackCanvasHeight - 16
                    color: Theme.focus
                    z: 9

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: -3
                        width: 8
                        height: 8
                        radius: 4
                        color: Theme.focus
                    }
                }

                Rectangle {
                    id: playhead
                    x: root.trackLeft + root.position * root.pixelsPerSecond
                    y: 20
                    width: 2
                    height: root.trackCanvasHeight - 20
                    color: Theme.danger
                    z: 7

                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 0
                        width: 10
                        height: 10
                        radius: 5
                        color: Theme.danger
                    }

                    MouseArea {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: -4
                        width: 24
                        height: parent.height + 8
                        cursorShape: Qt.SizeHorCursor
                        preventStealing: true
                        property real lastTarget: 0
                        onPressed: function(mouse) {
                            root.editingClip = true;
                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                            const rawTarget = root.clamp((point.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration);
                            lastTarget = root.clamp(root.snapPlayhead(rawTarget), 0, root.duration);
                            root.scrubStarted(lastTarget);
                            if (!root.managedScrubbing) root.seekRequested(lastTarget);
                        }
                        onPositionChanged: function (mouse) {
                            if (!pressed)
                                return;
                            const point = mapToItem(timelineCanvas, mouse.x, mouse.y);
                            const rawTarget = root.clamp((point.x - root.trackLeft) / root.pixelsPerSecond, 0, root.duration);
                            lastTarget = root.clamp(root.snapPlayhead(rawTarget), 0, root.duration);
                            root.scrubMoved(lastTarget);
                            if (!root.managedScrubbing) root.seekRequested(lastTarget);
                        }
                        onReleased: { root.activeSnapGuideTime = -1; root.editingClip = false; root.scrubFinished(lastTarget); }
                        onCanceled: { root.activeSnapGuideTime = -1; root.editingClip = false; root.scrubFinished(lastTarget); }
                    }
                }
            }

            ScrollBar.horizontal: ScrollBar {
                policy: root.zoomFactor > 1.001 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
            }
            ScrollBar.vertical: ScrollBar {
                policy: timelineFlick.contentHeight > timelineFlick.height
                    ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
            }
        }
    }
}
