from types import SimpleNamespace
from unittest.mock import Mock

from icebearsub.desktop.qml_controller import IcebearSubController
from icebearsub.schemas.video import SubtitleStyle


def test_auto_appearance_is_atomic_and_preserves_cover_alignment_and_geometry():
    original = SubtitleStyle(position_x_percent=45, position_y_percent=80,
                             box_width_percent=64, box_height_percent=12)
    patch = dict(font_family="Arial", font_size=84, text_color="#EF5350",
                 karaoke_color="#FFEF00", outline_color="#FFFFFF", outline=8,
                 bold=True, italic=True, uppercase=True, shadow=4,
                 letter_spacing=1.5, alignment="left")
    for manual in (False, True):
        host = SimpleNamespace(_subtitle_style=original, _subtitle_layout_override=manual,
                               subtitleSettingsChanged=Mock())
        assert IcebearSubController.applySubtitleAppearance(host, patch)
        style = host._subtitle_style
        assert all(getattr(style, key) == ("Bangers" if key == "font_family" else value)
                   for key, value in patch.items())
        assert (style.position_x_percent, style.position_y_percent,
                style.box_width_percent, style.box_height_percent) == (45, 80, 64, 12)
        assert host._subtitle_layout_override is manual
        assert SubtitleStyle.model_validate(style.model_dump()) == style
        host.subtitleSettingsChanged.emit.assert_called_once()
        assert IcebearSubController.applySubtitleAppearance(host, patch)
        host.subtitleSettingsChanged.emit.assert_called_once()


def test_invalid_auto_appearance_never_partially_replaces_saved_style():
    original = SubtitleStyle()
    host = SimpleNamespace(_subtitle_style=original, subtitleSettingsChanged=Mock())
    for patch in ({"text_color": "not a color", "bold": True}, {"outline": -2},
                  {"font_size": 500}, {"position_x_percent": 5}, {"alignment": "invalid"}, {}):
        assert not IcebearSubController.applySubtitleAppearance(host, patch)
        assert host._subtitle_style == original
    host.subtitleSettingsChanged.emit.assert_not_called()


def test_auto_ocr_font_outgrows_thin_box_without_changing_cover_or_manual_style():
    from icebearsub.pipeline import render
    from icebearsub.schemas.video import CropSettings

    for width, height, expected_size in ((1920, 1080, 80), (1080, 1920, 92), (2160, 3840, 184)):
        region = dict(x_percent=20, y_percent=88, width_percent=60, height_percent=2, line_height_percent=1)
        original = dict(region)
        layout = render._output_subtitle_region_layout(region, width, height, "keep_ratio", CropSettings(), width, height)
        style = render._style_for_original_subtitle_region(SubtitleStyle(), layout, width, height)
        enlarged = render._readable_auto_subtitle_layout(layout, style, height)
        assert style.font_size == expected_size
        assert enlarged.height > layout.height
        assert enlarged.x == layout.x and enlarged.width == layout.width
        assert 0 <= enlarged.y <= height - enlarged.height
        cue = SimpleNamespace(content="Phụ đề đủ lớn để đọc rõ trên video", start=render.timedelta(),
                              end=render.timedelta(seconds=5))
        parts = render._subtitle_parts_for_region(cue, enlarged, style, fixed_font_size=True)
        assert all(part[3] == expected_size for part in parts)
        preview = render.resolve_subtitle_preview_layout(region, width, height, "keep_ratio", CropSettings(), SubtitleStyle(), False)
        assert preview["fontSize"] == expected_size and preview["layoutHeight"] == round(enlarged.height)
        manual = render.resolve_subtitle_preview_layout(region, width, height, "keep_ratio", CropSettings(), SubtitleStyle(font_size=40), True)
        assert manual["fontSize"] == 40
        assert region == original


# Kiểm tra bật/tắt hiệu ứng chạy màu karaoke được áp dụng qua applySubtitleAppearance, resolved_subtitle_style và sinh file ASS đúng màu.
def test_karaoke_enabled_toggle_controls_ass_sweep_and_colors(tmp_path):
    from icebearsub.pipeline import render
    from icebearsub.pipeline.sequence_compiler import resolved_subtitle_style
    from icebearsub.schemas.editor import EditorDocument, EditorTextStyle

    host = SimpleNamespace(_subtitle_style=SubtitleStyle(), _subtitle_layout_override=False,
                           subtitleSettingsChanged=Mock())
    assert host._subtitle_style.karaoke_enabled is True
    assert IcebearSubController.applySubtitleAppearance(host, {"karaoke_enabled": False})
    assert host._subtitle_style.karaoke_enabled is False

    document = EditorDocument(
        video_id="v1",
        styles=[EditorTextStyle(style_id="subtitle-default", karaoke_enabled=False, text_color="#FFFFFF", karaoke_color="#FFEF00")],
        default_subtitle_style_id="subtitle-default",
    )
    resolved = resolved_subtitle_style(document, SubtitleStyle())
    assert resolved.karaoke_enabled is False

    srt_path = tmp_path / "sub.srt"
    srt_path.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chào mọi người\n", encoding="utf-8")
    region = render.SubtitleRegionLayout(0, 0, 800, 120)

    ass_on = tmp_path / "on.ass"
    render._write_positioned_ass(
        str(srt_path), str(ass_on),
        SubtitleStyle(karaoke_enabled=True, text_color="#FFFFFF", karaoke_color="#FFEF00"),
        1080, 1920,
        region_layout=region,
    )
    on_text = ass_on.read_text(encoding="utf-8-sig")
    assert "{\\kf" in on_text
    assert "\\1c&H0000EFFF" in on_text

    ass_off = tmp_path / "off.ass"
    render._write_positioned_ass(
        str(srt_path), str(ass_off),
        SubtitleStyle(karaoke_enabled=False, text_color="#FFFFFF", karaoke_color="#FFEF00"),
        1080, 1920,
        region_layout=region,
    )
    off_text = ass_off.read_text(encoding="utf-8-sig")
    assert "{\\kf" not in off_text
    assert "\\1c&H00FFFFFF\\2c&H00FFFFFF" in off_text
    assert "&H0000EFFF" not in off_text

    ass_off_no_region = tmp_path / "off_no_region.ass"
    render._write_positioned_ass(
        str(srt_path), str(ass_off_no_region),
        SubtitleStyle(karaoke_enabled=False, text_color="#FFFFFF", karaoke_color="#FFEF00"),
        1080, 1920,
        region_layout=None,
    )
    off_no_region_text = ass_off_no_region.read_text(encoding="utf-8-sig")
    assert "{\\kf" not in off_no_region_text
    assert "\\1c&H00FFFFFF\\2c&H00FFFFFF" in off_no_region_text


# Kiểm tra CompactTextStyleBar hiển thị nút bật/tắt karaoke và ẩn dải màu karaoke khi tắt.
def test_compact_text_style_bar_karaoke_toggle_ui():
    from pathlib import Path
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    qml_dir = Path(__file__).parents[1] / "src/icebearsub/desktop/qml"
    engine.addImportPath(str(qml_dir))
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_dir / "CompactTextStyleBar.qml")))
    assert component.status() == QQmlComponent.Status.Ready, component.errorString()

    bar = component.createWithInitialProperties({
        "karaokeEnabled": True,
        "style": {"text_color": "#FFFFFF", "karaoke_color": "#FFEF00", "karaoke_enabled": True},
    })
    assert bar is not None
    try:
        patches = []
        bar.changeRequested.connect(lambda patch: patches.append(patch.toVariant() if hasattr(patch, "toVariant") else dict(patch)))
        toggle = bar.findChild(object, "subtitleKaraokeToggle")
        strip = bar.findChild(object, "subtitleKaraokeColorStrip")
        assert toggle is not None and strip is not None
        assert toggle.property("visible") is True
        assert toggle.property("checked") is True
        assert strip.property("visible") is True

        toggle.setProperty("checked", False)
        toggle.toggled.emit()
        assert patches == [{"karaoke_enabled": False}]

        bar.setProperty("style", {"text_color": "#FFFFFF", "karaoke_color": "#FFEF00", "karaoke_enabled": False})
        assert toggle.property("checked") is False
        assert strip.property("visible") is False
    finally:
        bar.deleteLater()
        engine.deleteLater()
        app.processEvents()


# Kiểm tra DubbingSetupPanel có Flickable cuộn được khi form cài đặt cao hơn vùng hiển thị.
def test_dubbing_setup_panel_scrolls_when_content_exceeds_viewport():
    from pathlib import Path
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlPropertyMap
    from PySide6.QtTest import QTest

    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    qml_dir = Path(__file__).parents[1] / "src/icebearsub/desktop/qml"
    engine.addImportPath(str(qml_dir))
    controller = QQmlPropertyMap()
    for key, value in {
        "processingDevice": "cpu", "canEditSelectedVideo": True, "cpuOnly": True,
        "hasSelectedVideo": False, "isSelectedVideoQueued": False, "videoPath": "",
        "subtitleExtractionMode": "audio", "subtitleExtractionModeOptions": [], "subtitleExtractionModeIndex": 0,
        "ocrBrightnessThreshold": 200, "ocrSsimThreshold": 85,
        "speechRecognitionModel": "small", "speechRecognitionModelOptions": [], "speechRecognitionModelIndex": 0,
        "translationModel": "auto", "translationReasoningEffort": "medium",
        "geminiTranslationInstructions": "", "geminiTranslationGlossary": "", "geminiTranslationStyle": "balanced",
        "targetLanguage": "vi", "targetLanguageOptions": [],
        "ttsProvider": "edge", "ttsProviderOptions": [], "ttsProviderIndex": 0,
        "ttsVoice": "", "ttsVoiceOptions": [], "audioPreviewSource": "", "audioPreviewState": "idle",
        "speakerMode": "single", "voiceSyncMode": "speed_up_voice", "voiceSyncModeOptions": [], "voiceSyncModeIndex": 0,
        "removeOriginalSubtitles": True, "subtitleKaraokeEnabled": True,
        "originalSubtitleRemovalMode": "blur", "originalSubtitleBlurStrength": 100, "originalSubtitleBlurRadius": 0,
        "enableAudioSeparation": True, "outputFormat": "keep_ratio", "outputSpeed": 1.0,
        "backgroundMusicPath": "D:/music.mp3", "backgroundMusicLoop": True,
        "audioDuckingEnabled": True, "audioDuckingReductionDb": -12,
        "watermarkText": "", "watermarkKind": "text", "watermarkImagePath": "", "watermarkVideoPath": "",
        "projectKey": "", "selectedVideoId": "", "originalSubtitleRegionOverride": {}, "ocrSubtitleRegionOverride": {},
        "subtitleFontSize": 60, "subtitlePositionXPercent": 50, "subtitlePositionYPercent": 90,
        "subtitleBoxWidthPercent": 72, "subtitleBoxHeightPercent": 10,
        "subtitleLayoutOverride": False, "reviewPreviewMedia": {},
    }.items():
        controller.insert(key, value)
    engine.rootContext().setContextProperty("AppController", controller)
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_dir / "DubbingSetupPanel.qml")))
    assert component.status() == QQmlComponent.Status.Ready, component.errorString()

    panel = component.createWithInitialProperties({"width": 900, "height": 360})
    assert panel is not None
    try:
        QTest.qWait(30)
        scroll = panel.findChild(object, "dubbingSetupScroll")
        form = panel.findChild(object, "autoProcessingSettingsForm")
        toggle = panel.findChild(object, "processingSubtitleKaraokeToggle")
        assert scroll is not None and form is not None and toggle is not None
        assert float(scroll.property("contentHeight")) > float(scroll.property("height"))
        assert toggle.property("checked") is True
    finally:
        panel.deleteLater()
        engine.deleteLater()
        app.processEvents()
