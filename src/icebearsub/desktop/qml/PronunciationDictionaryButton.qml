pragma ComponentBehavior: Bound

import QtQuick
import "."

StudioButton {
    id: root

    readonly property int enabledRuleCount: Number(AppController.pronunciationDictionaryEnabledCount || 0)

    text: enabledRuleCount > 0
        ? qsTr("Từ điển phát âm (%1)").arg(enabledRuleCount)
        : qsTr("Từ điển phát âm")
    iconName: "text"
    variant: "secondary"
    onClicked: dictionaryLoader.invoke("openDictionary", [])

    LazyDialogLoader {
        id: dictionaryLoader
        sourceComponent: Component {
            PronunciationDictionaryDialog {
                objectName: "pronunciationDictionaryDialog"
                onClosed: dictionaryLoader.release()
            }
        }
    }
}

