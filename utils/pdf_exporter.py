"""Pure-Python Markdown-to-PDF exporter for Study Buddy AI summaries."""

from __future__ import annotations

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
BOTTOM_MARGIN = 64.0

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


def _build_word_atoms(text: str, default_bold: bool) -> list[list[tuple[str, bool]]]:
    """Split Markdown text into whitespace-delimited atoms of (fragment, is_bold) runs."""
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

        # Preserve exact space boundaries on leading/trailing whitespace so attached punctuation stays glued
        parts = re.split(r"(\s+)", inner)
        for part in parts:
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


def _wrap_styled_text(text: str, max_chars: int, default_bold: bool = False) -> list[list[tuple[str, bool]]]:
    """Wrap text into lines of coalesced (chunk, is_bold) runs preserving **bold** spans."""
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


def _coalesce_line_atoms(atoms: list[list[tuple[str, bool]]]) -> list[tuple[str, bool]]:
    """Join wrapped word atoms with single spaces and merge matching styles."""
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


def _text_cmd(
    x: float,
    y: float,
    runs: Iterable[tuple[str, bool]],
    font_size: float,
    rgb: tuple[float, float, float],
) -> bytes:
    """Build a PDF text-showing command sequence for styled runs at (x, y)."""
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
    """Accumulates vector drawing commands across automatically paginated A4 pages."""

    def __init__(self, header_title: str, header_meta: str) -> None:
        self.pages: list[list[bytes]] = []
        self.current: list[bytes] = []
        self.y = PAGE_HEIGHT - 54.0
        self._start_first_page(header_title, header_meta)

    def _start_first_page(self, title: str, meta: str) -> None:
        banner_y = 736.0
        banner_h = 66.0
        self.current.append(
            f"0.345 0.357 0.910 rg {MARGIN_X:.1f} {banner_y:.1f} {CONTENT_WIDTH:.1f} {banner_h:.1f} re f\n".encode("ascii")
        )
        self.current.append(_text_cmd(MARGIN_X + 14.0, banner_y + 38.0, [(title, True)], 16.0, (1.0, 1.0, 1.0)))
        meta_lines = _wrap_styled_text(meta, max_chars=82, default_bold=False)
        meta_text = meta_lines[0] if meta_lines else [("SDA: Study & Discovery AI Summary", False)]
        self.current.append(_text_cmd(MARGIN_X + 14.0, banner_y + 16.0, meta_text, 9.5, (0.91, 0.93, 1.0)))
        self.y = banner_y - 24.0

    def new_page(self) -> None:
        self.pages.append(self.current)
        self.current = []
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
            f"0.839 0.867 0.910 RG 0.7 w {MARGIN_X:.1f} {self.y:.2f} m {PAGE_WIDTH - MARGIN_X:.1f} {self.y:.2f} l S\n".encode("ascii")
        )
        self.y -= 12.0

    def add_heading(self, text: str, level: int) -> None:
        sizes = {1: (14.5, 52, 20.0, (0.263, 0.220, 0.792)), 2: (12.5, 62, 17.0, (0.118, 0.161, 0.231)), 3: (11.2, 70, 15.5, (0.200, 0.255, 0.333))}
        font_size, max_chars, leading, rgb = sizes.get(level, sizes[3])
        clean_title = text.replace("**", "").strip()
        lines = _wrap_styled_text(clean_title, max_chars=max_chars, default_bold=True)
        if not lines:
            return
        self.add_spacer(6.0 if level > 1 else 8.0)
        self.ensure_space(leading * len(lines) + 4.0)
        for line_runs in lines:
            self.current.append(_text_cmd(MARGIN_X, self.y, line_runs, font_size, rgb))
            self.y -= leading
        self.y -= 3.0

    def add_paragraph(self, text: str, indent: float = 0.0, prefix: str = "") -> None:
        font_size = 10.2
        leading = 14.5
        max_chars = max(48, int((CONTENT_WIDTH - indent) / 5.7))
        lines = _wrap_styled_text(text, max_chars=max_chars, default_bold=False)
        if not lines:
            return
        for idx, line_runs in enumerate(lines):
            self.ensure_space(leading)
            if idx == 0 and prefix:
                prefix_x = MARGIN_X + max(0.0, indent - 18.0)
                self.current.append(
                    _text_cmd(prefix_x, self.y, [(prefix, True)], font_size, (0.345, 0.357, 0.910))
                )
            self.current.append(_text_cmd(MARGIN_X + indent, self.y, line_runs, font_size, (0.090, 0.125, 0.196)))
            self.y -= leading
        self.y -= 2.5

    def finalize_streams(self) -> list[bytes]:
        if self.current or not self.pages:
            self.pages.append(self.current)
            self.current = []

        total = len(self.pages)
        rendered: list[bytes] = []
        for idx, cmds in enumerate(self.pages, start=1):
            footer = [
                f"0.839 0.867 0.910 RG 0.6 w {MARGIN_X:.1f} 44.0 m {PAGE_WIDTH - MARGIN_X:.1f} 44.0 l S\n".encode("ascii"),
                _text_cmd(MARGIN_X, 30.0, [("SDA: Study & Discovery AI - Grounded AI Study Notes", False)], 8.5, (0.392, 0.455, 0.545)),
                _text_cmd(PAGE_WIDTH - MARGIN_X - 54.0, 30.0, [(f"Page {idx} of {total}", False)], 8.5, (0.392, 0.455, 0.545)),
            ]
            rendered.append(b"".join(cmds + footer))
        return rendered


def _compile_pdf_bytes(page_streams: list[bytes]) -> bytes:
    """Assemble compressed page content streams into a valid PDF 1.4 byte payload."""
    objects: list[bytes] = [b"", b"", b"", b""]  # 1:Catalog, 2:Pages, 3:F1, 4:F2
    objects[2] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"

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
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {content_id} 0 R >>"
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
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


def build_summary_pdf_filename(document_name: str) -> str:
    """Create a safe downloadable .pdf filename for an AI summary export."""
    stem = Path(sanitize_filename(document_name or "study_notes")).stem or "study_notes"
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "study_notes"
    return f"{safe_stem}_summary.pdf"


def _needs_unicode_raster_fallback(text: str) -> bool:
    """Return True if text contains alphabetic scripts outside WinAnsi (cp1252)."""
    for ch in text or "":
        if ch.isalpha():
            try:
                ch.encode("cp1252")
            except UnicodeEncodeError:
                return True
    return False


def _load_unicode_font(size: int, bold: bool = False):
    """Load a system TrueType/TTC font covering non-Latin scripts cleanly."""
    from PIL import ImageFont

    candidates = [
        ("C:/Windows/Fonts/Nirmala.ttc", 1 if bold else 0),
        ("C:/Windows/Fonts/segoeui.ttf", 0),
        ("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf", 0),
    ]
    for font_path, idx in candidates:
        if os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, size=size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(font_path, size=size)
                except Exception:
                    continue
    return ImageFont.load_default()


def _wrap_pixel_lines(text: str, font, max_px: float) -> list[str]:
    """Wrap Unicode text by rendered pixel width."""
    clean = _strip_non_bold_markdown(text).replace("**", "").strip()
    if not clean:
        return []
    words = clean.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        candidate = w if not cur else f"{cur} {w}"
        if cur and font.getlength(candidate) > max_px:
            lines.append(cur)
            cur = w
        else:
            cur = candidate
    if cur:
        lines.append(cur)
    return lines


def _build_unicode_pdf(
    content: str,
    document_name: str,
    summary_type: str,
    difficulty: str,
) -> bytes:
    """Render non-WinAnsi Unicode Markdown summary into a formatted multi-page PDF."""
    from PIL import Image, ImageDraw

    w, h = 1240, 1754  # A4 at 150 DPI
    margin_x = 86
    content_w = w - margin_x * 2
    bottom_y = h - 130

    f_title = _load_unicode_font(34, bold=True)
    f_meta = _load_unicode_font(20, bold=False)
    f_h1 = _load_unicode_font(30, bold=True)
    f_h2 = _load_unicode_font(26, bold=True)
    f_h3 = _load_unicode_font(23, bold=True)
    f_body = _load_unicode_font(21, bold=False)
    f_bold = _load_unicode_font(21, bold=True)
    f_foot = _load_unicode_font(17, bold=False)

    pages: list[Image.Image] = []

    def _new_page(first: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        if first:
            draw.rectangle([margin_x, 82, w - margin_x, 222], fill=(88, 91, 232))
            draw.text((margin_x + 28, 108), "SDA: Study & Discovery AI - AI Summary", font=f_title, fill=(255, 255, 255))
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            meta = f"{document_name or 'Study Notes'} | {summary_type or 'AI Summary'} | Level: {difficulty or 'Intermediate'} | {date_str}"
            meta_lines = _wrap_pixel_lines(meta, f_meta, content_w - 56)
            draw.text((margin_x + 28, 166), meta_lines[0] if meta_lines else "Study Notes", font=f_meta, fill=(232, 238, 255))
            return img, draw, 265
        return img, draw, 96

    img, draw, y = _new_page(first=True)
    pages.append(img)

    for raw_line in (content or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            y += 12
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            if y + 24 > bottom_y:
                img, draw, y = _new_page(first=False)
                pages.append(img)
            draw.line([margin_x, y + 8, w - margin_x, y + 8], fill=(214, 221, 232), width=2)
            y += 24
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line)
        if heading_match:
            lvl = min(3, len(heading_match.group(1)))
            font = f_h1 if lvl == 1 else f_h2 if lvl == 2 else f_h3
            col = (67, 56, 202) if lvl == 1 else (30, 41, 59)
            step = 42 if lvl == 1 else 36
            y += 10
            for ln in _wrap_pixel_lines(heading_match.group(2), font, content_w):
                if y + step > bottom_y:
                    img, draw, y = _new_page(first=False)
                    pages.append(img)
                draw.text((margin_x, y), ln, font=font, fill=col)
                y += step
            y += 6
            continue

        indent = 0
        prefix = ""
        body_txt = line
        bullet_match = re.match(r"^[-*]\s+(.+)$", line)
        num_match = re.match(r"^(\d+[.)])\s+(.+)$", line)
        if bullet_match:
            indent = 36
            prefix = "-"
            body_txt = bullet_match.group(1)
        elif num_match:
            indent = 48
            prefix = num_match.group(1)
            body_txt = num_match.group(2)

        wrapped = _wrap_pixel_lines(body_txt, f_body, content_w - indent)
        for idx, ln in enumerate(wrapped):
            if y + 31 > bottom_y:
                img, draw, y = _new_page(first=False)
                pages.append(img)
            if idx == 0 and prefix:
                draw.text((margin_x + max(0, indent - 34), y), prefix, font=f_bold, fill=(88, 91, 232))
            draw.text((margin_x + indent, y), ln, font=f_body, fill=(23, 32, 50))
            y += 31
        y += 5

    total = len(pages)
    for idx, page_img in enumerate(pages, start=1):
        pdraw = ImageDraw.Draw(page_img)
        pdraw.line([margin_x, h - 88, w - margin_x, h - 88], fill=(214, 221, 232), width=2)
        pdraw.text((margin_x, h - 68), "SDA: Study & Discovery AI - Grounded AI Study Notes", font=f_foot, fill=(100, 116, 139))
        pdraw.text((w - margin_x - 115, h - 68), f"Page {idx} of {total}", font=f_foot, fill=(100, 116, 139))

    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:], resolution=150.0)
    return buf.getvalue()


def build_summary_pdf(
    content: str,
    document_name: str = "Study Notes",
    summary_type: str = "AI Summary",
    difficulty: str = "Intermediate",
) -> bytes:
    """Render Markdown summary text into a formatted, multi-page PDF."""
    combined_sample = f"{document_name} {summary_type} {difficulty} {content}"
    if _needs_unicode_raster_fallback(combined_sample):
        try:
            return _build_unicode_pdf(content, document_name, summary_type, difficulty)
        except ImportError:
            pass

    date_label = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    meta = f"{document_name or 'Study Notes'}  |  {summary_type or 'AI Summary'}  |  Level: {difficulty or 'Intermediate'}  |  {date_label}"
    builder = _PDFPageBuilder(header_title="SDA: Study & Discovery AI - AI Summary", header_meta=meta)

    for raw_line in (content or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            builder.add_spacer(5.0)
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            builder.add_rule()
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.+)$", line)
        if heading_match:
            level = min(3, len(heading_match.group(1)))
            builder.add_heading(heading_match.group(2), level=level)
            continue

        bullet_match = re.match(r"^[-*]\s+(.+)$", line)
        if bullet_match:
            builder.add_paragraph(bullet_match.group(1), indent=18.0, prefix="-")
            continue

        num_match = re.match(r"^(\d+[.)])\s+(.+)$", line)
        if num_match:
            builder.add_paragraph(num_match.group(2), indent=24.0, prefix=num_match.group(1))
            continue

        builder.add_paragraph(line)

    streams = builder.finalize_streams()
    return _compile_pdf_bytes(streams)
