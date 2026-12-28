# SpectraStudy — Rules, Privacy & AI Notice

Welcome to **SpectraStudy**. Please read these rules and important disclaimers before installing or using the application.

---

## 1. Independent Educational Tool
- **Personal & Educational Study Only:** SpectraStudy is designed for focused reading, highlighting, and annotating study PDFs.
- **Non-Affiliation:** SpectraStudy is an independent study PDF tool and is **not** affiliated with, endorsed by, or sponsored by any exam board or publisher (including NCERT or NTA).
- **Respect Content Rights:** Only open and annotate PDF files you own or are permitted to use.

## 2. Single Local AI API Key & Provider Terms
- **One Key At a Time:** SpectraStudy stores **only one (1) API key** at a time (no multi-key vault or automatic key rotation). You can switch between supported AI providers (**Google Gemini**, **OpenAI**, **Anthropic Claude**, **Groq**, **OpenRouter**, or **Custom / Local OpenAI-Compatible** endpoints) and replace your key whenever you want.
- **Stored Locally on Your PC Only:** Your API key is saved locally in plaintext JSON at `%USERPROFILE%\.spectrastudy_config.json`. It is never sent to the developer or uploaded to GitHub. Keep your PC/profile private.
- **Follow Provider Terms & Age Requirements:** When using AI Auto-Highlight, you must follow your chosen AI provider's Terms of Service, quota limits, and applicable age requirements (typically **18+** or with parental/guardian consent as required).

## 3. AI Accuracy Disclaimer (AI Can Make Mistakes)
- **Automated Suggestions Only:** AI highlights, topic tags, **PYQ margin badges & NCERT-line outlines**, formula boxes, flowcharts, and mnemonics **can be inaccurate, incomplete, or miss important lines**.
- **Always Verify:** Cross-check every formula, fact, exception, and exam year against your official textbook and exam papers.
- **Provided "As Is":** This application is provided "as is" without warranty of any kind.

## 4. Data, Storage & Privacy
- **Local-First Storage:** Your imported PDFs, highlights, Text Boxes, inserted note pages, UI theme preferences, and custom highlight categories are stored locally in:
  - `%USERPROFILE%\.spectrastudy_library`
  - `%USERPROFILE%\.spectrastudy_config.json`
- **What Gets Sent Online:**
  - **Nothing** is sent online during manual reading, highlighting, Pen/Underline/Strikethrough markup, page reordering, Revision Sheet PDF export, Interactive HTML export, or annotated PDF export.
  - **Only** a tiny test prompt (when clicking **Test Key**) or the text of pages you choose (when clicking **Auto-Highlight**) is sent directly from your PC to your chosen AI provider endpoint.
  - If auto-update checking is enabled, the app checks GitHub Releases for newer versions.

## 5. Open-Source Engine
SpectraStudy uses permissive open-source PDF libraries (**no AGPL dependencies**): **pypdfium2** (Apache-2.0 / BSD-3-Clause), **pypdf** (BSD-3-Clause), **reportlab** (BSD-3-Clause), and **Pillow** (MIT-CMU / HPND). See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

## 6. Shortcuts
- `1`–`0`: Highlight categories 1–10
- `F`: Toggle Focus Mode | `[` / `]`: Toggle sidebars | `Ctrl+F`: Find
- `+` / `-`: Zoom | `T`: Theme Studio | `?`: Shortcuts | `Esc`: Dismiss / Exit Focus
- `Ctrl+S`: Save in library | `Ctrl+Z` / `Ctrl+Y`: Undo / Redo | `Ctrl+O`: Open PDF | `F11`: Full screen
