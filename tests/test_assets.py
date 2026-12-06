"""Tests for image dimensions (scripts/build.py) and SVG rejection (scripts/content.py). Standard library only:

    python3 -m unittest discover -s tests
"""
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from build import ASSET_REF, image_size  # noqa: E402
from content import check_svg  # noqa: E402


def png(w, h):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))


def riff(chunk, payload):
    body = b"WEBP" + chunk + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


class ImageSizeTest(unittest.TestCase):
    def test_png(self):
        self.assertEqual(image_size(png(2080, 1360)), (2080, 1360))

    def test_gif(self):
        self.assertEqual(image_size(b"GIF89a" + struct.pack("<HH", 320, 200) + b"\x00" * 20), (320, 200))

    def test_webp_lossy(self):
        frame = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", 1280, 860)
        self.assertEqual(image_size(riff(b"VP8 ", frame)[:30]), (1280, 860))

    def test_webp_lossless(self):
        bits = (800 - 1) | ((1200 - 1) << 14)
        self.assertEqual(image_size(riff(b"VP8L", b"\x2f" + struct.pack("<I", bits))[:30]), (800, 1200))

    def test_webp_extended(self):
        payload = b"\x10\x00\x00\x00" + (1559).to_bytes(3, "little") + (999).to_bytes(3, "little")
        self.assertEqual(image_size(riff(b"VP8X", payload)[:30]), (1560, 1000))

    def test_unknown(self):
        self.assertIsNone(image_size(b"\xff\xd8\xff\xe0" + b"\x00" * 26))  # JPEG: not read
        self.assertIsNone(image_size(b""))
        self.assertIsNone(image_size(b"\x89PNG\r\n\x1a\n"))  # truncated


class AssetRefTest(unittest.TestCase):
    def test_refs(self):
        text = ('<img src="/assets/pt/a-dark.webp"> "screenshot": ["https://menew.pururucos.com.br/assets/b-dark.png"] '
                '<link href="/assets/site.0123abcd.css"> poster="/assets/v.jpg"')
        self.assertEqual(ASSET_REF.findall(text),
                         ["/assets/pt/a-dark.webp", "/assets/b-dark.png", "/assets/site.0123abcd.css", "/assets/v.jpg"])


class CheckSvgTest(unittest.TestCase):
    def test_clean(self):
        for svg in ('<svg xmlns="http://www.w3.org/2000/svg" version="1.1" viewBox="0 0 24 24"><path d="M0 0h24"/></svg>',
                    '<svg contentScriptType="text/ecmascript" font-family="x"><style>.a{fill:red}</style><text>click on it</text></svg>'):
            self.assertIsNone(check_svg(svg), svg)

    def test_rejected(self):
        for svg in ('<svg><script>alert(1)</script></svg>',
                    '<svg><SCRIPT href="x.js"/></svg>',
                    '<svg onload="alert(1)"></svg>',
                    '<svg><rect onClick = "x()"/></svg>',
                    '<svg><a href="javascript:alert(1)"><text>x</text></a></svg>',
                    '<svg><foreignObject><div>x</div></foreignObject></svg>'):
            self.assertIsNotNone(check_svg(svg), svg)


if __name__ == "__main__":
    unittest.main()
