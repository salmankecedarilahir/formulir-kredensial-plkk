"""Checks on rendered pages, independent of ReportLab style implementation."""
import pypdfium2 as pdfium
from PIL import ImageChops


def assert_monochrome(test, content):
    with pdfium.PdfDocument(content) as document:
        for number, page in enumerate(document, 1):
            bitmap = page.render(scale=0.6)
            image = bitmap.to_pil().convert("RGB")
            red, green, blue = image.split()
            test.assertIsNone(ImageChops.difference(red, green).getbbox(), f"Colored page {number}")
            test.assertIsNone(ImageChops.difference(green, blue).getbbox(), f"Colored page {number}")
            bitmap.close()
            page.close()
