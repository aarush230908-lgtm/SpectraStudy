# SpectraStudy

**AI Color-Coding PDF Reader for Focused Study**

SpectraStudy is a minimalist, laptop-first desktop PDF reader and AI-assisted study highlighter built with Python (`pywebview`, `pypdfium2`, `pypdf`, `reportlab`, `Pillow`, `google-genai`).

## Highlights
- **Animated Launch Screen:** Crisp pure-white splash screen playing `assets/launch_animation.mp4` once on startup with graceful logo fallback.
- **5-Zone Laptop Workspace (1280×720 to 1920×1080):**
  - **Top Toolbar (52px):** SpectraStudy icon + wordmark, Open/Chapter switcher, page navigation, zoom + Fit Width, Find (`Ctrl+F`), Gemini Auto-Highlight, Theme Studio pill (`T`), Focus Mode (`F`), and sidebar toggles (`[` / `]`).
  - **Left Sidebar (224px):** Tabbed **Thumbnails** and **Outline / Bookmarks** navigation.
  - **Center PDF Viewport:** Multi-page scrollable canvas with manual drag-to-highlight, click/right-click highlight popover (switch color/category or delete), floating Find bar, editable Text Boxes, and movable flowcharts.
  - **Right Inspector (288px):** 10 customizable highlight categories (click to activate, live color picker, click-to-rename label, visibility toggle, live count badge) plus opacity slider and Undo/Redo.
  - **Bottom Status Bar (26px):** Page count, zoom %, active highlighter category, total highlights, auto-save status, Rules, About & Legal, and Keyboard Shortcuts (`?`).
- **Live 8-Color UI Theme Studio (`T`):** Default **Spring Green** plus 7 bright presets (**Sky Cerulean**, **Sakura Rose**, **Apricot Sun**, **Lavender Bloom**, **Mint Teal**, **Coral Punch**, **Indigo Mist**), custom Hue/Saturation/Hex controls, Chrome Tint Intensity (`Crisp White` / `Soft Tint` / `Lush Tint`), and Viewport Desk Surface (`Match Theme` / `Cool Neutral` / `Warm Paper`). All settings persist locally in `~/.spectrastudy_config.json`.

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
- **Single Local API Key:** Stores only 1 Gemini API key locally in plaintext JSON at `%USERPROFILE%\.spectrastudy_config.json`. Never sent to the developer or GitHub.
- **AI Accuracy:** Gemini highlights, PYQ badges, formula boxes, and flowcharts can make mistakes — always verify against official textbooks.
- **Non-Affiliation:** SpectraStudy is an independent study PDF tool and is not affiliated with or endorsed by any exam board or publisher.
- **Open Source:** Uses permissive libraries only (zero AGPL). See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) and [RULES.md](RULES.md).
