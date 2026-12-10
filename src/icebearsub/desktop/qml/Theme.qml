pragma Singleton
import QtQuick

QtObject {
    property bool motionEnabled: true

    readonly property string fontFamily: "Segoe UI Variable"

    // Arctic Slate Studio. Cool slate surfaces carry hierarchy; ice cyan is
    // reserved for direct interaction, focus and progress.
    readonly property color window: "#0B1117"
    readonly property color surface: "#131C24"
    readonly property color surfaceElevated: "#1A2632"
    readonly property color surfaceMuted: "#212E3B"
    readonly property color surfaceStrong: "#283746"
    readonly property color input: "#0F171E"
    readonly property color sidebar: "#0E151D"
    readonly property color sidebarHover: "#1A2632"
    readonly property color sidebarSelected: "#1D2F3F"
    readonly property color topBar: "#0E151D"
    readonly property color windowCaptionHover: "#212E3B"
    readonly property color windowCaptionPressed: "#283746"
    readonly property color windowCloseHover: "#c42b1c"
    readonly property color windowClosePressed: "#a4262c"
    readonly property color outline: "#354556"
    readonly property color outlineStrong: "#4E6275"
    readonly property color divider: "#253240"

    readonly property color text: "#F2F6FA"
    readonly property color textMuted: "#A3B6C8"
    readonly property color textSubtle: "#7E93A8"
    readonly property color textDisabled: "#5F7387"
    readonly property color textOnAccent: "#07131C"
    readonly property color textOnDark: "#F2F6FA"
    readonly property color textOnDarkMuted: "#A3B6C8"

    readonly property color interactive: "#7CCCE4"
    readonly property color interactiveHover: "#9ADAF0"
    readonly property color interactivePressed: "#58AFCB"
    readonly property color interactiveMuted: "#172E3D"
    readonly property color interactiveOutline: "#3E7891"
    readonly property color focus: "#A8E1F7"
    // Neutral keyboard focus for controls; ice cyan still marks selected content.
    readonly property color controlFocus: "#A3B6C8"

    readonly property color amber: "#C29A57"
    readonly property color amberMuted: "#3B3020"
    readonly property color warmSurface: "#1A2632"
    readonly property color danger: "#C96F68"
    readonly property color dangerMuted: "#3D2421"
    readonly property color success: "#76A58A"
    readonly property color successMuted: "#22352A"
    readonly property color warning: "#C29A57"
    readonly property color warningMuted: "#3B3020"
    readonly property color scrim: "#b8000000"
    readonly property color video: "#060A0E"
    readonly property color codeSurface: "#080D12"
    readonly property color codeText: "#C6D4E1"
    readonly property color captionOverlay: "#DC0B1117"
    readonly property color captionText: "#FFFFFF"

    readonly property int radius: 6
    readonly property int radiusSmall: 4
    readonly property int radiusTiny: 4

    readonly property int space4: 4
    readonly property int space8: 8
    readonly property int space12: 12
    readonly property int space16: 16
    readonly property int space20: 20
    readonly property int space24: 24
    readonly property int space32: 32
    readonly property int gap: space16

    readonly property int label: TypeScale.metadata
    readonly property int caption: TypeScale.label
    readonly property int body: TypeScale.control
    readonly property int bodyLarge: TypeScale.body
    readonly property int h3: TypeScale.section
    readonly property int h2: TypeScale.title
    readonly property int h1: TypeScale.pageTitle
    readonly property int display: TypeScale.display

    readonly property int iconSmall: 14
    readonly property int icon: 16
    readonly property int iconLarge: 20
    readonly property string iconFont: "Segoe Fluent Icons"

    readonly property int motionFast: motionEnabled ? Motion.fast : 0
    readonly property int motionStandard: motionEnabled ? Motion.standard : 0
    readonly property int motionSlow: motionEnabled ? Motion.slow : 0
    readonly property int navigationExpanded: UiMetrics.navigationExpanded
    readonly property int navigationCompact: UiMetrics.navigationCompact
    readonly property int commandBarHeight: 48
}
