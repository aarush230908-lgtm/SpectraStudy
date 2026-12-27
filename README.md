# SpectraStudy

**AI Color-Coding PDF Reader for Focused Study**

SpectraStudy is a minimalist, laptop-first desktop PDF reader and AI-assisted study highlighter built with Python (`pywebview`, `pypdfium2`, `pypdf`, `reportlab`, `Pillow`, `google-genai`).

## Highlights
- **Animated Launch Screen:** Crisp pure-white splash screen playing `assets/launch_animation.mp4` once on startup with graceful logo fallback.
- **5-Zone Laptop Workspace (1280×720 to 1920×1080):**
  - **Top Toolbar (52px):** SpectraStudy icon + wordmark, Open/Chapter switcher, page navigation, zoom + Fit Width, Find (`Ctrl+F`), **Auto-Highlight with AI**, Theme Studio pill (`T`), Focus Mode (`F`), and sidebar toggles (`[` / `]`).
  - **Left Sidebar (224px):** Tabbed **Thumbnails** and **Outline / Bookmarks** navigation, plus **`+ Pages`** (insert study pages or remove the current page) and **Library** in the footer.
  - **Center PDF Viewport:** Multi-page scrollable canvas with manual drag-to-highlight, click/right-click highlight popover (switch color/category, **`+ PYQ`** tag, or delete), **interactive NEET PYQ NCERT-line outlines**, floating Find bar, editable Text Boxes, and movable flowcharts.
  - **Right Inspector (288px):** 10 customizable highlight categories (click to activate, live color picker, click-to-rename label, visibility toggle, live count badge) plus opacity slider, Undo/Redo, **Save**, **Export PDF**, **Set AI Key**, and version/update check.
  - **Bottom Status Bar (26px):** Page count, zoom %, active highlighter category, total highlights, auto-save status, Rules, About & Legal, and Keyboard Shortcuts (`?`).
- **Multi-Provider AI Auto-Highlight (Single Local API Key):** Choose **Google Gemini**, **OpenAI (GPT)**, **Anthropic Claude**, **Groq**, **OpenRouter**, or **Custom / Local (OpenAI-Compatible)** endpoints (such as Ollama, LM Studio, or DeepSeek). Strictly stores **only 1 API key** locally at a time (no multi-key vault or automatic key rotation), clears stale Base URLs when switching providers, and auto-normalizes `http://` / `https://` schemes.
- **NEET PYQ NCERT-Line Outlining:**
  - Automatically outlines the exact verbatim NCERT line(s) for every AI-generated NEET PYQ margin badge with tight per-line rose dashed boxes (no overlap across unrelated columns).
  - Hover or click any PYQ badge in the viewer to emphasize its linked NCERT lines; right-click to remove with `Ctrl+Z` / `Ctrl+Y` undo/redo.
  - Tag manual highlights anytime via **`+ PYQ`** in the highlight popover.
  - Exports ISO-32000 dashed `/Square` outline annotations with full `/AP /N` appearance streams so badges and outlines render in Chrome, Edge, Adobe Acrobat, Preview, and Foxit, and re-links them cleanly when reopening exported PDFs.
- **Clear `11001` Network/DNS Errors & Reliable Auto-Updates:** Friendly troubleshooting messages for DNS / Winsock `11001` / connectivity errors across AI calls and update checks, plus fixed GitHub Releases update detection (`update_available` / `latest_version`).
- **Live 8-Color UI Theme Studio (`T`):** Default **Spring Green** plus 7 bright presets (**Sky Cerulean**, **Sakura Rose**, **Apricot Sun**, **Lavender Bloom**, **Mint Teal**, **Coral Punch**, **Indigo Mist**), custom Hue/Saturation/Hex controls, Chrome Tint Intensity (`Crisp White` / `Soft Tint` / `Lush Tint`), and Viewport Desk Surface (`Match Theme` / `Cool Neutral` / `Warm Paper`). All settings persist locally in `~/.spectrastudy_config.json`.

## What's New in v2.1.0
- Added **multi-provider AI support** (Gemini, OpenAI, Anthropic Claude, Groq, OpenRouter, Custom/Local OpenAI-compatible) while keeping **only 1 local API key**.
- Added **NEET PYQ NCERT-line outlining** in-app (hover/click emphasis + manual `+ PYQ` tagging + undo/redo) and in exported PDFs (dashed `/AP /N` annotations + clean re-import).
- Fixed **`11001` DNS/connection error handling** with Base URL normalization/clearing on provider switch and fixed in-app **auto-update detection**.

## Keyboard Shortcuts
- `1`–`0`: Select highlight categories 1–10
- `F`: Toggle Focus Reading Mode
- `[` / `]`: Toggle Left Sidebar / Right Inspector
- `Ctrl+F` / `Cmd+F`: Open floating Find bar
- `+` / `-`: Zoom in / out
- `T`: Toggle Theme Studio
- `?`: Keyboard Shortcuts overlay
- `Esc`: Dismiss open overlays, skip splash, or exit Focus Mode

## Assets
- `assets/spectrastudy_icon.png` — Icon-only mark for top toolbar & window icon
- `assets/spectrastudy_icon.ico` — Multi-size Windows icon (16, 32, 48, 256px)
- `assets/spectrastudy_logo.png` — Full logo with wordmark for splash fallback & About dialog
- `assets/launch_animation.mp4` — Startup animation (muted, exact aspect fit)

## Run From Source
```bash
pip install -r requirements.txt
python ncert_highlighter_app.py
```

## Privacy, AI Notice & Legal
- **Single Local API Key:** Stores only **1 API key** at a time locally in plaintext JSON at `%USERPROFILE%\.spectrastudy_config.json` for your chosen AI provider (no multi-key storage or automatic rotation). Never sent to the developer or GitHub.
- **AI Accuracy:** AI highlights, PYQ badges/outlines, formula boxes, and flowcharts can make mistakes — always verify against official textbooks.
- **Non-Affiliation:** SpectraStudy is an independent study PDF tool and is not affiliated with or endorsed by any exam board or publisher.
- **Open Source:** Uses permissive libraries only (zero AGPL). See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) and [RULES.md](RULES.md).
