"""Local CPU recognition and transcript formatting for follow-up screenshots."""
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
import logging
from threading import Lock

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)
TILE_HEIGHT = 1440
TILE_OVERLAP = 160
MAX_WIDTH = 4096
MAX_HEIGHT = 40000
MAX_PIXELS = 40_000_000
_ENGINE_LOCK = Lock()


@dataclass(frozen=True)
class ScreenshotInspection:
    text: str
    unreadable_note: str | None = None


def validate_dimensions(width: int, height: int) -> None:
    if width < 1 or height < 1:
        raise ValueError("截图尺寸无效，请重新选择图片")
    if width > MAX_WIDTH or height > MAX_HEIGHT or width * height > MAX_PIXELS:
        raise ValueError("截图过大，请分成宽度不超过4096、高度不超过40000像素且总像素不超过4000万的图片")


@lru_cache(maxsize=1)
def _get_engine():
    from rapidocr_onnxruntime import RapidOCR
    # The packaged models run on CPU; limit worker contention on the web host.
    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1, max_side_len=MAX_WIDTH)


def _tile_starts(height: int) -> list[int]:
    starts = [0]
    while starts[-1] + TILE_HEIGHT < height:
        starts.append(starts[-1] + TILE_HEIGHT - TILE_OVERLAP)
    return starts


def _bubble_regions(rgb: np.ndarray):
    """Find only flat, bounded green/neutral regions, not text inferred from x position."""
    import cv2
    r, g, b = (rgb[:, :, i].astype(np.int16) for i in range(3))
    green = ((g > 155) & (g - r > 18) & (g - b > 35)).astype(np.uint8)
    white = ((((r >= 230) & (r <= 245)) | (r >= 253)) & (abs(r-g) < 8) & (abs(r-b) < 8)).astype(np.uint8)
    regions = []
    height, width = green.shape
    for mask, side in ((green, "右侧消息"), (white, "左侧消息")):
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        for index in range(1, count):
            x, y, w, h, area = stats[index]
            # Reject document canvases, tiny emoji strokes, avatars and edge crops.
            if w < 28 or h < 18 or area < w * h * .45 or w > width * .88:
                continue
            if x < width * .06 or x + w > width * .94:
                continue
            if side == "右侧消息" and x + w < width * .55:
                continue
            if side == "左侧消息" and x > width * .45:
                continue
            regions.append((int(x), int(y), int(x+w), int(y+h), side))
    # White rectangles alone are equally likely to be a non-chat application.
    if not any(region[4] == "右侧消息" for region in regions):
        return []
    return regions


def _clear_embedded_chats(rgb: np.ndarray):
    """Exclude only neutral rectangular media containing its own small green chat.

    Ordinary emoji, photographs and uncertain media are deliberately retained.
    """
    import cv2
    channels = rgb.astype(np.int16)
    low, high = channels.min(axis=2), channels.max(axis=2)
    white = (((low >= 225) & (high <= 245) & (high-low < 8)) | (low >= 253)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    regions = []
    width = rgb.shape[1]
    for x, y, w, h, area in stats[1:]:
        if w < width*.18 or w > width*.7 or h < 80 or h < w*.8 or area < w*h*.45:
            continue
        crop = rgb[y:y+h, x:x+w].astype(np.int16)
        green = (crop[:,:,1] > 155) & (crop[:,:,1]-crop[:,:,0] > 18) & (crop[:,:,1]-crop[:,:,2] > 35)
        _, _, inner_stats, _ = cv2.connectedComponentsWithStats(green.astype(np.uint8), 8)
        miniature_bubbles = [
            (gy, gh) for gx, gy, gw, gh, ga in inner_stats[1:]
            if gw >= w*.2 and 3 <= gh <= h*.15 and gw >= gh*2 and ga >= gw*gh*.6
        ]
        if len(miniature_bubbles) >= 2 and green.mean() > .015:
            regions.append((int(x), int(y), int(x+w), int(y+h), "图片内嵌聊天"))
    return regions


def _speaker(box, regions) -> str:
    xs, ys = zip(*box)
    cx, cy = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
    for x1, y1, x2, y2, label in regions:
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            return label
    return "未确定归属"


def inspect_screenshot(content: bytes) -> ScreenshotInspection:
    try:
        with Image.open(BytesIO(content)) as source:
            validate_dimensions(*source.size)
            image = ImageOps.exif_transpose(source)
            validate_dimensions(*image.size)
            if image.mode == "RGBA" or "transparency" in image.info:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = image.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取截图，请使用有效的PNG、JPEG或WebP图片") from exc

    lines = []
    failures = 0
    starts = _tile_starts(image.height)
    for index, top in enumerate(starts):
        bottom = min(top + TILE_HEIGHT, image.height)
        rgb = np.asarray(image.crop((0, top, image.width, bottom)))
        regions = _bubble_regions(rgb)
        embedded = _clear_embedded_chats(rgb)
        try:
            # One engine is shared; ONNX and RapidOCR retain mutable call state.
            with _ENGINE_LOCK:
                result, _ = _get_engine()(rgb[:, :, ::-1].copy())
        except Exception:
            # Do not log exceptions: third-party errors may include input material.
            logger.warning("Local screenshot OCR tile failed (tile %s/%s)", index+1, len(starts))
            print(f"Local screenshot OCR tile failed (tile {index+1}/{len(starts)})", flush=True)
            failures += 1
            continue
        for box, text, _score in result or []:
            text = str(text).strip()
            if not text:
                continue
            if _speaker(box, embedded) == "图片内嵌聊天":
                continue
            cy = sum(float(point[1]) for point in box)/len(box)
            # Keep both overlap observations, then deduplicate by text and geometry.
            # A neighboring tile failure must not remove otherwise readable lines.
            absolute_box = [(float(x), float(y)+top) for x, y in box]
            lines.append((top+cy, min(float(p[0]) for p in box), text, _speaker(box, regions), absolute_box))
    lines.sort(key=lambda line: (round(line[0]/8), line[1]))
    unique = []
    for line in lines:
        y, x, text, speaker, box = line
        if any(prev[2] == text and abs(prev[0]-y) < max(10, (max(p[1] for p in box)-min(p[1] for p in box))*.65) and abs(prev[1]-x) < 20 for prev in unique[-15:]):
            continue
        unique.append(line)
    output = "\n".join(f"[{line[3]}] {line[2]}" for line in unique)
    note = f"有{failures}个截图分块未能识别，请核对原图并补充遗漏内容。" if failures else None
    if not output:
        note = "未识别到可用文字，请核对原图或手动补充内容。" + (note or "")
    return ScreenshotInspection(output, note)
