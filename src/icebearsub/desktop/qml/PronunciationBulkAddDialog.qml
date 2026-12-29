pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "."

AppDialog {
    id: root

    property string selectedLanguage: "all"
    property bool caseSensitive: false
    property string errorText: ""

    signal entriesAdded(int added, int skipped, var invalidLines)

    title: qsTr("Thêm hàng loạt từ điển phát âm")
    subtitle: qsTr("Mỗi dòng nhập 1 cặp theo dạng: Từ gốc = Đọc thành (hỗ trợ =, =>, -> hoặc Tab).")
    preferredWidth: 560
    maximumWidth: 640
    maximumHeight: 560

    // Mở hộp thoại thêm hàng loạt với ngôn ngữ và tùy chọn hoa/thường hiện tại.
    function openWithDefaults(languageCode, matchCase) {
        selectedLanguage = String(languageCode || "all");
        caseSensitive = Boolean(matchCase);
        errorText = "";
        bulkInput.text = "";
        open();
        bulkInput.forceActiveFocus();
    }

    // Tìm vị trí ngôn ngữ trong danh sách lựa chọn theo mã ngôn ngữ.
    function languageIndexForCode(code) {
        const list = AppController.pronunciationLanguageOptions || [];
        const target = String(code || "all");
        for (let i = 0; i < list.length; ++i) {
            if (String(list[i].code || "") === target)
                return i;
        }
        return 0;
    }

    // Thực hiện phân tích và thêm hàng loạt các dòng người dùng đã dán.
    function submitBulk() {
        const raw = bulkInput.text;
        if (raw.trim().length === 0) {
            errorText = qsTr("Hãy nhập ít nhất một dòng từ điển.");
            return;
        }
        const result = AppController.bulkAddPronunciationEntries(raw, selectedLanguage, caseSensitive);
        if (!result || !result.ok) {
            errorText = String((result && result.error) || qsTr("Không thể thêm từ điển hàng loạt."));
            return;
        }
        const added = Number(result.added || 0);
        const skipped = Number(result.skipped || 0);
        const invalidLines = result.invalidLines || [];
        if (added === 0 && skipped === 0 && invalidLines.length > 0) {
            errorText = qsTr("Không có dòng hợp lệ (dòng lỗi: %1). Hãy dùng dạng: AI = ây ai").arg(invalidLines.join(", "));
            return;
        }
        root.entriesAdded(added, skipped, invalidLines);
        root.close();
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: Theme.space12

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
                id: bulkLanguageCombo
                objectName: "pronunciationBulkLanguageCombo"
                Layout.preferredWidth: 210
                model: AppController.pronunciationLanguageOptions
                textRole: "label"
                valueRole: "code"
                currentIndex: root.languageIndexForCode(root.selectedLanguage)
                onActivated: root.selectedLanguage = String(currentValue || "all")
            }

            AppCheckBox {
                id: bulkCaseCheck
                objectName: "pronunciationBulkCaseCheck"
                text: qsTr("Phân biệt hoa thường")
                checked: root.caseSensitive
                onToggled: root.caseSensitive = checked
            }

            Item { Layout.fillWidth: true }
        }

        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 220
            clip: true

            AppTextArea {
                id: bulkInput
                objectName: "pronunciationBulkTextArea"
                width: parent.width
                placeholderText: qsTr("bus I2C = bớt i2 sê\ni2c = i2 sê\nkHz = ka hát rét\nSCL = ét sê lờ")
                accessibleName: qsTr("Danh sách từ điển thêm hàng loạt")
                onTextChanged: if (root.errorText.length > 0) root.errorText = ""
            }
        }

        Text {
            Layout.fillWidth: true
            visible: root.errorText.length > 0
            text: root.errorText
            color: Theme.danger
            font.family: Theme.fontFamily
            font.pixelSize: TypeScale.metadata
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
        }
    }

    footerActions: [
        StudioButton {
            text: qsTr("Hủy")
            variant: "secondary"
            onClicked: root.close()
        },
        StudioButton {
            objectName: "pronunciationBulkConfirmButton"
            text: qsTr("Thêm vào từ điển")
            iconName: "add"
            variant: "primary"
            enabled: bulkInput.text.trim().length > 0
            onClicked: root.submitBulk()
        }
    ]
}

