from pathlib import Path
from typing import Tuple

from PIL import Image, ImageDraw, ImageFont

_BG_COLOR = (20, 22, 26)
_HEADER_COLOR = (30, 32, 38)
_DIVIDER_COLOR = (58, 63, 75)
_TEXT_COLOR = (240, 242, 245)
_ACCENT_COLOR = (130, 177, 255)
_HEADER_HEIGHT = 40
_FOOTER_HEIGHT = 30
_DIVIDER_WIDTH = 4
_PADDING = 12


def extract_frame_from_image(image_path: Path, frame_index: int = 0) -> Image.Image:
    """Open a PNG/JPEG/GIF image, seek safely to frame_index, and return an RGB copy."""
    with Image.open(image_path) as img:
        frame_count = getattr(img, "n_frames", 1)
        safe_index = max(0, min(frame_index, frame_count - 1))
        if frame_count > 1:
            img.seek(safe_index)
        return img.convert("RGB").copy()


def _resize_to_height(image: Image.Image, target_height: int) -> Image.Image:
    """Resize an image preserving its aspect ratio to match target_height."""
    if image.height == target_height or image.height <= 0:
        return image
    scale = target_height / image.height
    new_width = max(1, int(round(image.width * scale)))
    return image.resize((new_width, target_height), Image.Resampling.LANCZOS)


def _resize_to_fit(
    image: Image.Image, max_width: int, max_height: int
) -> Image.Image:
    """Scale an image proportionally so it fits inside (max_width, max_height)."""
    if image.width <= 0 or image.height <= 0:
        return image
    scale = min(max_width / image.width, max_height / image.height)
    new_width = max(1, int(round(image.width * scale)))
    new_height = max(1, int(round(image.height * scale)))
    return image.resize((new_width, new_height), Image.Resampling.LANCZOS)


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    box: Tuple[int, int, int, int],
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont,
    fill: Tuple[int, int, int],
) -> None:
    x0, y0, x1, y1 = box
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    tx = x0 + (x1 - x0 - text_w) / 2
    ty = y0 + (y1 - y0 - text_h) / 2 - bbox[1]
    draw.text((tx, ty), text, font=font, fill=fill)


def compose_side_by_side_image(
    v1_image_path: str | Path,
    v2_image_path: str | Path,
    output_png_path: str | Path,
    v1_label: str,
    v2_label: str,
    summary_text: str | None = None,
    frame_index: int = 0,
    panel_size: Tuple[int, int] | None = None,
) -> Tuple[int, int]:
    """Compose two version renders side-by-side into a labeled dailies comparison PNG."""
    img_v1 = extract_frame_from_image(Path(v1_image_path), frame_index=frame_index)
    img_v2 = extract_frame_from_image(Path(v2_image_path), frame_index=frame_index)

    try:
        if panel_size is not None:
            panel_w, panel_h = panel_size
            img_v1 = _resize_to_fit(img_v1, panel_w, panel_h)
            img_v2 = _resize_to_fit(img_v2, panel_w, panel_h)
            left_slot_w = right_slot_w = panel_w
            body_h = panel_h
        else:
            body_h = max(img_v1.height, img_v2.height, 1)
            img_v1 = _resize_to_height(img_v1, body_h)
            img_v2 = _resize_to_height(img_v2, body_h)
            left_slot_w = img_v1.width
            right_slot_w = img_v2.width

        footer_h = _FOOTER_HEIGHT if summary_text else 0
        total_w = left_slot_w + _DIVIDER_WIDTH + right_slot_w
        total_h = _HEADER_HEIGHT + body_h + footer_h

        canvas = Image.new("RGB", (total_w, total_h), _BG_COLOR)
        draw = ImageDraw.Draw(canvas)

        # Header band and vertical divider
        draw.rectangle([0, 0, total_w, _HEADER_HEIGHT], fill=_HEADER_COLOR)
        divider_x = left_slot_w
        draw.rectangle(
            [divider_x, 0, divider_x + _DIVIDER_WIDTH - 1, total_h],
            fill=_DIVIDER_COLOR,
        )

        # Center each panel inside its slot
        left_x = (left_slot_w - img_v1.width) // 2
        left_y = _HEADER_HEIGHT + (body_h - img_v1.height) // 2
        canvas.paste(img_v1, (left_x, left_y))

        right_origin = left_slot_w + _DIVIDER_WIDTH
        right_x = right_origin + (right_slot_w - img_v2.width) // 2
        right_y = _HEADER_HEIGHT + (body_h - img_v2.height) // 2
        canvas.paste(img_v2, (right_x, right_y))

        header_font = _load_font(15)
        _draw_centered_text(
            draw,
            v1_label,
            (_PADDING, 0, left_slot_w - _PADDING, _HEADER_HEIGHT),
            header_font,
            _TEXT_COLOR,
        )
        _draw_centered_text(
            draw,
            v2_label,
            (right_origin + _PADDING, 0, total_w - _PADDING, _HEADER_HEIGHT),
            header_font,
            _TEXT_COLOR,
        )

        if summary_text:
            footer_y0 = _HEADER_HEIGHT + body_h
            draw.rectangle([0, footer_y0, total_w, total_h], fill=_HEADER_COLOR)
            footer_font = _load_font(13)
            _draw_centered_text(
                draw,
                summary_text,
                (_PADDING, footer_y0, total_w - _PADDING, total_h),
                footer_font,
                _ACCENT_COLOR,
            )

        out_path = Path(output_png_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_path, format="PNG")
        return total_w, total_h
    finally:
        img_v1.close()
        img_v2.close()
