# ImgAutoName

**Version 1.2.0**

Rename images by **what's in them**, not by camera serial numbers (`IMG_4821.jpg` → `golden-retriever-puppy-in-grass.jpg`).

Pick files or a folder → a vision AI looks at each picture and invents a short descriptive name → you preview/edit the suggestions → Apply renames them (in place, or copy/move to a destination folder). Nothing changes until you press **Apply**, and **Undo Last Batch** reverses a completed batch.

## Run it

```
pip install -r requirements.txt   # Pillow only (previews + image shrinking)
python app.py                     # or double-click launch.bat
```

Needs Python 3.10+. No other dependencies — the GUI is Tkinter and HTTP is stdlib.

## Pick an AI provider (in the app's settings panel)

### Option A — Ollama, local & free (recommended to start)
1. Install [Ollama](https://ollama.com), then pull a vision model:
   ```
   ollama pull llava            # classic option
   ollama pull qwen2.5-vl       # newer, often better
   ollama pull llama3.2-vision
   ```
2. Leave the defaults in ImgAutoName (`http://localhost:11434`, model `llava`), hit **Test connection**, then **Analyze All**.

### Option B — OpenAI / OpenRouter (cloud, needs an API key)
Choose *OpenAI* (default model `gpt-4o-mini`) or *OpenRouter* in the provider dropdown and paste your key. `gpt-4o-mini` classing a photo costs a fraction of a cent.

### Option C — Anything OpenAI-compatible
LM Studio, llama.cpp server, …: pick *Custom*, set the base URL (e.g. `http://localhost:1234/v1`) and model name.

## Workflow

1. **Add Files** / **Add Folder** (tick *Include subfolders* to recurse).
2. **Analyze All** or **Analyze Selected** — names appear in the *Proposed new name* column; parallel requests are configurable (keep 1–2 for Ollama, higher is fine for cloud APIs).
3. Click any row to preview the photo; edit its proposed name on the right if you disagree.
4. Choose **Rename in place**, or **Copy/Move to destination** + a folder, then **Apply Renames**.

## Naming options

- Separator (`-` or `_`), max words, lowercase, optional `YYYY-MM-DD-` prefix from the photo's EXIF date.
- Optional extra prompt line (e.g. *"include the city if recognizable"*).
- Illegal filename characters are stripped, names are capped in length, and clashes automatically become `name_2`, `name_3`, …
- Images are down-scaled to 1024px before upload to keep requests fast/cheap.

## Files

| File | Purpose |
|---|---|
| `app.py` | The GUI |
| `ai_client.py` | Ollama + OpenAI-compatible vision clients, prompt |
| `metadata.py` | EXIF/XP (JPEG), PNG text, TIFF/WebP metadata writing |
| `naming.py` | Filename sanitising, EXIF date, collision handling |
| `themes.py` / `tooltips.py` | Colour themes (⚙ Settings tab) and hover help bubbles |
| `config.json` | Created on first run — saves your settings (incl. API key, treat it like a secret) |
| `undo_history.json` | Last rename batches, for Undo |

## Fill image metadata (v1.2.0)

Tick **Metadata → Fill image metadata on Apply** (Renamer tab, or the same switch on the ⚙ Settings tab). The AI then returns a one-sentence description and keywords for each photo (shown in the preview pane and in the CSV export), and **Apply** writes them *inside* the renamed/copied/moved file:

- **JPEG** — EXIF + Windows XP tags: ImageDescription, XPTitle, XPSubject, XPKeywords, XPComment, UserComment, Software, Copyright, DateTime/DateTimeOriginal. Written with `piexif` by rewriting only the EXIF segment, so pixel data is untouched; existing camera tags are preserved, gaps (dates) are filled.
- **PNG** — lossless re-save with Title / Description / Comment / Keywords / Software / Creation Time text chunks.
- **TIFF / WebP** — equivalent EXIF tags (WebP is re-encoded at quality 95).
- GIF/BMP/HEIC: reported as unsupported in the log; everything else still renames normally.

## Tabs & themes (v1.1.0)

- **🖼 Renamer tab** — the main workflow, plus a 🎓 **Tutorial** wizard (step-by-step) and ❓ Help.
- **⚙ Settings tab** — 6 themes (Light, Midnight Dark, Ocean, Forest, Sunset, Grape), toggles for hover tooltips, list thumbnails, rename confirmation, skipping already-named/duplicate images, plus Save/Reset and an About box with the version.
- **Hover tooltips everywhere** — pause over any button or field and a bubble explains it; it disappears when you move away. Turn them off in Settings.
- Extras: right-click a row (analyze / open / reveal in Explorer / copy name), keyboard shortcuts (`Ctrl+O`, `Ctrl+Shift+A`, `Ctrl+Enter`, `Delete`), **Find Duplicates** (byte-identical copies), **Export Plan (CSV)**, thumbnails in the list, files/folders passed on the command line are auto-loaded.

## Downloads (branches)

| Branch | Contents |
|---|---|
| `main` | Source code |
| `portable` | `ImgAutoName-portable.exe` — single-file, no install, run it from anywhere |
| `installer` | `ImgAutoName-Setup.exe` — proper installer with desktop/Start-menu shortcuts and an uninstaller |

Supported formats: jpg, jpeg, png, webp, gif, bmp, tif/tiff, heic/heif (HEIC previews may need the `pillow-heif` plugin).
