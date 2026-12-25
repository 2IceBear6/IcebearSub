from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from icebearsub.pipeline.image_overlay_sprite import (
    image_clip_needs_sprite,
    image_sprite_key,
    render_image_overlay_sprite,
)
from icebearsub.pipeline.sequence_compiler import _active_overlays, apply_overlays
from icebearsub.schemas.editor import (
    EditorAsset,
    EditorClip,
    EditorDocument,
    EditorImageAdjustments,
    EditorSequence,
    EditorTrack,
    EditorTransform,
)
from icebearsub.utils.ffmpeg import _binary


# Tạo một tệp ảnh PNG mẫu có kênh RGBA trong thư mục tạm để phục vụ kiểm thử.
def _make_sample_png(path: Path, size: tuple[int, int] = (200, 100), color=(220, 60, 40, 255)) -> Path:
    image = Image.new("RGBA", size, color)
    image.save(path, format="PNG")
    return path


# Kiểm tra tương thích ngược: đọc được EditorClip cũ chưa có z_index và image_adjustments.
def test_editor_clip_backward_compatible_defaults():
    legacy_payload = {
        "clip_id": "overlay-legacy",
        "track_id": "overlays",
        "kind": "image",
        "asset_id": "asset-1",
        "name": "Ảnh cũ",
        "start_ms": 0,
        "duration_ms": 2000,
    }
    clip = EditorClip.model_validate(legacy_payload)
    assert clip.z_index == 0
    assert clip.image_adjustments == EditorImageAdjustments()
    assert not image_clip_needs_sprite(clip)


# Kiểm tra cắt ảnh, lật ảnh, chỉnh màu, mặt nạ tròn, viền, đổ bóng và tái sử dụng cache sprite.
def test_render_image_overlay_sprite_transforms_and_caches(tmp_path):
    source = _make_sample_png(tmp_path / "photo.png", size=(200, 100), color=(120, 80, 40, 255))
    clip = EditorClip(
        clip_id="img-1",
        track_id="overlays",
        kind="image",
        asset_id="a1",
        duration_ms=3000,
        transform=EditorTransform(
            crop_left_percent=10,
            crop_right_percent=10,
            crop_top_percent=20,
            crop_bottom_percent=20,
        ),
        border_width=10,
        corner_radius=0,
        shadow_strength=50,
        image_adjustments=EditorImageAdjustments(
            flip_x=True,
            flip_y=False,
            brightness=25,
            contrast=15,
            saturation=10,
            mask_shape="circle",
            border_color="#FFEF00",
        ),
    )

    assert image_clip_needs_sprite(clip)
    first = render_image_overlay_sprite(str(source), "fp-abc", clip)
    second = render_image_overlay_sprite(str(source), "fp-abc", clip)

    assert first["key"] == image_sprite_key(str(source), "fp-abc", clip)
    assert first["path"] == second["path"]
    assert first["contentWidth"] == 160  # 200 * (1 - 0.20)
    assert first["contentHeight"] == 60  # 100 * (1 - 0.40)
    assert first["padding"] > 0
    assert first["width"] == first["contentWidth"] + 2 * first["padding"]
    assert first["height"] == first["contentHeight"] + 2 * first["padding"]

    with Image.open(first["path"]) as rendered:
        assert rendered.mode == "RGBA"
        # Góc ngoài cùng của vùng nội dung bị cắt tròn phải trong suốt (hoặc chỉ còn bóng mờ nhẹ).
        center_pixel = rendered.getpixel((first["width"] // 2, first["height"] // 2))
        assert center_pixel[3] == 255
        # Độ sáng tăng +25% nên kênh R phải sáng hơn màu gốc 120.
        assert center_pixel[0] > 120


# Kiểm tra mặt nạ hình tròn không đổ bóng tạo góc hoàn toàn trong suốt (alpha == 0).
def test_render_image_overlay_sprite_circle_mask_clears_corners(tmp_path):
    source = _make_sample_png(tmp_path / "square.png", size=(100, 100), color=(50, 150, 220, 255))
    clip = EditorClip(
        clip_id="img-circle",
        track_id="overlays",
        kind="image",
        asset_id="a1",
        duration_ms=2000,
        image_adjustments=EditorImageAdjustments(mask_shape="circle"),
    )
    result = render_image_overlay_sprite(str(source), "fp-circle", clip)
    with Image.open(result["path"]) as rendered:
        assert rendered.getpixel((0, 0))[3] == 0
        assert rendered.getpixel((50, 50))[3] == 255


# Kiểm tra sắp xếp thứ tự lớp z_index trong _active_overlays và lọc fade trong apply_overlays.
def test_active_overlays_respects_z_index_and_fade_filters(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"video")
    img_low = _make_sample_png(tmp_path / "low.png", size=(120, 80))
    img_high = _make_sample_png(tmp_path / "high.png", size=(120, 80))
    document = EditorDocument(
        video_id="z-test",
        sequence=EditorSequence(duration_ms=5000, source_asset_id="source"),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Lớp phủ")],
        assets=[
            EditorAsset(asset_id="source", kind="source", path=str(source), width=1920, height=1080),
            EditorAsset(asset_id="a-low", kind="image", path=str(img_low), fingerprint="fp-low"),
            EditorAsset(asset_id="a-high", kind="image", path=str(img_high), fingerprint="fp-high"),
        ],
        clips=[
            EditorClip(
                clip_id="top-layer",
                track_id="overlays",
                kind="image",
                asset_id="a-high",
                start_ms=0,
                duration_ms=4000,
                z_index=5,
                fade_in_ms=500,
                fade_out_ms=600,
            ),
            EditorClip(
                clip_id="bottom-layer",
                track_id="overlays",
                kind="image",
                asset_id="a-low",
                start_ms=0,
                duration_ms=4000,
                z_index=1,
            ),
        ],
    )

    ordered = _active_overlays(document)
    assert [item.clip_id for item in ordered] == ["bottom-layer", "top-layer"]

    with patch("icebearsub.pipeline.sequence_compiler._run") as run:
        apply_overlays(
            str(source),
            str(tmp_path / "out.mp4"),
            document,
            "test-z",
            canvas_dimensions=(1080, 1920),
        )

    command = run.call_args.args[0]
    graph = command[command.index("-filter_complex") + 1]
    assert "fade=t=in:st=0.000000:d=0.500000:alpha=1" in graph
    assert "fade=t=out:st=3.400000:d=0.600000:alpha=1" in graph
    # Canvas 1080px -> 20% = 216px.
    assert "scale=w='216*" in graph


# Kiểm tra chạy FFmpeg thật ghép 2 ảnh có cắt, bo tròn, viền, đổ bóng và fade lên video ngắn.
def test_apply_overlays_real_ffmpeg_composite_succeeds(tmp_path):
    ffmpeg = _binary("ffmpeg")
    source = tmp_path / "input.mp4"
    create = subprocess.run(
        [
            ffmpeg, "-y",
            "-f", "lavfi", "-i", "color=c=navy:s=320x180:d=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ],
        capture_output=True,
        text=True,
    )
    if create.returncode != 0:
        pytest.skip("FFmpeg is unavailable in this environment.")

    img1 = _make_sample_png(tmp_path / "badge.png", size=(100, 100), color=(255, 200, 0, 255))
    img2 = _make_sample_png(tmp_path / "banner.png", size=(160, 80), color=(0, 220, 120, 255))
    document = EditorDocument(
        video_id="real-ffmpeg-img",
        sequence=EditorSequence(duration_ms=1500, source_asset_id="source"),
        tracks=[EditorTrack(track_id="overlays", kind="overlay", name="Lớp phủ")],
        assets=[
            EditorAsset(asset_id="source", kind="source", path=str(source), width=320, height=180),
            EditorAsset(asset_id="a1", kind="image", path=str(img1), fingerprint="fp1", width=100, height=100),
            EditorAsset(asset_id="a2", kind="image", path=str(img2), fingerprint="fp2", width=160, height=80),
        ],
        clips=[
            EditorClip(
                clip_id="img-1",
                track_id="overlays",
                kind="image",
                asset_id="a1",
                start_ms=0,
                duration_ms=1200,
                z_index=1,
                corner_radius=30,
                border_width=8,
                shadow_strength=40,
                fade_in_ms=200,
                fade_out_ms=200,
                transform=EditorTransform(
                    position_x_percent=30, position_y_percent=40, scale_x_percent=120, rotation_degrees=15
                ),
            ),
            EditorClip(
                clip_id="img-2",
                track_id="overlays",
                kind="image",
                asset_id="a2",
                start_ms=300,
                duration_ms=1000,
                z_index=2,
                image_adjustments=EditorImageAdjustments(mask_shape="circle", flip_x=True, brightness=15),
                transform=EditorTransform(position_x_percent=70, position_y_percent=60, opacity_percent=85),
            ),
        ],
    )
    output = tmp_path / "composited.mp4"
    result_path = apply_overlays(str(source), str(output), document, "real-ffmpeg-test", canvas_dimensions=(320, 180))
    assert Path(result_path).is_file()
    assert Path(result_path).stat().st_size > 0
