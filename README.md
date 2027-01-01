# SpectraStudy

**AI Color-Coding PDF Reader for Focused Study**

SpectraStudy is a minimalist, laptop-first desktop PDF reader and AI-assisted study highlighter built with Python (`pywebview`, `pypdfium2`, `pypdf`, `reportlab`, `Pillow`, `google-genai`).

## Highlights
- **Animated Launch Screen:** Crisp pure-white splash screen playing `assets/launch_animation.mp4` once on startup with graceful logo fallback.
- **5-Zone Laptop Workspace (1280×720 to 1920×1080):**
  - **Top Toolbar (52px):** SpectraStudy icon + wordmark, Open/Chapter switcher, page navigation, zoom + Fit Width, Find (`Ctrl+F`), **Auto-Highlight with AI**, Theme Studio pill (`T`), Focus Mode (`F`), and sidebar toggles (`[` / `]`).
  - **Left Sidebar (224px):** Tabbed **Thumbnails** (drag-and-drop or `▲`/`▼` to reorder pages), **Outline / Bookmarks**, and **`AI Clear`** (one-click removal of AI highlights, PYQ tags/outlines & boxes + **`Fix All Highlights & Layers`** glitch repair), plus **`+ Pages`** (insert study pages or remove the current page) and **Library** in the footer.
  - **Center PDF Viewport:** Multi-page scrollable canvas with manual drag-to-highlight, **Freehand Pen / Underline / Strikethrough** tools, click/right-click highlight popover (switch color/category, **`+ PYQ`** tag, or delete), **interactive NEET & JEE Main PYQ NCERT-line outlines**, **in-app PDF animations** (marker sweep-in, PYQ pulse, card pop-in), floating Find bar, and **individually resizable** Mnemonics, Flowcharts, Text Boxes, Formula Boxes & PYQ badges.
  - **Right Inspector (288px):** 10 customizable highlight categories (click to activate, live color picker, click-to-rename label, visibility toggle, live count badge), `Highlight | Auto | Text | Erase` and `Pen | Underline | Strike` tool rows, Undo/Redo, opacity slider, **`Anim` toggle**, **Save**, **Export PDF**, **Set AI Key** (with **`Test Key`** connection check), and version/update check.
  - **Bottom Status Bar (26px):** Page count, zoom %, active highlighter category, total highlights, auto-save status, Rules, About & Legal, and Keyboard Shortcuts (`?`).
- **Multi-Provider AI Auto-Highlight (Single Local API Key):** Choose **Google Gemini**, **OpenAI (GPT)**, **Anthropic Claude**, **Groq**, **OpenRouter**, or **Custom / Local (OpenAI-Compatible)** endpoints (such as Ollama, LM Studio, or DeepSeek). Strictly stores **only 1 API key** locally at a time (no multi-key vault or automatic key rotation), clears stale Base URLs when switching providers, and auto-normalizes `http://` / `https://` schemes.
- **NEET & JEE Main PYQ NCERT-Line Outlining:**
  - Automatically outlines the exact verbatim NCERT line(s) for every AI-generated PYQ margin badge with tight per-line dashed boxes (no overlap across unrelated columns).
  - Subject-smart exam focus (**`PYQ: Auto (by Subject)`**, plus **`NEET Only`**, **`JEE Main Only`**, and **`NEET + JEE Main`** overrides): Chemistry & Physics extract both NEET & JEE Main PYQs, while Biology stays NEET-only.
  - Distinct color coding across the viewer, PDF export/re-import, Revision Sheet PDF, and Interactive HTML: **rose** for NEET, **blue** for JEE Main, and **violet** for both.
  - Hover over a PYQ badge or click it to highlight its linked NCERT lines cleanly (no hover tooltip popup); **double-click** any PYQ badge to open its info & action card, or right-click to remove with `Ctrl+Z` / `Ctrl+Y` undo/redo.
  - Tag manual highlights anytime via **`+ PYQ`** in the highlight popover with one-click **`NEET`** and **`JEE Main`** prefix chips.
  - Exports ISO-32000 dashed `/Square` outline annotations with full `/AP /N` appearance streams so badges and outlines render in Chrome, Edge, Adobe Acrobat, Preview, and Foxit, and re-links them cleanly when reopening exported PDFs.
- **Clear `11001` Network/DNS Errors & One-Go Multi-Version Auto-Updates:** Friendly troubleshooting messages for DNS / Winsock `11001` / connectivity errors across AI calls and update checks, plus GitHub Releases auto-updating that combines all pending missed updates together in one go (`Update All (N) → vX.Y.Z`).
- **Export Options (Desktop `SpectraStudy Exports` Folder & Custom Branding):**
  - All exports default to a dedicated **`SpectraStudy Exports`** folder on your Desktop styled with the custom SpectraStudy folder icon (`desktop.ini` + multi-size `.ico`), accessible via the menu's **Open SpectraStudy Exports Folder** option.
  - **Export Annotated PDF:** Includes untinted SpectraStudy logo branding (legend + corner stamp) and full ISO-32000 `/AP /N` streams for highlights, dashed NEET/JEE Main PYQ line outlines, formula boxes, flowcharts, text boxes, **`/Ink` pen strokes**, **`/Underline`**, and **`/StrikeOut`** markups.
  - **Export Revision Sheet (PDF):** 1-click printable cheat sheet (ReportLab + PDFium word extraction, zero extra API calls) with SpectraStudy logo banner/footer compiling **NEET & JEE Main PYQ Lines** (color-coded), **Formulas**, **Flowcharts / Mnemonics / Notes**, and **Highlighted Key Points**.
  - **Export Interactive HTML:** Single self-contained `.html` file with SpectraStudy favicon/header/page/footer logos, embedded page images, guaranteed all-highlights stacking + **All Highlights Index**, animated highlight sweep (**`Replay Sweep`** & **`Animations: ON/OFF`**), category filter, zoom controls, clickable/hoverable NEET & JEE Main PYQ outlines, and all markups for easy sharing.
- **Live 8-Color UI Theme Studio (`T`):** Default **Spring Green** plus 7 bright presets (**Sky Cerulean**, **Sakura Rose**, **Apricot Sun**, **Lavender Bloom**, **Mint Teal**, **Coral Punch**, **Indigo Mist**), custom Hue/Saturation/Hex controls, Chrome Tint Intensity (`Crisp White` / `Soft Tint` / `Lush Tint`), and Viewport Desk Surface (`Match Theme` / `Cool Neutral` / `Warm Paper`). All settings persist locally in `~/.spectrastudy_config.json`.

## What's New in v2.4.0
- **Individually Resizable Boxes:** Drag the bottom-right corner handle on **Mnemonic cards, Flowchart cards, Text boxes, Formula boxes, and PYQ badges** to resize each box independently (plus top-left move grips on Formula & Text boxes), with full `Ctrl+Z` / `Ctrl+Y` undo/redo and exact custom size preservation in exported Annotated PDFs & Interactive HTML.
- **Double-Click PYQ Info Card:** Removed the small white browser hover tooltip box on **NEET** & **JEE Main** PYQ badges; double-clicking a PYQ badge now opens a clean info & quick-action card (`Highlight Line` / `Remove`), while hovering and single-clicking still emphasize linked NCERT lines cleanly.
- **Update All Pending Versions in One Go:** When a user is multiple releases behind on GitHub Releases, the updater now combines changelogs across every skipped release (`Update All (N) → vX.Y.Z`) and installs everything together in a single download and restart.

## What's New in v2.3.0
- Added **JEE Main PYQ tagging & outlining** for **Chemistry** and **Physics**: subject-smart **`PYQ: Auto (by Subject)`** selector (plus `NEET Only`, `JEE Main Only`, `NEET + JEE Main`), distinct **rose (NEET)**, **blue (JEE Main)**, and **violet (Both)** badges & dashed line outlines across viewer, legend, PDF export/re-import, Revision Sheet PDF, and Interactive HTML, plus one-click **`NEET` / `JEE Main`** chips in the inline **`+ PYQ`** popover.
- Added dedicated **`SpectraStudy Exports`** Desktop folder with the custom **SpectraStudy** folder icon (`assets/spectrastudy_folder.ico`, `desktop.ini`, shell refresh) and **untinted SpectraStudy logo branding** inside Annotated PDFs, Revision Sheet PDFs, and Interactive HTML exports.
- Guaranteed **all highlights appear in Interactive HTML exports** (`isolation: isolate` stacking, `#RRGGBB` normalization, string/int keys) alongside a clickable **All Highlights Index**.
- Fixed **reopen highlight misalignment**: auto-save and fast-save no longer prepend Legend pages into library PDFs, previously corrupted library PDFs auto-heal on open, undo/redo stacks reset cleanly on page edits, and reopening saved books skips unnecessary auto-saves.

## What's New in v2.2.0
- Added **`AI Clear` Left Sidebar tab** (`All Pages` / `This Page` scope, live counts, `Include imported PDF highlights`, one-click removal of AI highlights / PYQ tags & outlines / formula & flowchart boxes, full `Ctrl+Z` / `Ctrl+Y` undo/redo).
- Added **`Fix All Highlights & Layers`** glitch repair (clamps/swaps inverted rects, drops corrupt `NaN`/empty items, merges duplicate stacked highlights/boxes/PYQs, syncs colors & IDs, unhides hidden categories, resets out-of-range opacity, refreshes PDF layers).
- Added **`Test Key`** button inside **Set AI Key** to verify provider, API key, model & Base URL before highlighting.
- Added **in-app PDF animations** (marker sweep-in, PYQ pulse, card pop-in) with persistent **`Anim`** toggle.
- Added **Freehand Pen, Underline & Strikethrough** tools with click-to-erase, Undo/Redo, and ISO-32000 `/Ink` / `/Underline` / `/StrikeOut` `/AP` PDF export.
- Added **PDF page reordering** via drag-and-drop thumbnails and `▲` / `▼` buttons (auto-remaps highlights & annotations).
- Added **1-Click Revision Sheet PDF Export** (zero extra API calls) and **Interactive HTML Export** (animated clickable PYQ outlines for sharing).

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
- `assets/spectrastudy_folder.png` / `assets/spectrastudy_folder.ico` — Custom Windows folder design for `Desktop\SpectraStudy Exports`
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
