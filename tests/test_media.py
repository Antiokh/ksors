import io
import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from PIL import Image
from media import convert, prepare


def encoded(image, fmt, **kwargs):
    stream = io.BytesIO()
    image.save(stream, format=fmt, **kwargs)
    return stream.getvalue()


class MediaTests(unittest.TestCase):
    def test_jpeg_orientation_and_resize(self):
        image = Image.effect_noise((1200, 600), 80).convert("RGB")
        exif = Image.Exif()
        exif[274] = 6
        data = encoded(image, "JPEG", quality=98, exif=exif)
        result, reason = convert(data, max_side=300)
        self.assertEqual(reason, "webp")
        with Image.open(io.BytesIO(result)) as output:
            self.assertEqual(output.size, (150, 300))
            self.assertEqual(output.format, "WEBP")
            self.assertNotIn(274, output.getexif())

    def test_default_photo_size(self):
        image = Image.effect_noise((1600, 800), 80).convert("RGB")
        result, reason = convert(encoded(image, "JPEG", quality=98))
        self.assertEqual(reason, "webp")
        with Image.open(io.BytesIO(result)) as output:
            self.assertEqual(output.size, (1000, 500))

    def test_lossless_alpha(self):
        image = Image.new("RGBA", (600, 600), (200, 40, 20, 128))
        data = encoded(image, "PNG", compress_level=0)
        result, reason = convert(data)
        self.assertEqual(reason, "webp")
        with Image.open(io.BytesIO(result)) as output:
            self.assertEqual(output.getpixel((0, 0)), (200, 40, 20, 128))
            self.assertEqual(output.size, image.size)

    def test_animation_preserved(self):
        data = encoded(Image.new("RGB", (16, 16), "red"), "GIF", save_all=True,
                       append_images=[Image.new("RGB", (16, 16), "blue")])
        self.assertEqual(convert(data), (None, "multiframe"))

    def test_prepare_deduplicates_and_preserves_originals(self):
        with tempfile.TemporaryDirectory() as root:
            snapshot = Path(root) / "current"
            (snapshot / "media").mkdir(parents=True)
            ids = [str(uuid4()), str(uuid4())]
            data = encoded(Image.new("RGB", (300, 300), "red"), "PNG", compress_level=0)
            for ident in ids:
                (snapshot / "media" / ident).write_bytes(data)
            (snapshot / "directus_files.json").write_text(json.dumps([
                {"id": ident, "type": "image/png", "filename_download": "test.png"} for ident in ids
            ]))
            out = Path(root) / "optimized"
            self.assertEqual(prepare(snapshot, out), 0)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["converted"], 2)
            self.assertEqual(len(list(out.glob("*.webp"))), 1)
            self.assertEqual((snapshot / "media" / ids[0]).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
