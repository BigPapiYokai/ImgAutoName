"""ImgAutoName — rename images by what an AI vision model sees in them.

Pick files/a folder -> AI suggests a descriptive name per image ->
review/edit the suggestions -> Apply renames (in place, or copy/move
to a destination folder). Undo button reverses the last batch.
"""
import json, os, queue, shutil, subprocess, sys, threading, tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from tkinter import filedialog, messagebox, ttk

import ai_client, metadata, naming, themes, tooltips

__version__ = "1.2.0"

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

HERE = os.path.dirname(os.path.abspath(__file__))

def _data_dir():
    """Where config/undo live. Source run: project folder. Frozen exe:
    beside the exe if writable (portable), else %APPDATA%\\ImgAutoName
    (installed under Program Files)."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        if os.access(exe_dir, os.W_OK):
            return exe_dir
        appdata = os.path.join(os.environ.get("APPDATA", exe_dir), "ImgAutoName")
        os.makedirs(appdata, exist_ok=True)
        return appdata
    return HERE

DATA_DIR = _data_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
UNDO_PATH = os.path.join(DATA_DIR, "undo_history.json")
ICON_PNG = os.path.join(getattr(sys, "_MEIPASS", HERE), "assets", "icon.png")
if not os.path.exists(ICON_PNG):
    ICON_PNG = os.path.join(HERE, "assets", "icon.png")
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}

PROVIDERS = {  # key -> (label, default base url, default model)
    "ollama":     ("Ollama — local & free (llava, qwen2.5-vl…)", "http://localhost:11434", "llava"),
    "openai":     ("OpenAI (gpt-4o-mini…)", "https://api.openai.com/v1", "gpt-4o-mini"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "custom":     ("Custom OpenAI-compatible (LM Studio, llama.cpp…)", "http://localhost:1234/v1", ""),
}
MODE_LABELS = {"rename": "Rename in place", "copy": "Copy to destination", "move": "Move to destination"}

DEFAULT_CFG = dict(provider="ollama", base_url=PROVIDERS["ollama"][1], model="llava",
                   api_key="", sep="-", max_words=6, lower=True, include_date=False,
                   mode="rename", dest_dir="", recursive=True, parallel=3, prompt_style="",
                   theme="Midnight (Dark)", tips_enabled=True, confirm_apply=True,
                   show_thumbs=True, skip_named=False, skip_duplicates=True,
                   fill_metadata=False,
                   window_geometry="", last_dir="")

@dataclass
class Item:
    path: str
    proposed: str = ""          # stem only, no extension
    status: str = "New"
    raw: str = field(default="", repr=False)
    description: str = field(default="", repr=False)   # AI sentence (for metadata)
    keywords: list = field(default_factory=list, repr=False)

def load_json(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return fallback

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"ImgAutoName v{__version__} — AI image renamer")
        self.cfg = {**DEFAULT_CFG, **load_json(CONFIG_PATH, {})}
        geo = self.cfg.get("window_geometry", "")
        self.geometry(geo if "x" in geo and "+" in geo else "1180x760")
        self.minsize(950, 620)
        self._set_window_icon()
        self.items = []                       # list[Item]
        self.row_of = {}                      # path -> tree iid
        self._row_thumbs = {}                 # path -> PhotoImage (keeps refs alive)
        self._tips = []                       # tooltip objects (keep refs alive)
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        saved_dir = self.cfg.get("last_dir", "")
        self.last_dir = saved_dir if saved_dir and os.path.isdir(saved_dir) else os.path.expanduser("~\\Pictures")
        self._thumb_img = None
        self._build(); self._apply_cfg_to_ui(); self._poll()
        self._apply_theme(self.cfg.get("theme", "Midnight (Dark)"))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._load_cli_args()

    def _set_window_icon(self):
        try:
            if os.path.exists(ICON_PNG):
                self._icon_img = tk.PhotoImage(file=ICON_PNG)
                self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _load_cli_args(self):
        """Files/folders passed on the command line (or 'Open with') are added."""
        paths = []
        for a in sys.argv[1:]:
            a = a.strip('"')
            if not a or a.startswith("-"): continue
            if os.path.isdir(a):
                paths += [os.path.join(dp, f) for dp, _, fs in os.walk(a) for f in fs]
            elif os.path.isfile(a):
                paths.append(a)
        if paths:
            self._add_paths(sorted(paths))
            self.log_msg(f"Loaded {len(paths)} item(s) from command line.")

    # ---------- config ----------
    def _collect_cfg(self):
        key = next(k for k, (lab, _, _) in PROVIDERS.items() if lab == self.provider_var.get())
        self.cfg.update(provider=key, base_url=self.base_var.get().strip(),
            model=self.model_var.get().strip(), api_key=self.key_var.get().strip(),
            sep=self.sep_var.get(), max_words=int(self.words_var.get() or 6),
            lower=bool(self.lower_var.get()), include_date=bool(self.date_var.get()),
            mode=next(k for k, lab in MODE_LABELS.items() if lab == self.mode_var.get()),
            dest_dir=self.dest_var.get().strip(), recursive=bool(self.rec_var.get()),
            parallel=int(self.par_var.get() or 1), prompt_style=self.style_var.get().strip(),
            theme=self.theme_var.get(), tips_enabled=bool(self.tips_var.get()),
            confirm_apply=bool(self.confirm_var.get()), show_thumbs=bool(self.thumbs_var.get()),
            skip_named=bool(self.skip_named_var.get()), skip_duplicates=bool(self.skip_dups_var.get()),
            fill_metadata=bool(self.meta_var.get()),
            last_dir=self.last_dir)
        return self.cfg

    def _save_cfg(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self._collect_cfg(), f, indent=2)
        except Exception:
            pass

    def _on_close(self):
        try:
            if self.winfo_width() > 300:
                self.cfg["window_geometry"] = self.winfo_geometry()
        except Exception:
            pass
        self._save_cfg(); self.destroy()

    def _apply_cfg_to_ui(self):
        c = self.cfg
        for var, key in [(self.provider_var, None)]:
            var.set(PROVIDERS[c["provider"]][0])
        self.base_var.set(c["base_url"]); self.model_var.set(c["model"])
        self.key_var.set(c["api_key"]); self.sep_var.set(c["sep"])
        self.words_var.set(c["max_words"]); self.lower_var.set(c["lower"])
        self.date_var.set(c["include_date"]); self.dest_var.set(c["dest_dir"])
        self.rec_var.set(c["recursive"]); self.par_var.set(c["parallel"])
        self.style_var.set(c["prompt_style"])
        self.mode_var.set(MODE_LABELS[c["mode"]])
        self.theme_var.set(c.get("theme", "Midnight (Dark)"))
        self.tips_var.set(c.get("tips_enabled", True)); self.confirm_var.set(c.get("confirm_apply", True))
        self.thumbs_var.set(c.get("show_thumbs", True)); self.skip_named_var.set(c.get("skip_named", False))
        self.skip_dups_var.set(c.get("skip_duplicates", True)); self.meta_var.set(c.get("fill_metadata", False))
        self._on_provider_change(update_fields=False)

    # ---------- layout ----------
    def _build(self):
        style = ttk.Style(self)
        try: style.theme_use("clam")
        except Exception: pass
        self.notebook = ttk.Notebook(self); self.notebook.pack(fill="both", expand=True)
        root = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(root, text="🖼  Renamer")
        self._tab_main = root

        # toolbar
        bar = ttk.Frame(root); bar.pack(fill="x", pady=(0, 8))
        for txt, cmd, tip in [
                ("＋ Add Files", self.add_files, "Add individual image files to the list.\nShortcut: Ctrl+O"),
                ("＋ Add Folder", self.add_folder, "Add every image in a folder (subfolders if the box is ticked)."),
                ("－ Remove Selected", self.remove_selected, "Remove the selected rows from the list (files are NOT deleted).\nShortcut: Delete"),
                ("Clear", self.clear_all, "Remove all images from the list (files are NOT deleted).")]:
            b = ttk.Button(bar, text=txt, command=cmd); b.pack(side="left", padx=(0, 6)); self._tip(b, tip)
        self.rec_var = tk.BooleanVar(value=True)
        cb = ttk.Checkbutton(bar, text="Include subfolders", variable=self.rec_var)
        cb.pack(side="left", padx=8)
        self._tip(cb, "When adding a folder, also scan its subfolders.\nApplies at the moment you click 'Add Folder'.")
        b = ttk.Button(bar, text="🎓 Tutorial", command=self.show_tutorial); b.pack(side="right")
        self._tip(b, "Open the step-by-step tutorial.")
        b = ttk.Button(bar, text="❓ Help", command=self.show_help); b.pack(side="right", padx=(0, 6))
        self._tip(b, "Quick help: providers, workflow and shortcuts.")

        # main split: list left, preview right
        main = ttk.Panedwindow(root, orient="horizontal"); main.pack(fill="both", expand=True)
        left = ttk.Frame(main); right = ttk.Frame(main, width=300)
        main.add(left, weight=4); main.add(right, weight=1)

        cols = ("original", "proposed", "status")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="extended")
        for col, txt, w in [("original", "Original name", 300), ("proposed", "Proposed new name", 320), ("status", "Status", 110)]:
            self.tree.heading(col, text=txt); self.tree.column(col, width=w, anchor="w")
        vsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True); vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_preview())
        self.tree.bind("<Double-1>", lambda e: self.name_entry.focus_set())
        self.tree.bind("<Button-3>", self._context_menu)
        self._tip(self.tree, "Your images. Click a row to preview it; double-click to edit its new name.\nRight-click for more actions (analyze, open folder, copy name…).")

        self.preview = ttk.Label(right, text="Select an image\nto preview it here", anchor="center")
        self.preview.pack(fill="both", expand=True, pady=(0, 6))
        self._tip(self.preview, "Preview of the selected image. Use 'Open full size' below to view it in your default image viewer.")
        ttk.Label(right, text="New name (without extension):").pack(anchor="w")
        self.name_entry = ttk.Entry(right); self.name_entry.pack(fill="x", pady=2)
        self._tip(self.name_entry, "The proposed new name for the selected image (no folder, no .jpg).\nIllegal characters are stripped automatically. Press Enter or the button below to keep it.")
        self.name_entry.bind("<Return>", lambda e: self._apply_entry())
        b = ttk.Button(right, text="✓ Use this name for selected image", command=self._apply_entry); b.pack(fill="x")
        self._tip(b, "Keep the name typed above for the selected image (marks it 'Edited ✓').\nDoes not rename the file yet — that happens on Apply.")
        b = ttk.Button(right, text="↗ Open full size", command=self.open_selected_external); b.pack(fill="x", pady=(4, 0))
        self._tip(b, "Open the selected image full-screen in your default viewer.")
        b = ttk.Button(right, text="📂 Reveal in Explorer", command=self.reveal_selected); b.pack(fill="x", pady=(4, 0))
        self._tip(b, "Open File Explorer with this image selected, so you can see it in its folder.")
        self.info = ttk.Label(right, text="", wraplength=290, foreground="#555555")
        self.info.pack(fill="x", pady=6, anchor="w")

        # AI + naming settings
        box = ttk.LabelFrame(root, text="AI vision model & naming style", padding=8)
        box.pack(fill="x", pady=8)
        self.provider_var = tk.StringVar(); self.base_var = tk.StringVar()
        self.model_var = tk.StringVar(); self.key_var = tk.StringVar()
        self.sep_var = tk.StringVar(value="-"); self.words_var = tk.IntVar(value=6)
        self.lower_var = tk.BooleanVar(value=True); self.date_var = tk.BooleanVar()
        self.mode_var = tk.StringVar(); self.dest_var = tk.StringVar()
        self.par_var = tk.IntVar(value=3); self.style_var = tk.StringVar()
        self.meta_var = tk.BooleanVar(value=False)
        prow = ttk.Combobox(box, textvariable=self.provider_var, state="readonly", width=52,
                            values=[v[0] for v in PROVIDERS.values()])
        prow.pack(fill="x"); prow.bind("<<ComboboxSelected>>", lambda e: self._on_provider_change())
        self._tip(prow, "Which AI looks at your photos.\n• Ollama: free & offline — install Ollama and pull a vision model (e.g. 'ollama pull llava').\n• OpenAI/OpenRouter: cloud models, paste an API key below.\n• Custom: LM Studio / llama.cpp style local servers.")
        def row(parent, label):
            f = ttk.Frame(parent); f.pack(fill="x", pady=2); ttk.Label(f, text=label, width=24).pack(side="left")
            return f
        f = row(box, "Base URL:"); e = ttk.Entry(f, textvariable=self.base_var); e.pack(side="left", fill="x", expand=True)
        self._tip(e, "Address of the AI server.\nOllama: http://localhost:11434 · OpenAI: https://api.openai.com/v1\nUsually leave the default for your provider.")
        f = row(box, "Model:"); e = ttk.Entry(f, textvariable=self.model_var); e.pack(side="left", fill="x", expand=True)
        self._tip(e, "Vision-capable model name.\nOllama examples: llava, qwen2.5-vl, llama3.2-vision.\nCloud example: gpt-4o-mini (cheap and good at this).")
        f = row(box, "API key:"); e = ttk.Entry(f, textvariable=self.key_var, show="•"); e.pack(side="left", fill="x", expand=True)
        self._tip(e, "Your API key for OpenAI/OpenRouter (not needed for local Ollama).\nSaved only in config.json on this PC — treat that file like a password.")
        self.key_row = f
        f = row(box, "Naming:")
        w = ttk.Combobox(f, textvariable=self.sep_var, state="readonly", width=4, values=["-", "_"]); w.pack(side="left")
        self._tip(w, "Character joining the words in a name:\n'golden-retriever-puppy' or 'golden_retriever_puppy'.")
        ttk.Label(f, text=" separator · max words").pack(side="left")
        w = ttk.Spinbox(f, from_=1, to=20, textvariable=self.words_var, width=4); w.pack(side="left")
        self._tip(w, "Longest name the AI may suggest, in words.\n4–6 works well for most photos.")
        w = ttk.Checkbutton(f, text="lowercase", variable=self.lower_var); w.pack(side="left", padx=6)
        self._tip(w, "Force proposed names to lowercase (recommended for compatibility).")
        w = ttk.Checkbutton(f, text="prefix with photo date (YYYY-MM-DD)", variable=self.date_var); w.pack(side="left", padx=6)
        self._tip(w, "Put the photo's date first, e.g. 2024-06-01-beach-sunset.jpg.\nDate comes from EXIF if present, else the file's modified date.")
        lbl = ttk.Label(f, text="parallel:"); lbl.pack(side="left"); self._tip(lbl, "How many images to analyze at the same time.\n1–2 for Ollama on modest PCs, 3–8 for cloud APIs.")
        w = ttk.Spinbox(f, from_=1, to=8, textvariable=self.par_var, width=3); w.pack(side="left")
        self._tip(w, "How many images to analyze at the same time.\n1–2 for Ollama on modest PCs, 3–8 for cloud APIs.")
        f = row(box, "Extra prompt (optional):")
        e = ttk.Entry(f, textvariable=self.style_var); e.pack(side="left", fill="x", expand=True)
        self._tip(e, "Extra instruction added to the AI's naming prompt.\nExamples: 'include the city if recognizable' · 'emphasise colours'.\nLeave empty for the default style.")
        b = ttk.Button(f, text="Test connection", command=self.test_connection); b.pack(side="left", padx=6)
        self._tip(b, "Check the AI server/model is reachable and report what's installed.")

        f = row(box, "Destination:")
        w = ttk.Combobox(f, textvariable=self.mode_var, state="readonly", width=24,
                     values=list(MODE_LABELS.values())); w.pack(side="left")
        self._tip(w, "What 'Apply Renames' does:\n• Rename in place: same folder, new name.\n• Copy to destination: originals stay, named copies go to the folder on the right.\n• Move to destination: named files are moved there.")
        e = ttk.Entry(f, textvariable=self.dest_var); e.pack(side="left", fill="x", expand=True, padx=6)
        self._tip(e, "Folder used by Copy/Move modes. Ignored for 'Rename in place'.")
        b = ttk.Button(f, text="Browse…", command=self.pick_dest); b.pack(side="left")
        self._tip(b, "Choose the destination folder.")

        f = row(box, "Metadata:")
        w = ttk.Checkbutton(f, text="Fill image metadata on Apply (description, keywords, title, dates…)",
                            variable=self.meta_var); w.pack(side="left")
        self._tip(w, "When ticked, the AI also writes a description and keywords, and Apply stores them INSIDE each image file:\n"
                     "• JPEG: EXIF + Windows XP tags (Title, Subject, Keywords, Comment, Date, Software) — image pixels untouched\n"
                     "• PNG: Title/Description/Keywords/Software/Creation Time text chunks\n"
                     "• TIFF/WebP: equivalent EXIF tags\n"
                     "Existing camera/settings tags are preserved; GIF/BMP/HEIC are reported as unsupported.\n"
                     "(Same switch on the ⚙ Settings tab.)")

        # actions + progress
        act = ttk.Frame(root); act.pack(fill="x", pady=(2, 6))
        self.btn_all = ttk.Button(act, text="🔍 Analyze All", command=lambda: self.analyze(False))
        self.btn_all.pack(side="left", padx=(0, 6))
        self._tip(self.btn_all, "Ask the AI to name every image in the list.\nShortcut: Ctrl+Shift+A. Nothing is renamed yet.")
        b = ttk.Button(act, text="🔍 Analyze Selected", command=lambda: self.analyze(True)); b.pack(side="left", padx=(0, 6))
        self._tip(b, "Ask the AI to name only the rows you have selected (click rows first; Ctrl+click for several).")
        self.btn_apply = ttk.Button(act, text="✅ Apply Renames", command=self.apply_renames)
        self.btn_apply.pack(side="left", padx=(0, 6))
        self._tip(self.btn_apply, "Actually rename/copy/move the files using their proposed names.\nYou'll get a confirmation list first (can be turned off in Settings).\nShortcut: Ctrl+Enter")
        b = ttk.Button(act, text="↩ Undo Last Batch", command=self.undo_last); b.pack(side="left", padx=(0, 6))
        self._tip(b, "Reverse the most recently applied batch of renames/moves (copies are deleted).")
        b = ttk.Button(act, text="⛔ Cancel", command=lambda: self.cancel.set()); b.pack(side="left")
        self._tip(b, "Stop the current analysis. Images already finished keep their suggestions.")
        b = ttk.Button(act, text="🧹 Find Duplicates", command=self.find_duplicates); b.pack(side="left", padx=(6, 0))
        self._tip(b, "Scan the listed files for byte-identical copies (same contents, different names).\nDuplicates are marked and skipped during analysis (Settings toggle).")
        b = ttk.Button(act, text="💾 Export Plan (CSV)", command=self.export_plan); b.pack(side="left", padx=(6, 0))
        self._tip(b, "Save a CSV of original name → proposed name, as a record/backup of the plan.")
        self.progress = ttk.Progressbar(act, mode="determinate"); self.progress.pack(side="left", fill="x", expand=True, padx=10)
        self._tip(self.progress, "Analysis progress.")
        self.count_lbl = ttk.Label(act, text="0 images"); self.count_lbl.pack(side="right")
        self._tip(self.count_lbl, "How many images are loaded and how many already have a proposed name.")

        self.log = tk.Text(root, height=6, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=False)
        self._tip(self.log, "Activity log: connections, analysis results and any errors appear here.")
        self._build_settings_tab()
        self.bind_all("<Control-o>", lambda e: self.add_files())
        self.bind_all("<Control-Shift-a>", lambda e: self.analyze(False))
        self.bind_all("<Control-Return>", lambda e: self.apply_renames())
        self.bind_all("<Delete>", lambda e: self.remove_selected() if self.focus_get() == self.tree else None)

    def _on_provider_change(self, update_fields=True):
        key = next((k for k, (lab, _, _) in PROVIDERS.items() if lab == self.provider_var.get()), "ollama")
        if update_fields:
            _, base, model = PROVIDERS[key]
            self.base_var.set(base); self.model_var.set(model)
        for w in self.key_row.winfo_children():
            w.configure(state="disabled" if key == "ollama" else "normal")

    # ---------- tooltips / themes / settings tab ----------
    def _tip(self, widget, text):
        tip = tooltips.ToolTip(widget, text)
        tip.enabled = bool(self.cfg.get("tips_enabled", True))
        self._tips.append(tip)
        return tip

    def _set_tips_enabled(self):
        on = bool(self.tips_var.get())
        for t in self._tips:
            t.enabled = on; t._hide()

    def _apply_theme(self, name=None):
        name = name or self.theme_var.get()
        t = themes.apply_theme(self, ttk.Style(self), name)
        self._theme = t
        try:
            self.log.configure(bg=t["log_bg"], fg=t["log_fg"], insertbackground=t["log_fg"])
            self.info.configure(foreground=t["muted"])
        except Exception:
            pass
        try: self.theme_var.set(name)
        except Exception: pass

    def _build_settings_tab(self):
        self.theme_var = tk.StringVar(value=self.cfg.get("theme", "Midnight (Dark)"))
        self.tips_var = tk.BooleanVar(value=self.cfg.get("tips_enabled", True))
        self.confirm_var = tk.BooleanVar(value=self.cfg.get("confirm_apply", True))
        self.thumbs_var = tk.BooleanVar(value=self.cfg.get("show_thumbs", True))
        self.skip_named_var = tk.BooleanVar(value=self.cfg.get("skip_named", False))
        self.skip_dups_var = tk.BooleanVar(value=self.cfg.get("skip_duplicates", True))
        tab = ttk.Frame(self.notebook, padding=14)
        self.notebook.add(tab, text="⚙  Settings")

        app = ttk.LabelFrame(tab, text="Appearance", padding=10); app.pack(fill="x", pady=(0, 10))
        ttk.Label(app, text="Theme:").pack(side="left")
        w = ttk.Combobox(app, textvariable=self.theme_var, state="readonly", width=26,
                         values=list(themes.THEMES.keys())); w.pack(side="left", padx=8)
        w.bind("<<ComboboxSelected>>", lambda e: (self._apply_theme(), self._save_cfg()))
        self._tip(w, "Colour theme for the whole app. Applies instantly and is remembered.\nTip: 'Light' is easy on the eyes in daylight; the dark ones are nicer at night.")
        for txt, var, tip, cmd in [
            ("Show hover tooltips", self.tips_var, "Show the little help bubbles when you hover over buttons and fields.", self._set_tips_enabled),
            ("Show thumbnails in the file list", self.thumbs_var, "Display a small preview picture next to each file name.", lambda: self._refresh_thumbs()),
            ("Confirm before applying renames", self.confirm_var, "Show the list of renames and ask OK before touching any files.", None),
        ]:
            c = ttk.Checkbutton(app, text=txt, variable=var, command=cmd); c.pack(anchor="w", pady=5)
            self._tip(c, tip)

        beh = ttk.LabelFrame(tab, text="Behaviour", padding=10); beh.pack(fill="x", pady=(0, 10))
        for txt, var, tip in [
            ("Skip already-named images on 'Analyze All'", self.skip_named_var, "If an image already has a proposed name, 'Analyze All' leaves it alone (saves AI calls/time). Turn off to re-name everything."),
            ("Skip exact duplicates during analysis", self.skip_dups_var, "Images flagged by 'Find Duplicates' (identical contents) are not sent to the AI and not renamed."),
            ("Fill image metadata on Apply (EXIF/PNG tags)", self.meta_var, "Same switch as the Metadata checkbox on the Renamer tab. The AI writes a description + keywords and Apply stores them inside each file (JPEG EXIF/XP, PNG text, TIFF/WebP tags). Existing tags are preserved."),
        ]:
            c = ttk.Checkbutton(beh, text=txt, variable=var); c.pack(anchor="w", pady=5); self._tip(c, tip)
        ttk.Label(beh, text="AI provider, model, naming style, destination and parallelism\n are set on the Renamer tab (they apply app-wide).", style="Muted.TLabel").pack(anchor="w", pady=4)

        rowb = ttk.Frame(tab); rowb.pack(fill="x", pady=(0, 10))
        for txt, cmd, tip in [
            ("💾 Save Settings", lambda: (self._save_cfg(), self.log_msg("Settings saved.")), "Save all settings (theme, provider, naming…) to config.json now.\nSettings also save automatically when you analyze/apply/close."),
            ("🎓 Open Tutorial", self.show_tutorial, "Step-by-step tour of every feature."),
            ("📁 Open Settings Folder", lambda: os.startfile(DATA_DIR), "Open the folder holding config.json and the undo history."),
            ("↺ Reset to Defaults", self.reset_defaults, "Restore factory defaults (provider Ollama/llava, Midnight theme…). Asks first."),
        ]:
            b = ttk.Button(rowb, text=txt, command=cmd); b.pack(side="left", padx=(0, 8)); self._tip(b, tip)

        ab = ttk.LabelFrame(tab, text=f"About ImgAutoName v{__version__}", padding=10); ab.pack(fill="x")
        ttk.Label(ab, text="Rename images by what an AI vision model sees in them.\n"
                  "Local (Ollama) or cloud (OpenAI/OpenRouter) — your photos, your choice.\n"
                  f"Settings file: {CONFIG_PATH}").pack(anchor="w")
        b = ttk.Button(ab, text="🌐 Project page / releases", command=self.open_project_page); b.pack(anchor="w", pady=(8, 0))
        self._tip(b, "Open the GitHub project page in your browser (new versions appear there).")

    def open_project_page(self):
        import webbrowser
        webbrowser.open("https://github.com/BigPapiYokai/ImgAutoName")

    def reset_defaults(self):
        if not messagebox.askyesno("Reset settings", "Restore all settings to defaults?", parent=self):
            return
        self.cfg = dict(DEFAULT_CFG)
        self._apply_cfg_to_ui(); self._apply_theme(self.cfg["theme"]); self._set_tips_enabled()
        self._save_cfg(); self.log_msg("Settings reset to defaults.")

    def show_tutorial(self):
        steps = [
            ("Welcome to ImgAutoName 🎓", "This app renames your photos based on what's IN them, using an AI vision model.\n\nInstead of IMG_4821.jpg you'll get names like golden-retriever-puppy-in-grass.jpg.\n\nHover over anything in the app any time — little help bubbles explain each control."),
            ("Step 1 — Add photos 📁", "Use 'Add Files' for individual pictures or 'Add Folder' for a whole folder.\n\nTick 'Include subfolders' first if your photos live in nested folders.\nRight-click a row later for shortcuts like 'Reveal in Explorer'.\n\nKeyboard: Ctrl+O adds files, Delete removes selected rows (files aren't deleted)."),
            ("Step 2 — Choose an AI 🤖", "• Ollama (free, offline): install Ollama, run e.g. 'ollama pull llava', keep defaults.\n• OpenAI/OpenRouter: pick the provider, paste your API key.\n• Custom: LM Studio / llama.cpp servers.\n\nPress 'Test connection' to check everything works before a big batch."),
            ("Step 3 — Analyze 🔍", "Press 'Analyze All' (Ctrl+Shift+A) or select rows and 'Analyze Selected'.\n\nThe AI invents a short descriptive name per photo. 'parallel:' controls how many at once — 1–2 for Ollama, more for cloud APIs.\n\nTip: run 'Find Duplicates' first on messy folders to skip identical copies."),
            ("Step 4 — Review & fix names ✏️", "Click any row to preview the photo on the right.\n\nIf the AI misread a picture, type a better name and press Enter / 'Use this name'.\n\nExport Plan (CSV) saves a record of original → proposed names."),
            ("Step 5 — Apply ✅", "Choose what Apply does:\n• Rename in place\n• Copy to destination folder\n• Move to destination folder\n\nYou confirm the list first (toggle in Settings). Name clashes get _2, _3 automatically.\nNothing changes on disk until this step."),
            ("Oops? Undo ↩", "Press 'Undo Last Batch' to reverse your last renames/moves (copies are deleted).\n\nSettings (themes!) live on the ⚙ Settings tab. Hover tips can be turned off there too.\n\nThat's it — happy renaming!"),
        ]
        win = tk.Toplevel(self); win.title("ImgAutoName tutorial"); win.geometry("580x380")
        win.transient(self)
        head = ttk.Label(win, text="", font=("Segoe UI", 13, "bold")); head.pack(fill="x", padx=16, pady=(14, 4))
        body = ttk.Label(win, text="", wraplength=540, justify="left"); body.pack(fill="both", expand=True, padx=16)
        nav = ttk.Frame(win, padding=12); nav.pack(fill="x")
        lbl = ttk.Label(nav, text=""); lbl.pack(side="left")
        state = {"i": 0}
        def render():
            i = state["i"]; head.configure(text=steps[i][0]); body.configure(text=steps[i][1])
            lbl.configure(text=f"Step {i + 1} of {len(steps)}")
            back.configure(state="normal" if i else "disabled")
            nxt.configure(text="Finish ✓" if i == len(steps) - 1 else "Next →")
        back = ttk.Button(nav, text="← Back", command=lambda: (state.update(i=state["i"] - 1), render()))
        back.pack(side="right", padx=(6, 0))
        nxt = ttk.Button(nav, text="Next →", command=lambda: (win.destroy() if state["i"] == len(steps) - 1 else (state.update(i=state["i"] + 1), render())))
        nxt.pack(side="right")
        ttk.Button(nav, text="Close", command=win.destroy).pack(side="right", padx=(0, 6))
        render()

    # ---------- per-image helpers ----------
    def _context_menu(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            if iid not in self.tree.selection():
                self.tree.selection_set(iid); self.tree.focus(iid)
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="🔍 Analyze selected", command=lambda: self.analyze(True))
        m.add_command(label="↗ Open full size", command=self.open_selected_external)
        m.add_command(label="📂 Reveal in Explorer", command=self.reveal_selected)
        m.add_command(label="⎘ Copy proposed name", command=self.copy_proposed_name)
        m.add_separator()
        m.add_command(label="－ Remove selected from list", command=self.remove_selected)
        m.post(event.x_root, event.y_root)

    def open_selected_external(self):
        sel = self._selected_items()
        if not sel: return
        try: os.startfile(sel[0].path)  # noqa: S606 (Windows)
        except Exception as e: self.log_msg(f"Could not open image: {e}")

    def reveal_selected(self):
        sel = self._selected_items()
        if not sel: return
        try: subprocess.Popen(["explorer", f'/select,"{sel[0].path}"'])
        except Exception as e: self.log_msg(f"Could not open Explorer: {e}")

    def copy_proposed_name(self):
        sel = self._selected_items()
        if sel and sel[0].proposed:
            self.clipboard_clear()
            self.clipboard_append(sel[0].proposed + os.path.splitext(sel[0].path)[1])

    def export_plan(self):
        import csv
        ready = [i for i in self.items if i.proposed]
        if not ready:
            messagebox.showinfo("Nothing to export", "Analyze some images first so they have proposed names.", parent=self); return
        path = filedialog.asksaveasfilename(parent=self, title="Export rename plan",
            initialfile="rename_plan.csv", defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path: return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["original_path", "proposed_path", "description", "keywords"])
            for it in ready:
                w.writerow([it.path, os.path.join(os.path.dirname(it.path),
                    it.proposed + os.path.splitext(it.path)[1]), it.description, "; ".join(it.keywords)])
        self.log_msg(f"Exported rename plan for {len(ready)} image(s) to {path}")

    def find_duplicates(self):
        if self.busy:
            messagebox.showinfo("Busy", "Wait for the current job, or press Cancel.", parent=self); return
        if not self.items:
            messagebox.showinfo("Nothing to scan", "Add some images first.", parent=self); return
        self.busy = True; self.btn_all.configure(state="disabled")
        def work():
            import hashlib
            by_size = {}
            for it in self.items:
                if self.cancel.is_set(): break
                try: by_size.setdefault(os.path.getsize(it.path), []).append(it)
                except Exception: pass
            dup_paths, groups = [], 0
            for size, group in by_size.items():
                if len(group) < 2: continue
                by_hash = {}
                for it in group:
                    h = hashlib.md5()
                    with open(it.path, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""): h.update(chunk)
                    by_hash.setdefault(h.hexdigest(), []).append(it)
                for same in by_hash.values():
                    if len(same) > 1:
                        groups += 1; dup_paths += [i.path for i in same[1:]]
            self.events.put(("dups", (dup_paths, groups)))
            self.events.put(("done", "dups"))
        threading.Thread(target=work, daemon=True).start()
        self.log_msg("Scanning for exact duplicate files…")

    def _refresh_thumbs(self):
        show = bool(self.thumbs_var.get()) if hasattr(self, "thumbs_var") else True
        self._row_thumbs = {}
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.row_of = {}
        for it in self.items:
            kw = {}
            if show and HAS_PIL:
                img = self._make_thumb(it.path)
                if img: kw["image"] = img
            iid = self.tree.insert("", "end", values=(os.path.basename(it.path), it.proposed, it.status), **kw)
            self.row_of[it.path] = iid

    def _make_thumb(self, path):
        try:
            with Image.open(path) as im:
                im = im.convert("RGB"); im.thumbnail((64, 48))
                img = ImageTk.PhotoImage(im)
            self._row_thumbs[path] = img
            return img
        except Exception:
            return None

    def show_help(self):
        messagebox.showinfo("How to use ImgAutoName", """\
1. Add Files or a Folder of photos (subfolders optional).
2. Pick an AI provider:
   • Ollama (free, offline): install Ollama, then run e.g.  ollama pull llava
     (or qwen2.5-vl / llama3.2-vision) and keep the default settings.
   • OpenAI / OpenRouter: paste an API key. gpt-4o-mini is cheap & good.
3. Click "Analyze All" — the model invents a descriptive name per photo.
4. Click a row to preview; edit the proposed name on the right if you like.
5. "Apply Renames" renames in place, or copies/moves to the destination.
   Name clashes get _2, _3… automatically. "Undo Last Batch" reverses it.
Nothing is renamed until you press Apply.""", parent=self)

    def log_msg(self, msg):
        self.log.configure(state="normal"); self.log.insert("end", msg + "\n")
        self.log.see("end"); self.log.configure(state="disabled")

    # ---------- file list ----------
    def _add_paths(self, paths):
        known = {i.path.lower() for i in self.items}; added = 0
        for p in paths:
            if os.path.splitext(p)[1].lower() in IMG_EXTS and p.lower() not in known:
                it = Item(p); kw = {}
                if HAS_PIL and len(paths) <= 300 and getattr(self, "thumbs_var", None) is not None and self.thumbs_var.get():
                    img = self._make_thumb(p)
                    if img: kw["image"] = img
                iid = self.tree.insert("", "end", values=(os.path.basename(p), "", "New"), **kw)
                self.items.append(it); self.row_of[p] = iid; known.add(p.lower()); added += 1
        self._update_count()
        if added: self.log_msg(f"Added {added} image(s).")
        return added

    def add_files(self):
        files = filedialog.askopenfilenames(parent=self, title="Choose images",
            initialdir=self.last_dir if os.path.isdir(self.last_dir) else "~",
            filetypes=[("Images", " ".join("*" + e for e in sorted(IMG_EXTS))), ("All files", "*.*")])
        if files:
            self.last_dir = os.path.dirname(files[0]); self._add_paths(files)

    def add_folder(self):
        folder = filedialog.askdirectory(parent=self, title="Choose folder of images",
                                          initialdir=self.last_dir)
        if not folder: return
        self.last_dir = folder; found = []
        if self.rec_var.get():
            for dp, _, fns in os.walk(folder):
                found += [os.path.join(dp, f) for f in fns]
        else:
            found = [os.path.join(folder, f) for f in os.listdir(folder)]
        self._add_paths(sorted(found))
        self.log_msg("Tip: tick 'Include subfolders' before adding if you want nested folders scanned.")

    def _selected_items(self):
        return [self.items[int(i)] for i in self.tree.selection()] if self.tree.selection() else []

    def remove_selected(self):
        iids = list(self.tree.selection())
        for idx in sorted((self.tree.index(i) for i in iids), reverse=True):
            self.items.pop(idx)
        for iid in iids:
            self.tree.delete(iid)
        self._rebuild_rows(); self._update_count(); self.name_entry.delete(0, "end")

    def clear_all(self):
        self.items.clear(); self.row_of.clear(); self._row_thumbs.clear(); self.tree.delete(*self.tree.get_children())
        self.preview.configure(image="", text="Select an image\nto preview it here")
        self.name_entry.delete(0, "end"); self.info.configure(text=""); self._update_count()

    def _rebuild_rows(self):
        # tree order must match self.items order; after deletions re-map iids
        self.row_of = {}
        for idx, iid in enumerate(self.tree.get_children()):
            if idx < len(self.items): self.row_of[self.items[idx].path] = iid

    def _set_row(self, item, proposed=None, status=None):
        iid = self.row_of.get(item.path)
        if not iid or iid not in self.tree.get_children(): return
        vals = list(self.tree.item(iid, "values"))
        vals[0] = os.path.basename(item.path)
        if proposed is not None: vals[1] = proposed
        if status is not None: vals[2] = status
        self.tree.item(iid, values=vals)

    def _update_count(self):
        done = sum(1 for i in self.items if i.proposed)
        self.count_lbl.configure(text=f"{len(self.items)} images · {done} named")

    def pick_dest(self):
        d = filedialog.askdirectory(parent=self, title="Destination folder", initialdir=self.dest_var.get() or "~")
        if d: self.dest_var.set(d)

    # ---------- preview ----------
    def _show_preview(self):
        sel = self._selected_items()
        if not sel: return
        item = sel[0]
        self._thumb_img = None
        if HAS_PIL:
            try:
                with Image.open(item.path) as im:
                    im = im.convert("RGB"); im.thumbnail((300, 300))
                    self._thumb_img = ImageTk.PhotoImage(im)
                self.preview.configure(image=self._thumb_img, text="")
            except Exception as e:
                self.preview.configure(image="", text=f"Can't preview:\n{e}")
        else:
            self.preview.configure(image="", text="(install Pillow for previews)")
        self.name_entry.delete(0, "end"); self.name_entry.insert(0, item.proposed)
        try: size = os.path.getsize(item.path) // 1024
        except Exception: size = 0
        self.info.configure(text=f"{item.path}\n{size} KB · {item.status}" +
                                 (f"\nAI said: {item.raw}" if item.raw and item.raw != item.proposed else "") +
                                 (f"\n{item.description}" if item.description else "") +
                                 (f"\n🏷 {', '.join(item.keywords)}" if item.keywords else ""))

    def _apply_entry(self):
        sel = self._selected_items()
        if not sel: return
        stem = naming.sanitize(self.name_entry.get(), self.sep_var.get(),
                               int(self.words_var.get() or 6), lower=self.lower_var.get())
        if not stem:
            messagebox.showwarning("Empty name", "Type a name first.", parent=self); return
        for it in sel:
            it.proposed = stem; it.status = "Edited ✓"; self._set_row(it, stem + os.path.splitext(it.path)[1], "Edited ✓")
        self._update_count(); self._show_preview()

    # ---------- AI ----------
    def _client(self):
        c = self._collect_cfg()
        if c["provider"] != "ollama" and not c["api_key"] and not messagebox.askyesno(
                "No API key", "No API key entered. Continue anyway?\n(Local OpenAI-compatible servers often need none.)",
                parent=self):
            return None
        if not c["model"]:
            messagebox.showwarning("No model", "Enter a model name first.", parent=self); return None
        return ai_client.make_client(c["provider"], c["base_url"], c["model"], c["api_key"])

    def test_connection(self):
        client = self._client()
        if not client: return
        self._save_cfg()
        def work():
            try: self.events.put(("log", client.test()))
            except Exception as e: self.events.put(("log", f"✗ Connection failed: {e}"))
        threading.Thread(target=work, daemon=True).start()
        self.log_msg("Testing connection…")

    def analyze(self, selected_only):
        if self.busy:
            messagebox.showinfo("Busy", "Wait for the current job, or press Cancel.", parent=self); return
        cfg_now = self._collect_cfg()
        if selected_only:
            jobs = self._selected_items()
        else:
            jobs = list(self.items)
            if cfg_now.get("skip_named"):
                jobs = [i for i in jobs if not i.proposed]
        if cfg_now.get("skip_duplicates", True):
            jobs = [i for i in jobs if i.status != "Duplicate"]
        if not jobs:
            messagebox.showinfo("Nothing to analyze", "Add some images first (or select rows).", parent=self); return
        client = self._client()
        if not client: return
        self._save_cfg(); c = self.cfg
        want_meta = bool(c.get("fill_metadata"))
        prompt = (ai_client.build_prompt_full(c["sep"], c["max_words"], c["prompt_style"]) if want_meta
                  else ai_client.build_prompt(c["sep"], c["max_words"], c["prompt_style"]))
        self.cancel.clear(); self.busy = True
        self.btn_all.configure(state="disabled"); self.btn_apply.configure(state="disabled")
        self.progress.configure(maximum=len(jobs), value=0)
        for it in jobs: it.status = "Analyzing…"; self._set_row(it, status="Analyzing…")
        def work():
            def one(it):
                if self.cancel.is_set(): return (it, None, "cancelled", "", [])
                try:
                    b64 = ai_client.encode_image(it.path)
                    desc, keywords = "", []
                    if want_meta and hasattr(client, "describe_full"):
                        full = client.describe_full(b64, prompt)
                        raw = full.get("filename", "")
                        desc, keywords = full.get("description", ""), full.get("keywords", [])
                    else:
                        raw = client.describe(b64, prompt)
                    stem = naming.sanitize(raw, c["sep"], c["max_words"], lower=c["lower"])
                    if not stem: return (it, None, f"AI reply unusable: {raw!r}", "", [])
                    if c["include_date"]:
                        d = naming.exif_date_str(it.path)
                        if d: stem = d + c["sep"] + stem
                    if want_meta and not desc:
                        desc = metadata.humanize(stem) + "."
                    if want_meta and not keywords:
                        keywords = [w for w in stem.replace("_", "-").split("-") if w and not w[:4].isdigit()]
                    return (it, stem, raw, desc, keywords)
                except Exception as e:
                    return (it, None, str(e), "", [])
            with ThreadPoolExecutor(max_workers=max(1, c["parallel"])) as ex:
                for res in ex.map(one, jobs):
                    self.events.put(("analyzed", res))
            self.events.put(("done", "analyze"))
        threading.Thread(target=work, daemon=True).start()
        self.log_msg(f"Analyzing {len(jobs)} image(s) with {c['model']}…")

    # ---------- apply / undo ----------
    def _dest_for(self, item, taken):
        ext = os.path.splitext(item.path)[1].lower()
        mode = self._collect_cfg()["mode"]
        folder = os.path.dirname(item.path) if mode == "rename" else self.cfg["dest_dir"]
        return naming.unique_path(os.path.join(folder, item.proposed + ext), taken), mode

    def apply_renames(self):
        if self.busy: return
        ready = [i for i in self.items if i.proposed]
        if not ready:
            messagebox.showinfo("Nothing to apply", "Analyze images first so they have proposed names.", parent=self); return
        mode = self._collect_cfg()["mode"]
        if mode != "rename" and not self.cfg["dest_dir"]:
            messagebox.showwarning("No destination", "Choose a destination folder for copy/move mode.", parent=self); return
        taken = set()
        plan = []
        for it in ready:
            dst, _ = self._dest_for(it, taken)
            if os.path.abspath(dst) == os.path.abspath(it.path): continue
            plan.append((it, dst))
        if not plan:
            messagebox.showinfo("Nothing to do", "Every proposed name matches its current name.", parent=self); return
        verb = {"rename": "Rename", "copy": "Copy", "move": "Move"}[mode]
        if self.cfg.get("confirm_apply", True) and not messagebox.askyesno("Confirm", f"{verb} {len(plan)} file(s)?\n\n" +
                "\n".join(f"{os.path.basename(s.path)}  →  {os.path.basename(d)}" for s, d in plan[:10]) +
                ("\n…" if len(plan) > 10 else ""), parent=self):
            return
        self._save_cfg(); self.busy = True
        want_meta = bool(self.cfg.get("fill_metadata"))
        meta_ok = meta_skip = meta_fail = 0
        def work():
            nonlocal meta_ok, meta_skip, meta_fail
            records = []
            for it, dst in plan:
                try:
                    if mode == "copy": shutil.copy2(it.path, dst)
                    elif mode == "move": shutil.move(it.path, dst)
                    else: os.rename(it.path, dst)
                    records.append({"src": it.path, "dst": dst, "mode": mode})
                    if want_meta:
                        try:
                            title = metadata.humanize(it.proposed)
                            desc = it.description or (title + "." if title else "")
                            kws = it.keywords or [w for w in metadata.strip_date_prefix(it.proposed).replace("_", "-").split("-") if w]
                            fields = metadata.fill_metadata(dst, title, desc, kws, f"ImgAutoName v{__version__}")
                            meta_ok += 1
                            self.events.put(("log", f"🏷 metadata → {os.path.basename(dst)}: {', '.join(fields)}"))
                        except metadata.UnsupportedFormat as e:
                            meta_skip += 1
                            self.events.put(("log", f"🏷 metadata skipped for {os.path.basename(dst)}: {e}"))
                        except Exception as e:
                            meta_fail += 1
                            self.events.put(("log", f"🏷 metadata failed for {os.path.basename(dst)}: {e}"))
                    self.events.put(("renamed", (it, dst, mode)))
                except Exception as e:
                    self.events.put(("failed", (it, str(e))))
            if want_meta and records:
                self.events.put(("log", f"Metadata: filled {meta_ok}, skipped {meta_skip}, failed {meta_fail}."))
            hist = load_json(UNDO_PATH, [])
            hist.append({"mode": mode, "records": records})
            try:
                with open(UNDO_PATH, "w", encoding="utf-8") as f: json.dump(hist, f, indent=2)
            except Exception: pass
            self.events.put(("done", "apply"))
        threading.Thread(target=work, daemon=True).start()
        self.log_msg(f"{verb}ing {len(plan)} file(s)…")

    def undo_last(self):
        hist = load_json(UNDO_PATH, [])
        if not hist:
            messagebox.showinfo("Nothing to undo", "No previous rename batch found.", parent=self); return
        batch = hist[-1]
        if not messagebox.askyesno("Undo", f"Undo last batch ({len(batch['records'])} file(s))?", parent=self): return
        undone = 0
        for r in reversed(batch["records"]):
            src, dst, mode = r["src"], r["dst"], r["mode"]
            try:
                if mode == "copy":
                    if os.path.exists(dst): os.remove(dst); undone += 1
                elif os.path.exists(dst):
                    os.rename(dst, src); undone += 1
                    for it in self.items:
                        if it.path == dst:
                            iid = self.row_of.pop(dst, None)
                            if iid: self.row_of[src] = iid
                            it.path = src; it.status = "New"; it.proposed = ""
                            self._set_row(it, "", "New")
            except Exception as e:
                self.log_msg(f"Undo failed for {dst}: {e}")
        hist.pop()
        try:
            with open(UNDO_PATH, "w", encoding="utf-8") as f: json.dump(hist, f, indent=2)
        except Exception: pass
        self._rebuild_rows(); self._update_count()
        self.log_msg(f"Undid {undone} file(s).")

    # ---------- event loop ----------
    def _poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self.log_msg(payload)
                elif kind == "analyzed":
                    item, stem, info = payload[:3]
                    desc = payload[3] if len(payload) > 3 else ""
                    keywords = payload[4] if len(payload) > 4 else []
                    if stem:
                        item.proposed, item.raw, item.status = stem, info, "Ready ✓"
                        item.description, item.keywords = desc, keywords
                        self._set_row(item, stem + os.path.splitext(item.path)[1], "Ready ✓")
                    elif info == "cancelled":
                        item.status = "Cancelled"; self._set_row(item, status="Cancelled")
                    else:
                        item.status = "Failed ✗"; self._set_row(item, status="Failed ✗")
                        self.log_msg(f"✗ {os.path.basename(item.path)}: {info}")
                    self.progress.configure(value=self.progress["value"] + 1); self._update_count()
                elif kind == "renamed":
                    item, dst, mode = payload
                    if mode != "copy":
                        iid = self.row_of.pop(item.path, None)
                        if iid: self.row_of[dst] = iid
                        item.path = dst
                    item.status = "Done ✓"; self._set_row(item)
                    self.log_msg(f"✓ {os.path.basename(dst)}")
                elif kind == "failed":
                    item, err = payload; item.status = "Failed ✗"; self._set_row(item, status="Failed ✗")
                    self.log_msg(f"✗ {os.path.basename(item.path)}: {err}")
                elif kind == "dups":
                    dup_paths, groups = payload
                    dup_set = {p.lower() for p in dup_paths}
                    for it in self.items:
                        if it.path.lower() in dup_set:
                            it.status = "Duplicate"; self._set_row(it, status="Duplicate")
                    self.log_msg(f"Duplicate scan: {groups} group(s), {len(dup_set)} exact duplicate(s) marked (skipped by analysis).")
                elif kind == "done":
                    self.busy = False
                    self.btn_all.configure(state="normal"); self.btn_apply.configure(state="normal")
                    self._rebuild_rows(); self._update_count(); self._show_preview()
                    self.log_msg("Finished." if payload == "apply" else
                                 "Duplicate scan finished." if payload == "dups" else
                                 "Analysis finished — review names, then Apply.")
                    if payload == "apply": self._save_cfg()
        except queue.Empty:
            pass
        self.after(120, self._poll)

    def _update_count_refresh(self):
        self._update_count()

if __name__ == "__main__":
    App().mainloop()
