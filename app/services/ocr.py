"""Text from an uploaded image or PDF. Scans are read with Tesseract."""
from __future__ import annotations

import io
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageOps, UnidentifiedImageError

WINDOWS_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
MIN_WIDTH = 1800  # small phone photos read far better when enlarged
MAX_PAGES = 10
Image.MAX_IMAGE_PIXELS = 60_000_000


class OCRError(RuntimeError):
    """The file cannot be read. The message is safe to show to the user."""


@dataclass(frozen=True)
class OCRResult:
    text: str
    method: str                 # text_layer | tesseract
    confidence: float | None    # mean word confidence; None for a text layer


def find_tesseract(cfg: dict[str, Any]) -> str:
    cmd = cfg["tesseract_cmd"] or shutil.which("tesseract")
    if not cmd and WINDOWS_TESSERACT.exists():
        cmd = str(WINDOWS_TESSERACT)
    if not cmd:
        raise OCRError("Tesseract is not installed")
    return cmd


def _prepare(image: Image.Image) -> Image.Image:
    grey = ImageOps.exif_transpose(image).convert("L")
    if grey.width < MIN_WIDTH:
        scale = MIN_WIDTH / grey.width
        grey = grey.resize((MIN_WIDTH, round(grey.height * scale)), Image.Resampling.LANCZOS)
    return ImageOps.autocontrast(grey, cutoff=1)


def _read_image(image: Image.Image, cfg: dict[str, Any]) -> tuple[str, list[float]]:
    pytesseract.pytesseract.tesseract_cmd = find_tesseract(cfg)
    try:
        # psm 4 keeps each printed row on one line, which label/value forms need.
        data = pytesseract.image_to_data(_prepare(image), lang=cfg["languages"], config="--psm 4",
                                         output_type=pytesseract.Output.DICT, timeout=60)
    except (pytesseract.TesseractError, RuntimeError) as exc:
        raise OCRError(f"OCR failed: {type(exc).__name__}") from exc
    lines: dict[tuple[int, int, int], list[str]] = {}
    scores = []
    for i, word in enumerate(data["text"]):
        if word.strip():
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(word)
            scores.append(float(data["conf"][i]))
    return "\n".join(" ".join(words) for words in lines.values()), scores


def read_document(content: bytes, cfg: dict[str, Any]) -> OCRResult:
    if not content.startswith(b"%PDF"):
        try:
            image = Image.open(io.BytesIO(content))
            image.load()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise OCRError("file is not a readable image or PDF") from exc
        text, scores = _read_image(image, cfg)
        return OCRResult(text, "tesseract", sum(scores) / len(scores) if scores else 0.0)

    try:
        pdf = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as exc:
        raise OCRError("PDF is damaged or password protected") from exc
    parts: list[str] = []
    scores: list[float] = []
    scanned = False
    try:
        for i in range(min(len(pdf), MAX_PAGES)):
            text = pdf[i].get_textpage().get_text_bounded().strip()
            if len(text) < cfg["min_text_layer_chars"]:
                scanned = True
                text, page_scores = _read_image(pdf[i].render(scale=cfg["pdf_dpi"] / 72).to_pil(), cfg)
                scores += page_scores
            parts.append(text)
    finally:
        pdf.close()
    confidence = (sum(scores) / len(scores) if scores else 0.0) if scanned else None
    return OCRResult("\n".join(parts).strip(), "tesseract" if scanned else "text_layer", confidence)
