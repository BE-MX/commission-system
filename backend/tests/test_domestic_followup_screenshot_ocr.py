"""Pure local tests: no application boot, database, remote OCR or real chat fixtures."""
from io import BytesIO
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from app.domestic_followup import screenshot_ocr as ocr


def image_bytes(size=(376, 200), mode="RGB", color="white"):
    stream = BytesIO()
    Image.new(mode, size, color).save(stream, format="PNG")
    return stream.getvalue()


def row(text="保留文字", y=20, x=30):
    return ([[x,y], [x+90,y], [x+90,y+20], [x,y+20]], text, .98)


class ScreenshotOCRTests(unittest.TestCase):
    def test_native_tiles_and_call_bound(self):
        self.assertEqual(len(ocr._tile_starts(18006)), 14)
        self.assertEqual(ocr._tile_starts(1440), [0])
        self.assertLessEqual(len(ocr._tile_starts(ocr.MAX_HEIGHT)), 32)
        observed = []
        def engine(image, **kwargs):
            observed.append(image.shape)
            return [row()], None
        with patch.object(ocr, "_get_engine", return_value=engine):
            result = ocr.inspect_screenshot(image_bytes((376, 3000)))
        self.assertEqual(observed, [(1440,376,3), (1440,376,3), (440,376,3)])
        self.assertEqual(len(result.text.splitlines()), 3)

    def test_overlap_deduplicated_but_repeated_messages_retained(self):
        calls = iter([([row(y=1330), row(y=1400)], None), ([row(y=50), row(y=120), row(y=220)],None)])
        with patch.object(ocr, "_get_engine", return_value=lambda *a, **k: next(calls)):
            result = ocr.inspect_screenshot(image_bytes((376, 2000)))
        self.assertEqual(len(result.text.splitlines()), 3)

    def test_partial_failure_retains_overlap_and_reports(self):
        def engine(image, **kwargs):
            if image.shape[0] == 1440:
                raise RuntimeError("private error content")
            return [row(y=20)], None
        with patch.object(ocr, "_get_engine", return_value=engine), self.assertLogs(ocr.logger) as logs:
            result = ocr.inspect_screenshot(image_bytes((376, 1500)))
        self.assertIn("保留文字", result.text)
        self.assertIn("1个", result.unreadable_note)
        self.assertNotIn("private error content", "".join(logs.output))

    def test_exif_transpose_before_ocr(self):
        stream = BytesIO()
        image = Image.new("RGB", (80,120), "white")
        exif = image.getexif()
        exif[274] = 6
        image.save(stream, format="JPEG", exif=exif)
        observed = []
        def engine(image, **kwargs):
            observed.append(image.shape)
            return None,None
        with patch.object(ocr, "_get_engine", return_value=engine):
            ocr.inspect_screenshot(stream.getvalue())
        self.assertEqual(observed, [(80,120,3)])

    def test_no_text_has_note(self):
        with patch.object(ocr, "_get_engine", return_value=lambda *a, **k: (None,None)):
            result = ocr.inspect_screenshot(image_bytes())
        self.assertEqual(result.text, "")
        self.assertTrue(result.unreadable_note)

    def test_limits_and_decode_validation(self):
        for dimensions in [(0, 10), (4097,1), (1,40001), (2000,21000)]:
            with self.assertRaises(ValueError):
                ocr.validate_dimensions(*dimensions)
        with self.assertRaises(ValueError):
            ocr.inspect_screenshot(b"invalid")
        with self.assertRaises(ValueError):
            ocr.inspect_screenshot(image_bytes((4097,1)))

    def test_transparent_pixels_are_matted_white_and_bgr(self):
        seen = []
        def engine(image, **kwargs):
            seen.append(image[0,0].tolist())
            return None,None
        with patch.object(ocr, "_get_engine", return_value=engine):
            ocr.inspect_screenshot(image_bytes(mode="RGBA", color=(255,0,0,0)))
            ocr.inspect_screenshot(image_bytes(color=(255,0,0)))
        self.assertEqual(seen, [[255,255,255], [0,0,255]])

    def test_non_chat_landscape_never_invents_speaker(self):
        with patch.object(ocr, "_get_engine", return_value=lambda *a, **k: ([row()],None)):
            result = ocr.inspect_screenshot(image_bytes((1000,400)))
        self.assertIn("[未确定归属] 保留文字", result.text)

    def test_clear_bubbles_and_uncertain_emoji(self):
        rgb = np.full((400,376,3),250,dtype=np.uint8)
        rgb[20:80, 120:330] = [157,242,159]
        rgb[100:160, 55:230] = [238,238,240]
        regions = ocr._bubble_regions(rgb)
        self.assertEqual(ocr._speaker(row(x=150,y=30)[0],regions), "右侧消息")
        self.assertEqual(ocr._speaker(row(x=60,y=110)[0],regions), "左侧消息")
        self.assertEqual(ocr._speaker(row(x=60,y=250)[0],regions), "未确定归属")
        self.assertEqual(ocr._clear_embedded_chats(rgb), [])

    def test_nested_media_filter_is_applied_to_ocr_lines(self):
        rgb = np.full((500,376,3),250,dtype=np.uint8)
        rgb[40:300,160:280] = [238,238,240]
        rgb[80:90,210:270] = [157,242,159]
        rgb[120:130,200:270] = [157,242,159]
        stream = BytesIO()
        Image.fromarray(rgb).save(stream,format="PNG")
        with patch.object(ocr, "_get_engine", return_value=lambda *a, **k: ([row("主聊天",y=350), row("图片内文字",x=170,y=150)],None)):
            result = ocr.inspect_screenshot(stream.getvalue())
        self.assertIn("主聊天", result.text)
        self.assertNotIn("图片内文字", result.text)

    def test_only_clear_nested_chat_is_excluded(self):
        rgb = np.full((500,376,3),250,dtype=np.uint8)
        rgb[40:300, 160:280] = 255
        rgb[80:90, 210:270] = [157,242,159]
        rgb[120:130, 200:270] = [157,242,159]
        regions = ocr._clear_embedded_chats(rgb)
        self.assertEqual(ocr._speaker(row(x=170,y=150)[0], regions), "图片内嵌聊天")
        rgb[40:300, 160:280] = [238,238,240]
        rgb[80:90, 210:270] = [157,242,159]
        rgb[120:130, 200:270] = [157,242,159]
        self.assertTrue(ocr._clear_embedded_chats(rgb))
        # A green emoji in a large ordinary bubble is not miniature chat.
        rgb[40:300,160:280] = [238,238,240]
        rgb[100:130,200:230] = [157,242,159]
        self.assertEqual(ocr._clear_embedded_chats(rgb), [])
        # An isolated sticker or photograph is not silently discarded.
        rgb[40:300,160:280] = [120,140,180]
        self.assertEqual(ocr._clear_embedded_chats(rgb), [])


if __name__ == "__main__":
    unittest.main()
