"""Tạo sprite PNG RGBA bất biến cho ảnh ghép, dùng chung giữa Preview và FFmpeg Export."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from icebearsub.config import RUNTIME_DATA_DIR
from icebearsub.schemas.editor import EditorClip, EditorImageAdjustments, EditorTransform

IMAGE_SPRITE_VERSION = 1


# Chuẩn hóa màu hex sang bộ RGBA hợp lệ cho Pillow.
def _parse_rgba(color_hex: str, alpha: int = 255) -> tuple[int, int, int, int]:
    try:
        red, green, blue = ImageColor.getrgb(str(color_hex or "#FFFFFF"))[:3]
    except ValueError:
        red, green, blue = 255, 255, 255
    return red, green, blue, max(0, min(255, int(alpha)))


# Tạo payload chuẩn hóa các tham số chỉnh sửa ảnh để tính mã băm cache.
def _sprite_payload(
    asset_fingerprint: str,
    asset_path: str,
    transform: EditorTransform,
    adjustments: EditorImageAdjustments,
    *,
    border_width: float,
    corner_radius: float,
    shadow_strength: float,
    max_dimension: int,
) -> dict:
    return {
        "version": IMAGE_SPRITE_VERSION,
        "fingerprint": str(asset_fingerprint or ""),
        "path": str(os.path.abspath(asset_path)) if not asset_fingerprint else "",
        "crop_left": round(float(transform.crop_left_percent), 3),
        "crop_right": round(float(transform.crop_right_percent), 3),
        "crop_top": round(float(transform.crop_top_percent), 3),
        "crop_bottom": round(float(transform.crop_bottom_percent), 3),
        "flip_x": bool(adjustments.flip_x),
        "flip_y": bool(adjustments.flip_y),
        "brightness": round(float(adjustments.brightness), 2),
        "contrast": round(float(adjustments.contrast), 2),
        "saturation": round(float(adjustments.saturation), 2),
        "mask_shape": str(adjustments.mask_shape or "rect"),
        "border_color": str(adjustments.border_color or "#FFFFFF").upper(),
        "border_width": round(float(border_width), 2),
        "corner_radius": round(float(corner_radius), 2),
        "shadow_strength": round(float(shadow_strength), 2),
        "max_dimension": max(64, int(max_dimension)),
    }


# Tính khóa cache content-addressed cho một clip ảnh ghép.
def image_sprite_key(
    asset_path: str,
    asset_fingerprint: str,
    clip: EditorClip,
    *,
    max_dimension: int = 1920,
) -> str:
    payload = _sprite_payload(
        asset_fingerprint,
        asset_path,
        clip.transform,
        clip.image_adjustments,
        border_width=clip.border_width,
        corner_radius=clip.corner_radius,
        shadow_strength=clip.shadow_strength,
        max_dimension=max_dimension,
    )
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:32]


# Kiểm tra xem clip ảnh có yêu cầu xử lý hiệu ứng/cắt bằng sprite hay không.
def image_clip_needs_sprite(clip: EditorClip) -> bool:
    t = clip.transform
    adj = clip.image_adjustments
    return any((
        t.crop_left_percent > 0,
        t.crop_right_percent > 0,
        t.crop_top_percent > 0,
        t.crop_bottom_percent > 0,
        adj.flip_x,
        adj.flip_y,
        abs(adj.brightness) > 1e-6,
        abs(adj.contrast) > 1e-6,
        abs(adj.saturation) > 1e-6,
        adj.mask_shape != "rect",
        clip.corner_radius > 0,
        clip.border_width > 0,
        clip.shadow_strength > 0,
    ))


# Cắt ảnh theo phần trăm 4 cạnh an toàn, luôn giữ lại tối thiểu 1 pixel.
def _crop_image(image: Image.Image, transform: EditorTransform) -> Image.Image:
    left_pct = max(0.0, min(95.0, float(transform.crop_left_percent)))
    right_pct = max(0.0, min(95.0 - left_pct, float(transform.crop_right_percent)))
    top_pct = max(0.0, min(95.0, float(transform.crop_top_percent)))
    bottom_pct = max(0.0, min(95.0 - top_pct, float(transform.crop_bottom_percent)))
    if not any((left_pct, right_pct, top_pct, bottom_pct)):
        return image
    width, height = image.size
    left = round(width * left_pct / 100.0)
    right = round(width * (100.0 - right_pct) / 100.0)
    top = round(height * top_pct / 100.0)
    bottom = round(height * (100.0 - bottom_pct) / 100.0)
    left = max(0, min(width - 1, left))
    top = max(0, min(height - 1, top))
    right = max(left + 1, min(width, right))
    bottom = max(top + 1, min(height, bottom))
    return image.crop((left, top, right, bottom))


# Áp dụng chỉnh độ sáng, tương phản, bão hòa trên kênh RGB mà vẫn bảo toàn alpha gốc.
def _apply_color_adjustments(image: Image.Image, adjustments: EditorImageAdjustments) -> Image.Image:
    if (
        abs(adjustments.brightness) <= 1e-6
        and abs(adjustments.contrast) <= 1e-6
        and abs(adjustments.saturation) <= 1e-6
    ):
        return image
    alpha = image.getchannel("A")
    rgb = image.convert("RGB")
    if abs(adjustments.brightness) > 1e-6:
        factor = max(0.0, 1.0 + float(adjustments.brightness) / 100.0)
        rgb = ImageEnhance.Brightness(rgb).enhance(factor)
    if abs(adjustments.contrast) > 1e-6:
        factor = max(0.0, 1.0 + float(adjustments.contrast) / 100.0)
        rgb = ImageEnhance.Contrast(rgb).enhance(factor)
    if abs(adjustments.saturation) > 1e-6:
        factor = max(0.0, 1.0 + float(adjustments.saturation) / 100.0)
        rgb = ImageEnhance.Color(rgb).enhance(factor)
    result = rgb.convert("RGBA")
    result.putalpha(alpha)
    return result


# Tạo mặt nạ alpha khử răng cưa cho khung bo góc hoặc hình tròn/oval.
def _build_shape_mask(width: int, height: int, mask_shape: str, corner_radius_percent: float) -> Image.Image | None:
    if mask_shape != "circle" and corner_radius_percent <= 0:
        return None
    scale = 2
    hi_w, hi_h = width * scale, height * scale
    mask = Image.new("L", (hi_w, hi_h), 0)
    draw = ImageDraw.Draw(mask)
    if mask_shape == "circle":
        draw.ellipse((0, 0, hi_w - 1, hi_h - 1), fill=255)
    else:
        max_radius = min(hi_w, hi_h) / 2.0
        radius = max(0.0, min(max_radius, max_radius * float(corner_radius_percent) / 100.0))
        draw.rounded_rectangle((0, 0, hi_w - 1, hi_h - 1), radius=radius, fill=255)
    return mask.resize((width, height), Image.Resampling.LANCZOS)


# Vẽ viền khử răng cưa theo đúng hình dạng (chữ nhật, bo góc hoặc tròn).
def _draw_border(
    image: Image.Image,
    border_width_percent: float,
    border_color: str,
    mask_shape: str,
    corner_radius_percent: float,
) -> Image.Image:
    if border_width_percent <= 0:
        return image
    width, height = image.size
    stroke = max(1, round(min(width, height) * float(border_width_percent) / 400.0))
    scale = 2
    hi_w, hi_h = width * scale, height * scale
    hi_stroke = stroke * scale
    overlay = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    color = _parse_rgba(border_color, 255)
    inset = hi_stroke // 2
    box = (inset, inset, hi_w - 1 - inset, hi_h - 1 - inset)
    if mask_shape == "circle":
        draw.ellipse(box, outline=color, width=hi_stroke)
    elif corner_radius_percent > 0:
        max_radius = min(hi_w, hi_h) / 2.0
        radius = max(0.0, min(max_radius, max_radius * float(corner_radius_percent) / 100.0))
        draw.rounded_rectangle(box, radius=radius, outline=color, width=hi_stroke)
    else:
        draw.rectangle(box, outline=color, width=hi_stroke)
    border_layer = overlay.resize((width, height), Image.Resampling.LANCZOS)
    return Image.alpha_composite(image, border_layer)


# Tạo bóng đổ mềm phía sau ảnh đã cắt/bo góc và trả về ảnh kèm khoảng đệm padding.
def _apply_shadow(image: Image.Image, shadow_strength: float) -> tuple[Image.Image, int]:
    strength = max(0.0, min(100.0, float(shadow_strength)))
    if strength <= 0:
        return image, 0
    width, height = image.size
    short_side = max(1, min(width, height))
    blur_radius = max(2.0, short_side * 0.04 * (strength / 100.0))
    offset_y = max(1, round(short_side * 0.025 * (strength / 100.0)))
    padding = max(4, round(blur_radius * 2.5 + offset_y))
    canvas_w = width + 2 * padding
    canvas_h = height + 2 * padding
    shadow_alpha = image.getchannel("A")
    shadow_opacity = max(0.0, min(0.85, 0.72 * (strength / 100.0)))
    scaled_alpha = shadow_alpha.point(lambda value: round(value * shadow_opacity))
    shadow = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    shadow_patch = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    shadow_patch.putalpha(scaled_alpha)
    shadow.paste(shadow_patch, (padding, padding + offset_y))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    shadow.alpha_composite(image, dest=(padding, padding))
    return shadow, padding


# Kết xuất và lưu cache sprite PNG RGBA cho clip ảnh ghép, đảm bảo giống hệt giữa preview và export.
def render_image_overlay_sprite(
    asset_path: str,
    asset_fingerprint: str,
    clip: EditorClip,
    *,
    max_dimension: int = 1920,
) -> dict:
    source = Path(str(asset_path or ""))
    if not source.is_file() or source.stat().st_size <= 0:
        raise FileNotFoundError(f"Image overlay asset is missing: {asset_path}")

    key = image_sprite_key(str(source), asset_fingerprint, clip, max_dimension=max_dimension)
    directory = Path(RUNTIME_DATA_DIR) / "cache" / "editor-image-sprites" / key
    target = directory / "sprite.png"
    marker = directory / "complete.json"
    if marker.is_file() and target.is_file() and target.stat().st_size > 0:
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
            payload["path"] = str(target)
            return payload
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass

    directory.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as raw_image:
        image = ImageOps.exif_transpose(raw_image).convert("RGBA")

    image = _crop_image(image, clip.transform)

    longest = max(image.size)
    limit = max(64, int(max_dimension))
    if longest > limit:
        scale_factor = limit / float(longest)
        new_size = (
            max(1, round(image.size[0] * scale_factor)),
            max(1, round(image.size[1] * scale_factor)),
        )
        image = image.resize(new_size, Image.Resampling.LANCZOS)

    adjustments = clip.image_adjustments
    if adjustments.flip_x:
        image = ImageOps.mirror(image)
    if adjustments.flip_y:
        image = ImageOps.flip(image)

    image = _apply_color_adjustments(image, adjustments)

    shape_mask = _build_shape_mask(
        image.size[0],
        image.size[1],
        adjustments.mask_shape,
        clip.corner_radius,
    )
    if shape_mask is not None:
        combined_alpha = ImageChops.multiply(image.getchannel("A"), shape_mask)
        image.putalpha(combined_alpha)

    image = _draw_border(
        image,
        clip.border_width,
        adjustments.border_color,
        adjustments.mask_shape,
        clip.corner_radius,
    )

    content_width, content_height = image.size
    image, padding = _apply_shadow(image, clip.shadow_strength)

    temporary = target.with_suffix(".png.part")
    image.save(temporary, format="PNG")
    os.replace(temporary, target)

    payload = {
        "key": key,
        "path": str(target),
        "width": image.size[0],
        "height": image.size[1],
        "contentWidth": content_width,
        "contentHeight": content_height,
        "padding": padding,
    }
    marker_tmp = marker.with_suffix(".json.part")
    marker_tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(marker_tmp, marker)
    return payload

