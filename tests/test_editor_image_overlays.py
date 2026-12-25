from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

from icebearsub.desktop.manual_edit_history import AppEditHistory
from icebearsub.desktop.manual_editor_document_model import ManualEditorDocumentModel
from icebearsub.desktop.manual_preview_composition_controller import ManualPreviewCompositionController
from icebearsub.desktop.qml_controller import IcebearSubController
from icebearsub.pipeline.manual_tools import audio_signature, export_signature
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorSequence,
    EditorTrack,
)
from icebearsub.schemas.video import CropSettings, SubtitleStyle
from icebearsub.services import editor_documents, video_store


# Tạo tệp ảnh PNG thật trong thư mục tạm để kiểm thử nhập tài nguyên ảnh.
def _create_png(path: Path, size: tuple[int, int] = (240, 120), color=(255, 80, 40, 255)) -> Path:
    Image.new("RGBA", size, color).save(path, format="PNG")
    return path


# Tạo đối tượng host giả lập đủ thuộc tính để kiểm thử trực tiếp các slot của IcebearSubController.
def _make_controller_host(video, document_model: ManualEditorDocumentModel):
    history = AppEditHistory()
    history.select_context(f"video:{video.video_id}")

    def set_payload(video_id: str, payload: dict) -> bool:
        restored = editor_documents.restore(video, payload)
        document_model.set_document(restored)
        return True

    host = SimpleNamespace(
        _manual_editor_document=document_model,
        _manual_edit_history=history,
        _selected_video_snapshot=video,
        _processing_queue=SimpleNamespace(contains=lambda _vid: False),
        _editor_video=lambda: video,
        _sync_subtitle_model_from_editor_document=lambda _doc: None,
        _set_editor_document_payload=set_payload,
        _show_app_alert=lambda *_args: None,
        _normalize_local_media_path=IcebearSubController._normalize_local_media_path,
        _ensure_overlays_track=IcebearSubController._ensure_overlays_track,
        _editor_track_locked=IcebearSubController._editor_track_locked,
        _split_media_clip=IcebearSubController._split_media_clip,
    )
    host._apply_editor_mutation = lambda label, cb, merge_key="": IcebearSubController._apply_editor_mutation(
        host, label, cb, merge_key=merge_key
    )
    return host


# Kiểm tra toàn bộ vòng đời CRUD, biến đổi, cắt, đổi lớp, undo/redo ảnh ghép và bảo vệ watermark-1.
def test_image_overlay_controller_workflow_and_watermark_protection(tmp_path, monkeypatch):
    video_dir = tmp_path / "video-1"
    (video_dir / "input").mkdir(parents=True)
    source_video = video_dir / "input" / "source.mp4"
    source_video.write_bytes(b"fake-mp4")

    video = SimpleNamespace(
        video_id="manual-img-1",
        original_filename="source.mp4",
        project_type="manual",
        subtitle_style=SubtitleStyle(),
        files={"video_input": str(source_video)},
        video_width=1080,
        video_height=1920,
        original_video_volume=60,
        background_music_volume=30,
        tts_volume=100,
        watermark_text="Brand",
        watermark_scale_percent=100,
        watermark_kind="text",
        watermark_opacity_percent=46,
        watermark_outline_percent=100,
        watermark_font_family="Arial",
        watermark_text_color="#FFFFFF",
        watermark_bold=True,
        watermark_italic=True,
        watermark_moving=True,
        watermark_position=None,
        output_format="keep_ratio",
        output_speed=1.0,
        export_preset="source",
        crop=CropSettings(),
        enable_audio_separation=False,
        source_language="auto",
        target_language="vi",
        translator_provider="hymt2",
        speech_recognition_model="small",
        translation_model="q4",
        remove_original_subtitles=False,
        original_subtitle_removal_mode="patch",
        original_subtitle_blur_strength=100,
        original_subtitle_blur_radius=0,
        original_subtitle_region_override={},
        subtitle_layout_override=False,
        voice_sync_mode="speed_up_voice",
        active_artifacts={},
        manual_tool_generations={},
        editor_document_schema_version=0,
        editor_document_revision=0,
        editor_document_path="",
    )
    monkeypatch.setattr(video_store, "get_video_dir", lambda _vid: str(video_dir))
    monkeypatch.setattr(video_store, "get_video", lambda _vid: video)
    monkeypatch.setattr(video_store, "update_video", lambda _vid, **_kw: video)
    monkeypatch.setattr(editor_documents, "get_video_duration", lambda _path: 10.0)

    initial_doc = EditorDocument(
        video_id=video.video_id,
        sequence=EditorSequence(duration_ms=10000, source_asset_id="source"),
        tracks=[
            EditorTrack(track_id="source-video", kind="source_video", name="Video nguồn", order=0),
            EditorTrack(track_id="overlays", kind="overlay", name="Lớp phủ", order=20),
        ],
        assets=[
            EditorAsset(
                asset_id="source", kind="source", path=str(source_video),
                width=1080, height=1920, duration_ms=10000,
            )
        ],
        clips=[
            EditorClip(
                clip_id="source-1", track_id="source-video", kind="source_video",
                asset_id="source", duration_ms=10000, source_out_ms=10000,
            ),
            EditorClip(clip_id="watermark-1", track_id="overlays", kind="text", name="Brand", duration_ms=10000),
        ],
    )
    editor_documents.save(video, initial_doc, bump_revision=False)

    model = ManualEditorDocumentModel()
    model.load(video)
    host = _make_controller_host(video, model)

    audio_sig_before = audio_signature(video, validate=False)
    export_sig_before = export_signature(video, validate=False)

    # 1. Thêm ảnh mới vào video.
    img_a = _create_png(tmp_path / "sticker_a.png", size=(300, 150))
    clip_id = IcebearSubController.addOverlay(host, "image", str(img_a), 1000)
    assert clip_id.startswith("overlay-image-")
    assert len(model.imageOverlayClips) == 1
    assert model.imageOverlayClips[0]["asset_width"] == 300
    assert model.imageOverlayClips[0]["asset_height"] == 150

    # Cache âm thanh không đổi, nhưng cache xuất video phải thay đổi!
    assert audio_signature(video, validate=False) == audio_sig_before
    assert export_signature(video, validate=False) != export_sig_before

    # 2. Chỉnh biến đổi (vị trí, tỷ lệ, xoay, crop) và kiểu (bo góc, viền, đổ bóng, fade).
    assert IcebearSubController.updateClipTransform(
        host,
        clip_id,
        {"position_x_percent": 35, "scale_x_percent": 140, "rotation_degrees": 20, "crop_left_percent": 10},
        True,
    )
    assert IcebearSubController.updateImageOverlayStyle(
        host,
        clip_id,
        {"mask_shape": "circle", "border_width": 12, "border_color": "#FF4D4F", "fade_in_ms": 400, "brightness": 20},
        True,
    )
    updated = editor_documents.clip_by_id(model.document_object, clip_id)
    assert updated.transform.position_x_percent == 35
    assert updated.transform.scale_x_percent == 140
    assert updated.transform.scale_y_percent == 140
    assert updated.transform.crop_left_percent == 10
    assert updated.image_adjustments.mask_shape == "circle"
    assert updated.image_adjustments.brightness == 20
    assert updated.fade_in_ms == 400

    # 3. Di chuyển, trim và tách đôi trên timeline.
    assert IcebearSubController.moveClip(host, clip_id, 2000, "overlays")
    assert IcebearSubController.trimClip(host, clip_id, "right", 6000)
    assert IcebearSubController.splitClip(host, clip_id, 4000, "")
    assert len(model.imageOverlayClips) == 2

    # 4. Nhân bản & đổi thứ tự lớp z_index.
    assert IcebearSubController.duplicateClip(host, clip_id)
    assert len(model.imageOverlayClips) == 3
    top_before = model.imageOverlayClips[0]["clip_id"]
    assert IcebearSubController.reorderOverlayClip(host, top_before, "bottom")
    assert model.imageOverlayClips[-1]["clip_id"] == top_before

    # 5. Đổi ảnh nguồn & Đặt lại mặc định.
    img_b = _create_png(tmp_path / "sticker_b.png", size=(100, 100))
    assert IcebearSubController.replaceOverlayAsset(host, clip_id, str(img_b))
    assert IcebearSubController.resetImageOverlay(host, clip_id, "all")
    reset_clip = editor_documents.clip_by_id(model.document_object, clip_id)
    assert reset_clip.transform.position_x_percent == 50.0
    assert reset_clip.image_adjustments.brightness == 0.0
    assert reset_clip.fade_in_ms == 0

    # 6. Bảo vệ watermark-1: không thể trim, move, transform, style hoặc xóa.
    assert not IcebearSubController.trimClip(host, "watermark-1", "right", 3000)
    assert not IcebearSubController.moveClip(host, "watermark-1", 500, "overlays")
    assert not IcebearSubController.updateClipTransform(host, "watermark-1", {"position_x_percent": 10}, True)
    assert not IcebearSubController.updateImageOverlayStyle(host, "watermark-1", {"brightness": 10}, True)
    assert not IcebearSubController.removeClips(host, ["watermark-1"], False)

    # 7. Ẩn/hiện track overlays được phép, nhưng tắt tiếng track overlays vẫn bị chặn.
    assert IcebearSubController.setTrackState(host, "overlays", "visible", False)
    assert not IcebearSubController.setTrackState(host, "overlays", "muted", True)

    # 8. Xóa clip ảnh & Undo khôi phục lại.
    assert IcebearSubController.removeClips(host, [clip_id], False)
    assert editor_documents.clip_by_id(model.document_object, clip_id) is None
    assert host._manual_edit_history.undo()
    assert editor_documents.clip_by_id(model.document_object, clip_id) is not None

    model.close()


# Kiểm tra ManualPreviewCompositionController tính fade in/out và sắp xếp theo z_index.
def test_preview_composition_fade_and_z_order():
    clip_low = EditorClip(
        clip_id="img-low",
        track_id="overlays",
        kind="image",
        start_ms=1000,
        duration_ms=2000,
        z_index=1,
        fade_in_ms=500,
        fade_out_ms=500,
    )
    clip_high = EditorClip(
        clip_id="img-high",
        track_id="overlays",
        kind="image",
        start_ms=1000,
        duration_ms=2000,
        z_index=5,
    )
    doc = EditorDocument(
        video_id="preview-fade",
        sequence=EditorSequence(duration_ms=5000),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Lớp phủ")],
        clips=[clip_high, clip_low],
    )
    model = ManualEditorDocumentModel()
    model.set_document(doc)
    preview = ManualPreviewCompositionController(model)

    preview.setTime(1.25)  # 250ms vào fade_in 500ms -> 50% opacity.
    assert [item["clip_id"] for item in preview.overlays] == ["img-low", "img-high"]
    assert preview.overlays[0]["transform"]["opacity_percent"] == pytest.approx(50.0)

    preview.setTime(2.0)  # Giữa clip -> 100% opacity.
    assert preview.overlays[0]["transform"]["opacity_percent"] == pytest.approx(100.0)

    preview.setTime(2.75)  # 250ms trước khi kết thúc fade_out 500ms -> 50% opacity.
    assert preview.overlays[0]["transform"]["opacity_percent"] == pytest.approx(50.0)

    preview.close()
    model.close()


# Kiểm tra khởi tạo không lỗi các tệp QML mới/đã nâng cấp trong chế độ headless.
def test_image_overlay_qml_components_compile_cleanly():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlEngine()
    qml_dir = Path(__file__).resolve().parents[1] / "src" / "icebearsub" / "desktop" / "qml"
    engine.addImportPath(str(qml_dir))

    for filename in (
        "ImageCropEditDialog.qml",
        "ManualImageOverlayToolPanel.qml",
        "EditorOverlayLayer.qml",
        "ManualStageInspector.qml",
        "SubtitleTimeline.qml",
    ):
        component = QQmlComponent(engine, QUrl.fromLocalFile(str(qml_dir / filename)))
        assert component.status() == QQmlComponent.Status.Ready, (
            f"{filename} failed to compile: {[err.toString() for err in component.errors()]}"
        )
    assert app is not None
