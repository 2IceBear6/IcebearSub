"""Local bounded editor export. No inference, whole render, or cache publication."""

import os
import subprocess
import threading
import uuid
from fractions import Fraction
from pathlib import Path

from icebearsub.pipeline import manual_tools
from icebearsub.pipeline.process_registry import cancel_video, clean_video, start_video
from icebearsub.pipeline.sequence_compiler import (
    _active_overlays, _run, apply_overlays, resolved_subtitle_style,
    subtitle_style_overrides, write_subtitles,
)
from icebearsub.services import manual_artifacts, video_store
from icebearsub.services.video_export import ExportCancelled, preset_settings
from icebearsub.utils.ffmpeg import (
    _binary, get_media_stream_types, get_video_dimensions, get_video_duration, validate_video_integrity,
)


def source_spans(document, start, end):
    """Intersect the edit map with one window, retaining gaps and source coordinates."""
    cursor = start
    result = []
    if not document.sequence.edit_decisions:
        return [(start, end, start)]
    for decision in sorted(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms):
        left = max(start, decision.sequence_start_ms)
        right = min(end, decision.sequence_start_ms + decision.source_end_ms - decision.source_start_ms)
        if right <= left:
            continue
        if left < cursor:
            raise ValueError("Overlapping source ranges in editor sequence.")
        if left > cursor:
            result.append((cursor, left, None))
        result.append((left, right, decision.source_start_ms + left - decision.sequence_start_ms))
        cursor = right
    if cursor < end:
        result.append((cursor, end, None))
    return result


def _source_picture(source, document, range_ms, directory, process_id, progress):
    spans = source_spans(document, *range_ms)
    if len(spans) == 1 and spans[0][2] is not None:
        return source, spans[0][2] / 1000
    width, height = get_video_dimensions(source)
    probe = subprocess.run([_binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "default=nw=1:nk=1", source],
        capture_output=True, text=True, timeout=15, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    frame_rate = None
    for raw in probe.stdout.splitlines():
        try:
            candidate = Fraction(raw.strip())
            if candidate > 0:
                frame_rate = candidate
                break
        except (ValueError, ZeroDivisionError):
            continue
    if frame_rate is None:
        raise RuntimeError("Cannot determine the source frame rate for segment assembly.")
    fps_filter = f"fps={frame_rate}"
    last_decision = max(document.sequence.edit_decisions, key=lambda item: item.sequence_start_ms, default=None)
    parts = []
    for index, (left, right, source_start) in enumerate(spans):
        part = directory / f"picture-{index}.mp4"
        duration = (right - left) / 1000
        command = [_binary("ffmpeg"), "-y", "-v", "error"]
        if source_start is None:
            last_end = (last_decision.sequence_start_ms + last_decision.source_end_ms - last_decision.source_start_ms
                        if last_decision else 0)
            if last_decision and left >= last_end:
                # The established source compiler holds the last frame when
                # voice/music extends beyond the picture. Preserve that tail.
                command += ["-ss", str(max(0, last_decision.source_end_ms / 1000 - 1 / float(frame_rate))), "-i", source]
                video_filter = f"{fps_filter},tpad=stop_mode=clone:stop_duration={duration}"
            else:
                command += ["-f", "lavfi", "-i", f"color=black:s={width}x{height}:r={frame_rate}"]
                video_filter = fps_filter
        else:
            command += ["-ss", str(source_start / 1000), "-i", source]
            video_filter = fps_filter
        command += ["-t", str(duration), "-an", "-vf", video_filter, "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(part)]
        _run(command, cwd=str(directory), process_id=process_id, label="Segment source picture",
             duration=duration, progress_callback=lambda value: progress(5 + round(10 * (index + value) / len(spans))))
        parts.append(part)
    concat = directory / "pictures.txt"
    concat.write_text("".join("file '" + part.as_posix().replace("'", "'\\''") + "'\n" for part in parts), encoding="utf-8")
    output = directory / "picture.mp4"
    _run([_binary("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
          "-an", "-c:v", "copy", str(output)], cwd=str(directory), process_id=process_id, label="Segment source assembly")
    return str(output), 0.0


# Tổng hợp toàn bộ các đoạn âm thanh nguồn hoạt động trong cửa sổ xuất đoạn.
def _source_bed(video, document, range_ms, directory, process_id):
    from icebearsub.pipeline.audio_timeline import _apply_volume, _decode_window, _window_fades
    from icebearsub.utils.audio import AudioSegment

    start, end = range_ms
    tracks = {track.track_id: track for track in document.tracks}
    clips = sorted(
        (clip for clip in document.clips if clip.track_id == "source-audio" and clip.enabled and not clip.muted),
        key=lambda item: (item.start_ms, item.clip_id),
    )
    track = tracks.get("source-audio")
    if not clips or not track or not track.visible or track.muted:
        return None
    background, _, _ = manual_tools._audio_background(video)
    if "audio" not in get_media_stream_types(background):
        return None
    bed = AudioSegment.silent(duration=end - start, frame_rate=48000).set_channels(2)
    # Existing source audio is placed after the source edit map, in sequence time.
    for clip in clips:
        clip_end = clip.start_ms + clip.duration_ms
        overlap_start = max(start, clip.start_ms)
        overlap_end = min(end, clip_end)
        if overlap_end <= overlap_start:
            continue
        local_start = overlap_start - clip.start_ms
        local_end = overlap_end - clip.start_ms
        src_window_start = clip.source_in_ms + local_start
        src_window_end = clip.source_in_ms + local_end
        for left, right, source_start in source_spans(document, src_window_start, src_window_end):
            if source_start is None:
                continue
            audio = _decode_window(background, source_start, right - left, process_id)
            audio = _apply_volume(audio, clip.volume_percent, "Source audio", video.video_id)
            clip_offset = left - clip.source_in_ms
            audio = _window_fades(audio, clip_offset, clip.duration_ms, clip.fade_in_ms, clip.fade_out_ms)
            bed = bed.overlay(audio, position=max(0, clip.start_ms + clip_offset - start))
    path = directory / "source-bed.wav"
    stream = bed.export(path, format="wav")
    stream.close()
    return str(path)


def render_segment(video, document, range_ms, output, token, progress):
    """Only encode/mix the requested interval; preserve absolute subtitle clocks."""
    start, end = range_ms
    duration = (end - start) / 1000
    directory = output.parent
    process_id = "segment-" + uuid.uuid4().hex
    stop = threading.Event()
    report = progress or (lambda _value: None)

    def watch_cancel():
        while not stop.wait(.05):
            if token.is_set():
                cancel_video(process_id)
                return

    start_video(process_id)
    monitor = threading.Thread(target=watch_cancel, name="segment-cancellation", daemon=True)
    monitor.start()
    try:
        if token.is_set():
            raise ExportCancelled("Export cancelled.")
        smart_sync_plan = None
        if getattr(video, "voice_sync_mode", "speed_up_voice") == "smart_slowdown":
            from icebearsub.pipeline.voice_sync import (
                map_editor_document,
                map_time,
                render_time_stretched_audio,
                render_time_stretched_video,
                resolve_video_smart_sync,
            )

            resolved_sync = resolve_video_smart_sync(video)
            if resolved_sync and resolved_sync.plan.has_video_slowdown:
                smart_sync_plan = resolved_sync.plan
        if smart_sync_plan is not None:
            document = map_editor_document(document, smart_sync_plan)
        manual_tools._audible_manual_voice_sources(video, document, range_ms=range_ms)
        video_store.log_to_video(video.video_id, f"Segment export window: {start}–{end} ms; no full-video render.")
        report(1)
        if smart_sync_plan is not None:
            from icebearsub.pipeline.audio_timeline import _decode_window
            from icebearsub.pipeline.voice_sync import map_editor_document, map_intervals
            from icebearsub.utils.atomic_file import atomic_json

            raw_source = manual_tools._video_input(video)
            stretched_video = directory / "smart-sync-video.mp4"
            source = render_time_stretched_video(raw_source, str(stretched_video), smart_sync_plan, process_id)
            source_start = start / 1000
            report(15)
            tts_record = manual_artifacts.active(video, "tts_manifest")
            resolved_tts = dict((tts_record or {}).get("resolved_outputs") or {})
            manifest_path = str(resolved_tts.get("manifest") or "")
            voice_dir = (
                str(Path(manifest_path).parent / "parts")
                if manifest_path
                else str(resolved_tts.get("parts_dir") or (video.files or {}).get("voice_parts_dir") or "")
            )
            mapped_seg_path = directory / "smart-sync-segments.json"
            atomic_json(str(mapped_seg_path), smart_sync_plan.mapped_segments, indent=2)
            sep = manual_artifacts.active(video, "separation") if video.enable_audio_separation else None
            bg_audio = (
                str(sep["resolved_outputs"]["no_vocals"])
                if sep and sep.get("resolved_outputs", {}).get("no_vocals")
                else raw_source
            )
            bg_audio = render_time_stretched_audio(
                bg_audio, str(directory / "smart-sync-bg.wav"), smart_sync_plan, process_id
            )
            full_audio_path = directory / "smart-sync-audio.wav"
            mapped_doc = map_editor_document(document, smart_sync_plan)
            smart_source_enabled, smart_source_specs, smart_music_specs = manual_tools._document_audio_clip_specs(
                mapped_doc
            )
            manual_tools.build_audio_timeline(
                str(mapped_seg_path),
                voice_dir,
                source,
                str(full_audio_path),
                process_id,
                background_audio_path=bg_audio if smart_source_enabled else None,
                original_video_volume=getattr(video, "original_video_volume", 60),
                background_music_path=smart_music_specs[0]["path"] if smart_music_specs else None,
                background_music_volume=getattr(video, "background_music_volume", 30),
                background_music_loop=getattr(video, "background_music_loop", True),
                ducking_enabled=mapped_doc.audio_ducking_enabled,
                ducking_reduction_db=mapped_doc.audio_ducking_reduction_db,
                ducking_attack_ms=mapped_doc.audio_ducking_attack_ms,
                ducking_release_ms=mapped_doc.audio_ducking_release_ms,
                tts_volume=getattr(video, "tts_volume", 100),
                source_audio_clips=smart_source_specs if smart_source_enabled else None,
                background_music_clips=smart_music_specs,
            )
            audio_path = directory / "audio.wav"
            mixed = _decode_window(str(full_audio_path), start, end - start, process_id)
            stream = mixed.export(audio_path, format="wav")
            stream.close()
            report(20)
            cues = document.model_copy(deep=True)
            cues.clips = [clip for clip in cues.clips if clip.kind != "subtitle" or (
                clip.start_ms < end and clip.start_ms + clip.duration_ms > start)]
            subtitles = directory / "subtitles.srt"
            manual_tools.generate_srt(
                str(mapped_seg_path),
                str(subtitles),
                int(manual_tools._style_dict(video).get("max_chars_per_line", 32)),
                process_id,
                preserve_segment_boundaries=True,
                voice_parts_dir=voice_dir,
            )
            region = manual_tools._ocr_region(video)
            if isinstance(region, dict):
                raw_layers = region.get("treatment_layers")
                if isinstance(raw_layers, list) and raw_layers:
                    mapped_layers = []
                    for layer in raw_layers:
                        if not isinstance(layer, dict):
                            mapped_layers.append(layer)
                            continue
                        layer_start_s = float(layer.get("start_ms", 0) or 0) / 1000.0
                        layer_end_s = layer_start_s + float(layer.get("duration_ms", 0) or 0) / 1000.0
                        new_start_ms = max(0, int(round(map_time(layer_start_s, smart_sync_plan) * 1000)))
                        new_end_ms = max(new_start_ms + 50, int(round(map_time(layer_end_s, smart_sync_plan) * 1000)))
                        mapped_layers.append({
                            **layer,
                            "start_ms": new_start_ms,
                            "duration_ms": new_end_ms - new_start_ms,
                        })
                    region = {**region, "treatment_layers": mapped_layers}
                region = {**region, "timeline_offset_seconds": start / 1000}
            subtitle_intervals = map_intervals(
                manual_tools._recognition_subtitle_intervals(video, document),
                smart_sync_plan,
            )
        else:
            source, source_start = _source_picture(manual_tools._video_input(video), document, range_ms,
                                                   directory, process_id, report)
            report(15)
            audio_path = directory / "audio.wav"
            audio = manual_artifacts.resolve(video.video_id, "audio_mix", manual_tools.audio_signature(video))
            if audio:
                from icebearsub.pipeline.audio_timeline import _decode_window

                mixed = _decode_window(audio["resolved_outputs"]["audio"], start, end - start, process_id)
                stream = mixed.export(audio_path, format="wav")
                stream.close()
            else:
                bed = _source_bed(video, document, range_ms, directory, process_id)
                manual_tools._compose_manual_audio(video, audio_path, directory, document=document,
                    range_ms=range_ms, bounded_video=source, bounded_background=bed, process_id=process_id)
            report(20)
            # Keep full cue durations/timestamps at window edges. This preserves
            # karaoke progress rather than restarting a partly spoken sentence.
            cues = document.model_copy(deep=True)
            cues.clips = [clip for clip in cues.clips if clip.kind != "subtitle" or (
                clip.start_ms < end and clip.start_ms + clip.duration_ms > start)]
            subtitles = directory / "subtitles.srt"
            if not write_subtitles(cues, subtitles):
                subtitles.write_text("1\n00:00:00,000 --> 00:00:00,080\n\u200b\n", encoding="utf-8")
            region = manual_tools._ocr_region(video)
            if region:
                region = {**region, "timeline_offset_seconds": start / 1000}
            subtitle_intervals = manual_tools._recognition_subtitle_intervals(video, document)
        quality = preset_settings(video.export_preset)["crf"]
        has_overlays = any(clip.start_ms < end and clip.start_ms + clip.duration_ms > start
                           for clip in _active_overlays(document))
        base = directory / "base.mp4"
        manual_tools.render_video(source, str(audio_path), str(subtitles), str(base), video.output_format,
            resolved_subtitle_style(cues, video.subtitle_style), video.crop, video.video_id, region, video.watermark_text,
            subtitle_layout_override=bool(video.subtitle_layout_override),
            source_start_seconds=source_start, source_duration_seconds=duration, process_registry_id=process_id,
            subtitle_timeline_offset_seconds=start / 1000,
            original_subtitle_removal_mode=video.original_subtitle_removal_mode,
            original_subtitle_blur_strength=getattr(video, "original_subtitle_blur_strength", 100),
            original_subtitle_blur_radius=getattr(video, "original_subtitle_blur_radius", 0),
            original_subtitle_intervals=subtitle_intervals,
            subtitle_style_overrides=subtitle_style_overrides(cues), encoding_quality=quality,
            subtitle_language=str(getattr(video, "subtitle_language", "") or getattr(video, "target_language", "")),
            export_preset="source" if has_overlays else video.export_preset,
            output_speed=1.0 if has_overlays else getattr(video, "output_speed", 1.0),
            **{name: getattr(video, name) for name in (
                "watermark_scale_percent", "watermark_kind", "watermark_opacity_percent", "watermark_outline_percent",
                "watermark_font_family", "watermark_text_color", "watermark_bold", "watermark_italic", "watermark_moving")},
            watermark_image_path=str(video.files.get("watermark_image") or ""),
            watermark_video_path=str(video.files.get("watermark_video") or ""),
            watermark_position=video.watermark_position.model_dump() if video.watermark_position else None,
            progress_callback=lambda value: report(20 + round(65 * value)))
        overlays = directory / "overlays.mp4"
        finished = apply_overlays(str(base), str(overlays), document, process_id, encoding_quality=quality,
                       passthrough=True,
                       export_preset=video.export_preset, output_speed=getattr(video, "output_speed", 1.0),
                       timeline_offset_seconds=start / 1000,
                       progress_callback=lambda value: report(85 + round(12 * value))) if has_overlays else str(base)
        if Path(finished) != output:
            os.replace(finished, output)
        validate_video_integrity(str(output))
        if abs(get_video_duration(str(output)) - duration / getattr(video, "output_speed", 1.0)) > .25:
            raise RuntimeError("Exported result segment duration does not match its timeline.")
        report(98)
    except Exception:
        if token.is_set():
            raise ExportCancelled("Export cancelled.") from None
        raise
    finally:
        stop.set()
        monitor.join(timeout=1)
        clean_video(process_id)
