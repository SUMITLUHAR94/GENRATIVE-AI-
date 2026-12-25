"""High-quality Markdown-to-PDF exporter for SDA: Study & Discovery AI.

Features:
- Bundled Google Noto variable fonts (Latin, Gujarati, Devanagari/Hindi/Marathi)
  with full HarfBuzz (raqm) complex-script shaping — zero tofu boxes on Linux/Cloud Run.
- Mixed-script run rendering with true inline **bold** styling.
- Ember Compass crimson-gold header banner with crisp rounded SDA logo.
- Soft, blurred, light translucent SDA logo watermark centered behind every page.
- Branded footer on every page with SDA logo, name, and page count.
- Fast vector PDF path for pure WinAnsi/English notes (searchable + tiny) and
  optimized 150 DPI JPEG-compressed PDF pages for Unicode/multilingual notes.
"""

from __future__ import annotations

import functools
import io
import os
import re
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from utils.helpers import sanitize_filename

PAGE_WIDTH = 595.0   # A4 portrait width (pt)
PAGE_HEIGHT = 842.0  # A4 portrait height (pt)
MARGIN_X = 42.0
CONTENT_WIDTH = PAGE_WIDTH - (MARGIN_X * 2)
BOTTOM_MARGIN = 68.0

_BASE_DIR = Path(__file__).resolve().parent.parent
_FONTS_DIR = _BASE_DIR / "assets" / "fonts"
_LOGO_PATH = _BASE_DIR / "static" / "icon-192.png"

UNICODE_ASCII_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u2192": "->",
        "\u2190": "<-",
        "\u2264": "<=",
        "\u2265": ">=",
        "\u2260": "!=",
        "\u2248": "~",
        "\u00d7": "x",
        "\u00f7": "/",
    }
)


def _normalize_for_pdf(text: str) -> str:
    """Normalize punctuation and strip unsupported glyphs for WinAnsi PDF fonts."""
    cleaned = (text or "").translate(UNICODE_ASCII_MAP)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.encode("cp1252", errors="ignore").decode("cp1252")


def _pdf_literal(text: str) -> bytes:
    """Encode text as an escaped PDF WinAnsi literal string."""
    encoded = _normalize_for_pdf(text).encode("cp1252", errors="ignore")
    escaped = encoded.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"(" + escaped + b")"


def _strip_non_bold_markdown(text: str) -> str:
    """Strip inline backticks and single-asterisk italics while keeping **bold** pairs."""
    out = re.sub(r"`([^`]+)`", r"\1", text or "")
    out = re.sub(r"(?<!\*)\*(?!\*)([^*]+?)(?<!\*)\*(?!\*)", r"\1", out)
    return out


# ----------------------------------------------------------------------
# Cached SDA logo & blurred background watermark assets
# ----------------------------------------------------------------------
@functools.lru_cache(maxsize=4)
def _load_rounded_logo_rgba(size: int):
    from PIL import Image, ImageDraw

    if not _LOGO_PATH.exists():
        return None
    raw = Image.open(_LOGO_PATH).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    radius = max(4, int(size * 0.22))
    mdraw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(raw, (0, 0), mask)
    return out


@functools.lru_cache(maxsize=2)
def _load_watermark_rgba(size: int = 440):
    """Create a soft, blurred, translucent SDA logo watermark for page backgrounds."""
    from PIL import Image, ImageFilter

    base = _load_rounded_logo_rgba(size)
    if base is None:
        return None
    blurred = base.filter(ImageFilter.GaussianBlur(radius=2.2))
    r, g, b, a = blurred.split()
    soft_a = a.point(lambda px: int(px * 0.085))
    return Image.merge("RGBA", (r, g, b, soft_a))


@functools.lru_cache(maxsize=2)
def _jpeg_xobject_bytes(kind: str) -> tuple[bytes, int, int] | None:
    """Return (jpeg_bytes, w, h) for vector PDF logo/watermark embedding."""
    try:
        from PIL import Image
    except ImportError:
        return None
    if kind == "logo":
        src = _load_rounded_logo_rgba(96)
        if src is None:
            return None
        bg = Image.new("RGB", src.size, (143, 23, 31))
        bg.paste(src, (0, 0), src)
    elif kind == "footer_logo":
        src = _load_rounded_logo_rgba(64)
        if src is None:
            return None
        bg = Image.new("RGB", src.size, (255, 255, 255))
        bg.paste(src, (0, 0), src)
    elif kind == "watermark":
        src = _load_watermark_rgba(320)
        if src is None:
            return None
        bg = Image.new("RGB", src.size, (255, 255, 255))
        bg.paste(src, (0, 0), src)
    else:
        return None
    buf = io.BytesIO()
    bg.save(buf, format="JPEG", quality=88)
    return buf.getvalue(), bg.width, bg.height


# ----------------------------------------------------------------------
# Vector WinAnsi PDF builder (fast, searchable English/Latin summaries)
# ----------------------------------------------------------------------
def _build_word_atoms(text: str, default_bold: bool) -> list[list[tuple[str, bool]]]:
    clean_src = _strip_non_bold_markdown(text).strip()
    if not clean_src:
        return []
    atoms: list[list[tuple[str, bool]]] = [[]]
    for seg in re.split(r"(\*\*[^*]+\*\*)", clean_src):
        if not seg:
            continue
        is_bold = default_bold
        inner = seg
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            is_bold = True
            inner = seg[2:-2]
        for part in re.split(r"(\s+)", inner):
            if not part:
                continue
            if part.isspace():
                if atoms[-1]:
                    atoms.append([])
                continue
            norm = _normalize_for_pdf(part).strip()
            if norm:
                atoms[-1].append((norm, is_bold))
    return [a for a in atoms if a]


def _coalesce_line_atoms(atoms: list[list[tuple[str, bool]]]) -> list[tuple[str, bool]]:
    runs: list[tuple[str, bool]] = []
    for idx, atom in enumerate(atoms):
        if idx > 0 and runs:
            runs[-1] = (runs[-1][0] + " ", runs[-1][1])
        for frag, is_bold in atom:
            if runs and runs[-1][1] == is_bold:
                runs[-1] = (runs[-1][0] + frag, is_bold)
            else:
                runs.append((frag, is_bold))
    return runs


def _wrap_styled_text(text: str, max_chars: int, default_bold: bool = False) -> list[list[tuple[str, bool]]]:
    atoms = _build_word_atoms(text, default_bold=default_bold)
    if not atoms:
        return []
    lines: list[list[tuple[str, bool]]] = []
    current_atoms: list[list[tuple[str, bool]]] = []
    current_len = 0
    for atom in atoms:
        atom_len = sum(len(frag) for frag, _ in atom)
        if atom_len > max_chars and not current_atoms:
            flat = "".join(frag for frag, _ in atom)
            atom_bold = atom[0][1]
            for i in range(0, len(flat), max_chars):
                lines.append([(flat[i : i + max_chars], atom_bold)])
            continue
        added_len = atom_len + (1 if current_atoms else 0)
        if current_atoms and current_len + added_len > max_chars:
            lines.append(_coalesce_line_atoms(current_atoms))
            current_atoms = [atom]
            current_len = atom_len
        else:
            current_atoms.append(atom)
            current_len += added_len
    if current_atoms:
        lines.append(_coalesce_line_atoms(current_atoms))
    return lines


def _text_cmd(x: float, y: float, runs: Iterable[tuple[str, bool]], font_size: float, rgb: tuple[float, float, float]) -> bytes:
    parts = [
        b"BT ",
        f"{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg ".encode("ascii"),
        f"1 0 0 1 {x:.2f} {y:.2f} Tm ".encode("ascii"),
    ]
    for txt, is_bold in runs:
        font_tag = "/F2" if is_bold else "/F1"
        parts.append(f"{font_tag} {font_size:.1f} Tf ".encode("ascii"))
        parts.append(_pdf_literal(txt))
        parts.append(b" Tj ")
    parts.append(b"ET\n")
    return b"".join(parts)


class _PDFPageBuilder:
    """Builds Ember Compass branded vector A4 pages with logo watermark & footer."""

    def __init__(self, header_title: str, header_meta: str, has_images: bool = False) -> None:
        self.pages: list[list[bytes]] = []
        self.current: list[bytes] = []
        self.has_images = has_images
        self.y = PAGE_HEIGHT - 54.0
        self._draw_watermark()
        self._start_first_page(header_title, header_meta)

    def _draw_watermark(self) -> None:
        if self.has_images:
            wm_size = 240.0
            wx = (PAGE_WIDTH - wm_size) / 2.0
            wy = (PAGE_HEIGHT - wm_size) / 2.0
            self.current.append(
                f"q {wm_size:.1f} 0 0 {wm_size:.1f} {wx:.1f} {wy:.1f} cm /ImWM Do Q\n".encode("ascii")
            )

    def _start_first_page(self, title: str, meta: str) -> None:
        banner_y = 732.0
        banner_h = 72.0
        # Crimson Ember banner + gold bottom stripe
        self.current.append(
            f"0.561 0.090 0.122 rg {MARGIN_X:.1f} {banner_y:.1f} {CONTENT_WIDTH:.1f} {banner_h:.1f} re f\n".encode("ascii")
        )
        self.current.append(
            f"0.929 0.659 0.075 rg {MARGIN_X:.1f} {banner_y:.1f} {CONTENT_WIDTH:.1f} 4.0 re f\n".encode("ascii")
        )
        text_x = MARGIN_X + 16.0
        if self.has_images:
            logo_s = 40.0
            lx = MARGIN_X + 14.0
            ly = banner_y + (banner_h - logo_s) / 2.0 + 1.0
            self.current.append(
                f"q {logo_s:.1f} 0 0 {logo_s:.1f} {lx:.1f} {ly:.1f} cm /ImLogo Do Q\n".encode("ascii")
            )
            text_x = lx + logo_s + 12.0
        self.current.append(_text_cmd(text_x, banner_y + 42.0, [(title, True)], 15.5, (1.0, 1.0, 1.0)))
        meta_lines = _wrap_styled_text(meta, max_chars=74, default_bold=False)
        meta_text = meta_lines[0] if meta_lines else [("SDA: Study & Discovery AI Summary", False)]
        self.current.append(_text_cmd(text_x, banner_y + 18.0, meta_text, 9.2, (0.996, 0.945, 0.780)))
        self.y = banner_y - 24.0

    def new_page(self) -> None:
        self.pages.append(self.current)
        self.current = []
        self._draw_watermark()
        self.y = PAGE_HEIGHT - 54.0

    def ensure_space(self, height_needed: float) -> None:
        if self.y - height_needed < BOTTOM_MARGIN:
            self.new_page()

    def add_spacer(self, pts: float = 7.0) -> None:
        if self.y < PAGE_HEIGHT - 60.0:
            self.y = max(BOTTOM_MARGIN, self.y - pts)

    def add_rule(self) -> None:
        self.ensure_space(12.0)
        self.current.append(
            f"0.870 0.840 0.820 RG 0.7 w {MARGIN_X:.1f} {self.y:.2f} m {PAGE_WIDTH - MARGIN_X:.1f} {self.y:.2f} l S\n".encode("ascii")
        )
        self.y -= 12.0

    def add_heading(self, text: str, level: int) -> None:
        sizes = {
            1: (15.0, 50, 21.0, (0.600, 0.106, 0.106)),
            2: (12.8, 60, 18.0, (0.118, 0.161, 0.231)),
            3: (11.4, 68, 16.0, (0.200, 0.255, 0.333)),
        }
        font_size, max_chars, leading, rgb = sizes.get(level, sizes[3])
        clean_title = text.replace("**", "").strip()
        lines = _wrap_styled_text(clean_title, max_chars=max_chars, default_bold=True)
        if not lines:
            return
        self.add_spacer(8.0 if level == 1 else 6.0)
        self.ensure_space(leading * len(lines) + 8.0)
        if level == 2:
            self.current.append(
                f"0.725 0.110 0.110 rg {MARGIN_X:.1f} {self.y - 2.0:.2f} 3.2 {leading - 2.0:.1f} re f\n".encode("ascii")
            )
        offset_x = 9.0 if level == 2 else 0.0
        for line_runs in lines:
            self.current.append(_text_cmd(MARGIN_X + offset_x, self.y, line_runs, font_size, rgb))
            self.y -= leading
        if level == 1:
            self.current.append(
                f"0.929 0.659 0.075 RG 1.0 w {MARGIN_X:.1f} {self.y + 4.0:.2f} m {PAGE_WIDTH - MARGIN_X:.1f} {self.y + 4.0:.2f} l S\n".encode("ascii")
            )
            self.y -= 4.0
        self.y -= 3.0

    def add_paragraph(self, text: str, indent: float = 0.0, prefix: str = "") -> None:
        font_size = 10.6
        leading = 15.2
        max_chars = max(46, int((CONTENT_WIDTH - indent) / 5.75))
        lines = _wrap_styled_text(text, max_chars=max_chars, default_bold=False)
        if not lines:
            return
        for idx, line_runs in enumerate(lines):
            self.ensure_space(leading)
            if idx == 0 and prefix:
                prefix_x = MARGIN_X + max(0.0, indent - 16.0)
                self.current.append(
                    _text_cmd(prefix_x, self.y, [(prefix, True)], font_size, (0.600, 0.106, 0.106))
                )
            self.current.append(_text_cmd(MARGIN_X + indent, self.y, line_runs, font_size, (0.090, 0.125, 0.196)))
            self.y -= leading
        self.y -= 3.0

    def finalize_streams(self) -> list[bytes]:
        if self.current or not self.pages:
            self.pages.append(self.current)
            self.current = []
        total = len(self.pages)
        rendered: list[bytes] = []
        for idx, cmds in enumerate(self.pages, start=1):
            footer = [
                f"0.870 0.840 0.820 RG 0.7 w {MARGIN_X:.1f} 48.0 m {PAGE_WIDTH - MARGIN_X:.1f} 48.0 l S\n".encode("ascii"),
            ]
            ft_x = MARGIN_X
            if self.has_images:
                fs = 18.0
                footer.append(f"q {fs:.1f} 0 0 {fs:.1f} {MARGIN_X:.1f} 24.0 cm /ImFLogo Do Q\n".encode("ascii"))
                ft_x = MARGIN_X + fs + 7.0
            footer.append(_text_cmd(ft_x, 29.5, [("SDA: Study & Discovery AI", True), ("  -  Smart Study Notes", False)], 8.8, (0.35, 0.30, 0.30)))
            footer.append(_text_cmd(PAGE_WIDTH - MARGIN_X - 58.0, 29.5, [(f"Page {idx} of {total}", False)], 8.8, (0.42, 0.45, 0.50)))
            rendered.append(b"".join(cmds + footer))
        return rendered


def _compile_pdf_bytes(page_streams: list[bytes], img_bundle: dict[str, tuple[bytes, int, int]] | None = None) -> bytes:
    objects: list[bytes] = [b"", b"", b"", b""]  # 1:Catalog, 2:Pages, 3:F1, 4:F2
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"

    xobj_entries: list[str] = []
    if img_bundle:
        name_map = {"logo": "ImLogo", "footer_logo": "ImFLogo", "watermark": "ImWM"}
        for key, pdf_name in name_map.items():
            info = img_bundle.get(key)
            if not info:
                continue
            jbytes, iw, ih = info
            img_id = len(objects) + 1
            objects.append(
                f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jbytes)} >>\nstream\n".encode("ascii")
                + jbytes
                + b"\nendstream"
            )
            xobj_entries.append(f"/{pdf_name} {img_id} 0 R")

    res_xobj = f" /XObject << {' '.join(xobj_entries)} >>" if xobj_entries else ""
    page_ids: list[int] = []
    for raw_stream in page_streams:
        compressed = zlib.compress(raw_stream, level=6)
        content_obj = (
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream"
        )
        content_id = len(objects) + 1
        objects.append(content_obj)
        page_id = len(objects) + 1
        page_obj = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {int(PAGE_WIDTH)} {int(PAGE_HEIGHT)}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >>{res_xobj} >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects.append(page_obj)
        page_ids.append(page_id)

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [ {kids_str} ] /Count {len(page_ids)} >>".encode("ascii")

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def build_summary_pdf_filename(document_name: str) -> str:
    """Create a safe downloadable .pdf filename for an AI summary export."""
    stem = Path(sanitize_filename(document_name or "study_notes")).stem or "study_notes"
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "study_notes"
    return f"{safe_stem}_summary.pdf"


def _needs_unicode_raster_fallback(text: str) -> bool:
    for ch in text or "":
        if ch.isalpha():
            try:
                ch.encode("cp1252")
            except UnicodeEncodeError:
                return True
    return False


# ----------------------------------------------------------------------
# Mixed-script Unicode PDF renderer (Noto Variable Fonts + HarfBuzz raqm)
# ----------------------------------------------------------------------
def _char_script(ch: str) -> str:
    cp = ord(ch)
    if 0x0A80 <= cp <= 0x0AFF:
        return "gu"
    if 0x0900 <= cp <= 0x097F:
        return "hi"
    return "latin"


_FRIBIDI_PRELOADED = False


def _ensure_fribidi_loaded() -> None:
    """Preload bundled libfribidi.so.0 so Pillow activates raqm/HarfBuzz shaping on Cloud Run."""
    global _FRIBIDI_PRELOADED
    if _FRIBIDI_PRELOADED:
        return
    _FRIBIDI_PRELOADED = True
    fribidi_path = _BASE_DIR / "vendor" / "pillow.libs" / "libfribidi.so.0"
    if fribidi_path.exists():
        try:
            import ctypes
            ctypes.CDLL(str(fribidi_path), mode=ctypes.RTLD_GLOBAL)
        except Exception:
            pass


@functools.lru_cache(maxsize=64)
def _load_script_font(script: str, size: int, bold: bool = False):
    _ensure_fribidi_loaded()
    from PIL import ImageFont

    font_map = {
        "gu": [
            _FONTS_DIR / "NotoSansGujarati-Regular.ttf",
            Path("/usr/share/fonts/truetype/noto/NotoSansGujarati-Regular.ttf"),
            Path("C:/Windows/Fonts/Nirmala.ttc"),
        ],
        "hi": [
            _FONTS_DIR / "NotoSansDevanagari-Regular.ttf",
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
            Path("C:/Windows/Fonts/Nirmala.ttc"),
        ],
        "latin": [
            _FONTS_DIR / "NotoSans-Regular.ttf",
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("C:/Windows/Fonts/segoeui.ttf"),
        ],
    }
    for fp in font_map.get(script, font_map["latin"]):
        if not fp.exists():
            continue
        try:
            font = ImageFont.truetype(str(fp), size=size)
            if hasattr(font, "set_variation_by_axes"):
                try:
                    axes = font.get_variation_axes()
                    if axes:
                        vals = [700 if bold else 400 if i == 0 else a.get("default", 100) for i, a in enumerate(axes)]
                        font.set_variation_by_axes(vals)
                except Exception:
                    pass
            return font
        except Exception:
            continue
    # Fallback to bundled Latin font before bitmap default
    latin_fallback = _FONTS_DIR / "NotoSans-Regular.ttf"
    if latin_fallback.exists():
        try:
            return ImageFont.truetype(str(latin_fallback), size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def _split_script_runs(text: str, is_bold: bool) -> list[tuple[str, str, bool]]:
    """Split text into contiguous (fragment, script, is_bold) runs for seamless mixed-script rendering."""
    if not text:
        return []
    runs: list[tuple[str, str, bool]] = []
    cur_script = ""
    buf: list[str] = []
    for ch in text:
        sc = cur_script if (ch.isspace() or ch in ".,;:!?()[]{}'\"-/+—–।") and cur_script else _char_script(ch)
        if sc != cur_script and buf:
            runs.append(("".join(buf), cur_script or "latin", is_bold))
            buf = []
        cur_script = sc
        buf.append(ch)
    if buf:
        runs.append(("".join(buf), cur_script or "latin", is_bold))
    return runs


def _parse_styled_runs(text: str, default_bold: bool = False) -> list[tuple[str, str, bool]]:
    clean = _strip_non_bold_markdown(text).strip()
    if not clean:
        return []
    out: list[tuple[str, str, bool]] = []
    for seg in re.split(r"(\*\*[^*]+\*\*)", clean):
        if not seg:
            continue
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            out.extend(_split_script_runs(seg[2:-2], True))
        else:
            out.extend(_split_script_runs(seg, default_bold))
    return out


def _measure_runs_px(runs: list[tuple[str, str, bool]], size: int) -> float:
    total = 0.0
    for txt, script, bold in runs:
        total += _load_script_font(script, size, bold).getlength(txt)
    return total


def _draw_mixed_line(draw, x: float, y: float, runs: list[tuple[str, str, bool]], size: int, fill: tuple[int, int, int]) -> None:
    cx = x
    for txt, script, bold in runs:
        font = _load_script_font(script, size, bold)
        draw.text((cx, y), txt, font=font, fill=fill)
        cx += font.getlength(txt)


def _wrap_mixed_runs(text: str, size: int, max_px: float, default_bold: bool = False) -> list[list[tuple[str, str, bool]]]:
    clean = _strip_non_bold_markdown(text).strip()
    if not clean:
        return []
    # Split into styled word atoms preserving inline **bold**
    word_atoms: list[list[tuple[str, str, bool]]] = [[]]
    for seg in re.split(r"(\*\*[^*]+\*\*)", clean):
        if not seg:
            continue
        is_bold = default_bold
        inner = seg
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            is_bold = True
            inner = seg[2:-2]
        for tok in re.split(r"(\s+)", inner):
            if not tok:
                continue
            if tok.isspace():
                if word_atoms[-1]:
                    word_atoms.append([])
                continue
            word_atoms[-1].extend(_split_script_runs(tok, is_bold))
    word_atoms = [a for a in word_atoms if a]

    space_w = _load_script_font("latin", size, default_bold).getlength(" ")
    lines: list[list[tuple[str, str, bool]]] = []
    cur: list[list[tuple[str, str, bool]]] = []
    cur_w = 0.0

    for atom in word_atoms:
        aw = _measure_runs_px(atom, size)
        added = aw + (space_w if cur else 0.0)
        if cur and cur_w + added > max_px:
            line_runs: list[tuple[str, str, bool]] = []
            for i, a in enumerate(cur):
                if i > 0:
                    line_runs.append((" ", "latin", default_bold))
                line_runs.extend(a)
            lines.append(line_runs)
            cur = [atom]
            cur_w = aw
        else:
            cur.append(atom)
            cur_w += added
    if cur:
        line_runs = []
        for i, a in enumerate(cur):
            if i > 0:
                line_runs.append((" ", "latin", default_bold))
            line_runs.extend(a)
        lines.append(line_runs)
    return lines


def _build_unicode_pdf(
    content: str,
    document_name: str,
    summary_type: str,
    difficulty: str,
) -> bytes:
    """Render Gujarati/Hindi/mixed-script Markdown summary into a branded, crisp A4 PDF."""
    from PIL import Image, ImageDraw

    w, h = 1240, 1754  # A4 at 150 DPI
    margin_x = 84
    content_w = w - margin_x * 2
    bottom_y = h - 134

    header_logo = _load_rounded_logo_rgba(88)
    footer_logo = _load_rounded_logo_rgba(32)
    watermark = _load_watermark_rgba(480)

    pages: list[Image.Image] = []

    def _new_page(first: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
        img = Image.new("RGB", (w, h), (255, 255, 255))
        if watermark is not None:
            wx = (w - watermark.width) // 2
            wy = (h - watermark.height) // 2
            img.paste(watermark, (wx, wy), watermark)
        draw = ImageDraw.Draw(img)
        if first:
            bx1, by1, bx2, by2 = margin_x, 70, w - margin_x, 224
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=20, fill=(143, 23, 31))
            draw.rectangle([bx1 + 10, by2 - 8, bx2 - 10, by2], fill=(237, 168, 19))
            tx = bx1 + 28
            if header_logo is not None:
                img.paste(header_logo, (bx1 + 24, by1 + 31), header_logo)
                tx = bx1 + 132
            _draw_mixed_line(draw, tx, by1 + 34, _parse_styled_runs("SDA: Study & Discovery AI", True), 38, (255, 255, 255))
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            meta = f"{document_name or 'Study Notes'}  •  {summary_type or 'AI Summary'}  •  {difficulty or 'Intermediate'}  •  {date_str}"
            meta_lines = _wrap_mixed_runs(meta, 20, bx2 - tx - 22, default_bold=False)
            if meta_lines:
                _draw_mixed_line(draw, tx, by1 + 92, meta_lines[0], 20, (254, 243, 199))
            return img, draw, by2 + 38
        return img, draw, 88

    img, draw, y = _new_page(first=True)
    pages.append(img)

    for raw_line in (content or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            y += 14
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            if y + 26 > bottom_y:
                img, draw, y = _new_page(first=False)
                pages.append(img)
            draw.line([margin_x, y + 10, w - margin_x, y + 10], fill=(224, 214, 208), width=2)
            y += 26
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line)
        if heading_match:
            lvl = min(3, len(heading_match.group(1)))
            sz = 34 if lvl == 1 else 28 if lvl == 2 else 25
            col = (153, 27, 27) if lvl == 1 else (30, 41, 59) if lvl == 2 else (51, 65, 85)
            step = 48 if lvl == 1 else 42 if lvl == 2 else 37
            wrapped = _wrap_mixed_runs(heading_match.group(2).replace("**", ""), sz, content_w - (18 if lvl == 2 else 0), default_bold=True)
            y += 14 if lvl == 1 else 10
            if y + step * len(wrapped) > bottom_y:
                img, draw, y = _new_page(first=False)
                pages.append(img)
            if lvl == 2:
                draw.rectangle([margin_x, y + 4, margin_x + 7, y + step * len(wrapped) - 8], fill=(185, 28, 28))
            for ln_runs in wrapped:
                _draw_mixed_line(draw, margin_x + (18 if lvl == 2 else 0), y, ln_runs, sz, col)
                y += step
            if lvl == 1:
                draw.line([margin_x, y - 4, w - margin_x, y - 4], fill=(237, 168, 19), width=3)
                y += 8
            y += 6
            continue

        # Simple Markdown table rows rendered neatly
        if line.startswith("|") and line.endswith("|"):
            if re.fullmatch(r"[\|\s:\-]+", line):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            line = "  |  ".join(cells)

        indent = 0
        prefix = ""
        body_txt = line
        bullet_match = re.match(r"^[-*•]\s+(.+)$", line)
        num_match = re.match(r"^(\d+[.)])\s+(.+)$", line)
        if bullet_match:
            indent = 38
            prefix = "•"
            body_txt = bullet_match.group(1)
        elif num_match:
            indent = 50
            prefix = num_match.group(1)
            body_txt = num_match.group(2)

        body_sz = 23
        leading = 36
        wrapped = _wrap_mixed_runs(body_txt, body_sz, content_w - indent, default_bold=False)
        for idx, ln_runs in enumerate(wrapped):
            if y + leading > bottom_y:
                img, draw, y = _new_page(first=False)
                pages.append(img)
            if idx == 0 and prefix:
                _draw_mixed_line(
                    draw,
                    margin_x + max(0, indent - (26 if prefix == "•" else 42)),
                    y,
                    [(prefix, "latin", True)],
                    body_sz,
                    (153, 27, 27),
                )
            _draw_mixed_line(draw, margin_x + indent, y, ln_runs, body_sz, (23, 32, 50))
            y += leading
        y += 6

    total = len(pages)
    f_foot_b = _load_script_font("latin", 18, bold=True)
    f_foot = _load_script_font("latin", 18, bold=False)
    for idx, page_img in enumerate(pages, start=1):
        pdraw = ImageDraw.Draw(page_img)
        pdraw.line([margin_x, h - 92, w - margin_x, h - 92], fill=(224, 214, 208), width=2)
        fx = margin_x
        if footer_logo is not None:
            page_img.paste(footer_logo, (margin_x, h - 76), footer_logo)
            fx = margin_x + 42
        pdraw.text((fx, h - 70), "SDA: Study & Discovery AI", font=f_foot_b, fill=(120, 42, 42))
        name_w = f_foot_b.getlength("SDA: Study & Discovery AI")
        pdraw.text((fx + name_w, h - 70), "  •  AI Study Notes", font=f_foot, fill=(100, 116, 139))
        p_txt = f"Page {idx} of {total}"
        pw = f_foot.getlength(p_txt)
        pdraw.text((w - margin_x - pw, h - 70), p_txt, font=f_foot, fill=(100, 116, 139))

    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0, quality=88)
    return buf.getvalue()


def build_summary_pdf(
    content: str,
    document_name: str = "Study Notes",
    summary_type: str = "AI Summary",
    difficulty: str = "Intermediate",
) -> bytes:
    """Render Markdown summary text into a formatted, branded multi-page PDF."""
    combined_sample = f"{document_name} {summary_type} {difficulty} {content}"
    if _needs_unicode_raster_fallback(combined_sample):
        try:
            return _build_unicode_pdf(content, document_name, summary_type, difficulty)
        except ImportError:
            pass

    img_bundle: dict[str, tuple[bytes, int, int]] = {}
    for k in ("logo", "footer_logo", "watermark"):
        item = _jpeg_xobject_bytes(k)
        if item:
            img_bundle[k] = item

    date_label = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    meta = f"{document_name or 'Study Notes'}  |  {summary_type or 'AI Summary'}  |  Level: {difficulty or 'Intermediate'}  |  {date_label}"
    builder = _PDFPageBuilder(
        header_title="SDA: Study & Discovery AI - AI Summary",
        header_meta=meta,
        has_images=len(img_bundle) == 3,
    )

    for raw_line in (content or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            builder.add_spacer(6.0)
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            builder.add_rule()
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line)
        if heading_match:
            level = min(3, len(heading_match.group(1)))
            builder.add_heading(heading_match.group(2), level=level)
            continue

        if line.startswith("|") and line.endswith("|"):
            if re.fullmatch(r"[\|\s:\-]+", line):
                continue
            line = "  |  ".join(c.strip() for c in line.strip("|").split("|"))

        bullet_match = re.match(r"^[-*•]\s+(.+)$", line)
        if bullet_match:
            builder.add_paragraph(bullet_match.group(1), indent=18.0, prefix="-")
            continue

        num_match = re.match(r"^(\d+[.)])\s+(.+)$", line)
        if num_match:
            builder.add_paragraph(num_match.group(2), indent=24.0, prefix=num_match.group(1))
            continue

        builder.add_paragraph(line)

    streams = builder.finalize_streams()
    return _compile_pdf_bytes(streams, img_bundle=img_bundle if len(img_bundle) == 3 else None)
