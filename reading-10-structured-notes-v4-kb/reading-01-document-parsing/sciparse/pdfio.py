"""PDF access layer: Poppler invocation, tolerant `-bbox` parsing, rasterisation.

Design notes
------------
* `pdftotext -bbox` output is *not* guaranteed to be well-formed XML: a published
  journal PDF was measured to break `xml.etree.ElementTree` with a ParseError at
  line 1750.  We therefore read `<word ...>` tags with a regular expression and
  unescape entities by hand.
* Some Windows installations cannot open paths containing non-ASCII characters
  from Poppler.  It works on the development machine, but the failure mode is
  cheap to handle: on an empty/failed extraction we stage the file under a
  temporary ASCII path and retry once.
* Coordinates are PDF points with a top-left origin, matching `-bbox`.
"""
from __future__ import annotations

import html
import itertools
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

WORD_RE = re.compile(
    rb'<word xMin="(-?[\d.]+)" yMin="(-?[\d.]+)" xMax="(-?[\d.]+)" yMax="(-?[\d.]+)">(.*?)</word>',
    re.S,
)
PAGE_RE = re.compile(rb'<page width="([\d.]+)" height="([\d.]+)">')
WORD_EMPTY_RE = re.compile(
    rb'<word xMin="(-?[\d.]+)" yMin="(-?[\d.]+)" xMax="(-?[\d.]+)" yMax="(-?[\d.]+)"\s*/>'
)


@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    block: int = -1          # index of the source block when produced by a layout pass
    idx: int = -1            # global index inside the page

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    def bbox(self) -> list[float]:
        return [round(self.x0, 2), round(self.y0, 2), round(self.x1, 2), round(self.y1, 2)]


@dataclass
class Page:
    index: int                       # 1-based physical page
    width: float
    height: float
    words: list[Word] = field(default_factory=list)
    layout_text: str = ""
    source: str = "poppler-bbox"
    route: str = "text"              # text | ocr | hybrid | failed
    rotation: int = 0
    degraded: bool = False           # content is known to be incomplete
    notes: list[str] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(w.text) for w in self.words)

    def text_profile(self) -> dict:
        """Character-class profile used to detect a broken CJK text layer.

        Chinese journals typeset with an unmapped legacy font produce a text
        layer that keeps the punctuation (U+FF0C etc.) and the full-width Latin
        but drops every ideograph.  Measured on a 2024 mechanical-engineering
        paper: 69 blocks, 0 ideographs, thousands of full-width punctuation
        characters — text that looks present but carries no content.
        """
        text = "".join(w.text for w in self.words)
        cjk_ideo = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        cjk_punct = sum(1 for ch in text if ch in "，。；：、！？（）《》“”‘’")
        fullwidth = sum(1 for ch in text if "\uff01" <= ch <= "\uff5e")
        latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
        return {"chars": len(text), "cjk_ideographs": cjk_ideo, "cjk_punct": cjk_punct,
                "fullwidth": fullwidth, "latin": latin}

    @property
    def cjk_layer_broken(self) -> bool:
        prof = self.text_profile()
        cjkish = prof["cjk_ideographs"] + prof["cjk_punct"]
        return prof["cjk_punct"] >= 8 and cjkish > 0 and prof["cjk_ideographs"] / cjkish < 0.15

    @property
    def body_box(self) -> tuple[float, float, float, float]:
        if not self.words:
            return (0.0, 0.0, self.width, self.height)
        return (
            min(w.x0 for w in self.words),
            min(w.y0 for w in self.words),
            max(w.x1 for w in self.words),
            max(w.y1 for w in self.words),
        )


# --------------------------------------------------------------------------- #
# process helpers
# --------------------------------------------------------------------------- #
def which(name: str) -> str | None:
    return shutil.which(name)


def run(cmd: list[str], timeout: float = 120.0, cwd: str | None = None) -> tuple[int, bytes, bytes]:
    """Run a command and return (returncode, stdout, stderr) without raising."""
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=cwd,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, b"", f"{cmd[0]} not found".encode()
    except subprocess.TimeoutExpired:
        return 124, b"", f"{cmd[0]} timed out after {timeout}s".encode()
    except Exception as exc:  # pragma: no cover - defensive
        return 1, b"", f"{type(exc).__name__}: {exc}".encode()


def _decode(data: bytes) -> str:
    for enc in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


class PdfSource:
    """A PDF path that can be handed to Poppler, with an ASCII fallback.

    ponytail: the fallback only triggers on failure (empty or non-zero exit), so
    the common path costs nothing.  The staged copy lives in a private temp dir
    that is removed by `close()`.
    """

    def __init__(self, path: str | Path):
        self.original = Path(path).resolve()
        self.path = self.original
        self._tmp: str | None = None
        self.staged = False
        self.notes: list[str] = []

    def stage(self) -> Path:
        if self.staged:
            return self.path
        tmp = scratch_dir("sciparse-stage-")
        self._tmp = str(tmp)
        target = tmp / ("input" + (self.original.suffix or ".pdf"))
        shutil.copyfile(self.original, target)
        self.path = target
        self.staged = True
        self.notes.append("staged to ASCII temp path because Poppler could not read the original path")
        return target

    def close(self) -> None:
        if self._tmp:
            cleanup(Path(self._tmp))
            self._tmp = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


# --------------------------------------------------------------------------- #
# text extraction
# --------------------------------------------------------------------------- #
def parse_bbox_xml(payload: bytes) -> list[Page]:
    """Parse `pdftotext -bbox` output tolerantly (no XML parser)."""
    pages: list[Page] = []
    chunks = payload.split(b"<page ")[1:]
    for idx, chunk in enumerate(chunks, start=1):
        head = chunk.split(b">", 1)[0]
        m = PAGE_RE.search(b"<page " + head + b">")
        if not m:
            continue
        width, height = float(m.group(1)), float(m.group(2))
        page = Page(index=idx, width=width, height=height)
        for wm in WORD_RE.finditer(chunk):
            text = html.unescape(wm.group(5).decode("utf-8", "replace"))
            text = text.replace("\u00a0", " ")
            if text == "":
                continue
            page.words.append(
                Word(text=text, x0=float(wm.group(1)), y0=float(wm.group(2)),
                     x1=float(wm.group(3)), y1=float(wm.group(4)), idx=len(page.words))
            )
        for em in WORD_EMPTY_RE.finditer(chunk):
            # zero-width word: keep the box, no text (used for spacing evidence)
            continue
        pages.append(page)
    return pages


def extract_pages(src: PdfSource, first: int | None = None, last: int | None = None,
                  timeout: float = 180.0) -> tuple[list[Page], str]:
    """Return pages with word boxes.  Falls back to an ASCII staging copy once."""
    cmd = ["pdftotext", "-bbox", "-enc", "UTF-8"]
    if first:
        cmd += ["-f", str(first)]
    if last:
        cmd += ["-l", str(last)]
    cmd += [str(src.path), "-"]
    rc, out, err = run(cmd, timeout=timeout)
    pages = parse_bbox_xml(out) if rc == 0 and out.strip() else []
    if not pages:
        err_text = _decode(err)
        src.notes.append(f"pdftotext -bbox failed (rc={rc}): {err_text[:200]}")
        src.stage()
        cmd[-2] = str(src.path)
        rc, out, err = run(cmd, timeout=timeout)
        pages = parse_bbox_xml(out) if rc == 0 and out.strip() else []
    for p in pages:
        p.source = "poppler-bbox"
    return pages, _decode(err)


def extract_layout_text(src: PdfSource, timeout: float = 180.0) -> list[str]:
    """`pdftotext -layout` page texts, used as an independent second path."""
    rc, out, err = run(["pdftotext", "-layout", "-enc", "UTF-8", str(src.path), "-"], timeout=timeout)
    if rc != 0 or not out.strip():
        return []
    text = _decode(out)
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


# --------------------------------------------------------------------------- #
# raster
# --------------------------------------------------------------------------- #
_SCRATCH_CACHE: Path | None = None
_COUNTER = itertools.count(1)


def mktemp_dir(base: Path, prefix: str = "sciparse-") -> Path:
    """Create a uniquely named scratch directory.

    `tempfile.mkdtemp` is deliberately not used: it creates the directory with
    mode 0700, and under the sandboxed Windows runtime used here that security
    descriptor made every later write (from Python *and* from the `pdftoppm`
    child) fail with EACCES, even inside the writable workspace.  Creating the
    directory with `Path.mkdir` (mode 0777 & umask) is accepted.
    """
    base = Path(base)
    for _ in range(200):
        cand = base / f"{prefix}{os.getpid()}-{next(_COUNTER)}"
        try:
            cand.mkdir(parents=False, exist_ok=False)
            return cand
        except FileExistsError:
            continue
    raise RuntimeError(f"could not create a scratch directory under {base}")


def _try_scratch(base: Path) -> Path | None:
    d = None
    try:
        d = mktemp_dir(base, "probe-")
        probe = d / "probe.txt"
        probe.write_bytes(b"x")
        probe.unlink()
        list(d.iterdir())          # listing is denied in some sandboxes even when writing works
        return d
    except Exception:
        if d is not None:
            cleanup(d)
        return None


def scratch_dir(prefix: str = "sciparse-", prefer: Path | None = None) -> Path:
    """A writable scratch directory, verified before use."""
    global _SCRATCH_CACHE
    if _SCRATCH_CACHE is not None:
        d = _try_scratch(_SCRATCH_CACHE)
        if d is not None:
            cleanup(d)
            return mktemp_dir(_SCRATCH_CACHE, prefix)
        _SCRATCH_CACHE = None
    cands: list[Path] = []
    if os.environ.get("SCIPARSE_TMPDIR"):
        cands.append(Path(os.environ["SCIPARSE_TMPDIR"]))
    if prefer is not None:
        cands += [Path(prefer), Path(prefer) / ".sciparse-tmp"]
    cands += [Path.cwd() / ".sciparse-tmp", Path.cwd(), Path(tempfile.gettempdir())]
    for base in cands:
        try:
            base.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        if not base.is_dir():
            continue
        d = _try_scratch(base)
        if d is not None:
            cleanup(d)
            _SCRATCH_CACHE = base
            return mktemp_dir(base, prefix)
    raise RuntimeError("no writable scratch directory found")


def cleanup(path: Path | None) -> None:
    if path is None:
        return
    try:
        shutil.rmtree(str(path), ignore_errors=True)
    except Exception:
        pass


def render_page(src: PdfSource, page: int, dpi: int = 150, timeout: float = 180.0,
                tmpdir: Path | None = None):
    """Render one page to a greyscale numpy array.  Returns (array, dpi) or (None, dpi)."""
    try:
        import numpy as np
    except Exception:  # pragma: no cover
        return None, dpi
    td = scratch_dir("sciparse-render-", prefer=tmpdir)
    try:
        stem = td / "p"
        rc, _, _ = run(
            ["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(dpi), "-gray", "-singlefile",
             str(src.path), str(stem)],
            timeout=timeout,
        )
        if rc != 0:
            return None, dpi
        for cand in (Path(str(stem) + ".pgm"), Path(str(stem) + ".pbm"), Path(str(stem) + ".png")):
            if cand.exists():
                try:
                    from PIL import Image
                    img = Image.open(cand).convert("L")
                    return np.asarray(img, dtype=np.uint8), dpi
                except Exception:
                    return None, dpi
        return None, dpi
    finally:
        cleanup(td)


def page_count(src: PdfSource) -> int:
    rc, out, _ = run(["pdftotext", "-f", "1", "-l", "1", "-enc", "UTF-8", str(src.path), "-"], timeout=60)
    if rc == 0 and out.strip():
        # poppler always ends a page with a form feed; the count needs a full pass
        pass
    pages, _ = extract_pages(src, timeout=240.0)
    return len(pages)
