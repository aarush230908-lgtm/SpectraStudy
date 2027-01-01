import base64
import ctypes
import hashlib
import html as html_lib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import webview
from google import genai
from google.genai import types
from PIL import Image
from pydantic import BaseModel, Field
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import FreeText, Highlight, Rectangle
from pypdf.generic import (
    ArrayObject,
    BooleanObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    RectangleObject,
    TextStringObject,
)
from reportlab.lib.colors import Color as RLColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas as rl_canvas

CONFIG_PATH = Path.home() / ".spectrastudy_config.json"
LEGACY_CONFIG_PATH = Path.home() / ".ncert_highlighter_config.json"
LIBRARY_DIR = Path.home() / ".spectrastudy_library"
LEGACY_LIBRARY_DIR = Path.home() / ".chroma_ncert_library"
UPDATES_DIR = Path.home() / ".spectrastudy_updates"

DEFAULT_APP_META = {
    "app_name": "SpectraStudy",
    "version": "1.0.0",
    "github_repo": "aarush230908-lgtm/SpectraStudy",
    "manifest_url": "",
    "release_notes": "",
}

AI_PROVIDERS = {
    "gemini": {"label": "Google Gemini", "default_model": "gemini-3.5-flash-lite", "base_url": ""},
    "openai": {"label": "OpenAI", "default_model": "gpt-4o-mini", "base_url": "https://api.openai.com/v1"},
    "anthropic": {"label": "Anthropic Claude", "default_model": "claude-3-5-haiku-latest", "base_url": "https://api.anthropic.com/v1"},
    "groq": {"label": "Groq", "default_model": "llama-3.3-70b-versatile", "base_url": "https://api.groq.com/openai/v1"},
    "openrouter": {"label": "OpenRouter", "default_model": "google/gemini-2.5-flash", "base_url": "https://openrouter.ai/api/v1"},
    "custom": {"label": "Custom / Local (OpenAI-Compatible)", "default_model": "llama3.2", "base_url": "http://localhost:11434/v1"},
}

DEFAULT_THEME = {
    "preset": "spring-green",
    "customHex": "#16A34A",
    "hue": 142,
    "saturation": 76,
    "chromeTint": "soft",
    "deskSurface": "match",
}

THIRD_PARTY_LICENSES = [
    {"name": "pypdfium2 / PDFium", "purpose": "PDF rendering, thumbnails, text extraction & search", "license": "Apache-2.0 / BSD-3-Clause"},
    {"name": "pypdf", "purpose": "PDF reading, outlines, page edit & annotations", "license": "BSD-3-Clause"},
    {"name": "reportlab", "purpose": "Vector note sheets & colour legend page", "license": "BSD-3-Clause"},
    {"name": "Pillow", "purpose": "Image encoding & icon/cover processing", "license": "MIT-CMU / HPND"},
    {"name": "pywebview", "purpose": "Native desktop WebView shell", "license": "BSD-3-Clause"},
    {"name": "pydantic", "purpose": "Structured JSON validation", "license": "MIT"},
    {"name": "google-genai", "purpose": "Official Gemini API client", "license": "Apache-2.0"},
    {"name": "PyInstaller", "purpose": "Windows executable bundler", "license": "GPLv2 w/ bootloader exception"},
]


def _migrate_legacy_data_dirs() -> None:
    """Copy legacy Chroma NCERT library/config once on first SpectraStudy launch."""
    try:
        if not LIBRARY_DIR.exists() and LEGACY_LIBRARY_DIR.exists():
            shutil.copytree(LEGACY_LIBRARY_DIR, LIBRARY_DIR, dirs_exist_ok=True)
    except Exception:
        pass
    try:
        if not CONFIG_PATH.exists() and LEGACY_CONFIG_PATH.exists():
            shutil.copy2(LEGACY_CONFIG_PATH, CONFIG_PATH)
    except Exception:
        pass


def extract_pdf_outline(reader: PdfReader) -> list[dict]:
    """Flatten embedded PDF bookmarks into [{title, page (1-based), level}]."""
    items: list[dict] = []
    try:
        raw_outline = reader.outline
    except Exception:
        return items
    if not raw_outline:
        return items

    def _walk(nodes, level: int = 0) -> None:
        if len(items) >= 400:
            return
        for node in nodes:
            if isinstance(node, list):
                _walk(node, min(level + 1, 5))
                continue
            try:
                title = str(getattr(node, "title", None) or node.get("/Title", "")).strip()
                if not title:
                    continue
                page_idx = reader.get_destination_page_number(node)
                if page_idx is None or page_idx < 0:
                    continue
                items.append({"title": title, "page": int(page_idx) + 1, "level": level})
                if len(items) >= 400:
                    return
            except Exception:
                continue

    _walk(raw_outline, 0)
    return items

RED_INK = (0.85, 0.08, 0.18)
PYQ_FILL = (1.00, 0.92, 0.94)
PYQ_OUTLINE = (0.88, 0.11, 0.28)
JEE_INK = (0.11, 0.31, 0.85)
JEE_FILL = (0.93, 0.96, 1.00)
JEE_OUTLINE = (0.15, 0.39, 0.92)
BOTH_INK = (0.43, 0.16, 0.85)
BOTH_FILL = (0.96, 0.95, 1.00)
BOTH_OUTLINE = (0.49, 0.23, 0.93)
FLOWCHART_TEXT = (0.35, 0.08, 0.55)
FLOWCHART_FILL = (0.97, 0.94, 1.00)
MNEMONIC_TEXT = (0.75, 0.15, 0.10)
MNEMONIC_FILL = (1.00, 0.95, 0.90)


def _classify_pyq_exam(tag_text: str) -> str:
    upper = str(tag_text or "").upper()
    has_neet = ("NEET" in upper) or ("AIPMT" in upper)
    has_jee = "JEE" in upper
    if has_neet and has_jee:
        return "both"
    if has_jee:
        return "jee"
    return "neet"


def _pyq_palette(exam: str) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    ex = str(exam or "neet").lower()
    if ex == "jee":
        return JEE_INK, JEE_FILL, JEE_OUTLINE
    if ex == "both":
        return BOTH_INK, BOTH_FILL, BOTH_OUTLINE
    return RED_INK, PYQ_FILL, PYQ_OUTLINE


def _resolve_exam_focus(subject: str, exam_focus: str = "auto") -> str:
    ef = str(exam_focus or "auto").strip().lower()
    if ef in ("neet", "jee", "both"):
        return ef
    subj = str(subject or "").strip().lower()
    if subj == "biology":
        return "neet"
    return "both"

BOOK_PALETTES = [
    ("#1E3A8A", "#00D2FF"),
    ("#065F46", "#34D399"),
    ("#581C87", "#C084FC"),
    ("#7C2D12", "#FBBF24"),
    ("#831843", "#F472B6"),
    ("#0F766E", "#5EEAD4"),
]


def default_book_look(filename: str, doc_id: str) -> dict:
    stem = Path(filename or "NCERT").stem.replace("_", " ").strip() or "NCERT Book"
    idx = sum(ord(ch) for ch in (doc_id or filename or "a")) % len(BOOK_PALETTES)
    cov, acc = BOOK_PALETTES[idx]
    return {
        "title": stem,
        "subtitle": "NCERT Study Book",
        "cover_style": "classic",
        "cover_color": cov,
        "accent_color": acc,
        "pattern": "none",
        "emblem": "📘",
        "cover_image": "",
    }


@dataclass
class PdfRect:
    """Top-left origin PDF rectangle (matching UI and saved library coordinates)."""
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def is_empty(self) -> bool:
        return self.x1 <= self.x0 or self.y1 <= self.y0

    @property
    def is_infinite(self) -> bool:
        vals = (self.x0, self.y0, self.x1, self.y1)
        return any(v != v or abs(v) > 1e9 for v in vals)

    def intersects(self, other: "PdfRect") -> bool:
        return not (
            self.x1 <= other.x0
            or other.x1 <= self.x0
            or self.y1 <= other.y0
            or other.y1 <= self.y0
        )

    def __or__(self, other: "PdfRect") -> "PdfRect":
        return PdfRect(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )

    def __add__(self, delta: tuple[float, float, float, float]) -> "PdfRect":
        return PdfRect(
            self.x0 + delta[0],
            self.y0 + delta[1],
            self.x1 + delta[2],
            self.y1 + delta[3],
        )


def _rl_color(rgb: tuple[float, float, float], alpha: float = 1.0) -> RLColor:
    return RLColor(float(rgb[0]), float(rgb[1]), float(rgb[2]), alpha=alpha)


def _hex_no_hash(hex_str: str, fallback: str = "00d2ff") -> str:
    h = str(hex_str or "").strip().lstrip("#").lower()
    return h if re.fullmatch(r"[0-9a-f]{6}", h) else fallback


def _page_crop_box(page) -> tuple[float, float, float, float, float]:
    """Return (cb_x0, cb_y0, crop_w, crop_h, cb_y1) in PDF points matching PDFium raster output."""
    pw, ph = page.get_size()
    cw, ch = float(pw), float(ph)
    try:
        cb = page.get_cropbox()
        if cb and len(cb) == 4:
            x0, y0, x1, y1 = (float(v) for v in cb)
            if x1 > x0 and y1 > y0:
                return x0, y0, x1 - x0, y1 - y0, y1
    except Exception:
        pass
    return 0.0, 0.0, cw, ch, ch


def _pdfium_page_words(page, _pw: float = 0.0, _ph: float = 0.0) -> list[tuple[float, float, float, float, str, int, int]]:
    """Extract top-left CropBox-relative word boxes (x0, y0, x1, y1, text, block_no, line_no) via PDFium."""
    cb_x0, _cb_y0, _cw, _ch, cb_y1 = _page_crop_box(page)
    tp = page.get_textpage()
    try:
        full_text = tp.get_text_range() or ""
        n_chars = min(len(full_text), tp.count_chars())
        raw_words: list[tuple[float, float, float, float, str]] = []
        cur_chars: list[str] = []
        wx0 = wy0 = float("inf")
        wx1 = wy1 = float("-inf")

        def _flush() -> None:
            nonlocal cur_chars, wx0, wy0, wx1, wy1
            if cur_chars and wx1 > wx0 and wy1 > wy0:
                raw_words.append((wx0, wy0, wx1, wy1, "".join(cur_chars)))
            cur_chars = []
            wx0 = wy0 = float("inf")
            wx1 = wy1 = float("-inf")

        for i in range(n_chars):
            ch = full_text[i]
            if ch.isspace():
                _flush()
                continue
            try:
                l, b, r, t = tp.get_charbox(i, loose=True)
            except Exception:
                continue
            tx0, ty0, tx1, ty1 = float(l) - cb_x0, cb_y1 - float(t), float(r) - cb_x0, cb_y1 - float(b)
            if tx1 < tx0:
                tx0, tx1 = tx1, tx0
            if ty1 < ty0:
                ty0, ty1 = ty1, ty0
            if tx1 <= tx0 and ty1 <= ty0:
                continue
            cur_chars.append(ch)
            if tx0 < wx0:
                wx0 = tx0
            if ty0 < wy0:
                wy0 = ty0
            if tx1 > wx1:
                wx1 = tx1
            if ty1 > wy1:
                wy1 = ty1
        _flush()
    finally:
        tp.close()

    if not raw_words:
        return []

    # Group words into reading lines (by vertical midpoint) and blocks
    raw_words.sort(key=lambda w: (round(((w[1] + w[3]) * 0.5) / 6.0), w[0]))
    out: list[tuple[float, float, float, float, str, int, int]] = []
    line_no = 0
    block_no = 0
    prev_mid = (raw_words[0][1] + raw_words[0][3]) * 0.5
    prev_h = max(6.0, raw_words[0][3] - raw_words[0][1])
    for x0, y0, x1, y1, txt in raw_words:
        mid = (y0 + y1) * 0.5
        h = max(6.0, y1 - y0)
        dy = abs(mid - prev_mid)
        if dy > max(prev_h, h) * 0.65:
            line_no += 1
            if dy > max(prev_h, h) * 2.2:
                block_no += 1
            prev_mid = mid
            prev_h = h
        out.append((x0, y0, x1, y1, txt, block_no, line_no))
    return out


def _pdfium_page_text(page) -> str:
    tp = page.get_textpage()
    try:
        raw = tp.get_text_range() or ""
    finally:
        tp.close()
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"-\n(?=[a-z])", "", raw)
    return raw.strip()


def _pdfium_page_blocks(page, pw: float, ph: float) -> list[tuple[float, float, float, float, str]]:
    words = _pdfium_page_words(page, pw, ph)
    if not words:
        return []
    blocks: dict[int, list[tuple[float, float, float, float, str]]] = {}
    for x0, y0, x1, y1, txt, blk, _ln in words:
        blocks.setdefault(blk, []).append((x0, y0, x1, y1, txt))
    out: list[tuple[float, float, float, float, str]] = []
    for items in blocks.values():
        bx0 = min(w[0] for w in items)
        by0 = min(w[1] for w in items)
        bx1 = max(w[2] for w in items)
        by1 = max(w[3] for w in items)
        text = " ".join(w[4] for w in items)
        out.append((bx0, by0, bx1, by1, text))
    return out


def render_template_page_bytes(
    pw: float,
    ph: float,
    page_type: str = "lined",
    paper_tint: str = "white",
    title: str = "",
) -> bytes:
    """Create a 1-page vector study template PDF using ReportLab (BSD-3-Clause)."""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(pw, ph))

    def ly(y_top: float) -> float:
        return ph - y_top

    tints = {
        "white": (1.0, 1.0, 1.0),
        "cream": (1.0, 0.98, 0.92),
        "blue": (0.95, 0.98, 1.0),
    }
    bg_col = tints.get(paper_tint, (1.0, 1.0, 1.0))
    c.setFillColor(_rl_color(bg_col))
    c.rect(0, 0, pw, ph, stroke=0, fill=1)

    line_col = _rl_color((0.83, 0.87, 0.93))
    major_col = _rl_color((0.71, 0.77, 0.86))
    margin_col = _rl_color((0.90, 0.56, 0.62))
    ink_col = _rl_color((0.16, 0.22, 0.34))
    clean_title = sanitize_ascii_pdf_text((title or "").strip())

    if clean_title and page_type not in ("cornell", "formula"):
        c.setFillColor(ink_col)
        c.setFont("Helvetica-Bold", 12.5)
        c.drawString(36, ly(38), clean_title)

    if page_type == "blank":
        if clean_title:
            c.setStrokeColor(major_col)
            c.setLineWidth(0.8)
            c.line(32, ly(48), pw - 32, ly(48))
    elif page_type == "lined":
        c.setStrokeColor(margin_col)
        c.setLineWidth(0.9)
        c.line(58, ly(24), 58, ly(ph - 24))
        if clean_title:
            c.setStrokeColor(major_col)
            c.setLineWidth(0.9)
            c.line(28, ly(52), pw - 28, ly(52))
        c.setStrokeColor(line_col)
        c.setLineWidth(0.65)
        y = 74.0
        while y < ph - 32.0:
            c.line(28, ly(y), pw - 28, ly(y))
            y += 22.0
    elif page_type == "grid":
        step = 16.0
        x0, x1 = 24.0, pw - 24.0
        y0, y1 = 52.0 if clean_title else 24.0, ph - 24.0
        col_i = 0
        x = x0
        while x <= x1 + 0.1:
            c.setStrokeColor(major_col if col_i % 5 == 0 else line_col)
            c.setLineWidth(0.65 if col_i % 5 == 0 else 0.4)
            c.line(x, ly(y0), x, ly(y1))
            col_i += 1
            x += step
        row_i = 0
        y = y0
        while y <= y1 + 0.1:
            c.setStrokeColor(major_col if row_i % 5 == 0 else line_col)
            c.setLineWidth(0.65 if row_i % 5 == 0 else 0.4)
            c.line(x0, ly(y), x1, ly(y))
            row_i += 1
            y += step
    elif page_type == "dotted":
        c.setFillColor(_rl_color((0.68, 0.74, 0.84)))
        y = 56.0 if clean_title else 30.0
        while y <= ph - 28.0:
            x = 30.0
            while x <= pw - 28.0:
                c.circle(x, ly(y), 0.7, stroke=0, fill=1)
                x += 18.0
            y += 18.0
    elif page_type == "cornell":
        hdr_y = 60.0
        cue_x = round(pw * 0.30, 1)
        sum_y = ph - 126.0
        c.setFillColor(ink_col)
        c.setFont("Helvetica-Bold", 12.5)
        c.drawString(32, ly(38), clean_title or "CORNELL REVISION NOTES")
        c.setStrokeColor(major_col)
        c.setLineWidth(1.1)
        c.line(26, ly(hdr_y), pw - 26, ly(hdr_y))
        c.line(cue_x, ly(hdr_y), cue_x, ly(sum_y))
        c.line(26, ly(sum_y), pw - 26, ly(sum_y))
        c.setFillColor(_rl_color((0.45, 0.52, 0.65)))
        c.setFont("Helvetica-Bold", 8.0)
        c.drawString(32, ly(hdr_y + 16), "CUES / KEYWORDS")
        c.drawString(cue_x + 12, ly(hdr_y + 16), "DETAILED NOTES")
        c.drawString(32, ly(sum_y + 16), "SUMMARY / TAKEAWAYS")
        c.setStrokeColor(line_col)
        c.setLineWidth(0.55)
        y = hdr_y + 34.0
        while y < sum_y - 12.0:
            c.line(cue_x + 10, ly(y), pw - 28, ly(y))
            y += 22.0
        sy = sum_y + 34.0
        while sy < ph - 24.0:
            c.line(30, ly(sy), pw - 28, ly(sy))
            sy += 22.0
    elif page_type == "formula":
        hdr_y = 64.0
        mid_x = round(pw * 0.44, 1)
        c.setStrokeColor(major_col)
        c.setFillColor(_rl_color((0.93, 0.96, 1.0)))
        c.setLineWidth(0.8)
        c.rect(26, ly(hdr_y), (pw - 26) - 26, hdr_y - 24, stroke=1, fill=1)
        c.setFillColor(ink_col)
        c.setFont("Helvetica-Bold", 11.5)
        c.drawString(36, ly(48), clean_title or "FORMULAS, EQUATIONS & KEY CONSTANTS")
        c.setFillColor(_rl_color((0.35, 0.42, 0.56)))
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(34, ly(hdr_y + 18), "Formula / Reaction")
        c.drawString(mid_x + 12, ly(hdr_y + 18), "Variables, Units & Exam Notes")
        c.setStrokeColor(major_col)
        c.setLineWidth(0.9)
        c.line(26, ly(hdr_y + 26), pw - 26, ly(hdr_y + 26))
        c.setLineWidth(0.85)
        c.line(mid_x, ly(hdr_y), mid_x, ly(ph - 28))
        c.setStrokeColor(line_col)
        c.setLineWidth(0.65)
        y = hdr_y + 26.0 + 44.0
        while y < ph - 28.0:
            c.line(26, ly(y), pw - 26, ly(y))
            y += 44.0

    c.showPage()
    c.save()
    return buf.getvalue()


def render_legend_page_bytes(payload: dict) -> bytes:
    """Create the Colour Code & Topic Legend front page via ReportLab (BSD-3-Clause)."""
    pw, ph = 595.0, 842.0
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(pw, ph))

    def ly(y_top: float) -> float:
        return ph - y_top

    logo_path = resource_path("assets/spectrastudy_logo.png")
    if not logo_path.exists():
        logo_path = resource_path("assets/spectrastudy_icon.png")
    title_x = 48.0
    if logo_path.exists():
        try:
            c.drawImage(str(logo_path), 44.0, ly(74.0), width=40.0, height=40.0, preserveAspectRatio=True, mask="auto")
            title_x = 92.0
        except Exception:
            pass
    c.setFillColor(_rl_color((0.04, 0.06, 0.12)))
    c.setFont("Helvetica-Bold", 17.5)
    c.drawString(title_x, ly(56), "SpectraStudy - Colour Code & Topic Legend")
    if logo_path.exists():
        c.setFillColor(_rl_color((0.35, 0.42, 0.50)))
        c.setFont("Helvetica", 8.5)
        c.drawString(title_x, ly(70), "AI Color-Coding PDF Reader for Focused Study")
    swatches_list = payload.get("swatches") or []
    swatch_names = {}
    for sw in swatches_list:
        sid = str(sw.get("id", ""))
        key = str(sw.get("key", "")).strip()
        lbl = str(sw.get("label", "")).strip()
        short_tag = f"#{key}" if key else (lbl.split()[0] if lbl else sid)
        swatch_names[sid] = short_tag
    y = 100
    topic_map = payload.get("topicMap") or []
    if topic_map:
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica-Bold", 12)
        c.drawString(48, ly(y), "Topics Covered:")
        y += 18
        for t_entry in topic_map[:12]:
            c.setStrokeColor(_rl_color((0.3, 0.3, 0.3)))
            c.setFillColor(_rl_color(hex_to_rgb01(t_entry["hex"])))
            c.setLineWidth(0.6)
            c.rect(48, ly(y + 5), 28, 14, stroke=1, fill=1)
            c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
            c.setFont("Helvetica", 9.8)
            tag_lbl = swatch_names.get(str(t_entry.get("id", "")), str(t_entry.get("id", "")))
            c.drawString(86, ly(y + 2), sanitize_ascii_pdf_text(f"{t_entry['topic']} ({tag_lbl})"))
            y += 20
        y += 10

    c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
    c.setFont("Helvetica-Bold", 12)
    c.drawString(48, ly(y), "Colour Palette:")
    y += 18
    pal_start_y = y
    col_x = 48
    max_pal_y = y
    for sw in swatches_list:
        if y > 710:
            if col_x < 280:
                col_x = 305
                y = pal_start_y
            else:
                break
        c.setStrokeColor(_rl_color((0.3, 0.3, 0.3)))
        c.setFillColor(_rl_color(hex_to_rgb01(sw["hex"])))
        c.setLineWidth(0.6)
        c.rect(col_x, ly(y + 5), 28, 14, stroke=1, fill=1)
        key_tag = f"[{sw['key']}] " if sw.get("key") else ""
        lbl_txt = f"{key_tag}{sanitize_ascii_pdf_text(sw['label'])}"
        if len(lbl_txt) > 38 and col_x >= 280:
            lbl_txt = lbl_txt[:35] + "..."
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica", 8.8 if col_x >= 280 else 9.2)
        c.drawString(col_x + 38, ly(y + 2), lbl_txt)
        y += 18
        if y > max_pal_y:
            max_pal_y = y
    y = max_pal_y + 12

    if payload.get("enable_pyq", True):
        c.setStrokeColor(_rl_color(RED_INK))
        c.setFillColor(_rl_color(PYQ_FILL))
        c.setLineWidth(0.6)
        c.rect(48, ly(y + 5), 60, 16, stroke=1, fill=1)
        c.setFillColor(_rl_color(RED_INK))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(55, ly(y + 1), "NEET 2024")
        c.saveState()
        c.setStrokeColor(_rl_color(PYQ_OUTLINE))
        c.setLineWidth(1.0)
        c.setDash(3, 2)
        c.rect(114, ly(y + 5), 42, 16, stroke=1, fill=0)
        c.restoreState()
        c.setFillColor(_rl_color((0.35, 0.35, 0.35)))
        c.setFont("Helvetica", 7.2)
        c.drawString(118, ly(y + 1), "NCERT line")
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica", 10)
        c.drawString(166, ly(y + 1), "Margin badge & rose dashed outline: NCERT line tested in NEET PYQs")
        y += 22
        c.setStrokeColor(_rl_color(JEE_INK))
        c.setFillColor(_rl_color(JEE_FILL))
        c.setLineWidth(0.6)
        c.rect(48, ly(y + 5), 60, 16, stroke=1, fill=1)
        c.setFillColor(_rl_color(JEE_INK))
        c.setFont("Helvetica-Bold", 6.9)
        c.drawString(52, ly(y + 1), "JEE Main 2024")
        c.saveState()
        c.setStrokeColor(_rl_color(JEE_OUTLINE))
        c.setLineWidth(1.0)
        c.setDash(3, 2)
        c.rect(114, ly(y + 5), 42, 16, stroke=1, fill=0)
        c.restoreState()
        c.setFillColor(_rl_color((0.35, 0.35, 0.35)))
        c.setFont("Helvetica", 7.2)
        c.drawString(118, ly(y + 1), "NCERT line")
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica", 10)
        c.drawString(166, ly(y + 1), "Blue badge & dashed outline: JEE Main PYQs (violet = both)")
        y += 26
    if payload.get("enable_formulas", True):
        c.setStrokeColor(_rl_color(RED_INK))
        c.setLineWidth(1.2)
        c.rect(48, ly(y + 5), 60, 16, stroke=1, fill=0)
        c.setFillColor(_rl_color((0.2, 0.2, 0.2)))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(56, ly(y + 1), "S = CA^Z")
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica", 10)
        c.drawString(120, ly(y + 1), "Red box: Must-memorise formula (red tick marks variable defs)")
        y += 26
    if payload.get("enable_flowcharts", True):
        c.setStrokeColor(_rl_color(FLOWCHART_TEXT))
        c.setFillColor(_rl_color(FLOWCHART_FILL))
        c.setLineWidth(0.6)
        c.rect(48, ly(y + 5), 60, 16, stroke=1, fill=1)
        c.setFillColor(_rl_color(FLOWCHART_TEXT))
        c.setFont("Helvetica", 7.5)
        c.drawString(53, ly(y + 1), "A -> B -> C")
        c.setFillColor(_rl_color((0.15, 0.15, 0.15)))
        c.setFont("Helvetica", 10)
        c.drawString(120, ly(y + 1), "Blank-side card: Arrow flowchart or diagram mnemonic")

    c.showPage()
    c.save()
    return buf.getvalue()


def enable_high_dpi_awareness() -> None:
    """Enable Windows Per-Monitor v2 DPI awareness for crisp 4K / HiDPI rendering."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def get_screen_work_area() -> tuple[int, int, int, int]:
    """Return usable primary screen area (x, y, width, height) excluding the Windows taskbar."""
    if sys.platform == "win32":
        try:
            class _RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]
            rect = _RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                w = max(960, int(rect.right - rect.left))
                h = max(620, int(rect.bottom - rect.top))
                return (int(rect.left), int(rect.top), w, h)
        except Exception:
            pass
    return (0, 0, 1280, 720)


def resource_path(filename: str) -> Path:
    """Resolve bundled asset paths for both source and PyInstaller --onefile runs."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / filename


def _get_windows_desktop_dir() -> Path:
    """Resolve the user's real Windows Desktop folder (handles OneDrive redirection)."""
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Desktop"


def _apply_exports_folder_icon(folder: Path) -> None:
    """Give a Windows folder the custom SpectraStudy folder icon via desktop.ini."""
    if sys.platform != "win32":
        return
    ico_src = resource_path("assets/spectrastudy_folder.ico")
    if not ico_src.exists():
        ico_src = resource_path("assets/spectrastudy_icon.ico")
    if not ico_src.exists():
        ico_src = resource_path("app_icon.ico")
    if not ico_src.exists():
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        ico_dst = folder / "spectrastudy_exports.ico"
        ini_file = folder / "desktop.ini"
        changed = False
        src_bytes = ico_src.read_bytes()
        if not ico_dst.exists() or ico_dst.read_bytes() != src_bytes:
            if ico_dst.exists():
                ctypes.windll.kernel32.SetFileAttributesW(str(ico_dst), 0x80)  # NORMAL
            ico_dst.write_bytes(src_bytes)
            ctypes.windll.kernel32.SetFileAttributesW(str(ico_dst), 0x02 | 0x04)  # HIDDEN | SYSTEM
            changed = True
        ini_content = (
            "[.ShellClassInfo]\r\n"
            "IconResource=spectrastudy_exports.ico,0\r\n"
            "IconFile=spectrastudy_exports.ico\r\n"
            "IconIndex=0\r\n"
            "InfoTip=Exported files from SpectraStudy\r\n"
        )
        if not ini_file.exists() or ini_file.read_text(encoding="utf-8", errors="ignore") != ini_content:
            if ini_file.exists():
                ctypes.windll.kernel32.SetFileAttributesW(str(ini_file), 0x80)
            ini_file.write_text(ini_content, encoding="utf-8")
            ctypes.windll.kernel32.SetFileAttributesW(str(ini_file), 0x02 | 0x04)  # HIDDEN | SYSTEM
            changed = True
        # Windows Explorer only reads desktop.ini when folder has Read-Only attribute
        cur_attr = ctypes.windll.kernel32.GetFileAttributesW(str(folder))
        if cur_attr != -1 and not (cur_attr & 0x01):
            ctypes.windll.kernel32.SetFileAttributesW(str(folder), cur_attr | 0x01)
            changed = True
        if changed:
            ctypes.windll.shell32.SHChangeNotify(0x00002000, 0x0005, str(folder), None)  # SHCNE_UPDATEITEM
    except Exception:
        pass


def get_desktop_exports_dir(ensure_icon: bool = True) -> Path:
    """Return (and create) the Desktop 'SpectraStudy Exports' folder with custom icon."""
    exports_dir = _get_windows_desktop_dir() / "SpectraStudy Exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    if ensure_icon:
        _apply_exports_folder_icon(exports_dir)
    return exports_dir


def _load_asset_data_uri(rel_path: str) -> str:
    p = resource_path(rel_path)
    if not p.exists():
        return ""
    ext = p.suffix.lower().lstrip(".")
    mime = "image/png" if ext == "png" else ("image/jpeg" if ext in ("jpg", "jpeg") else "application/octet-stream")
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def _is_legend_page_text(text: str) -> bool:
    low = (text or "").lower()
    return (
        "colour code & topic legend" in low
        and ("spectrastudy" in low or "chroma ncert" in low)
    )


def _strip_leading_legend_pages(raw_bytes: bytes) -> tuple[bytes, int]:
    """Remove accidental leading SpectraStudy/Chroma NCERT legend page(s) from a library PDF."""
    try:
        doc = pdfium.PdfDocument(raw_bytes)
        drop_count = 0
        try:
            total = len(doc)
            while drop_count < total - 1:
                pg = doc[drop_count]
                try:
                    txt = _pdfium_page_text(pg)[:400]
                finally:
                    pg.close()
                if _is_legend_page_text(txt):
                    drop_count += 1
                else:
                    break
        finally:
            doc.close()
        if drop_count <= 0:
            return raw_bytes, 0
        reader = PdfReader(io.BytesIO(raw_bytes))
        writer = PdfWriter()
        for i in range(drop_count, len(reader.pages)):
            writer.add_page(reader.pages[i])
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue(), drop_count
    except Exception:
        return raw_bytes, 0


def _make_brand_stamp_page(cb_bounds: tuple[float, float, float, float], mb_bounds: tuple[float, float, float, float]):
    """Create a transparent 1-page ReportLab overlay with a compact bottom-right SpectraStudy logo."""
    icon_path = resource_path("assets/spectrastudy_icon.png")
    if not icon_path.exists():
        return None
    cb_x0, cb_y0, cb_x1, cb_y1 = cb_bounds
    mb_w = max(100.0, mb_bounds[2] - mb_bounds[0])
    mb_h = max(100.0, mb_bounds[3] - mb_bounds[1])
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(mb_w, mb_h))
    pill_w, pill_h = 62.0, 14.0
    ox = cb_x1 - mb_bounds[0] - pill_w - 6.0
    oy = cb_y0 - mb_bounds[1] + 5.0
    ox = max(2.0, min(ox, mb_w - pill_w - 2.0))
    oy = max(2.0, min(oy, mb_h - pill_h - 2.0))
    c.saveState()
    c.setFillColor(_rl_color((1.0, 1.0, 1.0), alpha=0.88))
    c.setStrokeColor(_rl_color((0.80, 0.85, 0.90), alpha=0.90))
    c.setLineWidth(0.45)
    c.roundRect(ox, oy, pill_w, pill_h, 3.5, stroke=1, fill=1)
    try:
        c.drawImage(str(icon_path), ox + 3.0, oy + 2.0, width=10.0, height=10.0, preserveAspectRatio=True, mask="auto")
    except Exception:
        pass
    c.setFillColor(_rl_color((0.12, 0.16, 0.22)))
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(ox + 15.5, oy + 4.8, "SpectraStudy")
    c.restoreState()
    c.showPage()
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue())).pages[0]


def load_bundled_version_info() -> dict:
    info = dict(DEFAULT_APP_META)
    vf = resource_path("version.json")
    if vf.exists():
        try:
            parsed = json.loads(vf.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                info.update({k: v for k, v in parsed.items() if v is not None})
        except Exception:
            pass
    return info


def parse_semver(ver_str: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", str(ver_str or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_ver: str, local_ver: str) -> bool:
    ra = list(parse_semver(remote_ver))
    la = list(parse_semver(local_ver))
    n = max(len(ra), len(la))
    ra.extend([0] * (n - len(ra)))
    la.extend([0] * (n - len(la)))
    return tuple(ra) > tuple(la)


def _normalize_base_url(base_url: str, fallback: str = "") -> str:
    """Normalize an AI provider base URL (auto-adding scheme if omitted) and validate host."""
    raw = (base_url or "").strip() or (fallback or "").strip()
    if not raw:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        low = raw.lower()
        scheme = "http://" if low.startswith(("localhost", "127.0.0.1", "0.0.0.0", "[::1]")) else "https://"
        raw = scheme + raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid API Base URL: {base_url!r}. Example: https://api.openai.com/v1")
    return raw.rstrip("/")


def _format_network_error(exc: Exception, target_label: str = "server") -> str:
    """Translate Winsock 11001 / DNS / URLError failures into clear, actionable messages."""
    msg = str(exc or "").strip()
    low = msg.lower()
    if "11001" in msg or "getaddrinfo" in low or "nameresolutionerror" in low or "wsahost_not_found" in low:
        return (
            f"Network/DNS error (11001) reaching {target_label}: could not resolve server address. "
            "Check your internet/Wi-Fi/DNS connection, or if using Custom AI verify the Base URL (e.g. http://localhost:11434/v1)."
        )
    if isinstance(exc, urllib.error.URLError) and getattr(exc, "reason", None) is not None:
        return f"Connection error reaching {target_label}: {exc.reason}"
    return msg or f"Connection error reaching {target_label}."


def _fetch_json_url(url: str, timeout: int = 12) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "SpectraStudy-Updater/1.0",
            "Accept": "application/vnd.github+json, application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _normalize_update_source(repo_or_url: str, manifest_url: str = "") -> tuple[str, str]:
    custom = (manifest_url or "").strip()
    if custom:
        if "github.com/" in custom and not custom.endswith(".json") and "raw.githubusercontent.com" not in custom:
            m = re.search(r"github\.com/([^/]+/[^/]+?)(?:\.git|/releases.*|/.*)?$", custom.rstrip("/"))
            if m:
                return ("github", m.group(1))
        return ("direct", custom)
    repo = (repo_or_url or "").strip()
    if repo.startswith(("http://", "https://")):
        m = re.search(r"github\.com/([^/]+/[^/]+?)(?:\.git|/releases.*|/.*)?$", repo.rstrip("/"))
        if m:
            return ("github", m.group(1))
        return ("direct", repo)
    if "\\" in repo or repo.startswith(("\\\\", ".")) or (len(repo) >= 2 and repo[1] == ":") or Path(repo).exists():
        return ("direct", repo)
    if "/" in repo:
        return ("github", repo.strip("/"))
    return ("github", DEFAULT_APP_META["github_repo"])


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def resolve_update_manifest(repo_or_url: str, manifest_url: str = "", local_version: str | None = None) -> dict:
    """Resolve update metadata from GitHub Releases, custom HTTPS JSON URL, or local manifest file."""
    local_ver = local_version or load_bundled_version_info()["version"]
    kind, target = _normalize_update_source(repo_or_url, manifest_url)

    try:
        if kind == "direct":
            p = Path(target)
            if not target.startswith(("http://", "https://")) and p.exists():
                if p.is_dir():
                    p = p / "update_manifest.json"
                data = json.loads(p.read_text(encoding="utf-8"))
                base_dir = p.parent
                dl = str(data.get("download_url", "")).strip()
                if dl and not dl.startswith(("http://", "https://")) and not Path(dl).is_absolute():
                    dl = str((base_dir / dl).resolve())
                remote_ver = str(data.get("version", local_ver)).lstrip("vV")
                has_upd = is_newer_version(remote_ver, local_ver)
                pv_list = [str(v).lstrip("vV") for v in (data.get("pending_versions") or []) if str(v).strip()]
                if has_upd and not pv_list:
                    pv_list = [remote_ver]
                return {
                    "ok": True,
                    "current_version": local_ver,
                    "latest_version": remote_ver,
                    "update_available": has_upd,
                    "pending_count": len(pv_list) if has_upd else 0,
                    "pending_versions": pv_list if has_upd else [],
                    "is_multi_update": has_upd and len(pv_list) > 1,
                    "notes": str(data.get("notes") or data.get("release_notes") or ""),
                    "download_url": dl,
                    "sha256": str(data.get("sha256", "")).lower().removeprefix("sha256:"),
                    "size_bytes": int(data.get("size_bytes") or 0),
                    "published_at": str(data.get("released_at", "")),
                    "source_label": str(p),
                    "html_url": "",
                }

            data = _fetch_json_url(target)
            remote_ver = str(data.get("version", local_ver)).lstrip("vV")
            has_upd = is_newer_version(remote_ver, local_ver)
            pv_list = [str(v).lstrip("vV") for v in (data.get("pending_versions") or []) if str(v).strip()]
            if has_upd and not pv_list:
                pv_list = [remote_ver]
            return {
                "ok": True,
                "current_version": local_ver,
                "latest_version": remote_ver,
                "update_available": has_upd,
                "pending_count": len(pv_list) if has_upd else 0,
                "pending_versions": pv_list if has_upd else [],
                "is_multi_update": has_upd and len(pv_list) > 1,
                "notes": str(data.get("notes") or data.get("release_notes") or ""),
                "download_url": str(data.get("download_url", "")).strip(),
                "sha256": str(data.get("sha256", "")).lower().removeprefix("sha256:"),
                "size_bytes": int(data.get("size_bytes") or 0),
                "published_at": str(data.get("released_at", "")),
                "source_label": target,
                "html_url": str(data.get("html_url", "")),
            }

        # GitHub Releases resolution (aggregates all skipped versions into a single update)
        releases_url = f"https://api.github.com/repos/{target}/releases?per_page=30"
        all_releases: list[dict] = []
        try:
            raw_list = _fetch_json_url(releases_url)
            if isinstance(raw_list, list):
                all_releases = [
                    r for r in raw_list
                    if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")
                ]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise
        except Exception:
            all_releases = []

        if not all_releases:
            api_url = f"https://api.github.com/repos/{target}/releases/latest"
            single_rel = _fetch_json_url(api_url)
            if isinstance(single_rel, dict):
                all_releases = [single_rel]

        if not all_releases:
            return {
                "ok": False,
                "current_version": local_ver,
                "latest_version": local_ver,
                "update_available": False,
                "pending_count": 0,
                "pending_versions": [],
                "is_multi_update": False,
                "source_label": f"github.com/{target}",
                "error": f"No published release found yet for {target}.",
            }

        def _rel_ver(r: dict) -> str:
            return str(r.get("tag_name") or r.get("name") or "").lstrip("vV").strip()

        def _ver_sort_key(ver_str: str) -> tuple[int, ...]:
            parts = list(parse_semver(ver_str))
            while len(parts) < 4:
                parts.append(0)
            return tuple(parts)

        valid_rels = [r for r in all_releases if _rel_ver(r)]
        if not valid_rels:
            valid_rels = all_releases
        valid_rels.sort(key=lambda r: _ver_sort_key(_rel_ver(r)))

        pending_rels = [r for r in valid_rels if is_newer_version(_rel_ver(r), local_ver)]
        rel = pending_rels[-1] if pending_rels else valid_rels[-1]

        assets = rel.get("assets") or []
        tag_ver = _rel_ver(rel) or local_ver
        body_notes = str(rel.get("body") or "").strip()
        html_url = str(rel.get("html_url") or "")
        pub_at = str(rel.get("published_at") or "")[:10]

        manifest_asset = next(
            (a for a in assets if str(a.get("name", "")).lower() in ("update_manifest.json", "version.json")),
            None,
        )
        exe_asset = next(
            (
                a for a in assets
                if str(a.get("name", "")).lower().endswith(".exe")
                and "setup" not in str(a.get("name", "")).lower()
            ),
            None,
        )
        zip_asset = next(
            (a for a in assets if str(a.get("name", "")).lower().endswith(".zip")),
            None,
        )

        dl_url = ""
        expected_sha = ""
        size_bytes = 0
        remote_ver = tag_ver
        notes = body_notes

        if manifest_asset and manifest_asset.get("browser_download_url"):
            try:
                m_data = _fetch_json_url(manifest_asset["browser_download_url"])
                remote_ver = str(m_data.get("version") or tag_ver).lstrip("vV")
                notes = str(m_data.get("notes") or m_data.get("release_notes") or body_notes)
                dl_url = str(m_data.get("download_url") or "").strip()
                expected_sha = str(m_data.get("sha256") or "").lower().removeprefix("sha256:")
                size_bytes = int(m_data.get("size_bytes") or 0)
            except Exception:
                pass

        chosen = exe_asset or zip_asset
        if not dl_url and chosen:
            dl_url = str(chosen.get("browser_download_url") or "")
            size_bytes = int(chosen.get("size") or 0)
            digest = str(chosen.get("digest") or "")
            if digest.lower().startswith("sha256:") and not expected_sha:
                expected_sha = digest.split(":", 1)[1].strip().lower()
        elif exe_asset and not expected_sha:
            digest = str(exe_asset.get("digest") or "")
            if digest.lower().startswith("sha256:"):
                expected_sha = digest.split(":", 1)[1].strip().lower()
        if exe_asset and not size_bytes:
            size_bytes = int(exe_asset.get("size") or 0)

        pending_versions: list[str] = []
        if pending_rels:
            for idx_p, pr in enumerate(pending_rels):
                pv = remote_ver if idx_p == len(pending_rels) - 1 else _rel_ver(pr)
                if pv and pv not in pending_versions:
                    pending_versions.append(pv)
            if len(pending_rels) > 1:
                combined_sections: list[str] = []
                for idx_p, pr in enumerate(pending_rels):
                    pv = remote_ver if idx_p == len(pending_rels) - 1 else _rel_ver(pr)
                    p_note = (notes if idx_p == len(pending_rels) - 1 else str(pr.get("body") or "").strip()) or "Improvements and bug fixes."
                    combined_sections.append(f"• v{pv}: {p_note}")
                notes = "\n\n".join(combined_sections)
        elif is_newer_version(remote_ver, local_ver):
            pending_versions = [remote_ver]

        has_upd = is_newer_version(remote_ver, local_ver)
        return {
            "ok": True,
            "current_version": local_ver,
            "latest_version": remote_ver,
            "update_available": has_upd,
            "pending_count": len(pending_versions) if has_upd else 0,
            "pending_versions": pending_versions if has_upd else [],
            "is_multi_update": has_upd and len(pending_versions) > 1,
            "notes": notes,
            "download_url": dl_url,
            "sha256": expected_sha,
            "size_bytes": size_bytes,
            "published_at": pub_at,
            "source_label": f"github.com/{target}",
            "html_url": html_url,
        }
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {
                "ok": False,
                "current_version": local_ver,
                "latest_version": local_ver,
                "update_available": False,
                "source_label": f"github.com/{target}" if kind == "github" else target,
                "error": f"No published release found yet for {target}. Upload a release on GitHub or check your update URL.",
            }
        return {
            "ok": False,
            "current_version": local_ver,
            "latest_version": local_ver,
            "update_available": False,
            "error": f"Update check failed (HTTP {exc.code}).",
        }
    except Exception as exc:
        target_name = f"github.com/{target}" if kind == "github" else target
        return {
            "ok": False,
            "current_version": local_ver,
            "latest_version": local_ver,
            "update_available": False,
            "error": _format_network_error(exc, target_name),
        }


def stage_update_binary(src_path: Path, staging_dir: Path, expected_sha256: str = "") -> Path:
    """Validate an update .exe or .zip package and stage an atomic replacement executable."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    staged_exe = staging_dir / "SpectraStudy.staged.exe"
    if staged_exe.exists():
        staged_exe.unlink()

    ext = src_path.suffix.lower()
    if ext == ".zip":
        zip_sha = _sha256_file(src_path) if expected_sha256 else ""
        with zipfile.ZipFile(src_path, "r") as zf:
            candidates = [
                info for info in zf.infolist()
                if not info.is_dir()
                and info.filename.lower().endswith(".exe")
                and "setup" not in Path(info.filename).name.lower()
                and ".." not in Path(info.filename).parts
            ]
            if not candidates:
                raise ValueError("ZIP update package does not contain an application .exe.")
            chosen = next(
                (c for c in candidates if "spectra" in Path(c.filename).name.lower() or "chroma" in Path(c.filename).name.lower()),
                candidates[0],
            )
            with zf.open(chosen, "r") as src_f, staged_exe.open("wb") as out_f:
                shutil.copyfileobj(src_f, out_f)
        if expected_sha256:
            exp = expected_sha256.lower().strip()
            exe_sha = _sha256_file(staged_exe)
            if zip_sha != exp and exe_sha != exp:
                staged_exe.unlink(missing_ok=True)
                raise ValueError("Downloaded update checksum verification failed (SHA-256 mismatch).")
    else:
        if expected_sha256:
            got_sha = _sha256_file(src_path)
            if got_sha != expected_sha256.lower().strip():
                raise ValueError("Downloaded update checksum verification failed (SHA-256 mismatch).")
        shutil.copy2(src_path, staged_exe)

    if not staged_exe.exists() or staged_exe.stat().st_size < 1_000_000:
        raise ValueError("Update file is invalid or incomplete (expected SpectraStudy executable).")
    with staged_exe.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("Update file is not a valid Windows executable.")
    return staged_exe


def write_windows_update_helper(staged_exe: Path, target_exe: Path, app_pid: int, helper_dir: Path) -> Path:
    """Create a PowerShell helper that swaps the running executable cleanly after exit and relaunches it."""
    helper_dir.mkdir(parents=True, exist_ok=True)
    ps_script = helper_dir / "apply_update.ps1"
    script_text = """param(
    [int]$AppPid,
    [string]$StagedExe,
    [string]$TargetExe
)
$ErrorActionPreference = 'Stop'
for ($i = 0; $i -lt 45; $i++) {
    $proc = Get-Process -Id $AppPid -ErrorAction SilentlyContinue
    if (-not $proc) { break }
    Start-Sleep -Milliseconds 300
}
$BakExe = "$TargetExe.bak"
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        if (Test-Path -LiteralPath $BakExe) { Remove-Item -LiteralPath $BakExe -Force }
        if (Test-Path -LiteralPath $TargetExe) { Move-Item -LiteralPath $TargetExe -Destination $BakExe -Force }
        Move-Item -LiteralPath $StagedExe -Destination $TargetExe -Force
        if (Test-Path -LiteralPath $BakExe) { Remove-Item -LiteralPath $BakExe -Force -ErrorAction SilentlyContinue }
        Start-Process -FilePath $TargetExe
        Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
        exit 0
    } catch {
        if ((Test-Path -LiteralPath $BakExe) -and -not (Test-Path -LiteralPath $TargetExe)) {
            Move-Item -LiteralPath $BakExe -Destination $TargetExe -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 400
    }
}
"""
    ps_script.write_text(script_text, encoding="utf-8")
    return ps_script


def hex_to_rgb01(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.strip().lstrip("#")
    if len(h) != 6:
        return (0.0, 0.82, 1.0)
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgb01_to_hex(rgb: tuple | list) -> str:
    if not rgb or len(rgb) < 3:
        return "#00D2FF"
    r, g, b = [max(0, min(255, int(round(c * 255)))) for c in rgb[:3]]
    return f"#{r:02X}{g:02X}{b:02X}"


# =============================================================================
# Structured Output Schemas for Gemini Auto-Highlight
# =============================================================================
class AnnotationItem(BaseModel):
    phrase: str = Field(
        description="Exact verbatim 4-18 word substring from the page text."
    )
    topic: str = Field(
        default="",
        description="Short NCERT topic/subheading name this phrase belongs to (e.g. 'Spermatogenesis', 'Species-Area').",
    )
    color: str = Field(
        description="One of the allowed colour IDs from the prompt."
    )
    neet_pyq: str = Field(
        default="",
        description="NEET/AIPMT PYQ year(s), e.g. 'NEET 2024' or 'NEET 2020, 2024', else ''.",
    )
    jee_pyq: str = Field(
        default="",
        description="JEE Main PYQ year(s) for Chemistry/Physics, e.g. 'JEE Main 2024' or 'JEE Main 2022, 2024', else ''.",
    )
    is_formula: bool = Field(
        default=False,
        description="True if phrase is a key mathematical or scientific formula/equation.",
    )
    is_variable_def: bool = Field(
        default=False,
        description="True if phrase defines a formula variable or symbol.",
    )


class MarginNote(BaseModel):
    anchor_phrase: str = Field(
        description="Short verbatim phrase from the page near where this note belongs."
    )
    title: str = Field(
        description="Short 2-4 word title, e.g. 'Stability Chain' or 'Mnemonic'."
    )
    lines: list[str] = Field(
        default_factory=list,
        description="2 to 4 concise short lines using ASCII '->' arrows or memory hooks.",
    )
    note_type: str = Field(
        default="flowchart",
        description="Either 'flowchart' or 'mnemonic'.",
    )


class PageAnnotations(BaseModel):
    topic_summary: str = Field(
        default="",
        description="Brief 1-sentence summary of the topic on this page for cross-page context.",
    )
    annotations: list[AnnotationItem] = Field(default_factory=list)
    margin_notes: list[MarginNote] = Field(default_factory=list)


# =============================================================================
# Prompt, Search & Collision-Free Margin Placement Helpers
# =============================================================================
def parse_page_range(spec: str, total_pages: int) -> list[int]:
    """Parse 1-based page range strings like 'All', '1-5', or '1-3, 7' into 0-based indices."""
    cleaned = spec.strip().lower()
    if not cleaned or cleaned == "all":
        return list(range(total_pages))

    indices = set()
    for part in cleaned.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            pieces = token.split("-", 1)
            if len(pieces) != 2 or not pieces[0].strip().isdigit() or not pieces[1].strip().isdigit():
                raise ValueError(f"Invalid page range segment: '{token}'")
            start, end = int(pieces[0].strip()), int(pieces[1].strip())
            if start < 1 or end > total_pages or start > end:
                raise ValueError(f"Page range '{token}' is out of bounds (1-{total_pages}).")
            for p in range(start, end + 1):
                indices.add(p - 1)
        else:
            if not token.isdigit():
                raise ValueError(f"Invalid page number: '{token}'")
            p = int(token)
            if p < 1 or p > total_pages:
                raise ValueError(f"Page {p} is out of bounds (1-{total_pages}).")
            indices.add(p - 1)

    if not indices:
        raise ValueError("No valid pages specified.")
    return sorted(indices)


def build_system_prompt(
    swatches: list[dict],
    subject: str = "Auto (NCERT)",
    color_mode: str = "role",
    topic_color_map: dict[str, dict] | None = None,
    enable_pyq: bool = True,
    enable_formulas: bool = True,
    enable_flowcharts: bool = True,
    exam_focus: str = "auto",
) -> str:
    color_rules = "\n".join(
        f'   - "{sw["id"]}": {sw["label"]}' for sw in swatches
    )
    allowed_keys = "|".join(sw["id"] for sw in swatches)
    subject_note = (
        "NCERT Biology/Chemistry/Physics"
        if subject == "Auto (NCERT)"
        else f"NCERT {subject}"
    )
    raw_ef = str(exam_focus or "auto").strip().lower()
    resolved_ef = _resolve_exam_focus(subject, raw_ef)
    if resolved_ef == "jee":
        persona_exam = "JEE Main"
    elif resolved_ef == "both":
        persona_exam = "NEET UG & JEE Main"
    else:
        persona_exam = "NEET UG"
    if not enable_pyq:
        pyq_rule = '3. Set "neet_pyq" and "jee_pyq" to "" for all items.'
        schema_neet_ex = ""
        schema_jee_ex = ""
    elif resolved_ef == "jee":
        pyq_rule = (
            '3. Mark EVERY high-yield statement, formula, reaction, exception, comparison, or table entry tested in JEE Main PYQs with "jee_pyq" (e.g. "JEE Main 2024" or "JEE Main 2022, 2024"), using the verbatim NCERT line/statement tested in that question. Set "neet_pyq" to "" for all items.'
        )
        schema_neet_ex = ""
        schema_jee_ex = "JEE Main 2024"
    elif resolved_ef == "both" and subject == "Auto (NCERT)" and raw_ef == "auto":
        pyq_rule = (
            '3. Mark EVERY high-yield statement, reaction, exception, comparison, or table entry tested in NEET / AIPMT PYQs with "neet_pyq" (e.g. "NEET 2024" or "NEET 2020, 2024"). For Chemistry or Physics content, ALSO mark lines tested in JEE Main PYQs with "jee_pyq" (e.g. "JEE Main 2024" or "JEE Main 2022, 2024"); leave "jee_pyq" as "" for Biology-only content.'
        )
        schema_neet_ex = "NEET 2024"
        schema_jee_ex = "JEE Main 2024"
    elif resolved_ef == "both":
        pyq_rule = (
            '3. Mark EVERY high-yield statement, formula, reaction, exception, comparison, or table entry tested in NEET / AIPMT PYQs with "neet_pyq" (e.g. "NEET 2024") AND every line tested in JEE Main PYQs with "jee_pyq" (e.g. "JEE Main 2024" or "JEE Main 2022, 2024"), using the verbatim NCERT line/statement tested in those questions. Set either field to "" if not relevant to that exam.'
        )
        schema_neet_ex = "NEET 2024"
        schema_jee_ex = "JEE Main 2024"
    else:
        pyq_rule = (
            '3. Mark EVERY high-yield statement, reaction, exception, comparison, or table entry tested in NEET / AIPMT PYQs with "neet_pyq" (e.g. "NEET 2024" or "NEET 2020, 2024"), using the verbatim NCERT line/statement tested in that question so it is outlined accurately. Set "jee_pyq" to "" for all items.'
        )
        schema_neet_ex = "NEET 2024"
        schema_jee_ex = ""
    formula_rule = (
        '4. If the phrase is a key mathematical/scientific formula or equation, set "is_formula" to true. If it defines a variable/symbol, set "is_variable_def" to true.'
        if enable_formulas
        else '4. Set "is_formula" and "is_variable_def" to false for all items.'
    )
    margin_rule = (
        "5. Include up to 2 concise margin_notes per page for dense cause-effect chains or table comparisons (note_type: 'flowchart', 2-4 very short lines with ASCII '->' arrows) or diagram memory hooks (note_type: 'mnemonic'). Keep each line under 28 characters."
        if enable_flowcharts
        else '5. Return an empty list [] for "margin_notes".'
    )

    if color_mode == "topic":
        existing_topics = ""
        if topic_color_map:
            pairs = ", ".join(f'"{t}" -> "{v["id"]}"' for t, v in topic_color_map.items())
            existing_topics = f"\n   Already assigned topic colours (reuse these for continuing topics): {pairs}"
        color_instruction = (
            f'2. Group every phrase by its NCERT section/topic ("topic", e.g., "Male Reproductive System", "Table 7.2 Trends"). '
            f'Use the SAME colour ID for all phrases belonging to the same topic, and switch to a DIFFERENT allowed colour ID when a new topic begins. '
            f'Choose colour IDs ONLY from: {allowed_keys}.{existing_topics}'
        )
    elif color_mode == "hybrid":
        existing_topics = ""
        if topic_color_map:
            pairs = ", ".join(f'"{t}" -> "{v["id"]}"' for t, v in topic_color_map.items())
            existing_topics = f"\n   Existing topic colours: {pairs}"
        color_instruction = (
            f'2. Tag each phrase with its NCERT "topic". Colour-code primarily by topic (keeping one signature colour per topic), '
            f'except use specialized alert colours for exam traps/exceptions and formulas/numbers from this list:\n{color_rules}{existing_topics}'
        )
    else:
        color_instruction = (
            f'2. Set "topic" to the NCERT subheading/topic name and assign each phrase the best colour ONLY from this allowed list based on what the phrase is:\n{color_rules}'
        )

    return f"""
You are an expert {persona_exam} {subject_note} annotator.
Given the text of a single NCERT PDF page, identify high-yield phrases to highlight.

Rules:
1. Extract EXACT verbatim substrings (2 to 18 words long) from the page text so they can be located on the PDF. When the page contains NCERT Tables (properties, trends, ion colours, organisms, enzymes, hormones, examples), ALSO extract key high-yield table entries/anomalies verbatim (not just prose paragraphs). Never highlight entire paragraphs; alternate colours cleanly.
{color_instruction}
{pyq_rule}
{formula_rule}
{margin_rule}
6. Provide a 1-sentence "topic_summary" of the page.

Return ONLY valid JSON matching this schema:
{{
  "topic_summary": "short 1-sentence summary",
  "annotations": [
    {{
      "phrase": "exact verbatim text from page",
      "topic": "Short Topic Name",
      "color": "{allowed_keys}",
      "neet_pyq": "{schema_neet_ex}",
      "jee_pyq": "{schema_jee_ex}",
      "is_formula": false,
      "is_variable_def": false
    }}
  ],
  "margin_notes": [
    {{
      "anchor_phrase": "exact short phrase from page",
      "title": "Short Title",
      "lines": ["Step 1 -> Step 2", "-> Outcome"],
      "note_type": "flowchart"
    }}
  ]
}}
"""


def normalize_text(text: str) -> str:
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
        "\ufb01": "fi",
        "\ufb02": "fl",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def sanitize_ascii_pdf_text(text: str) -> str:
    replacements = {
        "\u2192": "->",
        "\u21d2": "=>",
        "\u2190": "<-",
        "\u2264": "<=",
        "\u2265": ">=",
        "\u00d7": "x",
        "\u2022": "*",
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def parse_ai_response(raw_text: str) -> dict:
    if not raw_text:
        return {}
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            return json.loads(m.group(0))
        raise


def _token_key(token: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize_text(token).lower())


def _group_matched_word_rects(matched_items: list[tuple]) -> list[PdfRect]:
    line_rects: dict[tuple[int, int], PdfRect] = {}
    for item in matched_items:
        rect, blk, ln = item[1], item[2], item[3]
        k = (blk, ln)
        if k in line_rects:
            line_rects[k] |= rect
        else:
            line_rects[k] = PdfRect(rect.x0, rect.y0, rect.x1, rect.y1)
    return list(line_rects.values())


def _search_by_word_sequence(page, phrase: str) -> list[PdfRect]:
    target_tokens = [_token_key(w) for w in normalize_text(phrase).split() if _token_key(w)]
    if not target_tokens:
        return []

    raw_words = _pdfium_page_words(page)
    page_tokens = []
    for w in raw_words:
        key = _token_key(w[4])
        if key:
            page_tokens.append((key, PdfRect(w[0], w[1], w[2], w[3]), w[5], w[6]))
    if not page_tokens:
        return []

    n = len(target_tokens)
    # 1) Exact consecutive normalized word sequence
    for idx in range(len(page_tokens) - n + 1):
        if all(page_tokens[idx + j][0] == target_tokens[j] for j in range(n)):
            return _group_matched_word_rects(page_tokens[idx : idx + n])

    # 2) Alphanumeric joined stream match (handles split/merged subscripts & table cells like '4f10 6s2' vs '4f 106s2')
    target_joined = "".join(target_tokens)
    if len(target_joined) >= 5:
        buf_parts = []
        spans = []
        pos = 0
        for tok_idx, (key, _r, _b, _l) in enumerate(page_tokens):
            buf_parts.append(key)
            spans.append((pos, pos + len(key), tok_idx))
            pos += len(key)
        stream = "".join(buf_parts)
        hit_pos = stream.find(target_joined)
        if hit_pos != -1:
            hit_end = hit_pos + len(target_joined)
            matched = [
                page_tokens[tok_idx]
                for s0, s1, tok_idx in spans
                if s1 > hit_pos and s0 < hit_end
            ]
            if matched and (len(matched) >= 2 or len(target_joined) >= 6):
                first_y = matched[0][1].y0
                last_y = matched[-1][1].y1
                if abs(last_y - first_y) <= 72.0:
                    return _group_matched_word_rects(matched)

    # 3) Compact gapped sequence match (handles table rows/cells with intervening symbols or footnote markers)
    if n >= 2:
        for idx in range(len(page_tokens)):
            if page_tokens[idx][0] != target_tokens[0]:
                continue
            matched = [page_tokens[idx]]
            cur = idx
            ok = True
            for tj in target_tokens[1:]:
                found = -1
                for step in range(1, 5):
                    cand_i = cur + step
                    if cand_i >= len(page_tokens):
                        break
                    if page_tokens[cand_i][0] == tj:
                        found = cand_i
                        break
                if found == -1:
                    ok = False
                    break
                cur = found
                matched.append(page_tokens[cur])
            if ok and abs(matched[-1][1].y1 - matched[0][1].y0) <= 56.0:
                return _group_matched_word_rects(matched)
    return []


def search_phrase_rects(page, phrase: str) -> list[PdfRect]:
    if not phrase:
        return []
    cb_x0, _cb_y0, _cw, _ch, cb_y1 = _page_crop_box(page)
    candidates = [
        phrase,
        normalize_text(phrase),
        normalize_text(phrase).strip(".,;:()[]{}\"'"),
    ]
    tp = page.get_textpage()
    try:
        for cand in candidates:
            if len(cand) < 3:
                continue
            searcher = tp.search(cand, match_case=False)
            hit = searcher.get_next()
            if hit is not None:
                c_idx, count = hit
                n_rects = tp.count_rects(c_idx, count)
                rects = []
                for ri in range(n_rects):
                    l, b, r, t = tp.get_rect(ri)
                    rects.append(PdfRect(float(l) - cb_x0, cb_y1 - float(t), float(r) - cb_x0, cb_y1 - float(b)))
                if rects:
                    return rects
    except Exception:
        pass
    finally:
        tp.close()
    return _search_by_word_sequence(page, phrase)


def union_rects(rects: list[PdfRect]) -> PdfRect:
    combined = PdfRect(rects[0].x0, rects[0].y0, rects[0].x1, rects[0].y1)
    for r in rects[1:]:
        combined |= r
    return combined


def _merge_line_rects(rects: list[PdfRect]) -> list[PdfRect]:
    """Merge horizontally adjacent/overlapping phrase rects that share the same visual line."""
    if not rects:
        return []
    ordered = sorted(rects, key=lambda r: (round((r.y0 + r.y1) * 0.5 / 5.0), r.x0))
    merged: list[PdfRect] = []
    for r in ordered:
        mid_y = (r.y0 + r.y1) * 0.5
        if merged:
            prev = merged[-1]
            prev_mid = (prev.y0 + prev.y1) * 0.5
            tol = max(prev.height, r.height, 6.0) * 0.65
            if abs(mid_y - prev_mid) <= tol:
                merged[-1] = PdfRect(
                    min(prev.x0, r.x0),
                    min(prev.y0, r.y0),
                    max(prev.x1, r.x1),
                    max(prev.y1, r.y1),
                )
                continue
        merged.append(PdfRect(r.x0, r.y0, r.x1, r.y1))
    return merged


def outline_rects_for_phrase(rects: list[PdfRect], pw: float, ph: float) -> list[list[float]]:
    """Build tight normalized per-line outline rects framing exact NCERT question lines."""
    if not rects or pw <= 0 or ph <= 0:
        return []
    out: list[list[float]] = []
    for lr in _merge_line_rects(rects):
        x0 = max(0.0, lr.x0 - 1.8)
        y0 = max(0.0, lr.y0 - 1.2)
        x1 = min(pw, lr.x1 + 1.8)
        y1 = min(ph, lr.y1 + 1.2)
        if x1 > x0 and y1 > y0:
            out.append([
                round(x0 / pw, 5),
                round(y0 / ph, 5),
                round(x1 / pw, 5),
                round(y1 / ph, 5),
            ])
    return out


def get_page_text_bounds(page) -> tuple[float, float]:
    _cb_x0, _cb_y0, page_w, page_h, _cb_y1 = _page_crop_box(page)
    x0_vals, x1_vals = [], []
    for bx0, _by0, bx1, _by1, text in _pdfium_page_blocks(page, page_w, page_h):
        if len(text.strip()) < 15 or (bx1 - bx0) < 20:
            continue
        x0_vals.append(bx0)
        x1_vals.append(bx1)
    min_x0 = min(x0_vals) if x0_vals else 72.0
    max_x1 = max(x1_vals) if x1_vals else page_w - 72.0
    return min_x0, max_x1


def collect_page_obstacles(page) -> list[PdfRect]:
    """Collect CropBox-relative text blocks, images, and non-watermark diagrams."""
    cb_x0, _cb_y0, page_w, page_h, cb_y1 = _page_crop_box(page)
    obstacles: list[PdfRect] = []

    for bx0, by0, bx1, by1, text in _pdfium_page_blocks(page, page_w, page_h):
        clean = text.strip()
        if len(clean) < 2 or "not to be republished" in clean.lower():
            continue
        obstacles.append(PdfRect(bx0, by0, bx1, by1))

    try:
        for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE, pdfium_c.FPDF_PAGEOBJ_PATH]):
            try:
                l, b, r, t = obj.get_bounds()
                bbox = PdfRect(float(l) - cb_x0, cb_y1 - float(t), float(r) - cb_x0, cb_y1 - float(b))
            except Exception:
                continue
            if bbox.is_empty or bbox.is_infinite:
                continue
            if bbox.width > 0.78 * page_w or bbox.height > 0.78 * page_h:
                continue
            if bbox.y1 < 64.0 or bbox.y0 > page_h - 24.0:
                continue
            obstacles.append(bbox)
    except Exception:
        pass

    return obstacles


def _rect_has_clearance(
    candidate: PdfRect,
    obstacles: list[PdfRect],
    occupied_rects: list[PdfRect],
    pad: float = 4.0,
) -> bool:
    expanded = candidate + (-pad, -pad, pad, pad)
    return not any(expanded.intersects(o) for o in obstacles) and not any(
        expanded.intersects(occ) for occ in occupied_rects
    )


def wrap_pyq_tag(tag_text: str, max_chars: int = 10) -> tuple[str, int]:
    clean = sanitize_ascii_pdf_text(tag_text).strip()
    if len(clean) <= max_chars:
        return clean, 1

    parts = [p.strip() for p in clean.split(",") if p.strip()]
    if len(parts) > 1:
        lines = []
        current = parts[0]
        for p in parts[1:]:
            candidate = f"{current}, {p}"
            if len(candidate) <= max_chars:
                current = candidate
            else:
                lines.append(current + ",")
                current = p
        lines.append(current)
        final_lines = []
        for ln in lines:
            if len(ln) <= max_chars:
                final_lines.append(ln)
            else:
                cur_w = ""
                for w in ln.split():
                    cand_w = f"{cur_w} {w}".strip()
                    if len(cand_w) <= max_chars or not cur_w:
                        cur_w = cand_w
                    else:
                        final_lines.append(cur_w)
                        cur_w = w
                if cur_w:
                    final_lines.append(cur_w)
        return "\n".join(final_lines), len(final_lines)

    words = clean.split()
    lines, current = [], ""
    for w in words:
        cand = f"{current} {w}".strip()
        if len(cand) <= max_chars or not current:
            current = cand
        else:
            lines.append(current)
            current = w
    if current:
        lines.append(current)
    return "\n".join(lines), len(lines)


def _column_left_x_for_y(
    first_rect: PdfRect, obstacles: list[PdfRect], fallback_min_x0: float
) -> float:
    row_x0s = [
        obs.x0
        for obs in obstacles
        if obs.y0 - 4.0 <= first_rect.y1
        and obs.y1 + 4.0 >= first_rect.y0
        and obs.x0 <= first_rect.x0 + 2.0
    ]
    if not row_x0s:
        return fallback_min_x0
    containing = [
        obs.x0
        for obs in obstacles
        if obs.y0 - 4.0 <= first_rect.y1
        and obs.y1 + 4.0 >= first_rect.y0
        and obs.x0 - 4.0 <= first_rect.x0 <= obs.x1 + 4.0
    ]
    return min(containing) if containing else min(row_x0s)


def compute_pyq_rect(
    page,
    pyq_tag: str,
    first_rect: PdfRect,
    min_text_x0: float,
    obstacles: list[PdfRect],
    occupied_rects: list[PdfRect],
) -> tuple[PdfRect | None, str, float]:
    _cb_x0, _cb_y0, page_w, page_h, _cb_y1 = _page_crop_box(page)
    col_x0 = _column_left_x_for_y(first_rect, obstacles, min_text_x0)
    slots: list[tuple[float, float, float, int]] = []
    if col_x0 >= 50.0:
        x1 = col_x0 - 4.0
        slots.append((max(6.0, x1 - 44.0), x1, 5.8, 10))
    else:
        slots.append((4.0, max(38.0, col_x0 - 2.0), 5.2, 9))
    # Fallback slot on right margin so PYQs near tables/left gutters never get dropped
    if page_w >= 200.0:
        slots.append((page_w - 48.0, page_w - 4.0, 5.4, 10))

    y_offsets = [0.0]
    for k in range(1, 22):
        y_offsets.extend([float(k), -float(k)])

    for tag_x0, tag_x1, fontsize, max_chars in slots:
        wrapped_tag, num_lines = wrap_pyq_tag(pyq_tag, max_chars=max_chars)
        tag_h = max(11.0, num_lines * (fontsize * 1.35) + 3.5)
        y_start = max(14.0, min(first_rect.y0, page_h - tag_h - 14.0))
        for step in y_offsets:
            y = y_start + step * (tag_h + 2.0)
            if y < 14.0 or y + tag_h > page_h - 14.0:
                continue
            cand = PdfRect(tag_x0, y, tag_x1, y + tag_h)
            if not any(cand.intersects(occ) for occ in occupied_rects):
                occupied_rects.append(cand)
                return cand, wrapped_tag, fontsize
    return None, "", 5.6


def compute_margin_note_slot(
    page,
    preferred_y: float,
    note: MarginNote,
    min_text_x0: float,
    max_text_x1: float,
    obstacles: list[PdfRect],
    occupied_rects: list[PdfRect],
) -> tuple[PdfRect | None, str]:
    pw, ph = page.get_size()
    page_w, page_h = float(pw), float(ph)

    title = sanitize_ascii_pdf_text(note.title.strip())
    body_lines = [sanitize_ascii_pdf_text(ln.strip()) for ln in note.lines[:4] if ln.strip()]
    if not body_lines:
        return None, ""

    card_text = f"[{title}]\n" + "\n".join(body_lines) if title else "\n".join(body_lines)
    est_lines = 1 + sum(max(1, (len(ln) // 20) + 1) for ln in body_lines)
    card_height = max(28.0, min(92.0, est_lines * 9.5 + 8.0))

    min_y = 74.0
    max_y = page_h - card_height - 32.0
    if max_y <= min_y:
        return None, ""

    base_y = max(min_y, min(preferred_y, max_y))
    y_offsets = [0.0]
    for delta in range(18, int(page_h), 18):
        y_offsets.extend([float(delta), -float(delta)])

    prefer_left = (min_text_x0 - 12.0) >= (page_w - max_text_x1 - 12.0)
    for card_w in (122.0, 96.0):
        left_x = (8.0, 8.0 + card_w)
        right_x = (page_w - 8.0 - card_w, page_w - 8.0)
        ordered = [left_x, right_x] if prefer_left else [right_x, left_x]
        for off in y_offsets:
            y = base_y + off
            if y < min_y or y > max_y:
                continue
            for x0, x1 in ordered:
                cand = PdfRect(x0, y, x1, y + card_height)
                if _rect_has_clearance(cand, obstacles, occupied_rects, pad=4.0):
                    occupied_rects.append(cand)
                    return cand, card_text
    return None, ""


# =============================================================================
# Minimalist PyWebView Backend API
# =============================================================================
def _pdf_str_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_pdf_lines(text: str, max_w: float, font_rl: str, font_size: float) -> list[str]:
    clean = sanitize_ascii_pdf_text(text).replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for raw_line in clean.split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            out.append("")
            continue
        words = stripped.split(" ")
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip() if cur else w
            if pdfmetrics.stringWidth(cand, font_rl, font_size) <= max_w:
                cur = cand
            else:
                if cur:
                    out.append(cur)
                    cur = w
                else:
                    part = ""
                    for ch in w:
                        if pdfmetrics.stringWidth(part + ch, font_rl, font_size) <= max_w or not part:
                            part += ch
                        else:
                            out.append(part)
                            part = ch
                    cur = part
        if cur:
            out.append(cur)
    return out or [""]


def _ensure_pdf_annot_resources(writer: PdfWriter, opacity: float) -> tuple[object, object, object]:
    """Register standard Helvetica fonts, AcroForm DR, and Multiply ExtGState on writer."""
    helv_ref = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    }))
    helvb_ref = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica-Bold"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    }))
    gs_ref = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/ExtGState"),
        NameObject("/BM"): NameObject("/Multiply"),
        NameObject("/ca"): FloatObject(opacity),
        NameObject("/CA"): FloatObject(opacity),
        NameObject("/AIS"): BooleanObject(False),
    }))
    root = writer._root_object
    acro = root.get("/AcroForm")
    acro_dict = acro.get_object() if acro is not None else DictionaryObject()
    if NameObject("/Fields") not in acro_dict:
        acro_dict[NameObject("/Fields")] = ArrayObject()
    acro_dict[NameObject("/NeedAppearances")] = BooleanObject(False)
    acro_dict[NameObject("/DR")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/Helv"): helv_ref,
            NameObject("/HelvB"): helvb_ref,
        })
    })
    if acro is None:
        root[NameObject("/AcroForm")] = writer._add_object(acro_dict)
    return helv_ref, helvb_ref, gs_ref


def _make_highlight_ap(
    writer: PdfWriter,
    quad_rects_pdf: list[tuple[float, float, float, float]],
    bbox_pdf: tuple[float, float, float, float],
    rgb: tuple[float, float, float],
    gs_ref,
):
    bx0, by0, bx1, by1 = bbox_pdf
    bw = max(1.0, bx1 - bx0)
    bh = max(1.0, by1 - by0)
    cmds = [f"q\n/H gs\n{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg"]
    for qx0, qy0, qx1, qy1 in quad_rects_pdf:
        lx0, ly0 = max(0.0, qx0 - bx0), max(0.0, qy0 - by0)
        lw = max(0.5, qx1 - qx0)
        lh = max(0.5, qy1 - qy0)
        r_cap = min(lh * 0.28, lw * 0.18)
        if lw > 2.2 * r_cap and lh > 2.0:
            x_l, x_r = lx0 + r_cap, lx0 + lw - r_cap
            cmds.append(
                f"{x_l:.2f} {ly0:.2f} m "
                f"{lx0:.2f} {ly0:.2f} {lx0:.2f} {ly0 + lh:.2f} {x_l:.2f} {ly0 + lh:.2f} c "
                f"{x_r:.2f} {ly0 + lh:.2f} l "
                f"{lx0 + lw:.2f} {ly0 + lh:.2f} {lx0 + lw:.2f} {ly0:.2f} {x_r:.2f} {ly0:.2f} c f"
            )
        else:
            cmds.append(f"{lx0:.2f} {ly0:.2f} {lw:.2f} {lh:.2f} re f")
    cmds.append("Q\n")
    ap = DecodedStreamObject()
    ap.set_data("\n".join(cmds).encode("latin-1", errors="replace"))
    ap[NameObject("/Type")] = NameObject("/XObject")
    ap[NameObject("/Subtype")] = NameObject("/Form")
    ap[NameObject("/BBox")] = RectangleObject((0.0, 0.0, bw, bh))
    ap[NameObject("/Matrix")] = ArrayObject([NumberObject(1), NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(0), NumberObject(0)])
    ap[NameObject("/Resources")] = DictionaryObject({
        NameObject("/ExtGState"): DictionaryObject({NameObject("/H"): gs_ref})
    })
    return writer._add_object(ap)


def _make_freetext_ap(
    writer: PdfWriter,
    text: str,
    rect_pdf: tuple[float, float, float, float],
    cb_bounds: tuple[float, float, float, float],
    font_ref,
    font_key: str,
    font_rl: str,
    font_size: float,
    text_rgb: tuple[float, float, float],
    border_rgb: tuple[float, float, float] | None,
    bg_rgb: tuple[float, float, float] | None,
    border_w: float,
    align_center: bool = False,
    respect_height: bool = False,
):
    x0, y0, x1, y1 = rect_pdf
    cb_x0, cb_y0, cb_x1, cb_y1 = cb_bounds
    x0 = max(cb_x0 + 1.0, min(x0, cb_x1 - 12.0))
    x1 = min(cb_x1 - 1.0, max(x0 + 12.0, x1))
    w = max(12.0, x1 - x0)
    pad_x = 2.5 if align_center else 4.0
    lines = _wrap_pdf_lines(text, max(8.0, w - 2.0 * pad_x), font_rl, font_size)
    line_h = font_size * 1.24
    needed_h = len(lines) * line_h + (4.0 if align_center else 6.0)
    h = max(10.0, y1 - y0) if respect_height else max(y1 - y0, needed_h)
    y0 = max(cb_y0 + 1.0, y1 - h)
    y1 = min(cb_y1 - 1.0, y0 + h)
    h = max(8.0, y1 - y0)

    cmds: list[str] = []
    if bg_rgb is not None:
        cmds.append(f"{bg_rgb[0]:.3f} {bg_rgb[1]:.3f} {bg_rgb[2]:.3f} rg 0 0 {w:.2f} {h:.2f} re f")
    if border_rgb is not None and border_w > 0:
        inset = border_w * 0.5
        cmds.append(
            f"{border_rgb[0]:.3f} {border_rgb[1]:.3f} {border_rgb[2]:.3f} RG {border_w:.2f} w "
            f"{inset:.2f} {inset:.2f} {max(0.5, w - border_w):.2f} {max(0.5, h - border_w):.2f} re S"
        )
    cmds.append(f"q 0.8 0.8 {max(1.0, w - 1.6):.2f} {max(1.0, h - 1.6):.2f} re W n")
    block_h = len(lines) * line_h
    if align_center:
        start_y = (h + block_h) * 0.5 - font_size * 0.90
    else:
        start_y = h - 3.0 - font_size * 0.88
    for i, ln in enumerate(lines):
        if not ln:
            continue
        lw = pdfmetrics.stringWidth(ln, font_rl, font_size)
        tx = max(pad_x, (w - lw) * 0.5) if align_center else pad_x
        ty = start_y - i * line_h
        cmds.append(
            f"BT {text_rgb[0]:.3f} {text_rgb[1]:.3f} {text_rgb[2]:.3f} rg "
            f"/{font_key} {font_size:.1f} Tf 1 0 0 1 {tx:.2f} {ty:.2f} Tm ({_pdf_str_escape(ln)}) Tj ET"
        )
    cmds.append("Q\n")

    ap = DecodedStreamObject()
    ap.set_data("\n".join(cmds).encode("latin-1", errors="replace"))
    ap[NameObject("/Type")] = NameObject("/XObject")
    ap[NameObject("/Subtype")] = NameObject("/Form")
    ap[NameObject("/BBox")] = RectangleObject((0.0, 0.0, w, h))
    ap[NameObject("/Matrix")] = ArrayObject([NumberObject(1), NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(0), NumberObject(0)])
    ap[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject(f"/{font_key}"): font_ref})
    })
    return writer._add_object(ap), (x0, y0, x1, y1)


def _make_square_ap(
    writer: PdfWriter,
    w: float,
    h: float,
    stroke_rgb: tuple[float, float, float],
    border_w: float,
    dash: tuple[float, float] | None = None,
):
    bw = max(0.5, border_w)
    inset = bw * 0.5
    dash_cmd = f"[{dash[0]:.1f} {dash[1]:.1f}] 0 d " if dash else ""
    stream = (
        f"q {stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG {bw:.2f} w {dash_cmd}"
        f"{inset:.2f} {inset:.2f} {max(0.5, w - bw):.2f} {max(0.5, h - bw):.2f} re S Q\n"
    )
    ap = DecodedStreamObject()
    ap.set_data(stream.encode("latin-1", errors="replace"))
    ap[NameObject("/Type")] = NameObject("/XObject")
    ap[NameObject("/Subtype")] = NameObject("/Form")
    ap[NameObject("/BBox")] = RectangleObject((0.0, 0.0, max(1.0, w), max(1.0, h)))
    ap[NameObject("/Matrix")] = ArrayObject([NumberObject(1), NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(0), NumberObject(0)])
    return writer._add_object(ap)


def _make_markup_ap(
    writer: PdfWriter,
    quad_rects_pdf: list[tuple[float, float, float, float]],
    bbox_pdf: tuple[float, float, float, float],
    stroke_rgb: tuple[float, float, float],
    is_strike: bool = False,
):
    bx0, by0, bx1, by1 = bbox_pdf
    bw, bh = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
    cmds = [f"q 1 J {stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG"]
    for qx0, qy0, qx1, qy1 in quad_rects_pdf:
        lh = max(1.0, qy1 - qy0)
        lw_stroke = max(0.9, min(2.0, lh * 0.085))
        lx0, lx1 = max(0.0, qx0 - bx0), max(0.5, qx1 - bx0)
        ly = max(0.4, (qy0 - by0) + (lh * 0.48 if is_strike else max(0.8, lh * 0.12)))
        cmds.append(f"{lw_stroke:.2f} w {lx0:.2f} {ly:.2f} m {lx1:.2f} {ly:.2f} l S")
    cmds.append("Q\n")
    ap = DecodedStreamObject()
    ap.set_data("\n".join(cmds).encode("latin-1", errors="replace"))
    ap[NameObject("/Type")] = NameObject("/XObject")
    ap[NameObject("/Subtype")] = NameObject("/Form")
    ap[NameObject("/BBox")] = RectangleObject((0.0, 0.0, bw, bh))
    ap[NameObject("/Matrix")] = ArrayObject([NumberObject(1), NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(0), NumberObject(0)])
    return writer._add_object(ap)


def _extract_words_text_in_rects(
    words: list[tuple[float, float, float, float, str, int, int]],
    norm_rects: list[list[float]],
    pw: float,
    ph: float,
) -> str:
    if not words or not norm_rects or pw <= 0 or ph <= 0:
        return ""
    picked: list[tuple[int, int, float, str]] = []
    seen: set[int] = set()
    for nr in norm_rects:
        if not isinstance(nr, (list, tuple)) or len(nr) < 4:
            continue
        rx0, ry0, rx1, ry1 = float(nr[0]) * pw, float(nr[1]) * ph, float(nr[2]) * pw, float(nr[3]) * ph
        for wi, w in enumerate(words):
            if wi in seen:
                continue
            cx = (w[0] + w[2]) * 0.5
            cy = (w[1] + w[3]) * 0.5
            if (rx0 - 2.0) <= cx <= (rx1 + 2.0) and (ry0 - 2.0) <= cy <= (ry1 + 2.0):
                seen.add(wi)
                picked.append((w[5], w[6], w[0], w[4]))
    picked.sort(key=lambda t: (t[0], t[1], t[2]))
    return normalize_text(" ".join(t[3] for t in picked))


def _make_ink_ap(writer: PdfWriter, pts_pdf: list[tuple[float, float]], bbox_pdf: tuple[float, float, float, float], stroke_rgb: tuple[float, float, float], stroke_w: float):
    bx0, by0, bx1, by1 = bbox_pdf
    bw, bh = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
    cmds = [f"q 1 J 1 j {stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG {stroke_w:.2f} w"]
    for i, (px, py) in enumerate(pts_pdf):
        op = "m" if i == 0 else "l"
        cmds.append(f"{px - bx0:.2f} {py - by0:.2f} {op}")
    cmds.append("S Q\n")
    ap = DecodedStreamObject()
    ap.set_data("\n".join(cmds).encode("latin-1", errors="replace"))
    ap[NameObject("/Type")] = NameObject("/XObject")
    ap[NameObject("/Subtype")] = NameObject("/Form")
    ap[NameObject("/BBox")] = RectangleObject((0.0, 0.0, bw, bh))
    ap[NameObject("/Matrix")] = ArrayObject([NumberObject(1), NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(0), NumberObject(0)])
    return writer._add_object(ap)


class HighlightAppAPI:
    def __init__(self):
        self._window: webview.Window | None = None
        self._is_maximized = True
        self._is_fullscreen = False
        self._doc: pdfium.PdfDocument | None = None
        self._pdf_path: str = ""
        self._pdf_bytes: bytes = b""
        self._doc_id: str = ""
        self._has_custom_pages: bool = False
        self._pdf_dirty: bool = False
        self._run_token: int = 0
        self._closing: bool = False
        self._doc_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._export_lock = threading.Lock()
        self._bg_export_lock = threading.Lock()
        self._bg_export_pending: tuple[str, str, bytes, str, dict] | None = None
        self._bg_export_thread: threading.Thread | None = None
        self._summary_cache: dict[str, tuple[int, int, dict]] = {}
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._update_stop_event = threading.Event()
        self._update_worker: threading.Thread | None = None
        self._version_info = load_bundled_version_info()
        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        self._cleanup_old_updates()

    def _cleanup_old_updates(self) -> None:
        try:
            if UPDATES_DIR.exists():
                for p in UPDATES_DIR.iterdir():
                    try:
                        p.unlink()
                    except Exception:
                        pass
            if getattr(sys, "frozen", False):
                bak = Path(f"{sys.executable}.bak")
                if bak.exists():
                    bak.unlink()
        except Exception:
            pass

    def _attach_window(self, window: webview.Window) -> None:
        self._window = window

    def _eval(self, js_code: str) -> None:
        win = self._window
        if self._closing or win is None:
            return
        try:
            win.evaluate_js(js_code)
        except Exception:
            pass

    # Window controls (pixel-aligned to monitor working area on frameless Windows)
    def _apply_winforms_rect(self, use_full_monitor: bool = False, centered_restore: bool = False) -> None:
        win = self._window
        if win is None:
            return
        wx, wy, ww, wh = get_screen_work_area()
        form = getattr(win, "native", None)
        if form is not None and sys.platform == "win32":
            try:
                import clr  # type: ignore
                clr.AddReference("System.Windows.Forms")
                clr.AddReference("System.Drawing")
                from System import Action  # type: ignore
                from System.Drawing import Rectangle  # type: ignore
                from System.Windows.Forms import FormWindowState, Screen  # type: ignore

                def _do() -> None:
                    scr = Screen.FromControl(form)
                    work = scr.WorkingArea
                    full = scr.Bounds
                    form.MaximizedBounds = work
                    form.WindowState = FormWindowState.Normal
                    if centered_restore:
                        rw = max(960, int(round(work.Width * 0.84)))
                        rh = max(620, int(round(work.Height * 0.84)))
                        rx = int(work.Left + (work.Width - rw) // 2)
                        ry = int(work.Top + (work.Height - rh) // 2)
                        form.Bounds = Rectangle(rx, ry, rw, rh)
                    elif use_full_monitor:
                        form.Bounds = Rectangle(full.Left, full.Top, full.Width, full.Height)
                    else:
                        form.Bounds = Rectangle(work.Left, work.Top, work.Width, work.Height)

                if form.InvokeRequired:
                    form.Invoke(Action(_do))
                else:
                    _do()
                return
            except Exception:
                pass
        try:
            if centered_restore:
                rw = max(960, int(round(ww * 0.84)))
                rh = max(620, int(round(wh * 0.84)))
                win.move(int(wx + (ww - rw) // 2), int(wy + (wh - rh) // 2))
                win.resize(rw, rh)
            else:
                win.move(wx, wy)
                win.resize(ww, wh)
        except Exception:
            pass

    def _on_window_shown(self) -> None:
        self._is_maximized = True
        self._is_fullscreen = False
        self._apply_winforms_rect(use_full_monitor=False, centered_restore=False)
        self._eval("if (typeof onWindowStateChanged === 'function') onWindowStateChanged(true, false);")

    def minimize_window(self) -> None:
        if self._window is not None:
            self._window.minimize()

    def toggle_maximize_window(self) -> None:
        if self._window is None:
            return
        if self._is_fullscreen:
            self._is_fullscreen = False
            self._is_maximized = True
            self._apply_winforms_rect(use_full_monitor=False, centered_restore=False)
        elif self._is_maximized:
            self._is_maximized = False
            self._apply_winforms_rect(centered_restore=True)
        else:
            self._is_maximized = True
            self._apply_winforms_rect(use_full_monitor=False, centered_restore=False)
        self._eval(f"if (typeof onWindowStateChanged === 'function') onWindowStateChanged({json.dumps(self._is_maximized)}, {json.dumps(self._is_fullscreen)});")

    def toggle_fullscreen_window(self) -> dict:
        if self._window is None:
            return {"isFullscreen": False, "isMaximized": self._is_maximized}
        self._is_fullscreen = not self._is_fullscreen
        if self._is_fullscreen:
            self._is_maximized = True
            self._apply_winforms_rect(use_full_monitor=True, centered_restore=False)
        else:
            self._is_maximized = True
            self._apply_winforms_rect(use_full_monitor=False, centered_restore=False)
        self._eval(f"if (typeof onWindowStateChanged === 'function') onWindowStateChanged({json.dumps(self._is_maximized)}, {json.dumps(self._is_fullscreen)});")
        return {"isFullscreen": self._is_fullscreen, "isMaximized": self._is_maximized}

    def close_window(self) -> None:
        self._closing = True
        self._run_token += 1
        self._stop_event.set()
        self._update_stop_event.set()
        with self._bg_export_lock:
            self._bg_export_pending = None
        win = self._window
        self._window = None
        with self._doc_lock:
            if self._doc is not None:
                try:
                    self._doc.close()
                except Exception:
                    pass
                self._doc = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    # Config persistence (single local API key + 14 colours + topic coding mode)
    def _load_config(self) -> dict:
        cfg = {
            "provider": "gemini",
            "api_key": os.environ.get("GEMINI_API_KEY", ""),
            "api_base_url": "",
            "model_name": "gemini-3.5-flash-lite",
            "subject": "Auto (NCERT)",
            "exam_focus": "auto",
            "color_mode": "hybrid",
            "opt_pyq_tags": True,
            "opt_formula_boxes": True,
            "opt_flowcharts": True,
            "opt_legend_page": True,
            "opt_cross_page_ctx": True,
            "opacity": 0.38,
            "animations_enabled": True,
            "swatches": None,
            "hidden_categories": [],
            "theme": dict(DEFAULT_THEME),
            "update_repo": self._version_info.get("github_repo", DEFAULT_APP_META["github_repo"]),
            "update_url": self._version_info.get("manifest_url", ""),
            "auto_check_updates": True,
        }
        if CONFIG_PATH.exists():
            try:
                saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                for k in (
                    "provider",
                    "api_base_url",
                    "subject",
                    "exam_focus",
                    "color_mode",
                    "opt_pyq_tags",
                    "opt_formula_boxes",
                    "opt_flowcharts",
                    "opt_legend_page",
                    "opt_cross_page_ctx",
                    "animations_enabled",
                    "update_repo",
                    "update_url",
                    "auto_check_updates",
                ):
                    if k in saved:
                        cfg[k] = saved[k]
                if cfg["provider"] not in AI_PROVIDERS:
                    cfg["provider"] = "gemini"
                single_key = str(saved.get("api_key", "")).strip()
                if not single_key and isinstance(saved.get("api_keys"), list) and saved["api_keys"]:
                    # Migrate legacy multi-key config down to a single key
                    active_id = str(saved.get("active_key_id", ""))
                    match = next(
                        (k for k in saved["api_keys"] if isinstance(k, dict) and str(k.get("id", "")) == active_id and str(k.get("key", "")).strip()),
                        None,
                    )
                    if match is None:
                        match = next((k for k in saved["api_keys"] if isinstance(k, dict) and str(k.get("key", "")).strip()), None)
                    if match:
                        single_key = str(match["key"]).strip()
                if single_key:
                    cfg["api_key"] = single_key
                if saved.get("model_name") and saved["model_name"] not in ("gemini-2.5-flash", "gemini-2.0-flash"):
                    cfg["model_name"] = saved["model_name"]
                if isinstance(saved.get("opacity"), (int, float)):
                    cfg["opacity"] = float(saved["opacity"])
                if isinstance(saved.get("swatches"), list) and len(saved["swatches"]) >= 1:
                    cfg["swatches"] = saved["swatches"]
                if isinstance(saved.get("hidden_categories"), list):
                    cfg["hidden_categories"] = [str(x) for x in saved["hidden_categories"]]
                if isinstance(saved.get("theme"), dict):
                    merged_theme = dict(DEFAULT_THEME)
                    merged_theme.update({k: v for k, v in saved["theme"].items() if k in DEFAULT_THEME and v is not None})
                    cfg["theme"] = merged_theme
            except Exception:
                pass
        return cfg

    def _write_config(self, updates: dict) -> None:
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        # Drop legacy multi-key fields so only 1 key is ever stored locally
        for legacy in ("api_keys", "active_key_id", "auto_rotate_keys"):
            data.pop(legacy, None)
        data.update(updates)
        try:
            CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def save_ui_prefs(self, prefs: dict) -> None:
        updates = {}
        if "opacity" in prefs:
            updates["opacity"] = prefs.get("opacity", 0.38)
        if "animations_enabled" in prefs:
            updates["animations_enabled"] = bool(prefs.get("animations_enabled", True))
        if "swatches" in prefs and prefs.get("swatches") is not None:
            updates["swatches"] = prefs.get("swatches")
        if "hidden_categories" in prefs and isinstance(prefs.get("hidden_categories"), list):
            updates["hidden_categories"] = [str(x) for x in prefs["hidden_categories"]]
        if "theme" in prefs and isinstance(prefs.get("theme"), dict):
            merged_theme = dict(DEFAULT_THEME)
            merged_theme.update({k: v for k, v in prefs["theme"].items() if k in DEFAULT_THEME and v is not None})
            updates["theme"] = merged_theme
        if updates:
            self._write_config(updates)

    def save_ai_settings(self, opts: dict) -> dict:
        provider = str(opts.get("provider", "gemini")).strip().lower()
        if provider not in AI_PROVIDERS:
            provider = "gemini"
        active_key = str(opts.get("api_key", "")).strip()
        base_url = str(opts.get("api_base_url", "")).strip()
        default_m = AI_PROVIDERS[provider]["default_model"]
        model_name = str(opts.get("model_name", default_m)).strip() or default_m
        self._write_config({
            "provider": provider,
            "api_key": active_key,
            "api_base_url": base_url,
            "model_name": model_name,
            "subject": str(opts.get("subject", "Auto (NCERT)")),
            "exam_focus": str(opts.get("exam_focus", "auto")).strip().lower() if str(opts.get("exam_focus", "auto")).strip().lower() in ("auto", "neet", "jee", "both") else "auto",
            "color_mode": str(opts.get("color_mode", "hybrid")),
            "opt_pyq_tags": bool(opts.get("enable_pyq", True)),
            "opt_formula_boxes": bool(opts.get("enable_formulas", True)),
            "opt_flowcharts": bool(opts.get("enable_flowcharts", True)),
            "opt_legend_page": bool(opts.get("add_legend", True)),
            "opt_cross_page_ctx": bool(opts.get("cross_page_ctx", True)),
        })
        return {"ok": True, "has_key": bool(active_key), "provider": provider}

    def get_initial_state(self) -> dict:
        logo_uri = ""
        icon_uri = ""
        logo_file = resource_path("assets/spectrastudy_logo.png")
        if not logo_file.exists():
            logo_file = resource_path("app_logo.png")
        if logo_file.exists():
            b64 = base64.b64encode(logo_file.read_bytes()).decode("ascii")
            logo_uri = f"data:image/png;base64,{b64}"
        icon_file = resource_path("assets/spectrastudy_icon.png")
        if icon_file.exists():
            b64i = base64.b64encode(icon_file.read_bytes()).decode("ascii")
            icon_uri = f"data:image/png;base64,{b64i}"
        else:
            icon_uri = logo_uri
        cfg = self._load_config()
        return {
            "iconDataUri": icon_uri,
            "logoDataUri": logo_uri,
            "config": cfg,
            "savedLibrary": self.list_saved_pdfs(),
            "appVersion": self._version_info.get("version", "1.0.0"),
            "appName": "SpectraStudy",
            "licenses": THIRD_PARTY_LICENSES,
            "configPath": str(CONFIG_PATH),
            "libraryDir": str(LIBRARY_DIR),
            "isFrozen": bool(getattr(sys, "frozen", False)),
            "exePath": str(Path(sys.executable).resolve()) if getattr(sys, "frozen", False) else "",
            "isMaximized": self._is_maximized,
            "isFullscreen": self._is_fullscreen,
        }

    # App Auto-Updater Methods
    def save_update_settings(self, opts: dict) -> dict:
        repo = str((opts or {}).get("update_repo", "")).strip() or DEFAULT_APP_META["github_repo"]
        url = str((opts or {}).get("update_url", "")).strip()
        auto_chk = bool((opts or {}).get("auto_check_updates", True))
        self._write_config({
            "update_repo": repo,
            "update_url": url,
            "auto_check_updates": auto_chk,
        })
        return {"ok": True, "update_repo": repo, "update_url": url, "auto_check_updates": auto_chk}

    def check_for_updates(self, opts: dict | None = None) -> dict:
        cfg = self._load_config()
        repo = str((opts or {}).get("update_repo", cfg.get("update_repo", ""))).strip()
        url = str((opts or {}).get("update_url", cfg.get("update_url", ""))).strip()
        return resolve_update_manifest(repo, url, local_version=self._version_info.get("version", "1.0.0"))

    def start_update_download(self, opts: dict | None = None) -> dict:
        if self._update_worker and self._update_worker.is_alive():
            return {"error": "An update download is already in progress."}
        dl_url = str((opts or {}).get("download_url", "")).strip()
        expected_sha = str((opts or {}).get("sha256", "")).lower().strip()
        pending_count = int((opts or {}).get("pending_count") or 1)
        target_ver = str((opts or {}).get("latest_version") or "").lstrip("vV").strip()
        if not dl_url:
            info = self.check_for_updates(opts)
            if not info.get("ok") or not info.get("download_url"):
                return {"error": info.get("error") or "No downloadable update asset found."}
            dl_url = info["download_url"]
            expected_sha = str(info.get("sha256") or expected_sha).lower().strip()
            pending_count = int(info.get("pending_count") or pending_count)
            target_ver = str(info.get("latest_version") or target_ver).lstrip("vV").strip()

        if not getattr(sys, "frozen", False):
            return {
                "error": "Self-install applies to the packaged SpectraStudy.exe. Run build_release.py when running directly from Python source.",
            }

        target_exe = Path(sys.executable).resolve()
        test_write = target_exe.parent / ".spectrastudy_write_test"
        try:
            test_write.write_text("ok", encoding="utf-8")
            test_write.unlink()
        except Exception:
            return {
                "error": f"No write permission in {target_exe.parent}. Move SpectraStudy.exe to Desktop or reinstall via Setup.",
            }

        self._update_stop_event.clear()
        self._update_worker = threading.Thread(
            target=self._run_update_download,
            args=(dl_url, expected_sha, target_exe, pending_count, target_ver),
            daemon=True,
        )
        self._update_worker.start()
        return {"started": True}

    def cancel_update_download(self) -> None:
        self._update_stop_event.set()

    def _run_update_download(self, dl_url: str, expected_sha: str, target_exe: Path, pending_count: int = 1, target_ver: str = "") -> None:
        try:
            UPDATES_DIR.mkdir(parents=True, exist_ok=True)
            is_zip = ".zip" in dl_url.lower().split("?")[0]
            raw_dl = UPDATES_DIR / ("SpectraStudy.download.zip" if is_zip else "SpectraStudy.download.exe")
            if raw_dl.exists():
                raw_dl.unlink()

            lbl = (
                f"all {pending_count} updates (→ v{target_ver})"
                if pending_count > 1 and target_ver
                else (f"update v{target_ver}" if target_ver else "update")
            )
            self._eval(f"onUpdateProgress(2, {json.dumps(f'Connecting for {lbl}...')})")
            src_local = Path(dl_url)
            if not dl_url.startswith(("http://", "https://")) and src_local.exists():
                shutil.copy2(src_local, raw_dl)
                self._eval(f"onUpdateProgress(90, {json.dumps(f'Verifying {lbl}...')})")
            else:
                req = urllib.request.Request(dl_url, headers={"User-Agent": "SpectraStudy-Updater/1.0"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    last_report = 0.0
                    with raw_dl.open("wb") as out_f:
                        while True:
                            if self._update_stop_event.is_set() or self._closing:
                                return
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            done += len(chunk)
                            now = time.monotonic()
                            if now - last_report >= 0.15:
                                last_report = now
                                pct = min(92, int(round((done / total) * 90))) if total > 0 else 45
                                mb_done = done / (1024 * 1024)
                                mb_tot = total / (1024 * 1024)
                                msg = f"Downloading {lbl}... {mb_done:.1f} / {mb_tot:.1f} MB" if total > 0 else f"Downloading {lbl}... {mb_done:.1f} MB"
                                self._eval(f"onUpdateProgress({pct}, {json.dumps(msg)})")

            if self._update_stop_event.is_set() or self._closing:
                raw_dl.unlink(missing_ok=True)
                return

            self._eval(f"onUpdateProgress(95, {json.dumps('Verifying checksum & staging update...')})")
            staged_exe = stage_update_binary(raw_dl, UPDATES_DIR, expected_sha256=expected_sha)
            try:
                raw_dl.unlink()
            except Exception:
                pass

            self._launch_self_replace(staged_exe, target_exe)
        except Exception as exc:
            self._eval(f"onUpdateError({json.dumps(_format_network_error(exc, 'update server'))})")

    def install_update_from_file(self) -> dict:
        if self._window is None:
            return {}
        if not getattr(sys, "frozen", False):
            return {"error": "File self-update works inside the packaged SpectraStudy.exe."}
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("SpectraStudy Update (*.exe;*.zip)",),
        )
        if not result:
            return {}
        chosen = Path(result[0] if isinstance(result, (list, tuple)) else result)
        try:
            staged_exe = stage_update_binary(chosen, UPDATES_DIR)
            self._launch_self_replace(staged_exe, Path(sys.executable).resolve())
            return {"ok": True, "restarting": True}
        except Exception as exc:
            return {"error": str(exc)}

    def _launch_self_replace(self, staged_exe: Path, target_exe: Path) -> None:
        ps_script = write_windows_update_helper(staged_exe, target_exe, os.getpid(), UPDATES_DIR)
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(ps_script),
                "-AppPid",
                str(os.getpid()),
                "-StagedExe",
                str(staged_exe),
                "-TargetExe",
                str(target_exe),
            ],
            creationflags=creation_flags,
            close_fds=True,
        )
        self._eval(f"onUpdateProgress(100, {json.dumps('Restarting into updated SpectraStudy...')})")
        threading.Timer(0.25, self.close_window).start()

    # In-App Saved PDFs Library & Auto-Save Helpers
    def _compute_doc_id(self, path: str, raw_bytes: bytes) -> str:
        stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(path).stem).strip("_")[:40] or "ncert"
        digest = hashlib.sha1(raw_bytes[:65536] + str(len(raw_bytes)).encode()).hexdigest()[:10]
        return f"{stem}_{digest}"

    def list_saved_pdfs(self) -> list[dict]:
        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        items = []
        seen_paths: set[str] = set()
        with self._save_lock:
            for meta_file in LIBRARY_DIR.glob("*.meta.json"):
                key = str(meta_file)
                seen_paths.add(key)
                try:
                    st = meta_file.stat()
                    cached = self._summary_cache.get(key)
                    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                        summary = cached[2]
                        if os.path.exists(summary["saved_pdf_path"]):
                            items.append(summary)
                        continue
                    m = json.loads(meta_file.read_text(encoding="utf-8"))
                    pdf_file = LIBRARY_DIR / f"{m['doc_id']}.pdf"
                    if pdf_file.exists():
                        fname = m.get("filename", "NCERT.pdf")
                        base_look = default_book_look(fname, m["doc_id"])
                        if isinstance(m.get("book_look"), dict):
                            base_look.update({k: v for k, v in m["book_look"].items() if v is not None})
                        summary = {
                            "doc_id": m["doc_id"],
                            "filename": fname,
                            "total_pages": m.get("total_pages", 0),
                            "last_page": m.get("last_page", 1),
                            "highlight_count": m.get("highlight_count", 0),
                            "updated_at": m.get("updated_at", 0),
                            "updated_label": m.get("updated_label", ""),
                            "is_auto": m.get("is_auto", True),
                            "saved_pdf_path": str(pdf_file),
                            "book_look": base_look,
                        }
                        self._summary_cache[key] = (st.st_mtime_ns, st.st_size, summary)
                        items.append(summary)
                except Exception:
                    pass
            for stale_key in list(self._summary_cache.keys()):
                if stale_key not in seen_paths:
                    self._summary_cache.pop(stale_key, None)
        items.sort(key=lambda x: x.get("updated_at", 0), reverse=True)
        return items

    def update_book_look(self, doc_id: str, look: dict) -> dict:
        meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"
        with self._save_lock:
            if not meta_file.exists():
                return {"error": "Book not found in app library."}
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                return {"error": "Failed to read book metadata."}

            merged = default_book_look(meta.get("filename", "NCERT.pdf"), doc_id)
            if isinstance(meta.get("book_look"), dict):
                merged.update(meta["book_look"])
            if isinstance(look, dict):
                for k in ("title", "subtitle", "cover_style", "cover_color", "accent_color", "pattern", "emblem", "cover_image"):
                    if k in look and look[k] is not None:
                        merged[k] = str(look[k])
            meta["book_look"] = merged
            tmp_meta = LIBRARY_DIR / f"{doc_id}.{threading.get_ident()}.meta.tmp"
            tmp_meta.write_text(json.dumps(meta), encoding="utf-8")
            os.replace(tmp_meta, meta_file)
            self._summary_cache.pop(str(meta_file), None)
        return {"ok": True, "book_look": merged, "library": self.list_saved_pdfs()}

    def pick_book_cover_image(self) -> dict:
        if self._window is None:
            return {}
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Image Files (*.png;*.jpg;*.jpeg;*.webp)",),
        )
        if not result:
            return {}
        img_path = result[0] if isinstance(result, (list, tuple)) else result
        if not img_path or not os.path.exists(img_path):
            return {}
        try:
            with Image.open(img_path) as im:
                im_rgb = im.convert("RGB").resize((320, 440), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im_rgb.save(buf, format="JPEG", quality=82, optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return {"dataUri": f"data:image/jpeg;base64,{b64}"}
        except Exception as exc:
            return {"error": f"Could not load image: {exc}"}

    def _schedule_bg_pdf_export(
        self, doc_id: str, out_path: str, raw_bytes: bytes, src_path: str, payload: dict
    ) -> None:
        with self._bg_export_lock:
            self._bg_export_pending = (doc_id, out_path, raw_bytes, src_path, payload)
            if self._bg_export_thread is not None and self._bg_export_thread.is_alive():
                return
            t = threading.Thread(target=self._run_bg_pdf_export, daemon=True)
            self._bg_export_thread = t
            t.start()

    def _run_bg_pdf_export(self) -> None:
        while not self._closing:
            time.sleep(0.35)
            with self._bg_export_lock:
                job = self._bg_export_pending
                self._bg_export_pending = None
                if job is None:
                    self._bg_export_thread = None
                    return
            doc_id, out_path, raw_bytes, src_path, payload = job
            meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"
            if self._closing or not meta_file.exists():
                continue
            try:
                self.export_pdf(
                    out_path,
                    payload,
                    raw_bytes_override=raw_bytes,
                    src_path_override=src_path,
                    fast_mode=True,
                    require_meta_file=meta_file,
                )
            except Exception:
                pass

    def auto_save_session(self, payload: dict) -> dict:
        """Persist current highlights/annotations/pages fast; export PDF annotations asynchronously."""
        with self._doc_lock:
            if not self._doc_id or not self._pdf_bytes:
                return {"ok": False}
            doc_id = self._doc_id
            src_path = self._pdf_path
            raw_bytes = self._pdf_bytes
            total_pages = len(self._doc) if self._doc is not None else 0
            has_custom_pages = self._has_custom_pages
            pdf_dirty = self._pdf_dirty
            self._pdf_dirty = False

        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        in_app_pdf = LIBRARY_DIR / f"{doc_id}.pdf"
        meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"

        highlights = payload.get("highlights") or {}
        annots = payload.get("annots") or {}
        hl_count = sum(len(v) for v in highlights.values())

        with self._save_lock:
            old_meta = {}
            if meta_file.exists():
                try:
                    old_meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    old_meta = {}

            # Ensure base in-app PDF file exists right away without blocking garbage=4 rebuilds
            if not in_app_pdf.exists() or pdf_dirty:
                tmp_pdf = LIBRARY_DIR / f"{doc_id}.{threading.get_ident()}.base.tmp"
                try:
                    tmp_pdf.write_bytes(raw_bytes)
                    os.replace(tmp_pdf, in_app_pdf)
                finally:
                    if tmp_pdf.exists():
                        try:
                            tmp_pdf.unlink()
                        except Exception:
                            pass

            fname = os.path.basename(src_path)
            book_look = default_book_look(fname, doc_id)
            if isinstance(old_meta.get("book_look"), dict):
                book_look.update({k: v for k, v in old_meta["book_look"].items() if v is not None})

            meta = {
                "doc_id": doc_id,
                "filename": fname,
                "source_path": src_path,
                "total_pages": total_pages,
                "last_page": int(payload.get("current_page", 1)),
                "opacity": float(payload.get("opacity", 0.38)),
                "highlight_count": hl_count,
                "highlights": highlights,
                "annots": annots,
                "topicMap": payload.get("topicMap") or [],
                "has_custom_pages": bool(has_custom_pages or old_meta.get("has_custom_pages")),
                "book_look": book_look,
                "updated_at": time.time(),
                "updated_label": time.strftime("%d %b %I:%M %p"),
                "is_auto": bool(payload.get("is_auto", True)),
            }
            tmp_meta = LIBRARY_DIR / f"{doc_id}.{threading.get_ident()}.meta.tmp"
            tmp_meta.write_text(json.dumps(meta), encoding="utf-8")
            os.replace(tmp_meta, meta_file)
            self._summary_cache.pop(str(meta_file), None)

        # Never prepend a legend page into the in-app library PDF (that shifts page indices on reopen!)
        save_payload = {**payload, "add_legend": False}
        if bool(payload.get("is_auto", True)):
            self._schedule_bg_pdf_export(doc_id, str(in_app_pdf), raw_bytes, src_path, save_payload)
        else:
            with self._bg_export_lock:
                if self._bg_export_pending and self._bg_export_pending[0] == doc_id:
                    self._bg_export_pending = None
            try:
                self.export_pdf(
                    str(in_app_pdf),
                    save_payload,
                    raw_bytes_override=raw_bytes,
                    src_path_override=src_path,
                    fast_mode=True,
                    require_meta_file=meta_file,
                )
            except Exception:
                pass

        return {
            "ok": True,
            "doc_id": doc_id,
            "saved_pdf_path": str(in_app_pdf),
            "updated_label": meta["updated_label"],
            "library": self.list_saved_pdfs(),
        }

    def open_saved_pdf(self, doc_id: str) -> dict:
        meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"
        pdf_file = LIBRARY_DIR / f"{doc_id}.pdf"
        if not pdf_file.exists():
            return {"error": "Saved PDF not found in app library."}

        meta = {}
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        display_path = meta.get("source_path") or str(pdf_file)
        return self.load_pdf(str(pdf_file), saved_meta=meta if meta else None, forced_doc_id=doc_id, display_path=display_path)

    def delete_saved_pdf(self, doc_id: str) -> dict:
        with self._bg_export_lock:
            if self._bg_export_pending and self._bg_export_pending[0] == doc_id:
                self._bg_export_pending = None
        with self._doc_lock:
            if self._doc_id == doc_id:
                self._run_token += 1
                self._stop_event.set()
                self._doc_id = ""
                self._pdf_path = ""
                self._pdf_bytes = b""
                self._has_custom_pages = False
                self._pdf_dirty = False
                if self._doc is not None:
                    try:
                        self._doc.close()
                    except Exception:
                        pass
                    self._doc = None
        with self._export_lock:
            with self._save_lock:
                self._summary_cache.pop(str(LIBRARY_DIR / f"{doc_id}.meta.json"), None)
                for ext in (".pdf", ".meta.json", ".meta.tmp"):
                    p = LIBRARY_DIR / f"{doc_id}{ext}"
                    if p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            pass
        return {"library": self.list_saved_pdfs()}

    # PDF Open, Render, Thumbnails & Save
    def open_pdf_dialog(self) -> dict:
        if self._window is None:
            return {}
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("PDF Files (*.pdf)",),
        )
        if not result:
            return {}
        return self.load_pdf(result[0])

    def load_pdf(self, path: str, saved_meta: dict | None = None, forced_doc_id: str | None = None, display_path: str | None = None) -> dict:
        if not path or not os.path.exists(path):
            return {}
        self._stop_event.set()
        raw_bytes = Path(path).read_bytes()
        doc_id = forced_doc_id or self._compute_doc_id(path, raw_bytes)

        if saved_meta is None:
            meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"
            if meta_file.exists():
                try:
                    saved_meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    saved_meta = None

        app_pdf_file = LIBRARY_DIR / f"{doc_id}.pdf"
        if saved_meta and saved_meta.get("has_custom_pages") and app_pdf_file.exists():
            raw_bytes = app_pdf_file.read_bytes()

        # Self-heal any library PDF that accidentally accumulated leading Legend page(s)
        if saved_meta is not None:
            cleaned_bytes, stripped_n = _strip_leading_legend_pages(raw_bytes)
            if stripped_n > 0:
                raw_bytes = cleaned_bytes
                try:
                    tmp_fix = LIBRARY_DIR / f"{doc_id}.{threading.get_ident()}.heal.tmp"
                    tmp_fix.write_bytes(raw_bytes)
                    os.replace(tmp_fix, app_pdf_file)
                    meta_file = LIBRARY_DIR / f"{doc_id}.meta.json"
                    if meta_file.exists():
                        m_fix = json.loads(meta_file.read_text(encoding="utf-8"))
                        with pdfium.PdfDocument(raw_bytes) as _tmp_d:
                            m_fix["total_pages"] = len(_tmp_d)
                        saved_meta["total_pages"] = m_fix["total_pages"]
                        tmp_m = LIBRARY_DIR / f"{doc_id}.{threading.get_ident()}.meta.tmp"
                        tmp_m.write_text(json.dumps(m_fix), encoding="utf-8")
                        os.replace(tmp_m, meta_file)
                        self._summary_cache.pop(str(meta_file), None)
                except Exception:
                    pass

        eff_path = display_path or path
        with self._doc_lock:
            self._run_token += 1
            if self._doc is not None:
                try:
                    self._doc.close()
                except Exception:
                    pass
            doc = pdfium.PdfDocument(raw_bytes)
            self._doc = doc
            self._pdf_path = eff_path
            self._pdf_bytes = raw_bytes
            self._doc_id = doc_id
            self._has_custom_pages = bool(saved_meta and saved_meta.get("has_custom_pages"))
            self._pdf_dirty = False

            page_sizes = []
            existing_highlights: dict[str, list] = {}
            existing_annots: dict[str, dict] = {}
            hl_counter = 1

            reader = PdfReader(io.BytesIO(raw_bytes))
            outline = extract_pdf_outline(reader)
            for idx in range(len(doc)):
                p_size = doc.get_page_size(idx)
                pw, ph = float(p_size[0]), float(p_size[1])
                page_sizes.append({"w": pw, "h": ph})

                if not saved_meta and idx < len(reader.pages):
                    r_page = reader.pages[idx]
                    cb = r_page.cropbox
                    cb_x0, cb_y1 = float(cb.left), float(cb.top)
                    cw = max(1.0, float(cb.width))
                    ch = max(1.0, float(cb.height))
                    page_hls = []
                    p_ann = {"formulas": [], "checks": [], "pyqs": [], "flowcharts": [], "textboxes": []}
                    imp_pyq_lines: list[tuple[str, list[float]]] = []
                    annots_ref = r_page.get("/Annots")
                    if annots_ref:
                        for annot_obj in annots_ref.get_object():
                            try:
                                annot = annot_obj.get_object()
                                st = str(annot.get("/Subtype", ""))
                                if st == "/Highlight":
                                    col_arr = annot.get("/C")
                                    stroke = [float(x) for x in col_arr] if col_arr and len(col_arr) >= 3 else (1.0, 0.92, 0.2)
                                    hex_col = rgb01_to_hex(stroke)
                                    qp = annot.get("/QuadPoints")
                                    rects = []
                                    if qp:
                                        qvals = [float(x) for x in qp]
                                        for k in range(0, len(qvals) - 7, 8):
                                            xs = [qvals[k + m] - cb_x0 for m in (0, 2, 4, 6)]
                                            ys_pdf = [qvals[k + m] for m in (1, 3, 5, 7)]
                                            y0_top = cb_y1 - max(ys_pdf)
                                            y1_top = cb_y1 - min(ys_pdf)
                                            rects.append([
                                                round(max(0.0, min(1.0, min(xs) / cw)), 5),
                                                round(max(0.0, min(1.0, y0_top / ch)), 5),
                                                round(max(0.0, min(1.0, max(xs) / cw)), 5),
                                                round(max(0.0, min(1.0, y1_top / ch)), 5),
                                            ])
                                    if not rects and annot.get("/Rect"):
                                        rv = [float(x) for x in annot.get("/Rect")]
                                        rects.append([
                                            round(max(0.0, min(1.0, (min(rv[0], rv[2]) - cb_x0) / cw)), 5),
                                            round(max(0.0, min(1.0, (cb_y1 - max(rv[1], rv[3])) / ch)), 5),
                                            round(max(0.0, min(1.0, (max(rv[0], rv[2]) - cb_x0) / cw)), 5),
                                            round(max(0.0, min(1.0, (cb_y1 - min(rv[1], rv[3])) / ch)), 5),
                                        ])
                                    if rects:
                                        page_hls.append({
                                            "id": f"imp_{hl_counter}",
                                            "colorHex": hex_col,
                                            "colorId": "custom",
                                            "isImported": True,
                                            "rects": rects,
                                        })
                                        hl_counter += 1
                                elif st == "/Square" and annot.get("/Rect"):
                                    rv = [float(x) for x in annot.get("/Rect")]
                                    sq_r = [
                                        round((min(rv[0], rv[2]) - cb_x0) / cw, 5),
                                        round((cb_y1 - max(rv[1], rv[3])) / ch, 5),
                                        round((max(rv[0], rv[2]) - cb_x0) / cw, 5),
                                        round((cb_y1 - min(rv[1], rv[3])) / ch, 5),
                                    ]
                                    sq_contents = str(annot.get("/Contents", "")).strip()
                                    bs_obj = annot.get("/BS")
                                    is_dashed = False
                                    try:
                                        if bs_obj is not None:
                                            is_dashed = str(bs_obj.get_object().get("/S", "")) == "/D"
                                    except Exception:
                                        pass
                                    if "(NCERT line)" in sq_contents or is_dashed:
                                        imp_pyq_lines.append((sq_contents, sq_r))
                                    else:
                                        p_ann["formulas"].append(sq_r)
                                elif st == "/FreeText" and annot.get("/Rect"):
                                    rv = [float(x) for x in annot.get("/Rect")]
                                    txt = str(annot.get("/Contents", "")).strip()
                                    if not txt:
                                        continue
                                    nr = [
                                        round((min(rv[0], rv[2]) - cb_x0) / cw, 5),
                                        round((cb_y1 - max(rv[1], rv[3])) / ch, 5),
                                        round((max(rv[0], rv[2]) - cb_x0) / cw, 5),
                                        round((cb_y1 - min(rv[1], rv[3])) / ch, 5),
                                    ]
                                    txt_u = txt.upper()
                                    if ("NEET" in txt_u or "AIPMT" in txt_u or "JEE" in txt_u) and (nr[2] - nr[0]) <= 0.16:
                                        p_ann["pyqs"].append({
                                            "rect": nr,
                                            "text": txt,
                                            "fontsize": 5.6,
                                            "exam": _classify_pyq_exam(txt),
                                            "lineRects": [],
                                        })
                                    elif txt.startswith("[") or "->" in txt:
                                        p_ann["flowcharts"].append({"rect": nr, "text": txt, "noteType": "flowchart"})
                                    else:
                                        p_ann["textboxes"].append({
                                            "id": f"imp_tb_{hl_counter}",
                                            "rect": nr,
                                            "text": txt,
                                            "fontSize": 11,
                                            "colorHex": "#111827",
                                            "bgHex": "#FFFDF5",
                                        })
                                        hl_counter += 1
                            except Exception:
                                continue
                    for sq_contents, sq_r in imp_pyq_lines:
                        if p_ann["pyqs"]:
                            lbl_guess = sq_contents.replace("(NCERT line)", "").strip()
                            matches = [
                                q for q in p_ann["pyqs"]
                                if not lbl_guess or sanitize_ascii_pdf_text(q["text"]).replace("\n", " ") == lbl_guess
                            ] or p_ann["pyqs"]
                            best_q = min(matches, key=lambda q: abs(q["rect"][1] - sq_r[1]))
                            best_q.setdefault("lineRects", []).append(sq_r)
                    if page_hls:
                        existing_highlights[str(idx)] = page_hls
                    if any(p_ann.values()):
                        existing_annots[str(idx)] = p_ann

            restored = False
            restored_opacity = None
            restored_page = 1
            restored_topic_map = []
            if saved_meta:
                existing_highlights = saved_meta.get("highlights") or {}
                existing_annots = saved_meta.get("annots") or {}
                restored_opacity = saved_meta.get("opacity")
                restored_page = int(saved_meta.get("last_page", 1))
                restored_topic_map = saved_meta.get("topicMap") or []
                restored = True

            fname = os.path.basename(eff_path)
            book_look = default_book_look(fname, doc_id)
            if saved_meta and isinstance(saved_meta.get("book_look"), dict):
                book_look.update({k: v for k, v in saved_meta["book_look"].items() if v is not None})

            return {
                "doc_id": doc_id,
                "path": eff_path,
                "filename": fname,
                "total_pages": len(doc),
                "page_sizes": page_sizes,
                "existing_highlights": existing_highlights,
                "existing_annots": existing_annots,
                "restored": restored,
                "restored_opacity": restored_opacity,
                "restored_page": restored_page,
                "topic_map": restored_topic_map,
                "book_look": book_look,
                "outline": outline,
            }

    def search_text(self, query: str, max_hits: int = 250) -> dict:
        """Search current PDF using PDFium and return normalized top-left rects per hit."""
        q = str(query or "").strip()
        if len(q) < 1:
            return {"query": q, "hits": [], "truncated": False}
        hits: list[dict] = []
        truncated = False
        with self._doc_lock:
            if self._doc is None:
                return {"query": q, "hits": [], "truncated": False}
            total = len(self._doc)
            for idx in range(total):
                if len(hits) >= max_hits:
                    truncated = True
                    break
                page = self._doc.get_page(idx)
                try:
                    cb_x0, _cb_y0, cw, ch, cb_y1 = _page_crop_box(page)
                    if cw <= 0 or ch <= 0:
                        continue
                    tp = page.get_textpage()
                    try:
                        searcher = tp.search(q, match_case=False)
                        while len(hits) < max_hits:
                            found = searcher.get_next()
                            if found is None:
                                break
                            c_idx, count = found
                            n_rects = tp.count_rects(c_idx, count)
                            rects = []
                            for ri in range(n_rects):
                                l, b, r, t = tp.get_rect(ri)
                                rects.append([
                                    round(max(0.0, min(1.0, (float(l) - cb_x0) / cw)), 5),
                                    round(max(0.0, min(1.0, (cb_y1 - float(t)) / ch)), 5),
                                    round(max(0.0, min(1.0, (float(r) - cb_x0) / cw)), 5),
                                    round(max(0.0, min(1.0, (cb_y1 - float(b)) / ch)), 5),
                                ])
                            if rects:
                                hits.append({"page": idx, "rects": rects})
                        if len(hits) >= max_hits:
                            truncated = True
                    finally:
                        tp.close()
                except Exception:
                    continue
                finally:
                    page.close()
        return {"query": q, "hits": hits, "truncated": truncated}

    def insert_pdf_page(self, opts: dict) -> dict:
        with self._doc_lock:
            if self._doc is None or not self._pdf_bytes:
                return {"error": "Open a PDF first."}
            reader = PdfReader(io.BytesIO(self._pdf_bytes))
            total = len(reader.pages)
            try:
                index = int(opts.get("index", total))
            except Exception:
                index = total
            index = max(0, min(total, index))
            ref_idx = max(0, min(total - 1, index if index < total else total - 1))
            if total > 0:
                p_size = self._doc.get_page_size(ref_idx)
                pw, ph = float(p_size[0]), float(p_size[1])
            else:
                pw, ph = 595.0, 842.0

            tmpl_bytes = render_template_page_bytes(
                pw,
                ph,
                page_type=str(opts.get("page_type", "lined")),
                paper_tint=str(opts.get("paper_tint", "white")),
                title=str(opts.get("title", "")),
            )
            tmpl_reader = PdfReader(io.BytesIO(tmpl_bytes))
            writer = PdfWriter()
            for i in range(total):
                if i == index:
                    writer.add_page(tmpl_reader.pages[0])
                writer.add_page(reader.pages[i])
            if index >= total:
                writer.add_page(tmpl_reader.pages[0])

            out_buf = io.BytesIO()
            writer.write(out_buf)
            new_bytes = out_buf.getvalue()
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = pdfium.PdfDocument(new_bytes)
            self._pdf_bytes = new_bytes
            self._has_custom_pages = True
            self._pdf_dirty = True
            page_sizes = [
                {"w": float(self._doc.get_page_size(i)[0]), "h": float(self._doc.get_page_size(i)[1])}
                for i in range(len(self._doc))
            ]
            return {
                "ok": True,
                "inserted_at": index,
                "total_pages": len(self._doc),
                "page_sizes": page_sizes,
            }

    def delete_pdf_page(self, index: int) -> dict:
        with self._doc_lock:
            if self._doc is None or not self._pdf_bytes:
                return {"error": "Open a PDF first."}
            reader = PdfReader(io.BytesIO(self._pdf_bytes))
            total = len(reader.pages)
            if total <= 1:
                return {"error": "Cannot remove the only remaining page in the PDF."}
            idx = int(index)
            if idx < 0 or idx >= total:
                return {"error": "Page index out of range."}
            writer = PdfWriter()
            for i in range(total):
                if i != idx:
                    writer.add_page(reader.pages[i])
            out_buf = io.BytesIO()
            writer.write(out_buf)
            new_bytes = out_buf.getvalue()
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = pdfium.PdfDocument(new_bytes)
            self._pdf_bytes = new_bytes
            self._has_custom_pages = True
            self._pdf_dirty = True
            page_sizes = [
                {"w": float(self._doc.get_page_size(i)[0]), "h": float(self._doc.get_page_size(i)[1])}
                for i in range(len(self._doc))
            ]
            return {
                "ok": True,
                "deleted_at": idx,
                "total_pages": len(self._doc),
                "page_sizes": page_sizes,
            }

    def reorder_pdf_pages(self, order: list[int]) -> dict:
        with self._doc_lock:
            if self._doc is None or not self._pdf_bytes:
                return {"error": "Open a PDF first."}
            reader = PdfReader(io.BytesIO(self._pdf_bytes))
            total = len(reader.pages)
            if not isinstance(order, list) or len(order) != total:
                return {"error": "Invalid page order."}
            try:
                clean_order = [int(i) for i in order]
            except Exception:
                return {"error": "Invalid page index in order."}
            if sorted(clean_order) != list(range(total)):
                return {"error": "Page order must contain every page index exactly once."}
            writer = PdfWriter()
            for src_idx in clean_order:
                writer.add_page(reader.pages[src_idx])
            out_buf = io.BytesIO()
            writer.write(out_buf)
            new_bytes = out_buf.getvalue()
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = pdfium.PdfDocument(new_bytes)
            self._pdf_bytes = new_bytes
            self._has_custom_pages = True
            self._pdf_dirty = True
            page_sizes = [
                {"w": float(self._doc.get_page_size(i)[0]), "h": float(self._doc.get_page_size(i)[1])}
                for i in range(len(self._doc))
            ]
            return {
                "ok": True,
                "order": clean_order,
                "total_pages": len(self._doc),
                "page_sizes": page_sizes,
            }

    def test_ai_connection(self, opts: dict) -> dict:
        """Send a minimal test request to verify API key, model name, and Base URL."""
        provider = str(opts.get("provider", "gemini")).strip().lower()
        if provider not in AI_PROVIDERS:
            provider = "gemini"
        api_key = str(opts.get("api_key", "")).strip()
        raw_base = str(opts.get("api_base_url", "")).strip()
        try:
            base_url = _normalize_base_url(raw_base, AI_PROVIDERS[provider]["base_url"]) if provider != "gemini" else ""
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not api_key and provider != "custom":
            return {"ok": False, "error": f"Enter your {AI_PROVIDERS[provider]['label']} API key first."}
        if provider == "custom" and not base_url:
            return {"ok": False, "error": "Enter your Custom API Base URL first."}
        default_m = AI_PROVIDERS[provider]["default_model"]
        model_name = str(opts.get("model_name", default_m)).strip() or default_m
        t0 = time.monotonic()
        try:
            if provider == "gemini":
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=model_name,
                    contents='Reply with only JSON: {"ok": true}',
                    config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=16),
                )
                _ = resp.text
            elif provider == "anthropic":
                clean_base = base_url.rstrip("/")
                url = clean_base if clean_base.endswith("/messages") else f"{clean_base}/messages"
                headers = {
                    "Content-Type": "application/json",
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "User-Agent": "SpectraStudy/2.2",
                }
                self._http_post_json(url, headers, {
                    "model": model_name,
                    "max_tokens": 16,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                }, timeout=20)
            else:
                clean_base = base_url.rstrip("/")
                url = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"
                headers = {"Content-Type": "application/json", "User-Agent": "SpectraStudy/2.2"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                self._http_post_json(url, headers, {
                    "model": model_name,
                    "max_tokens": 16,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                }, timeout=20)
            ms = int(round((time.monotonic() - t0) * 1000))
            return {
                "ok": True,
                "provider": provider,
                "model": model_name,
                "latency_ms": ms,
                "message": f"Connected to {AI_PROVIDERS[provider]['label']} ({model_name}) in {ms} ms",
            }
        except Exception as exc:
            err_s = str(exc)
            low = err_s.lower()
            host_lbl = urllib.parse.urlparse(base_url).netloc if base_url else AI_PROVIDERS[provider]["label"]
            if "11001" in err_s or "getaddrinfo" in low or "nameresolutionerror" in low:
                return {"ok": False, "error": _format_network_error(exc, host_lbl)}
            if "401" in err_s or "403" in err_s or "invalid api key" in low or "api_key_invalid" in low:
                return {"ok": False, "error": f"Authentication failed ({AI_PROVIDERS[provider]['label']}): check your API key."}
            if "404" in err_s or "not_found" in low:
                return {"ok": False, "error": f"Model '{model_name}' not found (404) on {AI_PROVIDERS[provider]['label']}."}
            if "429" in err_s or "resource_exhausted" in low:
                return {"ok": False, "error": f"Rate limit reached (429) on {AI_PROVIDERS[provider]['label']}: key is valid, quota busy."}
            return {"ok": False, "error": err_s[:240]}

    def render_page(self, page_idx: int, dpi: int = 144) -> dict:
        with self._doc_lock:
            if self._doc is None or page_idx < 0 or page_idx >= len(self._doc):
                return {}
            page = self._doc[page_idx]
            try:
                _cb_x0, _cb_y0, cw, ch, _cb_y1 = _page_crop_box(page)
                scale = min(240, max(96, int(dpi))) / 72.0
                bitmap = page.render(scale=scale, draw_annots=False, may_draw_forms=False)
                pil_img = bitmap.to_pil()
                words = [
                    [
                        round(max(0.0, min(1.0, w[0] / cw)), 4),
                        round(max(0.0, min(1.0, w[1] / ch)), 4),
                        round(max(0.0, min(1.0, w[2] / cw)), 4),
                        round(max(0.0, min(1.0, w[3] / ch)), 4),
                        w[4][:28],
                    ]
                    for w in _pdfium_page_words(page)
                ]
            finally:
                page.close()

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        uri = f"data:image/png;base64,{b64}"
        return {
            "imgSrc": uri,
            "image": uri,
            "words": words,
        }

    def render_thumbnail(self, page_idx: int) -> str:
        with self._doc_lock:
            if self._doc is None or page_idx < 0 or page_idx >= len(self._doc):
                return ""
            page = self._doc[page_idx]
            try:
                scale = 140.0 / max(1.0, float(page.get_width()))
                bitmap = page.render(scale=scale, may_draw_forms=False)
                pil_img = bitmap.to_pil()
            finally:
                page.close()

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"

    # Auto-Highlight Worker (single local API key, multi-provider)
    def start_auto_highlight(self, opts: dict) -> dict:
        if self._worker and self._worker.is_alive():
            return {"error": "Auto-Highlight is already running."}
        if self._doc is None:
            return {"error": "Open an NCERT PDF first."}

        provider = str(opts.get("provider", "gemini")).strip().lower()
        if provider not in AI_PROVIDERS:
            provider = "gemini"
        api_key = str(opts.get("api_key", "")).strip()
        raw_base = str(opts.get("api_base_url", "")).strip()
        try:
            base_url = _normalize_base_url(raw_base, AI_PROVIDERS[provider]["base_url"]) if provider != "gemini" else ""
        except ValueError as exc:
            return {"error": str(exc)}
        if not api_key and provider != "custom":
            return {"error": f"{AI_PROVIDERS[provider]['label']} API key is required."}
        if provider == "custom" and not base_url:
            return {"error": "Custom API Base URL is required."}

        default_m = AI_PROVIDERS[provider]["default_model"]
        model_name = str(opts.get("model_name", default_m)).strip() or default_m
        swatches = opts.get("swatches") or []
        if not swatches:
            return {"error": "No highlight colours configured."}

        with self._doc_lock:
            if self._doc is None:
                return {"error": "Open an NCERT PDF first."}
            total_doc_pages = len(self._doc)
            run_doc_id = self._doc_id
            run_token = self._run_token
        try:
            target_pages = parse_page_range(str(opts.get("page_range", "All")), total_doc_pages)
        except Exception as exc:
            return {"error": str(exc)}

        ef_raw = str(opts.get("exam_focus", "auto")).strip().lower()
        exam_focus = ef_raw if ef_raw in ("auto", "neet", "jee", "both") else "auto"
        run_opts = {
            "provider": provider,
            "api_key": api_key,
            "api_base_url": base_url,
            "model_name": model_name,
            "subject": str(opts.get("subject", "Auto (NCERT)")),
            "exam_focus": exam_focus,
            "color_mode": str(opts.get("color_mode", "hybrid")),
            "target_pages": target_pages,
            "enable_pyq": bool(opts.get("enable_pyq", True)),
            "enable_formulas": bool(opts.get("enable_formulas", True)),
            "enable_flowcharts": bool(opts.get("enable_flowcharts", True)),
            "cross_page_ctx": bool(opts.get("cross_page_ctx", True)),
            "swatches": swatches,
            "run_doc_id": run_doc_id,
            "run_token": run_token,
        }
        self._write_config({
            "provider": provider,
            "api_key": api_key,
            "api_base_url": str(opts.get("api_base_url", "")).strip(),
            "model_name": model_name,
            "subject": run_opts["subject"],
            "exam_focus": run_opts["exam_focus"],
            "color_mode": run_opts["color_mode"],
            "opt_pyq_tags": run_opts["enable_pyq"],
            "opt_formula_boxes": run_opts["enable_formulas"],
            "opt_flowcharts": run_opts["enable_flowcharts"],
            "opt_legend_page": bool(opts.get("add_legend", True)),
            "opt_cross_page_ctx": run_opts["cross_page_ctx"],
            "swatches": opts.get("all_swatches") or swatches,
        })
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run_auto_highlight,
            args=(run_opts,),
            daemon=True,
        )
        self._worker.start()
        return {"started": True}

    def stop_auto_highlight(self) -> None:
        self._stop_event.set()

    @staticmethod
    def _http_post_json(url: str, headers: dict, payload: dict, timeout: int = 75) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        host = urllib.parse.urlparse(url).netloc or url
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:320]
            raise RuntimeError(f"HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(_format_network_error(exc, host)) from exc

    def _call_openai_compatible(
        self, base_url: str, api_key: str, model_name: str, sys_prompt: str, user_prompt: str
    ) -> dict:
        clean_base = base_url.rstrip("/")
        url = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"
        headers = {"Content-Type": "application/json", "User-Agent": "SpectraStudy/2.0"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model_name,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        try:
            data = self._http_post_json(url, headers, payload)
        except RuntimeError as exc:
            if "HTTP 400" in str(exc) and "response_format" in str(exc).lower():
                payload.pop("response_format", None)
                data = self._http_post_json(url, headers, payload)
            else:
                raise
        msg_content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        if isinstance(msg_content, list):
            msg_content = "".join(
                str(part.get("text", "")) for part in msg_content if isinstance(part, dict)
            )
        return parse_ai_response(str(msg_content))

    def _call_anthropic(
        self, base_url: str, api_key: str, model_name: str, sys_prompt: str, user_prompt: str
    ) -> dict:
        clean_base = base_url.rstrip("/")
        url = clean_base if clean_base.endswith("/messages") else f"{clean_base}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "User-Agent": "SpectraStudy/2.0",
        }
        payload = {
            "model": model_name,
            "max_tokens": 4096,
            "temperature": 0.2,
            "system": sys_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        data = self._http_post_json(url, headers, payload)
        blocks = data.get("content") or []
        text = "".join(
            str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        )
        return parse_ai_response(text)

    def _call_ai(
        self,
        gemini_client: genai.Client | None,
        run_opts: dict,
        sys_prompt: str,
        user_prompt: str,
    ) -> dict:
        provider = run_opts.get("provider", "gemini")
        model_name = run_opts["model_name"]
        api_key = run_opts["api_key"]
        base_url = run_opts.get("api_base_url") or AI_PROVIDERS.get(provider, {}).get("base_url", "")
        last_err = None
        for attempt in range(3):
            if self._stop_event.is_set():
                return {}
            try:
                if provider == "gemini":
                    resp = gemini_client.models.generate_content(
                        model=model_name,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=sys_prompt,
                            response_mime_type="application/json",
                            response_schema=PageAnnotations,
                            temperature=0.2,
                        ),
                    )
                    return parse_ai_response(resp.text)
                if provider == "anthropic":
                    return self._call_anthropic(base_url, api_key, model_name, sys_prompt, user_prompt)
                return self._call_openai_compatible(base_url, api_key, model_name, sys_prompt, user_prompt)
            except Exception as exc:
                last_err = exc
                err_s = str(exc)
                low_s = err_s.lower()
                if "404" in err_s or "NOT_FOUND" in err_s:
                    raise RuntimeError(f"Model '{model_name}' not found (404).") from exc
                if "11001" in err_s or "getaddrinfo" in low_s or "nameresolutionerror" in low_s:
                    host_lbl = urllib.parse.urlparse(base_url).netloc if base_url else AI_PROVIDERS.get(provider, {}).get("label", "AI server")
                    if attempt >= 1:
                        raise RuntimeError(_format_network_error(exc, host_lbl)) from exc
                if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s or "401" in err_s or "403" in err_s:
                    if "per day" in low_s or "401" in err_s or "403" in err_s or attempt == 1:
                        raise
                wait_s = 2 * (attempt + 1)
                for _ in range(wait_s * 2):
                    if self._stop_event.is_set():
                        return {}
                    time.sleep(0.5)
        raise last_err

    def _run_auto_highlight(self, run_opts: dict) -> None:
        run_doc_id = run_opts.get("run_doc_id", "")
        run_token = run_opts.get("run_token", -1)
        try:
            provider = run_opts.get("provider", "gemini")
            gemini_client = genai.Client(api_key=run_opts["api_key"]) if provider == "gemini" else None
            swatches = run_opts["swatches"]
            color_mode = run_opts.get("color_mode", "hybrid")
            topic_color_map: dict[str, dict] = {}
            swatch_map = {str(sw["id"]).lower(): sw for sw in swatches}
            fallback_sw = swatches[0]
            target_pages = run_opts["target_pages"]
            total_target = len(target_pages)

            rolling_context = ""
            for step_idx, idx in enumerate(target_pages):
                if self._stop_event.is_set() or self._closing or self._run_token != run_token:
                    break

                sys_prompt = build_system_prompt(
                    swatches=swatches,
                    subject=run_opts["subject"],
                    color_mode=color_mode,
                    topic_color_map=topic_color_map,
                    enable_pyq=run_opts["enable_pyq"],
                    enable_formulas=run_opts["enable_formulas"],
                    enable_flowcharts=run_opts["enable_flowcharts"],
                    exam_focus=run_opts.get("exam_focus", "auto"),
                )

                self._eval(
                    f"onAiProgress({step_idx}, {total_target}, {json.dumps(f'Highlighting Page {idx + 1} ({step_idx + 1} of {total_target})...')})"
                )

                with self._doc_lock:
                    if self._doc is None or self._run_token != run_token or self._doc_id != run_doc_id or idx >= len(self._doc):
                        break
                    page = self._doc[idx]
                    try:
                        text = _pdfium_page_text(page)
                    finally:
                        page.close()

                if len(text) < 40:
                    continue

                ctx_hdr = f"Previous page topic: {rolling_context}\n\n" if (run_opts["cross_page_ctx"] and rolling_context) else ""
                user_prompt = f"{ctx_hdr}Analyze and annotate NCERT Page {idx + 1}:\n\n{text}"

                data = self._call_ai(gemini_client, run_opts, sys_prompt, user_prompt)

                if self._stop_event.is_set() or data is None:
                    break

                if data.get("topic_summary"):
                    rolling_context = str(data["topic_summary"]).strip()

                with self._doc_lock:
                    if self._doc is None or self._run_token != run_token or self._doc_id != run_doc_id or idx >= len(self._doc):
                        break
                    page = self._doc[idx]
                    try:
                        _cb_x0, _cb_y0, pw, ph, _cb_y1 = _page_crop_box(page)
                        min_x0, max_x1 = get_page_text_bounds(page)
                        obstacles = collect_page_obstacles(page)
                        occupied_rects: list[PdfRect] = []

                        highlights_out = []
                        formulas_out = []
                        checks_out = []
                        pyqs_out = []
                        flowcharts_out = []

                        for item in data.get("annotations", []):
                            phrase = str(item.get("phrase", "")).strip()
                            topic_name = str(item.get("topic", "")).strip()
                            col_id = str(item.get("color", fallback_sw["id"])).lower()
                            sw = swatch_map.get(col_id, fallback_sw)

                            # Enforce consistent topic-based colour when Topic mode is selected
                            if color_mode == "topic" and topic_name:
                                t_key = topic_name.lower()
                                if t_key in topic_color_map:
                                    sw = topic_color_map[t_key]
                                else:
                                    used_ids = {v["id"] for v in topic_color_map.values()}
                                    if sw["id"] in used_ids and len(used_ids) < len(swatches):
                                        sw = next(s for s in swatches if s["id"] not in used_ids)
                                    topic_color_map[t_key] = {"id": sw["id"], "hex": sw["hex"], "topic": topic_name}
                            elif topic_name and topic_name.lower() not in topic_color_map:
                                topic_color_map[topic_name.lower()] = {"id": sw["id"], "hex": sw["hex"], "topic": topic_name}

                            resolved_ef = _resolve_exam_focus(run_opts["subject"], run_opts.get("exam_focus", "auto"))
                            raw_neet = str(item.get("neet_pyq", "")).strip()
                            raw_jee = str(item.get("jee_pyq", "")).strip()
                            pyq_tags_list: list[str] = []
                            if raw_neet:
                                rn_u = raw_neet.upper()
                                rn_has_jee = "JEE" in rn_u
                                rn_has_neet = ("NEET" in rn_u) or ("AIPMT" in rn_u)
                                if rn_has_jee and not rn_has_neet:
                                    if resolved_ef in ("jee", "both"):
                                        pyq_tags_list.append(raw_neet)
                                elif rn_has_neet and rn_has_jee:
                                    if resolved_ef == "both":
                                        pyq_tags_list.append(raw_neet)
                                    elif resolved_ef == "jee":
                                        if raw_jee:
                                            pyq_tags_list.append(raw_jee if "JEE" in raw_jee.upper() else f"JEE Main {raw_jee}")
                                    else:
                                        pyq_tags_list.append(raw_neet)
                                else:
                                    if resolved_ef in ("neet", "both"):
                                        pyq_tags_list.append(raw_neet)
                            if raw_jee and resolved_ef in ("jee", "both"):
                                norm_jee = raw_jee if "JEE" in raw_jee.upper() else f"JEE Main {raw_jee}"
                                if norm_jee.lower() not in [t.lower() for t in pyq_tags_list]:
                                    pyq_tags_list.append(norm_jee)
                            pyq_tag = ", ".join(pyq_tags_list)
                            pyq_exam = _classify_pyq_exam(pyq_tag) if pyq_tag else "neet"
                            is_formula = bool(item.get("is_formula", False))
                            is_var = bool(item.get("is_variable_def", False))

                            rects = search_phrase_rects(page, phrase)
                            if not rects:
                                continue

                            norm_rects = [
                                [round(r.x0 / pw, 5), round(r.y0 / ph, 5), round(r.x1 / pw, 5), round(r.y1 / ph, 5)]
                                for r in rects
                            ]
                            highlights_out.append({
                                "colorHex": sw["hex"],
                                "colorId": sw["id"],
                                "topic": topic_name,
                                "rects": norm_rects,
                            })

                            full_r = union_rects(rects)
                            first_r = rects[0]
                            if run_opts["enable_formulas"] and is_formula:
                                fr = full_r + (-2.5, -2.0, 2.5, 2.0)
                                formulas_out.append([
                                    round(fr.x0 / pw, 5), round(fr.y0 / ph, 5),
                                    round(fr.x1 / pw, 5), round(fr.y1 / ph, 5),
                                ])
                            if run_opts["enable_formulas"] and is_var:
                                checks_out.append([round(first_r.x0 / pw, 5), round(first_r.y0 / ph, 5)])

                            if run_opts["enable_pyq"] and pyq_tag:
                                p_rect, wrapped_tag, fontsize = compute_pyq_rect(
                                    page, pyq_tag, first_r, min_x0, obstacles, occupied_rects
                                )
                                if p_rect is not None:
                                    pyqs_out.append({
                                        "rect": [
                                            round(p_rect.x0 / pw, 5), round(p_rect.y0 / ph, 5),
                                            round(p_rect.x1 / pw, 5), round(p_rect.y1 / ph, 5),
                                        ],
                                        "text": wrapped_tag,
                                        "fontsize": fontsize,
                                        "exam": pyq_exam,
                                        "lineRects": outline_rects_for_phrase(rects, pw, ph),
                                    })

                        if run_opts["enable_flowcharts"]:
                            for raw_note in data.get("margin_notes", [])[:2]:
                                try:
                                    note = MarginNote(**raw_note)
                                except Exception:
                                    continue
                                anchor_rects = search_phrase_rects(page, note.anchor_phrase)
                                anchor_y = anchor_rects[0].y0 if anchor_rects else 90.0 + len(flowcharts_out) * 90.0
                                slot, card_text = compute_margin_note_slot(
                                    page, anchor_y, note, min_x0, max_x1, obstacles, occupied_rects
                                )
                                if slot is not None:
                                    flowcharts_out.append({
                                        "rect": [
                                            round(slot.x0 / pw, 5), round(slot.y0 / ph, 5),
                                            round(slot.x1 / pw, 5), round(slot.y1 / ph, 5),
                                        ],
                                        "text": card_text,
                                        "noteType": note.note_type.lower(),
                                    })
                    finally:
                        page.close()

                payload = {
                    "highlights": highlights_out,
                    "topicMap": list(topic_color_map.values()),
                    "annots": {
                        "formulas": formulas_out,
                        "checks": checks_out,
                        "pyqs": pyqs_out,
                        "flowcharts": flowcharts_out,
                    },
                }
                if self._run_token != run_token or self._closing:
                    break
                self._eval(f"onPageAnnotated({idx}, {json.dumps(payload)})")
                self._eval(
                    f"onAiProgress({step_idx + 1}, {total_target}, {json.dumps(f'Highlighting Page {idx + 1} ({step_idx + 1} of {total_target})...')})"
                )

            if self._run_token == run_token and not self._closing:
                self._eval(f"onAiFinished({json.dumps({'done': True})})")
        except Exception as exc:
            if self._run_token == run_token and not self._closing:
                self._eval(f"onAiFinished({json.dumps({'error': str(exc)})})")

    def open_exports_folder(self) -> dict:
        folder = get_desktop_exports_dir(ensure_icon=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))
            return {"ok": True, "path": str(folder)}
        except Exception as exc:
            return {"ok": False, "path": str(folder), "error": str(exc)}

    # Save PDF with Standard Open-Source PDF Annotations (pypdf + reportlab, BSD-3-Clause)
    def save_pdf_dialog(self, payload: dict) -> dict:
        if self._window is None or not self._pdf_path:
            return {"error": "No PDF loaded."}

        exports_dir = get_desktop_exports_dir(ensure_icon=True)
        base, ext = os.path.splitext(os.path.basename(self._pdf_path))
        default_name = base if base.endswith("_Highlighted") else f"{base}_Highlighted"
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(exports_dir),
            save_filename=f"{default_name}{ext}",
            file_types=("PDF Files (*.pdf)",),
        )
        if not result:
            return {}
        out_path = result[0] if isinstance(result, (list, tuple)) else result
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"

        return self.export_pdf(out_path, payload)

    def export_pdf(
        self,
        out_path: str,
        payload: dict,
        raw_bytes_override: bytes | None = None,
        src_path_override: str = "",
        fast_mode: bool = False,
        require_meta_file: Path | None = None,
    ) -> dict:
        opacity = max(0.05, min(1.0, float(payload.get("opacity", 0.38))))
        highlights = payload.get("highlights") or {}
        annots = payload.get("annots") or {}

        if raw_bytes_override is not None or src_path_override:
            raw_bytes = raw_bytes_override or b""
            src_path = src_path_override
        else:
            with self._doc_lock:
                raw_bytes = self._pdf_bytes
                src_path = self._pdf_path
        src_stream = io.BytesIO(raw_bytes) if raw_bytes else open(src_path, "rb")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        tmp_path = f"{out_path}.{threading.get_ident()}.tmp"
        stamp_brand = (not fast_mode) and (require_meta_file is None)
        stamp_cache: dict[tuple[int, int, int, int, int, int, int, int], object] = {}
        try:
            reader = PdfReader(src_stream)
            writer = PdfWriter()
            helv_ref, helvb_ref, gs_ref = _ensure_pdf_annot_resources(writer, opacity)
            offset = 0
            if payload.get("add_legend") and (not fast_mode) and (require_meta_file is None):
                leg_bytes = render_legend_page_bytes(payload)
                leg_reader = PdfReader(io.BytesIO(leg_bytes))
                writer.add_page(leg_reader.pages[0])
                offset = 1

            for idx, page in enumerate(reader.pages):
                writer.add_page(page)
                dst_idx = idx + offset
                dst_page = writer.pages[dst_idx]
                cb = dst_page.cropbox
                cb_x0 = float(cb.left)
                cb_y0 = float(cb.bottom)
                cb_x1 = float(cb.right)
                cb_y1 = float(cb.top)
                cw = max(1.0, cb_x1 - cb_x0)
                ch = max(1.0, cb_y1 - cb_y0)
                cb_bounds = (cb_x0, cb_y0, cb_x1, cb_y1)
                if stamp_brand:
                    mb = dst_page.mediabox
                    mb_bounds = (float(mb.left), float(mb.bottom), float(mb.right), float(mb.top))
                    sk = tuple(int(round(v)) for v in (*cb_bounds, *mb_bounds))
                    if sk not in stamp_cache:
                        stamp_cache[sk] = _make_brand_stamp_page(cb_bounds, mb_bounds)
                    sp = stamp_cache.get(sk)
                    if sp is not None:
                        try:
                            dst_page.merge_page(sp)
                        except Exception:
                            pass

                # Clear prior SpectraStudy / legacy ChromaNCERT annotations so edits/deletions persist cleanly
                annots_ref = dst_page.get("/Annots")
                if annots_ref:
                    kept = ArrayObject()
                    for a_ref in annots_ref.get_object():
                        try:
                            a_obj = a_ref.get_object()
                            if a_obj.get("/Subtype") == "/Highlight" or str(a_obj.get("/Subj", "")) in ("SpectraStudy", "ChromaNCERT"):
                                continue
                        except Exception:
                            pass
                        kept.append(a_ref)
                    dst_page[NameObject("/Annots")] = kept

                for item in highlights.get(str(idx), []):
                    raw_rects = item.get("rects", [])
                    if not raw_rects:
                        continue
                    xs_all, ys_all = [], []
                    quad_pts = []
                    quad_rects_pdf = []
                    for r in raw_rects:
                        x0, x1 = cb_x0 + r[0] * cw, cb_x0 + r[2] * cw
                        y_top_pdf, y_bot_pdf = cb_y1 - (r[1] * ch), cb_y1 - (r[3] * ch)
                        xs_all.extend([x0, x1])
                        ys_all.extend([y_bot_pdf, y_top_pdf])
                        quad_pts.extend([x0, y_top_pdf, x1, y_top_pdf, x0, y_bot_pdf, x1, y_bot_pdf])
                        quad_rects_pdf.append((min(x0, x1), min(y_bot_pdf, y_top_pdf), max(x0, x1), max(y_bot_pdf, y_top_pdf)))
                    bbox_hl = (min(xs_all), min(ys_all), max(xs_all), max(ys_all))
                    col_hex = _hex_no_hash(item.get("colorHex", "#00D2FF"))
                    hl = Highlight(
                        rect=RectangleObject(bbox_hl),
                        quad_points=ArrayObject([FloatObject(v) for v in quad_pts]),
                        highlight_color=col_hex,
                        printing=True,
                    )
                    hl[NameObject("/CA")] = FloatObject(opacity)
                    hl[NameObject("/BM")] = NameObject("/Multiply")
                    hl[NameObject("/F")] = NumberObject(4)
                    hl[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                    ap_hl = _make_highlight_ap(writer, quad_rects_pdf, bbox_hl, hex_to_rgb01(col_hex), gs_ref)
                    hl[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_hl})
                    writer.add_annotation(page_number=dst_idx, annotation=hl)

                page_a = annots.get(str(idx), {})
                for fr in page_a.get("formulas", []):
                    fx0, fy0 = cb_x0 + fr[0] * cw, cb_y1 - fr[3] * ch
                    fx1, fy1 = cb_x0 + fr[2] * cw, cb_y1 - fr[1] * ch
                    rect_pdf = RectangleObject((fx0, fy0, fx1, fy1))
                    box = Rectangle(rect=rect_pdf, border_color=_hex_no_hash(rgb01_to_hex(RED_INK)))
                    box[NameObject("/BS")] = DictionaryObject({NameObject("/W"): FloatObject(1.25)})
                    box[NameObject("/F")] = NumberObject(4)
                    box[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                    ap_sq = _make_square_ap(writer, fx1 - fx0, fy1 - fy0, RED_INK, 1.25)
                    box[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_sq})
                    writer.add_annotation(page_number=dst_idx, annotation=box)

                for pt in page_a.get("checks", []):
                    x_right = max(cb_x0 + pt[0] * cw - 3.0, cb_x0 + 10.0)
                    x_left = max(x_right - 9.0, cb_x0 + 2.0)
                    y_mid = pt[1] * ch + 5.0
                    pts_pdf = [
                        (x_left, cb_y1 - y_mid),
                        (x_left + 3.0, cb_y1 - (y_mid + 3.5)),
                        (x_right, cb_y1 - (y_mid - 4.0)),
                    ]
                    ink_coords = ArrayObject([FloatObject(c) for pair in pts_pdf for c in pair])
                    xs = [p[0] for p in pts_pdf]
                    ys = [p[1] for p in pts_pdf]
                    bbox_ink = (min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0)
                    ap_ink = _make_ink_ap(writer, pts_pdf, bbox_ink, RED_INK, 1.6)
                    ink = DictionaryObject({
                        NameObject("/Type"): NameObject("/Annot"),
                        NameObject("/Subtype"): NameObject("/Ink"),
                        NameObject("/Rect"): RectangleObject(bbox_ink),
                        NameObject("/InkList"): ArrayObject([ink_coords]),
                        NameObject("/C"): ArrayObject([FloatObject(c) for c in RED_INK]),
                        NameObject("/BS"): DictionaryObject({NameObject("/W"): FloatObject(1.6)}),
                        NameObject("/F"): NumberObject(4),
                        NameObject("/Subj"): TextStringObject("SpectraStudy"),
                        NameObject("/AP"): DictionaryObject({NameObject("/N"): ap_ink}),
                    })
                    writer.add_annotation(page_number=dst_idx, annotation=ink)

                for p in page_a.get("pyqs", []):
                    pr = p["rect"]
                    fs = float(p.get("fontsize", 5.6))
                    txt_p = sanitize_ascii_pdf_text(p["text"])
                    pyq_exam = str(p.get("exam") or _classify_pyq_exam(txt_p)).lower()
                    ink_rgb, fill_rgb, outline_rgb = _pyq_palette(pyq_exam)
                    r_pdf = (cb_x0 + pr[0] * cw, cb_y1 - pr[3] * ch, cb_x0 + pr[2] * cw, cb_y1 - pr[1] * ch)
                    ap_pyq, adj_rect = _make_freetext_ap(
                        writer, txt_p, r_pdf, cb_bounds,
                        helvb_ref, "HelvB", "Helvetica-Bold", fs,
                        ink_rgb, ink_rgb, fill_rgb, 0.45, align_center=True,
                        respect_height=bool(p.get("customSized")),
                    )
                    tag = FreeText(
                        text=txt_p,
                        rect=RectangleObject(adj_rect),
                        font="Helvetica",
                        bold=True,
                        font_size=f"{fs:.1f}pt",
                        font_color=_hex_no_hash(rgb01_to_hex(ink_rgb)),
                        border_color=_hex_no_hash(rgb01_to_hex(ink_rgb)),
                        background_color=_hex_no_hash(rgb01_to_hex(fill_rgb)),
                    )
                    tag[NameObject("/DA")] = TextStringObject(f"{ink_rgb[0]:.3f} {ink_rgb[1]:.3f} {ink_rgb[2]:.3f} rg /HelvB {fs:.1f} Tf")
                    tag[NameObject("/Q")] = NumberObject(1)
                    tag[NameObject("/BS")] = DictionaryObject({NameObject("/W"): FloatObject(0.45)})
                    tag[NameObject("/F")] = NumberObject(4)
                    tag[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                    tag[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_pyq})
                    writer.add_annotation(page_number=dst_idx, annotation=tag)

                    for lr in (p.get("lineRects") or []):
                        if not isinstance(lr, (list, tuple)) or len(lr) < 4:
                            continue
                        ox0, oy0 = cb_x0 + lr[0] * cw, cb_y1 - lr[3] * ch
                        ox1, oy1 = cb_x0 + lr[2] * cw, cb_y1 - lr[1] * ch
                        if ox1 <= ox0 or oy1 <= oy0:
                            continue
                        outline_box = Rectangle(
                            rect=RectangleObject((ox0, oy0, ox1, oy1)),
                            border_color=_hex_no_hash(rgb01_to_hex(outline_rgb)),
                        )
                        outline_box[NameObject("/BS")] = DictionaryObject({
                            NameObject("/W"): FloatObject(1.15),
                            NameObject("/S"): NameObject("/D"),
                            NameObject("/D"): ArrayObject([NumberObject(3), NumberObject(2)]),
                        })
                        outline_box[NameObject("/Contents")] = TextStringObject(f"{txt_p} (NCERT line)")
                        outline_box[NameObject("/F")] = NumberObject(4)
                        outline_box[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                        ap_pyq_line = _make_square_ap(
                            writer, ox1 - ox0, oy1 - oy0, outline_rgb, 1.15, dash=(3.0, 2.0)
                        )
                        outline_box[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_pyq_line})
                        writer.add_annotation(page_number=dst_idx, annotation=outline_box)

                for f in page_a.get("flowcharts", []):
                    fr = f["rect"]
                    is_mnem = f.get("noteType") == "mnemonic"
                    fg_rgb = MNEMONIC_TEXT if is_mnem else FLOWCHART_TEXT
                    bg_rgb = MNEMONIC_FILL if is_mnem else FLOWCHART_FILL
                    txt_f = sanitize_ascii_pdf_text(f["text"])
                    r_pdf = (cb_x0 + fr[0] * cw, cb_y1 - fr[3] * ch, cb_x0 + fr[2] * cw, cb_y1 - fr[1] * ch)
                    ap_fc, adj_rect = _make_freetext_ap(
                        writer, txt_f, r_pdf, cb_bounds,
                        helv_ref, "Helv", "Helvetica", 6.6,
                        fg_rgb, fg_rgb, bg_rgb, 0.65, align_center=False,
                        respect_height=bool(f.get("customSized")),
                    )
                    card = FreeText(
                        text=txt_f,
                        rect=RectangleObject(adj_rect),
                        font="Helvetica",
                        bold=False,
                        font_size="6.6pt",
                        font_color=_hex_no_hash(rgb01_to_hex(fg_rgb)),
                        border_color=_hex_no_hash(rgb01_to_hex(fg_rgb)),
                        background_color=_hex_no_hash(rgb01_to_hex(bg_rgb)),
                    )
                    card[NameObject("/DA")] = TextStringObject(f"{fg_rgb[0]:.3f} {fg_rgb[1]:.3f} {fg_rgb[2]:.3f} rg /Helv 6.6 Tf")
                    card[NameObject("/Q")] = NumberObject(0)
                    card[NameObject("/BS")] = DictionaryObject({NameObject("/W"): FloatObject(0.65)})
                    card[NameObject("/F")] = NumberObject(4)
                    card[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                    card[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_fc})
                    writer.add_annotation(page_number=dst_idx, annotation=card)

                for tb in page_a.get("textboxes", []):
                    raw_tb_txt = str(tb.get("text", "")).replace("\r\n", "\n").replace("\r", "\n").strip()
                    txt = sanitize_ascii_pdf_text(raw_tb_txt)
                    r = tb.get("rect")
                    if not txt or not r or len(r) < 4:
                        continue
                    x0, y0 = max(0.0, r[0] * cw), max(0.0, r[1] * ch)
                    x1 = min(cw, max(x0 + 36.0, r[2] * cw))
                    y1 = min(ch, max(y0 + 18.0, r[3] * ch))
                    r_pdf = (cb_x0 + x0, cb_y1 - y1, cb_x0 + x1, cb_y1 - y0)
                    bg = str(tb.get("bgHex", "transparent"))
                    has_bg = bg not in ("", "transparent", "none")
                    fg_hex = _hex_no_hash(str(tb.get("colorHex", "#111827")), "111827")
                    fg_rgb = hex_to_rgb01(fg_hex)
                    bg_hex = _hex_no_hash(bg, "fffdf5") if has_bg else None
                    bg_rgb = hex_to_rgb01(bg_hex) if bg_hex else None
                    fs = max(7.0, min(28.0, float(tb.get("fontSize", 11))))
                    ap_tb, adj_rect = _make_freetext_ap(
                        writer, txt, r_pdf, cb_bounds,
                        helv_ref, "Helv", "Helvetica", fs,
                        fg_rgb, fg_rgb if has_bg else None, bg_rgb, 0.55 if has_bg else 0.0, align_center=False,
                        respect_height=True,
                    )
                    tb_annot = FreeText(
                        text=txt,
                        rect=RectangleObject(adj_rect),
                        font="Helvetica",
                        bold=False,
                        font_size=f"{fs:.1f}pt",
                        font_color=fg_hex,
                        border_color=fg_hex if has_bg else None,
                        background_color=bg_hex,
                    )
                    tb_annot[NameObject("/DA")] = TextStringObject(f"{fg_rgb[0]:.3f} {fg_rgb[1]:.3f} {fg_rgb[2]:.3f} rg /Helv {fs:.1f} Tf")
                    tb_annot[NameObject("/Q")] = NumberObject(0)
                    tb_annot[NameObject("/BS")] = DictionaryObject({NameObject("/W"): FloatObject(0.55 if has_bg else 0.0)})
                    tb_annot[NameObject("/F")] = NumberObject(4)
                    tb_annot[NameObject("/Subj")] = TextStringObject("SpectraStudy")
                    tb_annot[NameObject("/AP")] = DictionaryObject({NameObject("/N"): ap_tb})
                    writer.add_annotation(page_number=dst_idx, annotation=tb_annot)

                for is_strike, key_name in ((False, "underlines"), (True, "strikethroughs")):
                    for mk in page_a.get(key_name, []):
                        raw_rects = mk.get("rects") or []
                        if not raw_rects:
                            continue
                        xs_all, ys_all, quad_pts, quad_rects_pdf = [], [], [], []
                        for r in raw_rects:
                            if not isinstance(r, (list, tuple)) or len(r) < 4:
                                continue
                            x0, x1 = cb_x0 + r[0] * cw, cb_x0 + r[2] * cw
                            y_top_pdf, y_bot_pdf = cb_y1 - (r[1] * ch), cb_y1 - (r[3] * ch)
                            xs_all.extend([x0, x1])
                            ys_all.extend([y_bot_pdf, y_top_pdf])
                            quad_pts.extend([x0, y_top_pdf, x1, y_top_pdf, x0, y_bot_pdf, x1, y_bot_pdf])
                            quad_rects_pdf.append((min(x0, x1), min(y_bot_pdf, y_top_pdf), max(x0, x1), max(y_bot_pdf, y_top_pdf)))
                        if not quad_rects_pdf:
                            continue
                        bbox_mk = (min(xs_all), min(ys_all), max(xs_all), max(ys_all))
                        col_hex = _hex_no_hash(mk.get("colorHex", "#DC2626"), "dc2626")
                        rgb_mk = hex_to_rgb01(col_hex)
                        ap_mk = _make_markup_ap(writer, quad_rects_pdf, bbox_mk, rgb_mk, is_strike=is_strike)
                        mk_annot = DictionaryObject({
                            NameObject("/Type"): NameObject("/Annot"),
                            NameObject("/Subtype"): NameObject("/StrikeOut" if is_strike else "/Underline"),
                            NameObject("/Rect"): RectangleObject(bbox_mk),
                            NameObject("/QuadPoints"): ArrayObject([FloatObject(v) for v in quad_pts]),
                            NameObject("/C"): ArrayObject([FloatObject(c) for c in rgb_mk]),
                            NameObject("/F"): NumberObject(4),
                            NameObject("/Subj"): TextStringObject("SpectraStudy"),
                            NameObject("/AP"): DictionaryObject({NameObject("/N"): ap_mk}),
                        })
                        writer.add_annotation(page_number=dst_idx, annotation=mk_annot)

                for st_obj in page_a.get("penStrokes", []):
                    raw_pts = st_obj.get("pts") or []
                    if len(raw_pts) < 2:
                        continue
                    pts_pdf = [(cb_x0 + float(pt[0]) * cw, cb_y1 - float(pt[1]) * ch) for pt in raw_pts if len(pt) >= 2]
                    if len(pts_pdf) < 2:
                        continue
                    col_hex = _hex_no_hash(st_obj.get("colorHex", "#0EA5E9"), "0ea5e9")
                    rgb_st = hex_to_rgb01(col_hex)
                    sw_pt = max(0.8, min(6.0, float(st_obj.get("width", 2.0))))
                    xs = [p[0] for p in pts_pdf]
                    ys = [p[1] for p in pts_pdf]
                    pad = sw_pt + 2.0
                    bbox_st = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
                    ink_coords = ArrayObject([FloatObject(c) for pair in pts_pdf for c in pair])
                    ap_st = _make_ink_ap(writer, pts_pdf, bbox_st, rgb_st, sw_pt)
                    pen_annot = DictionaryObject({
                        NameObject("/Type"): NameObject("/Annot"),
                        NameObject("/Subtype"): NameObject("/Ink"),
                        NameObject("/Rect"): RectangleObject(bbox_st),
                        NameObject("/InkList"): ArrayObject([ink_coords]),
                        NameObject("/C"): ArrayObject([FloatObject(c) for c in rgb_st]),
                        NameObject("/BS"): DictionaryObject({NameObject("/W"): FloatObject(sw_pt)}),
                        NameObject("/F"): NumberObject(4),
                        NameObject("/Subj"): TextStringObject("SpectraStudy"),
                        NameObject("/AP"): DictionaryObject({NameObject("/N"): ap_st}),
                    })
                    writer.add_annotation(page_number=dst_idx, annotation=pen_annot)

            with open(tmp_path, "wb") as out_f:
                writer.write(out_f)
            with self._export_lock:
                if require_meta_file is not None and not require_meta_file.exists():
                    return {"cancelled": True}
                os.replace(tmp_path, out_path)
            return {"saved_path": out_path, "filename": os.path.basename(out_path)}
        finally:
            try:
                src_stream.close()
            except Exception:
                pass
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    # 1-Click Revision Sheet PDF Export (zero extra API calls, pure ReportLab)
    def export_revision_sheet_dialog(self, payload: dict) -> dict:
        if self._window is None or not self._pdf_path:
            return {"error": "No PDF loaded."}
        exports_dir = get_desktop_exports_dir(ensure_icon=True)
        base, _ext = os.path.splitext(os.path.basename(self._pdf_path))
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(exports_dir),
            save_filename=f"{base}_Revision_Sheet.pdf",
            file_types=("PDF Files (*.pdf)",),
        )
        if not result:
            return {}
        out_path = result[0] if isinstance(result, (list, tuple)) else result
        if not out_path.lower().endswith(".pdf"):
            out_path += ".pdf"
        return self.export_revision_sheet_pdf(out_path, payload)

    def export_revision_sheet_pdf(self, out_path: str, payload: dict) -> dict:
        with self._doc_lock:
            if self._doc is None:
                return {"error": "No PDF loaded."}
            total_pages = len(self._doc)
            doc_name = os.path.basename(self._pdf_path or "Study Book.pdf")
            highlights = payload.get("highlights") or {}
            annots = payload.get("annots") or {}
            swatches = payload.get("swatches") or []
            sw_labels = {str(s.get("id", "")): str(s.get("label", "Highlight")) for s in swatches}

            pyq_items: list[tuple[int, str, str, str]] = []
            formula_items: list[tuple[int, str]] = []
            note_items: list[tuple[int, str, str]] = []
            hl_by_page: list[tuple[int, list[tuple[str, str, str]]]] = []

            for p_idx in range(total_pages):
                p_hls = highlights.get(str(p_idx)) or []
                p_ann = annots.get(str(p_idx)) or {}
                if not p_hls and not any(p_ann.get(k) for k in ("pyqs", "formulas", "flowcharts", "textboxes")):
                    continue
                page = self._doc[p_idx]
                try:
                    _cb_x0, _cb_y0, cw, ch, _cb_y1 = _page_crop_box(page)
                    words = _pdfium_page_words(page)
                finally:
                    page.close()

                for pq in (p_ann.get("pyqs") or []):
                    tag = sanitize_ascii_pdf_text(str(pq.get("text", "")).replace("\n", " ").strip()) or "PYQ"
                    exam = str(pq.get("exam") or _classify_pyq_exam(tag)).lower()
                    ltxt = sanitize_ascii_pdf_text(_extract_words_text_in_rects(words, pq.get("lineRects") or [], cw, ch))
                    pyq_items.append((p_idx + 1, tag, ltxt or "(See highlighted line on page)", exam))

                for fr in (p_ann.get("formulas") or []):
                    ftxt = sanitize_ascii_pdf_text(_extract_words_text_in_rects(words, [fr], cw, ch))
                    formula_items.append((p_idx + 1, ftxt or "(Formula box on page)"))

                for fc in (p_ann.get("flowcharts") or []):
                    kind = "Mnemonic" if fc.get("noteType") == "mnemonic" else "Flowchart"
                    ntxt = sanitize_ascii_pdf_text(str(fc.get("text", "")).strip())
                    if ntxt:
                        note_items.append((p_idx + 1, kind, ntxt))

                for tb in (p_ann.get("textboxes") or []):
                    ntxt = sanitize_ascii_pdf_text(str(tb.get("text", "")).strip())
                    if ntxt:
                        note_items.append((p_idx + 1, "Note", ntxt))

                extracted_hls: list[tuple[str, str, str]] = []
                for h in p_hls:
                    htxt = sanitize_ascii_pdf_text(_extract_words_text_in_rects(words, h.get("rects") or [], cw, ch))
                    if htxt:
                        chex = str(h.get("colorHex", "#0EA5E9"))
                        clbl = sanitize_ascii_pdf_text(sw_labels.get(str(h.get("colorId", "")), "Highlight"))
                        extracted_hls.append((chex, clbl, htxt))
                if extracted_hls:
                    hl_by_page.append((p_idx + 1, extracted_hls))

        pw, ph = 595.0, 842.0
        margin_x = 42.0
        max_w = pw - 2 * margin_x
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf, pagesize=(pw, ph))
        y_top = 48.0
        page_num = 1
        logo_path = resource_path("assets/spectrastudy_logo.png")
        icon_path = resource_path("assets/spectrastudy_icon.png")

        def draw_footer() -> None:
            if icon_path.exists():
                try:
                    c.drawImage(str(icon_path), margin_x, 20.0, width=10.5, height=10.5, preserveAspectRatio=True, mask="auto")
                except Exception:
                    pass
            c.setFillColor(_rl_color((0.40, 0.46, 0.54)))
            c.setFont("Helvetica", 7.8)
            c.drawString(margin_x + (14.0 if icon_path.exists() else 0.0), 22.5, "SpectraStudy")
            c.drawRightString(pw - margin_x, 22.5, f"SpectraStudy Revision Sheet  |  Page {page_num}")

        def new_page() -> None:
            nonlocal y_top, page_num
            draw_footer()
            c.showPage()
            page_num += 1
            y_top = 48.0

        def ensure_space(needed: float) -> None:
            if y_top + needed > ph - 44.0:
                new_page()

        def draw_section_hdr(title: str, rgb: tuple[float, float, float]) -> None:
            nonlocal y_top
            ensure_space(34.0)
            y_top += 8.0
            c.setFillColor(_rl_color(rgb))
            c.setFont("Helvetica-Bold", 11.5)
            c.drawString(margin_x, ph - y_top, title)
            y_top += 5.0
            c.setStrokeColor(_rl_color(rgb))
            c.setLineWidth(1.0)
            c.line(margin_x, ph - y_top, pw - margin_x, ph - y_top)
            y_top += 13.0

        # Banner with untinted SpectraStudy logo badge
        c.setFillColor(_rl_color((0.08, 0.35, 0.20)))
        c.roundRect(margin_x, ph - 106.0, max_w, 60.0, 8.0, stroke=0, fill=1)
        text_start_x = margin_x + 14.0
        if logo_path.exists():
            c.setFillColor(_rl_color((1.0, 1.0, 1.0)))
            c.roundRect(margin_x + 10.0, ph - 99.0, 46.0, 46.0, 6.0, stroke=0, fill=1)
            try:
                c.drawImage(str(logo_path), margin_x + 12.0, ph - 97.0, width=42.0, height=42.0, preserveAspectRatio=True, mask="auto")
            except Exception:
                pass
            text_start_x = margin_x + 66.0
        c.setFillColor(_rl_color((1.0, 1.0, 1.0)))
        c.setFont("Helvetica-Bold", 15.0)
        c.drawString(text_start_x, ph - 72.0, "SpectraStudy - Revision Cheat Sheet")
        c.setFont("Helvetica", 8.8)
        tot_hls = sum(len(items) for _p, items in hl_by_page)
        sub_txt = sanitize_ascii_pdf_text(f"{doc_name}  |  {len(pyq_items)} PYQs  |  {len(formula_items)} Formulas  |  {len(note_items)} Notes  |  {tot_hls} Highlights")
        c.drawString(text_start_x, ph - 91.0, sub_txt[:92])
        y_top = 124.0

        if not pyq_items and not formula_items and not note_items and not hl_by_page:
            c.setFillColor(_rl_color((0.35, 0.40, 0.48)))
            c.setFont("Helvetica", 10.5)
            c.drawString(margin_x, ph - y_top, "No highlights, formulas, PYQs, or notes found on this PDF yet.")
        else:
            if pyq_items:
                exams_seen = {ex for _pg, _t, _l, ex in pyq_items}
                if exams_seen == {"jee"}:
                    pyq_hdr, pyq_hdr_col = "JEE Main PYQ Lines", JEE_OUTLINE
                elif exams_seen == {"neet"}:
                    pyq_hdr, pyq_hdr_col = "NEET PYQ Lines", PYQ_OUTLINE
                else:
                    pyq_hdr, pyq_hdr_col = "NEET & JEE Main PYQ Lines", BOTH_OUTLINE
                draw_section_hdr(pyq_hdr, pyq_hdr_col)
                for pg_no, tag, line_txt, exam in pyq_items:
                    ink_rgb, fill_rgb, _outline_rgb = _pyq_palette(exam)
                    lines = _wrap_pdf_lines(f"[{tag}]  {line_txt}", max_w - 48.0, "Helvetica", 9.0)
                    ensure_space(len(lines) * 12.2 + 8.0)
                    c.setFillColor(_rl_color(fill_rgb))
                    c.rect(margin_x, ph - y_top - len(lines) * 12.2 + 6.0, max_w, len(lines) * 12.2 + 4.0, stroke=0, fill=1)
                    c.setFillColor(_rl_color(ink_rgb))
                    c.setFont("Helvetica-Bold", 8.2)
                    c.drawString(margin_x + 6.0, ph - y_top - 4.0, f"p.{pg_no}")
                    c.setFillColor(_rl_color((0.12, 0.14, 0.18)))
                    c.setFont("Helvetica", 9.0)
                    for li, ln in enumerate(lines):
                        c.drawString(margin_x + 38.0, ph - y_top - 4.0 - li * 12.0, ln)
                    y_top += len(lines) * 12.2 + 8.0

            if formula_items:
                draw_section_hdr("Formulas & Equations", RED_INK)
                for pg_no, ftxt in formula_items:
                    lines = _wrap_pdf_lines(ftxt, max_w - 48.0, "Helvetica-Bold", 9.2)
                    ensure_space(len(lines) * 12.5 + 8.0)
                    c.setStrokeColor(_rl_color(RED_INK))
                    c.setLineWidth(0.75)
                    c.rect(margin_x, ph - y_top - len(lines) * 12.5 + 6.0, max_w, len(lines) * 12.5 + 4.0, stroke=1, fill=0)
                    c.setFillColor(_rl_color(RED_INK))
                    c.setFont("Helvetica-Bold", 8.2)
                    c.drawString(margin_x + 6.0, ph - y_top - 4.0, f"p.{pg_no}")
                    c.setFillColor(_rl_color((0.10, 0.12, 0.16)))
                    c.setFont("Helvetica-Bold", 9.2)
                    for li, ln in enumerate(lines):
                        c.drawString(margin_x + 38.0, ph - y_top - 4.0 - li * 12.2, ln)
                    y_top += len(lines) * 12.5 + 8.0

            if note_items:
                draw_section_hdr("Flowcharts, Mnemonics & Notes", FLOWCHART_TEXT)
                for pg_no, kind, ntxt in note_items:
                    lines = _wrap_pdf_lines(ntxt, max_w - 86.0, "Helvetica", 8.8)
                    ensure_space(len(lines) * 11.8 + 8.0)
                    fill_rgb = MNEMONIC_FILL if kind == "Mnemonic" else FLOWCHART_FILL
                    txt_rgb = MNEMONIC_TEXT if kind == "Mnemonic" else FLOWCHART_TEXT
                    c.setFillColor(_rl_color(fill_rgb))
                    c.rect(margin_x, ph - y_top - len(lines) * 11.8 + 6.0, max_w, len(lines) * 11.8 + 4.0, stroke=0, fill=1)
                    c.setFillColor(_rl_color(txt_rgb))
                    c.setFont("Helvetica-Bold", 7.9)
                    c.drawString(margin_x + 6.0, ph - y_top - 4.0, f"p.{pg_no} {kind}")
                    c.setFillColor(_rl_color((0.14, 0.16, 0.20)))
                    c.setFont("Helvetica", 8.8)
                    for li, ln in enumerate(lines):
                        c.drawString(margin_x + 76.0, ph - y_top - 4.0 - li * 11.6, ln)
                    y_top += len(lines) * 11.8 + 8.0

            if hl_by_page:
                draw_section_hdr("Highlighted Key Points", (0.09, 0.64, 0.29))
                for pg_no, items in hl_by_page:
                    ensure_space(22.0)
                    c.setFillColor(_rl_color((0.20, 0.25, 0.33)))
                    c.setFont("Helvetica-Bold", 9.5)
                    c.drawString(margin_x, ph - y_top - 3.0, f"Page {pg_no}")
                    y_top += 14.0
                    for chex, clbl, htxt in items:
                        lines = _wrap_pdf_lines(htxt, max_w - 22.0, "Helvetica", 8.8)
                        ensure_space(len(lines) * 11.6 + 6.0)
                        rgb = hex_to_rgb01(chex)
                        c.setFillColor(_rl_color(rgb))
                        c.rect(margin_x + 2.0, ph - y_top - 7.0, 9.0, 9.0, stroke=0, fill=1)
                        c.setFillColor(_rl_color((0.12, 0.15, 0.20)))
                        c.setFont("Helvetica", 8.8)
                        for li, ln in enumerate(lines):
                            c.drawString(margin_x + 17.0, ph - y_top - 3.0 - li * 11.4, ln)
                        y_top += len(lines) * 11.6 + 4.0
                    y_top += 4.0

        draw_footer()
        c.showPage()
        c.save()
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(buf.getvalue())
        return {
            "saved_path": out_path,
            "filename": os.path.basename(out_path),
            "counts": {
                "pyqs": len(pyq_items),
                "formulas": len(formula_items),
                "notes": len(note_items),
                "highlights": sum(len(v) for _p, v in hl_by_page),
                "pages": page_num,
            },
        }

    # Interactive Self-Contained HTML Export (animated highlights + clickable PYQ outlines)
    def export_interactive_html_dialog(self, payload: dict) -> dict:
        if self._window is None or not self._pdf_path:
            return {"error": "No PDF loaded."}
        exports_dir = get_desktop_exports_dir(ensure_icon=True)
        base, _ext = os.path.splitext(os.path.basename(self._pdf_path))
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(exports_dir),
            save_filename=f"{base}_Interactive.html",
            file_types=("HTML Files (*.html)",),
        )
        if not result:
            return {}
        out_path = result[0] if isinstance(result, (list, tuple)) else result
        if not out_path.lower().endswith(".html"):
            out_path += ".html"
        return self.export_interactive_html(out_path, payload)

    def export_interactive_html(self, out_path: str, payload: dict) -> dict:
        raw_hls = payload.get("highlights") or {}
        raw_anns = payload.get("annots") or {}
        swatches = payload.get("swatches") or []
        sw_labels = {str(s.get("id", "")): str(s.get("label", "Highlight")) for s in swatches}
        norm_hls: dict[str, list] = {}
        for k, v in raw_hls.items():
            if isinstance(v, list) and v:
                norm_hls[str(k)] = v
        norm_anns: dict[str, dict] = {}
        for k, v in raw_anns.items():
            if isinstance(v, dict):
                norm_anns[str(k)] = v

        hl_index: list[dict] = []
        total_pyqs = 0
        total_formulas = 0
        total_notes = 0
        with self._doc_lock:
            if self._doc is None:
                return {"error": "No PDF loaded."}
            doc_name = os.path.basename(self._pdf_path or "SpectraStudy.pdf")
            total_pages = len(self._doc)
            pages_json = []
            for idx in range(total_pages):
                page = self._doc[idx]
                try:
                    _cb_x0, _cb_y0, cw, ch, _cb_y1 = _page_crop_box(page)
                    pw, ph = float(page.get_width()), float(page.get_height())
                    scale = 1.45 if total_pages <= 20 else 1.2
                    pil_img = page.render(scale=scale, draw_annots=False, may_draw_forms=False).to_pil().convert("RGB")
                    p_hls = norm_hls.get(str(idx)) or []
                    words = _pdfium_page_words(page) if p_hls else []
                finally:
                    page.close()
                ib = io.BytesIO()
                pil_img.save(ib, format="JPEG", quality=80, optimize=True)
                b64 = base64.b64encode(ib.getvalue()).decode("ascii")
                pages_json.append({
                    "index": idx,
                    "w": round(pw, 1),
                    "h": round(ph, 1),
                    "img": f"data:image/jpeg;base64,{b64}",
                })
                for h in p_hls:
                    hx = str(h.get("colorHex", "#0EA5E9")).strip()
                    if not hx.startswith("#"):
                        hx = "#" + hx
                    cid = str(h.get("colorId", ""))
                    txt_ex = _extract_words_text_in_rects(words, h.get("rects") or [], cw, ch)
                    hl_index.append({
                        "page": idx + 1,
                        "colorHex": hx,
                        "colorId": cid,
                        "label": sw_labels.get(cid, "Highlight"),
                        "text": txt_ex or "(Highlighted region)",
                    })
                pa = norm_anns.get(str(idx)) or {}
                total_pyqs += len(pa.get("pyqs") or [])
                total_formulas += len(pa.get("formulas") or [])
                total_notes += len(pa.get("flowcharts") or []) + len(pa.get("textboxes") or [])

        icon_uri = _load_asset_data_uri("assets/spectrastudy_icon.png")
        logo_uri = _load_asset_data_uri("assets/spectrastudy_logo.png") or icon_uri
        export_data = {
            "title": doc_name,
            "opacity": max(0.12, min(0.85, float(payload.get("opacity", 0.38)))),
            "swatches": swatches,
            "highlights": norm_hls,
            "highlightIndex": hl_index,
            "annots": norm_anns,
            "pages": pages_json,
            "iconUri": icon_uri,
            "logoUri": logo_uri,
            "counts": {
                "highlights": len(hl_index),
                "pyqs": total_pyqs,
                "formulas": total_formulas,
                "notes": total_notes,
            },
        }
        safe_title = html_lib.escape(doc_name)
        safe_json = json.dumps(export_data).replace("</", "<\\/")
        favicon_tag = f'<link rel="icon" type="image/png" href="{icon_uri}"/>' if icon_uri else ""
        hdr_icon_tag = f'<img src="{icon_uri}" alt="SpectraStudy" class="brand-ic"/>' if icon_uri else ""
        footer_logo_tag = f'<img src="{logo_uri}" alt="SpectraStudy" class="footer-logo"/>' if logo_uri else ""
        doc_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
{favicon_tag}
<title>{safe_title} — SpectraStudy Interactive Notes</title>
<style>
  :root {{ --op: {export_data['opacity']}; --accent: #16a34a; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: 'Segoe UI', system-ui, sans-serif; background: #eef4ef; color: #111827; }}
  header {{ position: sticky; top: 0; z-index: 40; display: flex; align-items: center; gap: 8px; padding: 9px 16px; background: rgba(255,255,255,0.94); backdrop-filter: blur(12px); border-bottom: 1px solid #d1e3d6; flex-wrap: wrap; }}
  .brand-ic {{ width: 24px; height: 24px; object-fit: contain; display: block; }}
  .brand-wm {{ font-weight: 800; font-size: 13.5px; color: #111827; letter-spacing: -0.02em; }}
  .title {{ font-weight: 600; font-size: 13px; color: #475569; margin-right: auto; }}
  .stats-pill {{ font-size: 11px; font-weight: 600; color: #166534; background: #dcfce7; border: 1px solid #bbf7d0; padding: 3px 8px; border-radius: 999px; }}
  button, select {{ border: 1px solid #cbd5e1; background: #fff; color: #111827; border-radius: 7px; padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer; }}
  button.on {{ background: #dcfce7; border-color: #16a34a; color: #166534; }}
  .pages {{ display: flex; flex-direction: column; align-items: center; gap: 20px; padding: 20px 14px 28px; }}
  .pg {{ position: relative; isolation: isolate; background: #fff; border-radius: 6px; box-shadow: 0 8px 28px rgba(15,23,42,0.12); overflow: hidden; }}
  .pg img {{ position: relative; z-index: 1; width: 100%; height: 100%; display: block; }}
  .layer {{ position: absolute; inset: 0; pointer-events: none; }}
  .hl-layer {{ z-index: 2; mix-blend-mode: multiply; }}
  .an-layer {{ z-index: 3; }}
  .hl {{ position: absolute; border-radius: 2px; opacity: var(--op); transform-origin: left center; }}
  body.anim .hl {{ animation: sweep 0.55s cubic-bezier(.22,1,.36,1) both; }}
  @keyframes sweep {{ from {{ transform: scaleX(0); opacity: 0; }} to {{ transform: scaleX(1); opacity: var(--op); }} }}
  .ul {{ position: absolute; border-bottom: 2px solid; }}
  .st {{ position: absolute; display: flex; align-items: center; }}
  .st::after {{ content: ''; display: block; width: 100%; height: 2px; background: currentColor; }}
  .formula {{ position: absolute; border: 1.6px solid #dc2626; border-radius: 3px; }}
  .pyq-ol {{ position: absolute; border: 1.5px dashed #e11d48; border-radius: 3px; background: rgba(225,29,72,0.05); transition: all .15s ease; }}
  .pyq-ol.jee {{ border-color: #2563eb; background: rgba(37,99,235,0.05); }}
  .pyq-ol.both {{ border-color: #7c3aed; background: rgba(124,58,237,0.05); }}
  .pyq-ol.active {{ border: 2px solid #e11d48; background: rgba(225,29,72,0.14); box-shadow: 0 0 0 3px rgba(225,29,72,0.22); }}
  .pyq-ol.jee.active {{ border-color: #2563eb; background: rgba(37,99,235,0.14); box-shadow: 0 0 0 3px rgba(37,99,235,0.22); }}
  .pyq-ol.both.active {{ border-color: #7c3aed; background: rgba(124,58,237,0.14); box-shadow: 0 0 0 3px rgba(124,58,237,0.22); }}
  body.anim .pyq-ol.active {{ animation: pulse 1.1s ease-in-out infinite; }}
  body.anim .pyq-ol.jee.active {{ animation: pulseJee 1.1s ease-in-out infinite; }}
  body.anim .pyq-ol.both.active {{ animation: pulseBoth 1.1s ease-in-out infinite; }}
  @keyframes pulse {{ 0%,100% {{ box-shadow: 0 0 0 2px rgba(225,29,72,0.20); }} 50% {{ box-shadow: 0 0 0 5px rgba(225,29,72,0.34); }} }}
  @keyframes pulseJee {{ 0%,100% {{ box-shadow: 0 0 0 2px rgba(37,99,235,0.20); }} 50% {{ box-shadow: 0 0 0 5px rgba(37,99,235,0.34); }} }}
  @keyframes pulseBoth {{ 0%,100% {{ box-shadow: 0 0 0 2px rgba(124,58,237,0.20); }} 50% {{ box-shadow: 0 0 0 5px rgba(124,58,237,0.34); }} }}
  .pyq-b {{ position: absolute; pointer-events: auto; cursor: pointer; background: #fff1f2; border: 1px solid #e11d48; color: #be123c; font-weight: 700; font-size: 9px; padding: 2px 4px; border-radius: 3px; text-align: center; white-space: pre-line; box-shadow: 0 1px 4px rgba(225,29,72,.18); transition: transform .12s ease; }}
  .pyq-b:hover, .pyq-b.active {{ transform: scale(1.07); background: #ffe4e6; }}
  .pyq-b.jee {{ background: #eff6ff; border-color: #2563eb; color: #1d4ed8; box-shadow: 0 1px 4px rgba(37,99,235,.18); }}
  .pyq-b.jee:hover, .pyq-b.jee.active {{ background: #dbeafe; }}
  .pyq-b.both {{ background: #f5f3ff; border-color: #7c3aed; color: #6d28d9; box-shadow: 0 1px 4px rgba(124,58,237,.18); }}
  .pyq-b.both:hover, .pyq-b.both.active {{ background: #ede9fe; }}
  .fc {{ position: absolute; background: #faf5ff; border: 1px solid #7e22ce; color: #581c87; border-radius: 5px; padding: 4px 6px; font-size: 10px; line-height: 1.25; white-space: pre-wrap; box-shadow: 0 3px 10px rgba(15,23,42,.12); }}
  .fc.mnem {{ background: #fff7ed; border-color: #c2410c; color: #9a3412; }}
  body.anim .fc, body.anim .formula {{ animation: pop .35s ease both; }}
  @keyframes pop {{ from {{ opacity: 0; transform: translateY(5px) scale(.98); }} to {{ opacity: 1; transform: none; }} }}
  .tb {{ position: absolute; padding: 4px 6px; font-size: 11px; line-height: 1.3; white-space: pre-wrap; border-radius: 4px; border: 1px solid rgba(15,23,42,.15); }}
  .pg-brand {{ position: absolute; right: 8px; bottom: 8px; z-index: 4; display: inline-flex; align-items: center; gap: 4px; background: rgba(255,255,255,0.9); border: 1px solid rgba(148,163,184,0.45); border-radius: 5px; padding: 2px 6px; font-size: 9px; font-weight: 700; color: #1e293b; pointer-events: none; }}
  .pg-brand img {{ width: 12px; height: 12px; object-fit: contain; }}
  svg.ink {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
  .hl-index-card {{ max-width: 820px; margin: 0 auto 28px; background: #fff; border: 1px solid #d1e3d6; border-radius: 10px; padding: 14px 18px; box-shadow: 0 4px 18px rgba(15,23,42,0.06); }}
  .hl-index-hdr {{ display: flex; align-items: center; justify-content: space-between; font-size: 14px; font-weight: 700; margin-bottom: 10px; }}
  .hl-index-row {{ display: flex; align-items: flex-start; gap: 8px; padding: 6px 0; border-top: 1px solid #eef2f6; font-size: 12.5px; line-height: 1.4; }}
  .hl-dot {{ width: 10px; height: 10px; border-radius: 3px; flex-shrink: 0; margin-top: 4px; }}
  .hl-pg-btn {{ font-size: 10.5px; padding: 1px 6px; border-radius: 999px; flex-shrink: 0; }}
  footer {{ display: flex; align-items: center; justify-content: center; gap: 10px; padding: 16px; color: #64748b; font-size: 12px; border-top: 1px solid #d1e3d6; background: #fff; }}
  .footer-logo {{ width: 32px; height: 32px; object-fit: contain; }}
</style>
</head>
<body class="anim">
<header>
  {hdr_icon_tag}
  <span class="brand-wm">SpectraStudy</span>
  <span class="title">{safe_title}</span>
  <span class="stats-pill" id="statsPill">{len(hl_index)} highlights · {total_pyqs} PYQs · {total_formulas} formulas</span>
  <select id="catFilter"><option value="">All Categories</option></select>
  <button id="animBtn" class="on" type="button">Animations: ON</button>
  <button id="replayBtn" type="button">Replay Sweep</button>
  <button id="zoomOut" type="button">−</button>
  <span id="zoomLbl" style="font-size:12px;font-weight:600;">100%</span>
  <button id="zoomIn" type="button">+</button>
</header>
<div class="pages" id="pages"></div>
<section class="hl-index-card" id="hlIndexCard">
  <div class="hl-index-hdr"><span>All Highlights Index</span><span id="hlIndexCount" style="font-size:11.5px;color:#64748b;"></span></div>
  <div id="hlIndexList"></div>
</section>
<footer>
  {footer_logo_tag}
  <span>Exported with <b>SpectraStudy</b> — AI Color-Coding PDF Reader for Focused Study</span>
</footer>
<script>
const DATA = {safe_json};
let zoom = 1.0, filterCid = '';
const normHex = h => {{ const s = String(h || '#0EA5E9').trim(); return s.startsWith('#') ? s : '#' + s; }};
const sel = document.getElementById('catFilter');
for (const sw of DATA.swatches) {{
  const o = document.createElement('option');
  o.value = sw.id; o.textContent = sw.label; sel.appendChild(o);
}}
function renderHighlightIndex() {{
  const list = document.getElementById('hlIndexList');
  list.innerHTML = '';
  const items = (DATA.highlightIndex || []).filter(it => !filterCid || it.colorId === filterCid);
  document.getElementById('hlIndexCount').textContent = items.length + ' highlight' + (items.length === 1 ? '' : 's');
  if (!items.length) {{ list.innerHTML = '<div style="font-size:12px;color:#64748b;">No matching highlights.</div>'; return; }}
  for (const it of items) {{
    const row = document.createElement('div'); row.className = 'hl-index-row';
    const dot = document.createElement('span'); dot.className = 'hl-dot'; dot.style.background = normHex(it.colorHex);
    const pgBtn = document.createElement('button'); pgBtn.type = 'button'; pgBtn.className = 'hl-pg-btn'; pgBtn.textContent = 'p.' + it.page;
    pgBtn.onclick = () => {{ const el = document.getElementById('pg-' + (it.page - 1)); if (el) el.scrollIntoView({{behavior:'smooth',block:'start'}}); }};
    const txt = document.createElement('span'); txt.textContent = it.text;
    row.appendChild(dot); row.appendChild(pgBtn); row.appendChild(txt); list.appendChild(row);
  }}
}}
function render() {{
  const root = document.getElementById('pages');
  root.innerHTML = '';
  document.getElementById('zoomLbl').textContent = Math.round(zoom * 100) + '%';
  for (const p of DATA.pages) {{
    const wPx = Math.round(780 * zoom), hPx = Math.round((p.h / p.w) * wPx);
    const pg = document.createElement('div');
    pg.id = 'pg-' + p.index; pg.className = 'pg'; pg.style.width = wPx + 'px'; pg.style.height = hPx + 'px';
    const img = document.createElement('img'); img.src = p.img; pg.appendChild(img);
    const hlL = document.createElement('div'); hlL.className = 'layer hl-layer'; pg.appendChild(hlL);
    const anL = document.createElement('div'); anL.className = 'layer an-layer'; pg.appendChild(anL);
    const pageHls = DATA.highlights[String(p.index)] || DATA.highlights[p.index] || [];
    pageHls.forEach((h, hi) => {{
      if (filterCid && h.colorId !== filterCid) return;
      const hx = normHex(h.colorHex);
      (h.rects || []).forEach(r => {{
        const d = document.createElement('div'); d.className = 'hl';
        d.style.cssText = `left:${{r[0]*100}}%;top:${{r[1]*100}}%;width:${{(r[2]-r[0])*100}}%;height:${{(r[3]-r[1])*100}}%;background:${{hx}};animation-delay:${{Math.min(hi*35,600)}}ms;`;
        hlL.appendChild(d);
      }});
    }});
    const a = DATA.annots[String(p.index)] || DATA.annots[p.index] || {{}};
    (a.underlines || []).forEach(u => (u.rects || []).forEach(r => {{
      const d = document.createElement('div'); d.className = 'ul';
      d.style.cssText = `left:${{r[0]*100}}%;top:${{r[1]*100}}%;width:${{(r[2]-r[0])*100}}%;height:${{(r[3]-r[1])*100}}%;border-color:${{normHex(u.colorHex)}};`;
      anL.appendChild(d);
    }}));
    (a.strikethroughs || []).forEach(u => (u.rects || []).forEach(r => {{
      const d = document.createElement('div'); d.className = 'st';
      d.style.cssText = `left:${{r[0]*100}}%;top:${{r[1]*100}}%;width:${{(r[2]-r[0])*100}}%;height:${{(r[3]-r[1])*100}}%;color:${{normHex(u.colorHex)}};`;
      anL.appendChild(d);
    }}));
    (a.formulas || []).forEach(r => {{
      const d = document.createElement('div'); d.className = 'formula';
      d.style.cssText = `left:${{r[0]*100}}%;top:${{r[1]*100}}%;width:${{(r[2]-r[0])*100}}%;height:${{(r[3]-r[1])*100}}%;`;
      anL.appendChild(d);
    }});
    (a.pyqs || []).forEach((q, qi) => {{
      const txtU = String(q.text || '').toUpperCase();
      const ex = (q.exam === 'jee' || q.exam === 'both' || q.exam === 'neet')
        ? q.exam
        : ((txtU.includes('JEE') && (txtU.includes('NEET') || txtU.includes('AIPMT'))) ? 'both' : (txtU.includes('JEE') ? 'jee' : 'neet'));
      const exCls = ex === 'jee' ? ' jee' : (ex === 'both' ? ' both' : '');
      const toggle = on => anL.querySelectorAll(`[data-qi="${{qi}}"]`).forEach(el => el.classList.toggle('active', on));
      (q.lineRects || []).forEach(r => {{
        const ol = document.createElement('div'); ol.className = 'pyq-ol' + exCls; ol.dataset.qi = qi;
        ol.style.cssText = `left:${{r[0]*100}}%;top:${{r[1]*100}}%;width:${{(r[2]-r[0])*100}}%;height:${{(r[3]-r[1])*100}}%;`;
        anL.appendChild(ol);
      }});
      const b = document.createElement('div'); b.className = 'pyq-b' + exCls; b.dataset.qi = qi; b.textContent = q.text || 'PYQ';
      const bH = q.customSized ? `height:${{(q.rect[3]-q.rect[1])*100}}%;display:flex;align-items:center;justify-content:center;` : '';
      const bFs = q.fontsize ? `font-size:${{Math.max(7, q.fontsize * 1.3 * zoom)}}px;` : '';
      b.style.cssText = `left:${{q.rect[0]*100}}%;top:${{q.rect[1]*100}}%;width:${{(q.rect[2]-q.rect[0])*100}}%;${{bH}}${{bFs}}`;
      b.onmouseenter = () => toggle(true); b.onmouseleave = () => toggle(false);
      b.onclick = () => {{ toggle(true); const ol = anL.querySelector(`.pyq-ol[data-qi="${{qi}}"]`); if (ol) ol.scrollIntoView({{behavior:'smooth',block:'center'}}); setTimeout(()=>toggle(false),1600); }};
      anL.appendChild(b);
    }});
    (a.flowcharts || []).forEach(f => {{
      const c = document.createElement('div'); c.className = 'fc' + (f.noteType === 'mnemonic' ? ' mnem' : '');
      c.textContent = f.text || '';
      const fH = f.customSized ? `height:${{(f.rect[3]-f.rect[1])*100}}%;overflow:auto;` : '';
      c.style.cssText = `left:${{f.rect[0]*100}}%;top:${{f.rect[1]*100}}%;width:${{(f.rect[2]-f.rect[0])*100}}%;${{fH}}`;
      anL.appendChild(c);
    }});
    (a.textboxes || []).forEach(tb => {{
      const t = document.createElement('div'); t.className = 'tb'; t.textContent = tb.text || '';
      const tbH = (tb.rect && tb.rect.length >= 4) ? `height:${{(tb.rect[3]-tb.rect[1])*100}}%;overflow:hidden;` : '';
      const tbFs = tb.fontSize ? `font-size:${{Math.max(8, tb.fontSize * zoom)}}px;` : '';
      t.style.cssText = `left:${{tb.rect[0]*100}}%;top:${{tb.rect[1]*100}}%;width:${{(tb.rect[2]-tb.rect[0])*100}}%;${{tbH}}${{tbFs}}color:${{tb.colorHex||'#111827'}};background:${{tb.bgHex||'#fffdf5'}};`;
      anL.appendChild(t);
    }});
    if ((a.penStrokes || []).length) {{
      const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 100 100'); svg.setAttribute('preserveAspectRatio','none'); svg.classList.add('ink');
      a.penStrokes.forEach(s => {{
        const pl = document.createElementNS('http://www.w3.org/2000/svg','polyline');
        pl.setAttribute('fill','none'); pl.setAttribute('stroke', normHex(s.colorHex));
        pl.setAttribute('stroke-width', String((s.width || 2) * 0.16)); pl.setAttribute('stroke-linecap','round');
        pl.setAttribute('stroke-linejoin','round');
        pl.setAttribute('points', (s.pts||[]).map(pt=>`${{pt[0]*100}},${{pt[1]*100}}`).join(' '));
        svg.appendChild(pl);
      }});
      anL.appendChild(svg);
    }}
    if (DATA.iconUri) {{
      const br = document.createElement('div'); br.className = 'pg-brand';
      br.innerHTML = `<img src="${{DATA.iconUri}}" alt=""/><span>SpectraStudy</span>`;
      pg.appendChild(br);
    }}
    root.appendChild(pg);
  }}
  renderHighlightIndex();
}}
sel.onchange = () => {{ filterCid = sel.value; render(); }};
document.getElementById('animBtn').onclick = (e) => {{ const on = document.body.classList.toggle('anim'); e.target.classList.toggle('on', on); e.target.textContent = 'Animations: ' + (on ? 'ON' : 'OFF'); }};
document.getElementById('replayBtn').onclick = () => {{ document.body.classList.add('anim'); render(); }};
document.getElementById('zoomIn').onclick = () => {{ zoom = Math.min(2.0, zoom + 0.15); render(); }};
document.getElementById('zoomOut').onclick = () => {{ zoom = Math.max(0.55, zoom - 0.15); render(); }};
render();
</script>
</body>
</html>"""
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(doc_html, encoding="utf-8")
        return {
            "saved_path": out_path,
            "filename": os.path.basename(out_path),
            "pages": len(pages_json),
            "size_bytes": Path(out_path).stat().st_size,
            "counts": export_data["counts"],
        }


def main() -> None:
    enable_high_dpi_awareness()
    _migrate_legacy_data_dirs()
    api = HighlightAppAPI()
    html_file = resource_path("ui_studio.html")
    ico_file = resource_path("assets/spectrastudy_icon.ico")
    if not ico_file.exists():
        ico_file = resource_path("app_icon.ico")
    wx, wy, ww, wh = get_screen_work_area()

    window = webview.create_window(
        title="SpectraStudy",
        url=html_file.as_uri(),
        js_api=api,
        x=wx,
        y=wy,
        width=ww,
        height=wh,
        min_size=(960, 620),
        frameless=True,
        easy_drag=False,
        background_color="#FFFFFF",
        text_select=False,
        zoomable=False,
    )
    api._attach_window(window)
    window.events.shown += api._on_window_shown
    webview.start(icon=str(ico_file) if ico_file.exists() else None)


if __name__ == "__main__":
    main()
