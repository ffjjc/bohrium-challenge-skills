"""Optional OCR backends, used only for pages whose text layer is missing.

No OCR engine is bundled with the skill and none is assumed to exist.  The
adapters probe for what is installed (`tesseract` CLI, `pytesseract`,
`ocrmypdf`) and report their absence; in that case a page without a text layer is
marked `failed` with a reason rather than being filled with invented text.

Only the pages routed to OCR are rasterised, at a resolution the caller chooses,
and the deskew angle is estimated from the same projection-variance criterion
used by the diagnostics stage.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .pdfio import Word, run, scratch_dir, cleanup


def probe_ocr() -> dict:
    caps = {"available": False, "adapter": None, "detail": []}
    exe = shutil.which("tesseract")
    if exe:
        rc, out, err = run([exe, "--version"], timeout=20)
        ver = (out or err).decode("utf-8", "replace").splitlines()[0] if (out or err) else ""
        caps.update(available=True, adapter="tesseract-cli", detail=[ver.strip()])
    else:
        try:
            import pytesseract  # noqa: F401
            caps.update(available=True, adapter="pytesseract", detail=["python module"])
        except Exception:
            caps["detail"].append("tesseract CLI not found")
    if shutil.which("ocrmypdf"):
        caps["detail"].append("ocrmypdf present")
    langs = os.environ.get("SCIPARSE_OCR_LANG", "eng")
    caps["lang"] = langs
    return caps


def estimate_skew(img, max_deg: float = 5.0, step: float = 0.5) -> float:
    """Skew in degrees from the angle that maximises projection variance."""
    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return 0.0
    if img is None:
        return 0.0
    h, w = img.shape
    scale = min(1.0, 700.0 / max(1, w))
    small = Image.fromarray(img).resize((max(1, int(w * scale)), max(1, int(h * scale))))
    dark = np.asarray(small) < 170
    best, best_score = 0.0, -1.0
    angle = -max_deg
    while angle <= max_deg + 1e-6:
        rot = Image.fromarray(img).rotate(angle, resample=Image.BILINEAR, fillcolor=255)
        rot_small = rot.resize(small.size)
        prof = (np.asarray(rot_small) < 170).sum(axis=1).astype(float)
        score = float(prof.var())
        if score > best_score:
            best, best_score = angle, score
        angle += step
    return round(best, 2)


def _parse_tsv(tsv: str, dpi: float, page_w: float, page_h: float) -> list[Word]:
    scale = 72.0 / dpi
    words: list[Word] = []
    for line in tsv.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 12 or parts[0] != "5":
            continue
        try:
            left, top, width, height = (float(parts[6]), float(parts[7]),
                                        float(parts[8]), float(parts[9]))
            conf = float(parts[10])
        except ValueError:
            continue
        text = parts[11].strip()
        if not text or conf < 40:
            continue
        x0, y0 = left * scale, top * scale
        words.append(Word(text=text, x0=x0, y0=y0, x1=x0 + width * scale, y1=y0 + height * scale))
    return words


def ocr_page(src, page: int, dpi: int = 200, tmpdir: Path | None = None) -> dict | None:
    caps = probe_ocr()
    if not caps["available"]:
        return None
    from .pdfio import render_page
    img, used = render_page(src, page, dpi=dpi, tmpdir=tmpdir)
    if img is None:
        return None
    angle = estimate_skew(img)
    td = scratch_dir("sciparse-ocr-", prefer=tmpdir)
    try:
        try:
            from PIL import Image
            im = Image.fromarray(img)
            if abs(angle) >= 0.5:
                im = im.rotate(angle, resample=Image.BILINEAR, fillcolor=255)
            png = td / "page.png"
            im.save(png)
        except Exception:
            return None
        tsv = td / "page.tsv"
        rc, out, err = run(["tesseract", str(png), str(tsv.with_suffix("")), "-l", caps.get("lang", "eng"),
                            "--psm", "3", "tsv"], timeout=180)
        if rc != 0 or not tsv.exists():
            return None
        text = tsv.read_text(encoding="utf-8", errors="replace")
        words = _parse_tsv(text, dpi, 595.0, 842.0)
        return {"adapter": caps["adapter"], "words": words, "skew": angle, "dpi": dpi}
    finally:
        cleanup(td)
