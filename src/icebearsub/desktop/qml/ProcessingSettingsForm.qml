import QtQuick
import QtQuick.Layouts
import "."

GridLayout {
    id: root

    property bool editable: true
    property string outputFormat: "keep_ratio"
    signal outputFormatEdited(string value)
    signal outputSpeedEdited(real value)
    property bool cpuOnly: false
    property bool hasSource: false
    property bool showCloneAction: false
    property bool showTranslationSettings: true
    property bool showVoiceSettings: true
    property bool showMusicPlaybackSettings: true
    property real availableHeight: 0
    readonly property real voiceSpacing: Math.max(Theme.space8, Math.min(Theme.space20,
        Theme.space8 + (availableHeight - 500) / 18))
    readonly property real mediaSpacing: Math.max(3, Math.min(Theme.space16,
        3 + (availableHeight - 500) / 24))
    property string subtitleExtractionMode: "asr"
    property var subtitleExtractionOptions: []
    property int subtitleExtractionIndex: 0
    property int ocrBrightnessThreshold: 0
    property int ocrSsimThreshold: 92
    property string speechRecognitionModel: "small"
    property string translationModel: "q4"
    property string translationReasoningEffort: ""
    signal translationReasoningEdited(string value)
    property string geminiInstructions: ""
    property string geminiGlossary: ""
    property string geminiStyle: "balanced"
    property var geminiGuidanceSaveHandler: null
    signal geminiGuidanceEdited(string instructions, string glossary, string style)
    property var speechRecognitionOptions: []
    property int speechRecognitionIndex: 0
    property string targetLanguage: "vi"
    property var targetLanguageOptions: []
    property string ttsProvider: "omnivoice"
    property real outputSpeed: 1.0
    property var ttsProviderOptions: []
    property int ttsProviderIndex: 0
    property string ttsVoice: ""
    property var ttsVoiceOptions: []
    property string voicePreviewSource: ""
    property string voicePreviewState: "idle"
    property string speakerMode: "single"
    property string voiceSyncMode: "speed_up_voice"
    property var voiceSyncOptions: []
    property int voiceSyncIndex: 0
    property bool removeOriginalSubtitles: true
    property bool subtitleKaraokeEnabled: true
    property string subtitleRemovalMode: "patch"
    property int subtitleBlurStrength: 100
    property int subtitleBlurRadius: 0
    property bool enableAudioSeparation: true
    property string backgroundMusicPath: ""
    property bool backgroundMusicLoop: true
    property bool audioDuckingEnabled: false
    property int audioDuckingReductionDb: -12
    property string watermarkText: ""
    property string watermarkKind: "text"
    property string watermarkImagePath: ""
    property string watermarkVideoPath: ""

    signal subtitleExtractionModeEdited(string value)
    signal ocrScanRegionRequested()
    signal ocrBrightnessThresholdEdited(int value)
    signal ocrSsimThresholdEdited(int value)
    signal speechRecognitionEdited(string value)
    signal translationModelEdited(string value)
    signal translationSetupRequested(string provider)
    signal targetLanguageEdited(string value)
    signal ttsProviderEdited(string value)
    signal ttsVoiceEdited(string value)
    signal ttsVoicePreviewRequested(string value)
    signal cloneVoiceRequested()
    signal speakerModeEdited(string value)
    signal voiceSyncModeEdited(string value)
    signal removeOriginalSubtitlesEdited(bool value)
    signal subtitleKaraokeEnabledEdited(bool value)
    signal subtitleRemovalModeEdited(string value)
    signal subtitleBlurStrengthEdited(int value)
    signal subtitleBlurRadiusEdited(int value)
    signal subtitleLayoutRequested()
    signal sourceCoverRequested()
    signal audioSeparationEdited(bool value)
    signal audioMixRequested()
    signal backgroundMusicFileRequested()
    signal backgroundMusicLinkRequested()
    signal backgroundMusicClearRequested()
    signal backgroundMusicLoopEdited(bool value)
    signal audioDuckingEdited(bool value)
    signal audioDuckingReductionEdited(int value)
    signal watermarkKindEdited(string value)
    signal watermarkRequested()

    columns: width >= 650 ? 2 : 1
    columnSpacing: Theme.space20
    rowSpacing: Theme.space16

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: root.columns === 2
        Layout.alignment: Qt.AlignTop
        implicitHeight: voiceColumn.implicitHeight

        ColumnLayout {
            id: voiceColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: Theme.space4
            anchors.rightMargin: Theme.space4
            spacing: root.voiceSpacing

            Text {
                text: qsTr("Ngôn ngữ và giọng")
                color: Theme.text
                font.pixelSize: Theme.body
                font.weight: Font.DemiBold
                textFormat: Text.PlainText
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

            Text {
                Layout.fillWidth: true
                text: AppController.processingDevice === "gpu"
                ? qsTr("Chế độ GPU: có thể chọn model GPU hoặc CPU.")
                    : qsTr("Chế độ CPU: model GPU chưa khả dụng. Đổi bộ xử lý trong Cài đặt → Chung để sử dụng GPU.")
                color: Theme.textMuted
                font.pixelSize: TypeScale.metadata
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
            }

            SettingLabel {
                Layout.fillWidth: true
                text: qsTr("Nguồn lấy phụ đề")
                helpText: qsTr("Âm thanh dùng Whisper; OCR quét chữ in trên video; Kết hợp ưu tiên chữ OCR và lấp đoạn thiếu bằng âm thanh.")
            }
            StudioComboBox {
                Layout.fillWidth: true
                enabled: root.editable
                textRole: "label"
                valueRole: "value"
                model: root.subtitleExtractionOptions
                currentIndex: root.subtitleExtractionIndex
                onActivated: root.subtitleExtractionModeEdited(currentValue)
            }
            StudioButton {
                Layout.fillWidth: true
                visible: root.subtitleExtractionMode !== "asr"
                text: qsTr("Chọn vùng quét OCR")
                enabled: root.editable && root.hasSource
                onClicked: root.ocrScanRegionRequested()
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: root.subtitleExtractionMode !== "asr"
                spacing: Theme.space4
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space8
                    SettingLabel {
                        Layout.preferredWidth: 118
                        text: qsTr("Lọc nền tối")
                        helpText: qsTr("Tô đen pixel tối hơn ngưỡng (0 = tắt, ~180–220 cho chữ trắng trên nền rối).")
                    }
                    ValueSlider {
                        objectName: "ocrBrightnessThresholdSlider"
                        Layout.fillWidth: true
                        enabled: root.editable
                        from: 0
                        to: 255
                        stepSize: 5
                        value: root.ocrBrightnessThreshold
                        onPreviewed: function(v) { root.ocrBrightnessThresholdEdited(Math.round(v)) }
                        onCommitted: function(_before, v) { root.ocrBrightnessThresholdEdited(Math.round(v)) }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space8
                    SettingLabel {
                        Layout.preferredWidth: 118
                        text: qsTr("Lọc trùng SSIM")
                        helpText: qsTr("Bỏ qua frame có độ giống nhau vượt ngưỡng để tăng tốc độ quét OCR (70% – 99%).")
                    }
                    ValueSlider {
                        objectName: "ocrSsimThresholdSlider"
                        Layout.fillWidth: true
                        enabled: root.editable
                        from: 70
                        to: 99
                        stepSize: 1
                        suffix: "%"
                        value: root.ocrSsimThreshold
                        onPreviewed: function(v) { root.ocrSsimThresholdEdited(Math.round(v)) }
                        onCommitted: function(_before, v) { root.ocrSsimThresholdEdited(Math.round(v)) }
                    }
                }
            }

            SettingLabel {
                Layout.fillWidth: true
                text: qsTr("Nhận dạng giọng nói")
                helpText: qsTr("Turbo cần GPU NVIDIA. Small dùng được trên CPU và GPU.")
            }
            StudioComboBox {
                Layout.fillWidth: true
                enabled: root.editable && root.subtitleExtractionMode !== "ocr"
                textRole: "label"
                valueRole: "value"
                model: root.speechRecognitionOptions
                currentIndex: root.speechRecognitionIndex
                onActivated: root.speechRecognitionEdited(currentValue)
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.showTranslationSettings
                spacing: root.voiceSpacing

                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Model dịch")
                    helpText: qsTr("HY-MT2 chạy cục bộ. Các model API cần Internet và key riêng; nhà cung cấp có thể tính phí.")
                }
                TranslationModelCombo {
                    Layout.fillWidth: true
                    enabled: root.editable && !AppController.isSwitchingProcessingDevice
                    selectedModel: root.translationModel
                    onEdited: function(value) { root.translationModelEdited(value) }
                    onSetupRequested: function(provider) { root.translationSetupRequested(provider); }
                }
                TranslationReasoningControl {
                    Layout.fillWidth: true
                    enabled: root.editable
                    selectedModel: root.translationModel
                    reasoningEffort: root.translationReasoningEffort
                    hasGuidance: Boolean(root.geminiInstructions || root.geminiGlossary || root.geminiStyle !== "balanced")
                    onEdited: function(value) { root.translationReasoningEdited(value); }
                }
                GeminiGuidanceButton {
                    Layout.fillWidth: true
                    visible: root.translationModel.indexOf("gemini-") === 0 || root.translationModel.indexOf("api:") === 0
                    enabled: root.editable
                    instructions: root.geminiInstructions
                    glossary: root.geminiGlossary
                    translationStyle: root.geminiStyle
                    saveHandler: root.geminiGuidanceSaveHandler
                    onGuidanceEdited: function(instructions, glossary, style) { root.geminiGuidanceEdited(instructions, glossary, style); }
                }

                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Dịch sang")
                }
                SearchableLanguageCombo {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    enabled: root.editable
                    options: root.targetLanguageOptions
                    selectedCode: root.targetLanguage
                    onSelected: function(code) { root.targetLanguageEdited(code) }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.showVoiceSettings
                spacing: root.voiceSpacing

                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Công cụ giọng đọc")
                }
                StudioComboBox {
                    Layout.fillWidth: true
                    enabled: root.editable
                    model: root.ttsProviderOptions
                    textRole: "label"
                    valueRole: "provider"
                    currentIndex: root.ttsProviderIndex
                    onActivated: {
                        root.ttsProviderEdited(currentValue);
                        currentIndex = Qt.binding(function() { return root.ttsProviderIndex; });
                    }
                }
                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Giọng đọc")
                    helpText: qsTr("Nhận diện nhiều người nói chọn giọng thư viện ổn định cho từng người; kết quả có thể cần chỉnh lại. Giọng nhân bản dùng mẫu do bạn cung cấp.")
                }
                Text {
                    Layout.fillWidth: true
                    visible: root.ttsProvider === "edge" || root.ttsProvider === "capcut"
                    text: root.ttsProvider === "capcut"
                        ? qsTr("Cần Internet. Nội dung phụ đề được gửi tới CapCut để tạo giọng.")
                        : qsTr("Cần Internet. Nội dung phụ đề được gửi tới Microsoft để tạo giọng.")
                    color: Theme.textMuted
                    font.pixelSize: TypeScale.metadata
                    wrapMode: Text.Wrap
                }
                VoicePicker {
                    Layout.fillWidth: true
                    enabled: root.editable
                    model: root.ttsVoiceOptions
                    currentValue: root.speakerMode === "multiple" ? "omnivoice:multiple" : root.ttsVoice
                    allowMultipleSpeakers: root.ttsProvider.indexOf("omnivoice") === 0 || root.ttsProvider.indexOf("vieneu") === 0
                    allowVoiceClone: root.showCloneAction && (root.ttsProvider.indexOf("omnivoice") === 0 || root.ttsProvider.indexOf("vieneu") === 0)
                    previewSource: root.voicePreviewSource
                    previewState: root.voicePreviewState
                    onSelected: function(voice) {
                        root.speakerModeEdited(voice === "omnivoice:multiple" ? "multiple" : "single");
                        root.ttsVoiceEdited(voice === "omnivoice:multiple" ? "omnivoice:female" : voice);
                    }
                    onPreviewRequested: function(voice) { root.ttsVoicePreviewRequested(voice) }
                    onCloneRequested: root.cloneVoiceRequested()
                }

                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Đồng bộ giọng & video")
                    helpText: qsTr("Tua nhanh giọng giữ nguyên tốc độ video. Kết hợp thông minh: mượn khoảng lặng → tua nhẹ ≤ 1.2x → làm chậm video phần còn dư để nghe rõ chữ.")
                }
                StudioComboBox {
                    objectName: "voiceSyncModeCombo"
                    Layout.fillWidth: true
                    enabled: root.editable
                    textRole: "label"
                    valueRole: "value"
                    model: root.voiceSyncOptions
                    currentIndex: root.voiceSyncIndex
                    onActivated: root.voiceSyncModeEdited(currentValue)
                }

                PronunciationDictionaryButton {
                    objectName: "processingVoicePronunciationButton"
                    Layout.fillWidth: true
                    enabled: root.editable
                }
            }

        }
    }

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: root.columns === 2
        Layout.alignment: Qt.AlignTop
        implicitHeight: mediaColumn.implicitHeight

        ColumnLayout {
            id: mediaColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: Theme.space4
            anchors.rightMargin: Theme.space4
            spacing: root.mediaSpacing

            Text {
                text: qsTr("Hình ảnh và âm thanh")
                color: Theme.text
                font.pixelSize: Theme.body
                font.weight: Font.DemiBold
                textFormat: Text.PlainText
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

            OutputFrameSettings {
                Layout.fillWidth: true
                compact: true
                editable: root.editable
                outputFormat: root.outputFormat
                showSpeed: true
                outputSpeed: root.outputSpeed
                onSpeedEdited: function(value) { root.outputSpeedEdited(value); }
                onEdited: function(value) { root.outputFormatEdited(value); }
            }

            RowLayout {
                Layout.fillWidth: true
                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Phụ đề gốc")
                }
                StudioButton {
                    objectName: "sourceCoverButton"
                    text: qsTr("Chỉnh vùng che")
                    enabled: root.editable && root.hasSource && root.removeOriginalSubtitles
                    onClicked: root.sourceCoverRequested()
                }
                StudioButton {
                    text: qsTr("Chỉnh phụ đề")
                    enabled: root.editable && root.hasSource
                    onClicked: root.subtitleLayoutRequested()
                }
            }
            AppCheckBox {
                objectName: "processingSubtitleKaraokeToggle"
                Layout.fillWidth: true
                enabled: root.editable
                text: qsTr("Chạy màu chữ theo giọng đọc (Karaoke)")
                checked: root.subtitleKaraokeEnabled
                onToggled: root.subtitleKaraokeEnabledEdited(checked)
            }
            SegmentedControl {
                Layout.fillWidth: true
                Layout.preferredHeight: 38
                enabled: root.editable
                currentValue: root.removeOriginalSubtitles ? "remove" : "keep"
                options: [
                    { "label": qsTr("Che phụ đề gốc"), "value": "remove" },
                    { "label": qsTr("Giữ nguyên video gốc"), "value": "keep" }
                ]
                onActivated: function(value) { root.removeOriginalSubtitlesEdited(value === "remove") }
            }

            RowLayout {
                Layout.fillWidth: true
                visible: root.removeOriginalSubtitles
                spacing: Theme.space8
                SettingLabel {
                    text: qsTr("Cách xóa")
                    helpText: qsTr("Làm mờ làm nhòe chữ được nhận diện. Vá nền dùng vùng ảnh sạch lân cận để lấp chữ.")
                }
                SegmentedControl {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 38
                    enabled: root.editable
                    currentValue: root.subtitleRemovalMode
                    options: [
                        { "label": qsTr("Làm mờ"), "value": "blur" },
                        { "label": qsTr("Vá nền lân cận"), "value": "patch" }
                    ]
                    onActivated: function(value) { root.subtitleRemovalModeEdited(value) }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.removeOriginalSubtitles && root.subtitleRemovalMode === "blur"
                spacing: Theme.space4
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space8
                    SettingLabel {
                        Layout.preferredWidth: 110
                        text: qsTr("Độ mờ")
                        helpText: qsTr("Tăng hoặc giảm cường độ làm mờ chữ phụ đề gốc (10% – 200%).")
                    }
                    ValueSlider {
                        objectName: "subtitleBlurStrengthSlider"
                        Layout.fillWidth: true
                        enabled: root.editable
                        from: 10
                        to: 200
                        stepSize: 5
                        suffix: "%"
                        value: root.subtitleBlurStrength
                        onPreviewed: function(v) { root.subtitleBlurStrengthEdited(Math.round(v)) }
                        onCommitted: function(_before, v) { root.subtitleBlurStrengthEdited(Math.round(v)) }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space8
                    SettingLabel {
                        Layout.preferredWidth: 110
                        text: qsTr("Bo góc làm mờ")
                        helpText: qsTr("Bo tròn 4 góc của vùng làm mờ (0% là góc vuông, 100% là bo tròn tối đa).")
                    }
                    ValueSlider {
                        objectName: "subtitleBlurRadiusSlider"
                        Layout.fillWidth: true
                        enabled: root.editable
                        from: 0
                        to: 100
                        stepSize: 5
                        suffix: "%"
                        value: root.subtitleBlurRadius
                        onPreviewed: function(v) { root.subtitleBlurRadiusEdited(Math.round(v)) }
                        onCommitted: function(_before, v) { root.subtitleBlurRadiusEdited(Math.round(v)) }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: Theme.divider }

            SettingLabel {
                Layout.fillWidth: true
                text: qsTr("Nguồn âm thanh")
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8
                SegmentedControl {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 38
                    enabled: root.editable
                    currentValue: root.enableAudioSeparation ? "separated" : "original"
                    options: [
                        { "label": qsTr("Giữ âm thanh gốc"), "value": "original" },
                        { "label": qsTr("Tách giọng"), "value": "separated" }
                    ]
                    onActivated: function(value) { root.audioSeparationEdited(value === "separated") }
                }
                StudioButton {
                    text: qsTr("Âm lượng")
                    variant: "secondary"
                    compact: true
                    enabled: root.editable
                    onClicked: root.audioMixRequested()
                }
            }
            Text {
                Layout.fillWidth: true
                visible: root.cpuOnly && root.enableAudioSeparation
                text: qsTr("Tách âm sẽ chậm hơn khi chạy bằng CPU")
                color: Theme.warning
                font.pixelSize: Theme.label
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8
                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Nhạc nền")
                }
                StudioButton { text: qsTr("Tệp"); enabled: root.editable; onClicked: root.backgroundMusicFileRequested() }
                StudioButton { text: qsTr("Liên kết"); enabled: root.editable; onClicked: root.backgroundMusicLinkRequested() }
                StudioIconButton {
                    visible: root.backgroundMusicPath.length > 0
                    iconName: "delete"
                    toolTipText: qsTr("Bỏ nhạc nền")
                    enabled: root.editable
                    onClicked: root.backgroundMusicClearRequested()
                }
            }

            Text {
                Layout.fillWidth: true
                text: root.backgroundMusicPath.length > 0 ? root.backgroundMusicPath : qsTr("Chưa có nhạc nền")
                color: root.backgroundMusicPath.length > 0 ? Theme.text : Theme.textMuted
                font.pixelSize: Theme.label
                elide: Text.ElideMiddle
            }

            MusicPlaybackSettings {
                Layout.fillWidth: true
                compact: root.availableHeight < 580
                visible: root.showMusicPlaybackSettings
                editable: root.editable
                hasMusic: root.backgroundMusicPath.length > 0
                loopMusic: root.backgroundMusicLoop
                ducking: root.audioDuckingEnabled
                reductionDb: root.audioDuckingReductionDb
                onLoopEdited: function(value) { root.backgroundMusicLoopEdited(value) }
                onDuckingEdited: function(value) { root.audioDuckingEdited(value) }
                onReductionEdited: function(value) { root.audioDuckingReductionEdited(value) }
                onMusicRequired: AppController.appAlertRequested(qsTr("Nhạc nền"), qsTr("Hãy nhập nhạc nền trước."), "info")
            }

            RowLayout {
                Layout.fillWidth: true
                SettingLabel {
                    Layout.fillWidth: true
                    text: qsTr("Watermark")
                }
                StudioButton {
                    objectName: "autoWatermarkEditButton"
                    text: qsTr("Chỉnh sửa")
                    enabled: root.editable
                    onClicked: root.watermarkRequested()
                }
            }
            SegmentedControl {
                Layout.fillWidth: true
                enabled: root.editable
                currentValue: root.watermarkKind
                options: [
                    { "label": qsTr("Chữ"), "value": "text" },
                    { "label": qsTr("Ảnh"), "value": "image" },
                    { "label": qsTr("Video"), "value": "video" }
                ]
                onActivated: function(value) { root.watermarkKindEdited(value) }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.space8
                Text {
                    Layout.fillWidth: true
                    text: root.watermarkKind === "image"
                        ? (root.watermarkImagePath.length > 0 ? qsTr("Ảnh watermark") : qsTr("Chưa chọn ảnh"))
                        : root.watermarkKind === "video"
                            ? (root.watermarkVideoPath.length > 0 ? qsTr("Video watermark") : qsTr("Chưa chọn video"))
                            : (root.watermarkText.length > 0 ? root.watermarkText : qsTr("Không có watermark"))
                    color: (root.watermarkKind === "image" && root.watermarkImagePath.length > 0)
                        || (root.watermarkKind === "video" && root.watermarkVideoPath.length > 0)
                        || (root.watermarkKind === "text" && root.watermarkText.length > 0)
                        ? Theme.text : Theme.textMuted
                    font.pixelSize: Theme.label
                    elide: Text.ElideRight
                }
            }
        }
    }
}
