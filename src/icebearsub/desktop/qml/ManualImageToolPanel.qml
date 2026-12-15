pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    property var inspector
    property var controller: AppController
    id: imagePane
    spacing: Theme.space8
    readonly property var selectedLayer: inspector.selectedOcrLayer || ({})
    readonly property string clipId: String(selectedLayer.clip_id || "ocr-source-region")
    readonly property bool primary: Boolean(selectedLayer.primary) || clipId === "ocr-source-region"
    readonly property string appliedTreatment: primary
        ? (!controller.removeOriginalSubtitles ? "keep" : controller.originalSubtitleRemovalMode)
        : String(selectedLayer.mode || "blur")
    readonly property string draftTreatment: String(inspector.ocrModeDrafts[clipId] || appliedTreatment)

    function applyTreatment() {
        // Committing a region emits model notifications synchronously. Capture
        // the complete draft before those bindings can refresh.
        const region = inspector.ocrRegionDraft || selectedLayer.region;
        const treatment = draftTreatment;
        return primary ? imagePane.controller.setManualSubtitleTreatment(treatment, region || ({}))
            : imagePane.controller.updateOcrLayer(clipId, region || ({}), treatment);
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.space8
        OcrLayerList {
            Layout.fillWidth: true
            layers: imagePane.inspector.ocrLayers
            selectedId: imagePane.clipId
            editable: imagePane.inspector.editable && !imagePane.inspector.taskQueued
            onLayerSelected: function(id) { imagePane.inspector.ocrLayerSelected(id); }
        }
        StudioButton {
            objectName: "addOcrLayerButton"
            text: qsTr("Thêm lớp")
            iconName: "add"
            variant: "secondary"
            enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
            onClicked: {
                const id = imagePane.controller.addOcrLayer();
                if (id.length > 0)
                    imagePane.inspector.ocrLayerSelected(id);
            }
        }
    }
    AppComboBox {
        objectName: "ocrTreatmentSelector"
        Layout.fillWidth: true
        enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
        textRole: "label"
        valueRole: "value"
        model: imagePane.primary ? [
            { "label": qsTr("Giữ nguyên"), "value": "keep" },
            { "label": qsTr("Che · Làm mờ"), "value": "blur" },
            { "label": qsTr("Che · Vá nền"), "value": "patch" }
        ] : [
            { "label": qsTr("Làm mờ"), "value": "blur" },
            { "label": qsTr("Vá nền"), "value": "patch" }
        ]
        currentIndex: imagePane.primary ? (imagePane.draftTreatment === "keep" ? 0
            : imagePane.draftTreatment === "blur" ? 1 : 2)
            : imagePane.draftTreatment === "blur" ? 0 : 1
        onActivated: function(index) {
            const selected = model[index]
            if (selected)
                imagePane.inspector.ocrModeDraftRequested(imagePane.clipId, String(selected.value || "blur"));
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: imagePane.draftTreatment === "blur"
        spacing: Theme.space4
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            SettingLabel {
                Layout.preferredWidth: 96
                text: qsTr("Độ mờ")
                helpText: qsTr("Tăng hoặc giảm cường độ làm mờ chữ phụ đề gốc (10% – 200%).")
            }
            ValueSlider {
                objectName: "manualSubtitleBlurStrengthSlider"
                Layout.fillWidth: true
                enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
                from: 10
                to: 200
                stepSize: 5
                suffix: "%"
                value: imagePane.controller.originalSubtitleBlurStrength
                onPreviewed: function(v) {
                    imagePane.controller.originalSubtitleBlurStrength = Math.round(v);
                }
                onCommitted: function(_before, v) {
                    imagePane.controller.originalSubtitleBlurStrength = Math.round(v);
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.space8
            SettingLabel {
                Layout.preferredWidth: 96
                text: qsTr("Bo góc làm mờ")
                helpText: qsTr("Bo tròn 4 góc của vùng làm mờ (0% là góc vuông, 100% là bo tròn tối đa).")
            }
            ValueSlider {
                objectName: "manualSubtitleBlurRadiusSlider"
                Layout.fillWidth: true
                enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
                from: 0
                to: 100
                stepSize: 5
                suffix: "%"
                value: imagePane.controller.originalSubtitleBlurRadius
                onPreviewed: function(v) {
                    imagePane.controller.originalSubtitleBlurRadius = Math.round(v);
                }
                onCommitted: function(_before, v) {
                    imagePane.controller.originalSubtitleBlurRadius = Math.round(v);
                }
            }
        }
    }
    Flow {
        Layout.fillWidth: true
        spacing: Theme.space8
        StudioButton {
            objectName: "manualSourceCoverButton"
            visible: imagePane.draftTreatment !== "keep"
            text: qsTr("Chỉnh vùng che")
            variant: "secondary"
            enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
            onClicked: {
                const currentRegion = imagePane.primary
                    ? (imagePane.inspector.ocrRegionDraft || imagePane.controller.originalSubtitleRegionOverride || ({}))
                    : (imagePane.inspector.ocrRegionDraft || imagePane.selectedLayer.region || ({}));
                manualSourceCoverDialogLoader.invoke("openForSource", [
                    imagePane.controller.sourceCoverPreviewMedia(imagePane.controller.selectedVideoId),
                    currentRegion]);
            }
        }
        StudioButton {
            visible: imagePane.primary && Number((imagePane.controller.reviewPreviewMedia.detectedOcrRegion || {}).width_percent || 0) > 0
            text: qsTr("Khôi phục vùng nhận diện")
            variant: "secondary"
            enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
            onClicked: imagePane.inspector.restoreDetectedOcrRegion()
        }
        StudioButton {
            visible: imagePane.inspector.ocrRegionDraft !== null || imagePane.draftTreatment !== imagePane.appliedTreatment
            text: qsTr("Bỏ thay đổi")
            variant: "secondary"
            enabled: imagePane.inspector.editable && !imagePane.inspector.taskQueued
            onClicked: imagePane.inspector.ocrRegionDiscardRequested()
        }
    }
    LazyDialogLoader {
        id: manualSourceCoverDialogLoader
        sourceComponent: Component {
            SourceCoverDialog {
                toolTitle: qsTr("Chỉnh vùng che")
                saveHandler: function(region) {
                    if (imagePane.primary) {
                        if (imagePane.draftTreatment && imagePane.draftTreatment !== "keep") {
                            imagePane.controller.removeOriginalSubtitles = true;
                            imagePane.controller.originalSubtitleRemovalMode = imagePane.draftTreatment;
                        }
                        const saved = imagePane.controller.saveSourceCoverRegion(
                            media.videoId, media.projectKey, media.sourceKey, region);
                        if (saved)
                            imagePane.inspector.ocrRegionApplied(imagePane.clipId);
                        return saved;
                    }
                    if (!region || !region.width_percent)
                        return false;
                    const updated = imagePane.controller.updateOcrLayer(
                        imagePane.clipId, region, imagePane.draftTreatment);
                    if (updated)
                        imagePane.inspector.ocrRegionApplied(imagePane.clipId);
                    return updated;
                }
                onClosed: manualSourceCoverDialogLoader.release()
            }
        }
    }
}
