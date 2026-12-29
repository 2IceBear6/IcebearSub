pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

AppDialog {
    id: root

    property string editingEntryId: ""
    property string selectedLanguage: "all"
    property bool caseSensitive: false
    property string feedbackText: ""
    property bool feedbackIsError: false

    readonly property var entries: AppController.pronunciationDictionaryEntries || []
    readonly property bool isEditing: editingEntryId.length > 0

    title: qsTr("Từ điển phát âm của bạn")
    subtitle: qsTr("Định nghĩa cách đọc cho các từ viết tắt, tiếng Anh hoặc từ đọc sai (Ví dụ: AI = ây ai).")
    preferredWidth: 860
    maximumWidth: 940
    maximumHeight: 740

    // Mở hộp thoại từ điển phát âm và đưa form nhập về trạng thái mặc định.
    function openDictionary() {
        resetForm();
        feedbackText = "";
        feedbackIsError = false;
        open();
        sourceField.forceActiveFocus();
    }

    // Đặt lại các trường nhập liệu về chế độ thêm từ mới.
    function resetForm() {
        editingEntryId = "";
        sourceField.text = "";
        replacementField.text = "";
        selectedLanguage = "all";
        caseSensitive = false;
    }

    // Nạp dữ liệu một mục có sẵn lên form để người dùng chỉnh sửa.
    function startEditing(entry) {
        editingEntryId = String(entry.id || "");
        sourceField.text = String(entry.source || "");
        replacementField.text = String(entry.replacement || "");
        selectedLanguage = String(entry.language || "all");
        caseSensitive = Boolean(entry.caseSensitive);
        feedbackText = "";
        feedbackIsError = false;
        sourceField.forceActiveFocus();
    }

    // Tìm vị trí mục ngôn ngữ trong danh sách dựa theo mã ngôn ngữ.
    function languageIndexForCode(code) {
        const list = AppController.pronunciationLanguageOptions || [];
        const target = String(code || "all");
        for (let i = 0; i < list.length; ++i) {
            if (String(list[i].code || "") === target)
                return i;
        }
        return 0;
    }

    // Lưu mục mới hoặc cập nhật mục đang chỉnh sửa xuống controller.
    function submitForm() {
        const src = sourceField.text.trim();
        const rep = replacementField.text.trim();
        if (src.length === 0 || rep.length === 0) {
            feedbackText = qsTr("Hãy nhập cả Từ gốc (A) và Đọc thành (B).");
            feedbackIsError = true;
            return;
        }
        const result = isEditing
            ? AppController.updatePronunciationEntry(editingEntryId, src, rep, selectedLanguage, caseSensitive)
            : AppController.addPronunciationEntry(src, rep, selectedLanguage, caseSensitive);
        if (!result || !result.ok) {
            feedbackText = String((result && result.error) || qsTr("Không lưu được mục từ điển."));
            feedbackIsError = true;
            return;
        }
        const wasEditing = isEditing;
        resetForm();
        feedbackText = wasEditing ? qsTr("Đã cập nhật mục từ điển.") : qsTr("Đã thêm từ mới vào từ điển.");
        feedbackIsError = false;
        sourceField.forceActiveFocus();
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        spacing: Theme.space16

        // Khung thêm / chỉnh sửa mục từ điển
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: formColumn.implicitHeight + Theme.space16 * 2
            radius: Theme.radius
            color: Theme.surfaceElevated
            border.width: 1
            border.color: root.isEditing ? Theme.interactiveOutline : Theme.outline

            ColumnLayout {
                id: formColumn
                anchors.fill: parent
                anchors.margins: Theme.space16
                spacing: Theme.space12

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space12

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space4

                        Text {
                            text: qsTr("Từ gốc (A)")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.Medium
                            textFormat: Text.PlainText
                        }

                        AppTextField {
                            id: sourceField
                            objectName: "pronunciationSourceField"
                            Layout.fillWidth: true
                            placeholderText: qsTr("VD: AI")
                            accessibleName: qsTr("Từ gốc (A)")
                            Keys.onReturnPressed: root.submitForm()
                            Keys.onEnterPressed: root.submitForm()
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space4

                        Text {
                            text: qsTr("Đọc thành (B)")
                            color: Theme.textMuted
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.Medium
                            textFormat: Text.PlainText
                        }

                        AppTextField {
                            id: replacementField
                            objectName: "pronunciationReplacementField"
                            Layout.fillWidth: true
                            placeholderText: qsTr("VD: ây ai")
                            accessibleName: qsTr("Đọc thành (B)")
                            Keys.onReturnPressed: root.submitForm()
                            Keys.onEnterPressed: root.submitForm()
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space12

                    Text {
                        text: qsTr("Ngôn ngữ")
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: TypeScale.label
                        textFormat: Text.PlainText
                    }

                    AppComboBox {
                        id: languageCombo
                        objectName: "pronunciationLanguageCombo"
                        Layout.preferredWidth: 190
                        model: AppController.pronunciationLanguageOptions
                        textRole: "label"
                        valueRole: "code"
                        currentIndex: root.languageIndexForCode(root.selectedLanguage)
                        onActivated: root.selectedLanguage = String(currentValue || "all")
                    }

                    AppCheckBox {
                        id: caseCheck
                        objectName: "pronunciationCaseCheck"
                        text: qsTr("Phân biệt hoa thường")
                        checked: root.caseSensitive
                        onToggled: root.caseSensitive = checked
                    }

                    Item { Layout.fillWidth: true }

                    StudioButton {
                        objectName: "pronunciationBulkAddButton"
                        visible: !root.isEditing
                        text: qsTr("Thêm hàng loạt")
                        iconName: "batch"
                        variant: "secondary"
                        onClicked: bulkDialogLoader.invoke("openWithDefaults", [root.selectedLanguage, root.caseSensitive])
                    }

                    StudioButton {
                        objectName: "pronunciationCancelEditButton"
                        visible: root.isEditing
                        text: qsTr("Hủy sửa")
                        variant: "secondary"
                        onClicked: {
                            root.resetForm();
                            root.feedbackText = "";
                            root.feedbackIsError = false;
                        }
                    }

                    StudioButton {
                        objectName: "pronunciationSubmitButton"
                        text: root.isEditing ? qsTr("Lưu thay đổi") : qsTr("Thêm từ mới")
                        iconName: root.isEditing ? "edit" : "add"
                        variant: "primary"
                        enabled: sourceField.text.trim().length > 0 && replacementField.text.trim().length > 0
                        onClicked: root.submitForm()
                    }
                }

                Text {
                    objectName: "pronunciationFeedbackText"
                    Layout.fillWidth: true
                    visible: root.feedbackText.length > 0
                    text: root.feedbackText
                    color: root.feedbackIsError ? Theme.danger : Theme.success
                    font.family: Theme.fontFamily
                    font.pixelSize: TypeScale.metadata
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                }
            }
        }

        // Bảng danh sách các quy tắc từ điển phát âm
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 280
            Layout.preferredHeight: 340
            radius: Theme.radius
            color: Theme.surfaceElevated
            border.width: 1
            border.color: Theme.outline
            clip: true

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                // Tiêu đề các cột của bảng
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 40
                    color: Theme.surfaceMuted

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.space12
                        anchors.rightMargin: Theme.space12
                        spacing: Theme.space8

                        Item { Layout.preferredWidth: 32 }

                        Text {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 180
                            text: qsTr("Từ gốc (A)")
                            color: Theme.amber
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                        }

                        Text {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 180
                            text: qsTr("Đọc thành (B)")
                            color: Theme.amber
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                        }

                        Text {
                            Layout.preferredWidth: 130
                            text: qsTr("Ngôn ngữ")
                            color: Theme.amber
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                        }

                        Text {
                            Layout.preferredWidth: 74
                            horizontalAlignment: Text.AlignHCenter
                            text: qsTr("Match Case")
                            color: Theme.amber
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                        }

                        Text {
                            Layout.preferredWidth: 124
                            horizontalAlignment: Text.AlignRight
                            text: qsTr("Hành động")
                            color: Theme.amber
                            font.family: Theme.fontFamily
                            font.pixelSize: TypeScale.label
                            font.weight: Font.DemiBold
                            textFormat: Text.PlainText
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: Theme.divider
                }

                // Danh sách các mục từ điển
                ListView {
                    id: dictionaryList
                    objectName: "pronunciationDictionaryList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: root.entries
                    boundsBehavior: Flickable.StopAtBounds

                    ScrollBar.vertical: ScrollBar {
                        policy: dictionaryList.contentHeight > dictionaryList.height
                            ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
                    }

                    delegate: Rectangle {
                        id: rowItem
                        required property int index
                        required property var modelData
                        readonly property bool rowEnabled: Boolean(modelData.enabled)
                        readonly property bool isBeingEdited: root.editingEntryId === String(modelData.id || "")

                        width: dictionaryList.width
                        height: 48
                        color: isBeingEdited ? Theme.interactiveMuted
                            : rowHover.hovered ? Theme.surfaceMuted : "transparent"

                        HoverHandler { id: rowHover }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: Theme.space12
                            anchors.rightMargin: Theme.space12
                            spacing: Theme.space8

                            AppCheckBox {
                                objectName: "pronunciationRowEnabledCheck_" + rowItem.index
                                Layout.preferredWidth: 32
                                checked: rowItem.rowEnabled
                                Accessible.name: qsTr("Bật quy tắc %1").arg(String(rowItem.modelData.source || ""))
                                onToggled: AppController.setPronunciationEntryEnabled(String(rowItem.modelData.id || ""), checked)
                            }

                            Text {
                                Layout.fillWidth: true
                                Layout.preferredWidth: 180
                                text: String(rowItem.modelData.source || "")
                                color: rowItem.rowEnabled ? Theme.text : Theme.textDisabled
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.control
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                            }

                            Text {
                                Layout.fillWidth: true
                                Layout.preferredWidth: 180
                                text: String(rowItem.modelData.replacement || "")
                                color: rowItem.rowEnabled ? Theme.textMuted : Theme.textDisabled
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.control
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                            }

                            Item {
                                Layout.preferredWidth: 130
                                Layout.fillHeight: true

                                Rectangle {
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.left: parent.left
                                    width: Math.min(parent.width, languageBadgeText.implicitWidth + Theme.space12)
                                    height: 24
                                    radius: Theme.radiusSmall
                                    color: Theme.surfaceStrong
                                    border.width: 1
                                    border.color: Theme.outline

                                    Text {
                                        id: languageBadgeText
                                        anchors.centerIn: parent
                                        width: parent.width - Theme.space8
                                        horizontalAlignment: Text.AlignHCenter
                                        text: String(rowItem.modelData.languageLabel || "")
                                        color: rowItem.rowEnabled ? Theme.text : Theme.textDisabled
                                        font.family: Theme.fontFamily
                                        font.pixelSize: TypeScale.metadata
                                        elide: Text.ElideRight
                                        textFormat: Text.PlainText
                                    }
                                }
                            }

                            Text {
                                Layout.preferredWidth: 74
                                horizontalAlignment: Text.AlignHCenter
                                text: Boolean(rowItem.modelData.caseSensitive) ? "✓" : "✕"
                                color: Boolean(rowItem.modelData.caseSensitive) ? Theme.success : Theme.textSubtle
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.control
                                font.weight: Font.DemiBold
                                textFormat: Text.PlainText
                            }

                            RowLayout {
                                Layout.preferredWidth: 124
                                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                spacing: 2

                                IconButton {
                                    objectName: "pronunciationMoveUpButton_" + rowItem.index
                                    controlSize: 28
                                    iconSize: Theme.iconSmall
                                    glyph: IconCatalog.glyph("chevronUp")
                                    toolTipText: qsTr("Đẩy lên ưu tiên cao hơn")
                                    showToolTip: true
                                    enabled: rowItem.index > 0
                                    onClicked: AppController.movePronunciationEntry(String(rowItem.modelData.id || ""), -1)
                                }

                                IconButton {
                                    objectName: "pronunciationMoveDownButton_" + rowItem.index
                                    controlSize: 28
                                    iconSize: Theme.iconSmall
                                    glyph: IconCatalog.glyph("chevronDown")
                                    toolTipText: qsTr("Đẩy xuống ưu tiên thấp hơn")
                                    showToolTip: true
                                    enabled: rowItem.index < root.entries.length - 1
                                    onClicked: AppController.movePronunciationEntry(String(rowItem.modelData.id || ""), 1)
                                }

                                IconButton {
                                    objectName: "pronunciationEditButton_" + rowItem.index
                                    controlSize: 28
                                    iconSize: Theme.iconSmall
                                    glyph: IconCatalog.glyph("edit")
                                    toolTipText: qsTr("Chỉnh sửa")
                                    showToolTip: true
                                    onClicked: root.startEditing(rowItem.modelData)
                                }

                                IconButton {
                                    objectName: "pronunciationDeleteButton_" + rowItem.index
                                    controlSize: 28
                                    iconSize: Theme.iconSmall
                                    tone: "danger"
                                    glyph: IconCatalog.glyph("delete")
                                    toolTipText: qsTr("Xóa")
                                    showToolTip: true
                                    onClicked: {
                                        if (root.editingEntryId === String(rowItem.modelData.id || ""))
                                            root.resetForm();
                                        AppController.deletePronunciationEntry(String(rowItem.modelData.id || ""));
                                    }
                                }
                            }
                        }

                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            height: 1
                            color: Theme.divider
                        }
                    }

                    // Trạng thái trống khi chưa có quy tắc nào
                    Item {
                        anchors.fill: parent
                        visible: root.entries.length === 0

                        ColumnLayout {
                            anchors.centerIn: parent
                            spacing: Theme.space8

                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: qsTr("Chưa có từ nào trong từ điển phát âm")
                                color: Theme.textMuted
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.control
                                font.weight: Font.Medium
                                textFormat: Text.PlainText
                            }

                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: qsTr("Thêm từ viết tắt hoặc thuật ngữ ở trên để giọng đọc phát âm chuẩn hơn.")
                                color: Theme.textSubtle
                                font.family: Theme.fontFamily
                                font.pixelSize: TypeScale.metadata
                                textFormat: Text.PlainText
                            }
                        }
                    }
                }
            }
        }
    }

    footerActions: [
        Text {
            Layout.fillWidth: true
            text: qsTr("Đang bật %1 / %2 quy tắc · Áp dụng theo thứ tự từ trên xuống dưới.")
                .arg(AppController.pronunciationDictionaryEnabledCount)
                .arg(root.entries.length)
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            elide: Text.ElideRight
            textFormat: Text.PlainText
        },
        StudioButton {
            objectName: "pronunciationCloseButton"
            text: qsTr("Đóng")
            variant: "primary"
            onClicked: root.close()
        }
    ]

    LazyDialogLoader {
        id: bulkDialogLoader
        sourceComponent: Component {
            PronunciationBulkAddDialog {
                objectName: "pronunciationBulkAddDialog"
                onEntriesAdded: function(added, skipped, invalidLines) {
                    const parts = [qsTr("Đã thêm %1 mục").arg(added)];
                    if (skipped > 0)
                        parts.push(qsTr("bỏ qua %1 mục trùng").arg(skipped));
                    if (invalidLines && invalidLines.length > 0)
                        parts.push(qsTr("%1 dòng lỗi").arg(invalidLines.length));
                    root.feedbackText = parts.join(" · ");
                    root.feedbackIsError = false;
                }
                onClosed: bulkDialogLoader.release()
            }
        }
    }
}

