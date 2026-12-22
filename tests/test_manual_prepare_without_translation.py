from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from icebearsub.pipeline import manual_tools


QML_DIR = Path(__file__).resolve().parents[1] / "src" / "icebearsub" / "desktop" / "qml"


# Kiểm tra khi phụ đề hiện tại là phụ đề gốc từ bước prepare, bấm Dịch không xóa cache recognition.
def test_prepare_manual_rerun_preserves_recognition_cache_before_first_translation(monkeypatch):
    video = SimpleNamespace(
        video_id="manual-1",
        project_type="manual",
        files={"manual_subtitles_origin": "recognition"},
        manual_tool_generations={},
        enable_audio_separation=False,
    )
    monkeypatch.setattr(manual_tools.video_store, "get_video", lambda _vid: video)
    monkeypatch.setattr(manual_tools, "_requested_artifact", lambda _v, _t, validate=False: ("translation", "trans-sig"))
    monkeypatch.setattr(manual_tools, "recognition_signature", lambda _v: "rec-sig")
    monkeypatch.setattr(
        manual_tools.manual_artifacts,
        "peek",
        lambda _vid, kind, _sig: {"artifact_id": "rec-1"} if kind == "recognition" else None,
    )
    updates = []
    monkeypatch.setattr(manual_tools.video_store, "update_video", lambda vid, **kw: updates.append((vid, kw)))

    invalidated = manual_tools.prepare_manual_rerun("manual-1", "translation")

    assert invalidated is False
    assert updates == []


# Kiểm tra _translation_source_segments_path ưu tiên phụ đề gốc vừa chỉnh sửa trên màn hình Edit.
def test_translation_source_uses_edited_subtitle_document_when_origin_is_recognition(monkeypatch, tmp_path):
    raw_rec = tmp_path / "raw-recognition.json"
    raw_rec.write_text(json.dumps([{"start": 0.0, "end": 1.0, "text": "raw"}]), encoding="utf-8")
    edited_sub = tmp_path / "edited-subtitles.json"
    edited_sub.write_text(json.dumps([{"start": 0.0, "end": 1.0, "text": "edited"}]), encoding="utf-8")

    video = SimpleNamespace(
        video_id="manual-2",
        files={"manual_subtitles_origin": "recognition"},
    )
    recognition = {"resolved_outputs": {"segments": str(raw_rec)}}
    monkeypatch.setattr(
        manual_tools,
        "_current_subtitle_record",
        lambda _v, validate=False: {"resolved_outputs": {"segments": str(edited_sub)}},
    )

    assert manual_tools._translation_source_segments_path(video, recognition) == str(edited_sub)

    translated_video = SimpleNamespace(
        video_id="manual-2",
        files={"manual_subtitles_origin": "translation"},
    )
    assert manual_tools._translation_source_segments_path(translated_video, recognition) == str(raw_rec)


# Kiểm tra chữ ký translation_signature thay đổi khi người dùng sửa phụ đề gốc trước khi dịch.
def test_translation_signature_tracks_edited_source_subtitle_document(monkeypatch):
    video = SimpleNamespace(
        video_id="manual-3",
        translation_model="auto",
        target_language="vi",
        files={"manual_subtitles_origin": "recognition"},
        manual_tool_generations={},
    )
    monkeypatch.setattr(manual_tools, "recognition_signature", lambda _v: "rec-sig-1")
    monkeypatch.setattr("icebearsub.services.gemini_context.signature_parts", lambda _v: ())

    active_sig = {"value": "sub-doc-v1"}
    monkeypatch.setattr(
        manual_tools,
        "_active_signature",
        lambda _v, kind: active_sig["value"] if kind == "subtitle_document" else "",
    )
    sig_before = manual_tools.translation_signature(video)

    active_sig["value"] = "sub-doc-v2"
    sig_after = manual_tools.translation_signature(video)

    assert sig_before != sig_after


# Kiểm tra _run_translation truyền đúng tệp phụ đề gốc mới sửa vào translate_segments mà không chạy lại _run_recognition.
def test_run_translation_translates_edited_subtitles_without_rerunning_recognition(monkeypatch, tmp_path):
    raw_rec = tmp_path / "raw-recognition.json"
    raw_rec.write_text(json.dumps([{"start": 0.0, "end": 1.0, "text": "raw"}]), encoding="utf-8")
    edited_sub = tmp_path / "edited-subtitles.json"
    edited_sub.write_text(json.dumps([{"start": 0.0, "end": 1.0, "text": "edited by user"}]), encoding="utf-8")
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()

    video = SimpleNamespace(
        video_id="manual-4",
        translation_model="auto",
        target_language="vi",
        files={"manual_subtitles_origin": "recognition"},
        progress=0,
        resume_step="",
    )
    rec_record = {"artifact_id": "rec-art-1", "resolved_outputs": {"segments": str(raw_rec)}}
    published_record = {"resolved_outputs": {"segments": str(staging_dir / "translated-segments.json")}}

    recognition_ran = []
    translate_inputs = []
    replaced_with = []

    monkeypatch.setattr("icebearsub.services.subtitle_import.has_import", lambda _v: False)
    monkeypatch.setattr(manual_tools, "recognition_signature", lambda _v: "rec-sig")
    monkeypatch.setattr(manual_tools, "translation_signature", lambda _v: "trans-sig")
    monkeypatch.setattr(
        manual_tools.manual_artifacts,
        "resolve",
        lambda _vid, kind, _sig: rec_record if kind == "recognition" else None,
    )
    monkeypatch.setattr(manual_tools, "_run_recognition", lambda _v, _r: recognition_ran.append(True))
    monkeypatch.setattr(
        manual_tools,
        "_current_subtitle_record",
        lambda _v, validate=False: {"resolved_outputs": {"segments": str(edited_sub)}},
    )
    monkeypatch.setattr(manual_tools.manual_artifacts, "create_staging_directory", lambda _vid, _kind: staging_dir)
    monkeypatch.setattr(manual_tools.manual_artifacts, "discard_staging_directory", lambda _dir: None)
    monkeypatch.setattr(manual_tools, "_release_recognition_runtime", lambda: None)
    monkeypatch.setattr("icebearsub.pipeline.omnivoice_tts.clear_runtime", lambda: None)
    monkeypatch.setattr("icebearsub.core.hardware.processing_device_preference", lambda: "gpu")
    monkeypatch.setattr("icebearsub.services.translation_progress.manual_progress_path", lambda _vid: tmp_path / "cp.json")
    monkeypatch.setattr("icebearsub.services.translation_progress.clear_manual_progress", lambda _vid: None)
    monkeypatch.setattr(manual_tools, "gemini_guidance", lambda _v: {})

    def fake_translate(input_path, output_path, *_args, **_kwargs):
        translate_inputs.append(input_path)
        Path(output_path).write_text(json.dumps([{"start": 0.0, "end": 1.0, "text": "đã dịch"}]), encoding="utf-8")

    monkeypatch.setattr(manual_tools, "translate_segments", fake_translate)
    monkeypatch.setattr(manual_tools.manual_artifacts, "publish", lambda *_args, **_kwargs: published_record)
    monkeypatch.setattr(
        manual_tools,
        "_replace_subtitles_from_translation",
        lambda vid, path: replaced_with.append((vid, path)),
    )

    reporter = SimpleNamespace(update=lambda *_args, **_kwargs: None)
    manual_tools._run_translation(video, reporter)

    assert recognition_ran == []
    assert translate_inputs == [str(edited_sub)]
    assert replaced_with == [("manual-4", str(staging_dir / "translated-segments.json"))]


# Kiểm tra tool_readiness mở khóa tab Phụ đề ngay khi đã có kết quả nhận dạng (chưa cần dịch).
def test_tool_readiness_allows_subtitle_after_recognition_without_translation(monkeypatch):
    video = SimpleNamespace(video_id="manual-5", enable_audio_separation=False)
    monkeypatch.setattr(manual_tools, "_translation_ready", lambda _v, validate=False: False)
    monkeypatch.setattr(manual_tools, "_recognition_ready", lambda _v, validate=False: True)
    monkeypatch.setattr("icebearsub.services.subtitle_import.has_import", lambda _v: False)

    readiness = manual_tools.tool_readiness(video, "subtitle", language="vi")
    assert readiness["canRun"] is True
    assert readiness["blockedReason"] == ""


# Kiểm tra giao diện QML ẩn cài đặt dịch ở màn setup, tách tab Dịch chỉ có dịch, chuyển nhận dạng về tab Nguồn và có nút Dịch trong tab Phụ đề.
def test_manual_setup_hides_translation_and_subtitle_tab_has_translate_shortcut():
    setup_qml = (QML_DIR / "ManualSetupPanel.qml").read_text(encoding="utf-8")
    dubbing_qml = (QML_DIR / "DubbingSetupPanel.qml").read_text(encoding="utf-8")
    form_qml = (QML_DIR / "ProcessingSettingsForm.qml").read_text(encoding="utf-8")
    subtitle_qml = (QML_DIR / "ManualSubtitleToolPanel.qml").read_text(encoding="utf-8")
    inspector_qml = (QML_DIR / "ManualStageInspector.qml").read_text(encoding="utf-8")
    source_qml = (QML_DIR / "ManualSourceToolPanel.qml").read_text(encoding="utf-8")
    translation_qml = (QML_DIR / "ManualTranslationToolPanel.qml").read_text(encoding="utf-8")

    assert "showTranslationSettings: false" in setup_qml
    assert 'text: qsTr("Lấy phụ đề")' in setup_qml
    assert "showTranslationSettings: root.showTranslationSettings" in dubbing_qml
    assert "visible: root.showTranslationSettings" in form_qml
    assert 'objectName: "manualSubtitleTranslateButton"' in subtitle_qml
    assert "root.inspector.toolSelected(1);" in subtitle_qml
    assert 'toolState.cacheHit ? qsTr("Dịch lại") : qsTr("Dịch phụ đề")' in inspector_qml
    # Phần nhận dạng nằm ở tab Nguồn, không còn trong tab Dịch.
    assert 'objectName: "manualRecognizeButton"' in source_qml
    assert 'qsTr("Nguồn lấy phụ đề")' in source_qml
    assert 'qsTr("Model nhận dạng")' in source_qml
    assert 'qsTr("Nguồn lấy phụ đề")' not in translation_qml
    assert 'qsTr("Model nhận dạng")' not in translation_qml
    assert 'qsTr("Model dịch")' in translation_qml
    assert 'qsTr("Dịch sang")' in translation_qml
    assert 'objectName: "manualTranslationExportSrtButton"' in translation_qml
    assert 'objectName: "manualTranslationImportSrtButton"' in translation_qml
    assert "root.inspector.srtExportRequested()" in translation_qml
    assert "root.inspector.srtImportRequested()" in translation_qml


# Kiểm tra chạy độc lập công cụ recognition từ tab Nguồn cập nhật phụ đề gốc lên màn hình Edit.
def test_run_recognition_tool_publishes_source_subtitles(monkeypatch):
    video = SimpleNamespace(video_id="manual-6")
    calls = []
    monkeypatch.setattr(manual_tools, "_run_recognition", lambda _v, _r: calls.append("recognition"))
    monkeypatch.setattr(manual_tools.video_store, "get_video", lambda _vid: video)
    monkeypatch.setattr(manual_tools, "recognition_signature", lambda _v: "rec-sig-6")
    monkeypatch.setattr(
        manual_tools.manual_artifacts,
        "resolve",
        lambda _vid, kind, _sig: {"resolved_outputs": {"segments": "src-6.json"}} if kind == "recognition" else None,
    )
    monkeypatch.setattr(
        manual_tools,
        "_replace_subtitles_from_recognition",
        lambda vid, path: calls.append(f"publish:{vid}:{path}"),
    )

    reporter = SimpleNamespace(update=lambda *_args, **_kwargs: None)
    manual_tools._run_recognition_tool(video, reporter)

    assert calls == ["recognition", "publish:manual-6:src-6.json"]

