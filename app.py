"""ImgAutoName — rename images by what an AI vision model sees in them.

Pick files/a folder -> AI suggests a descriptive name per image ->
review/edit the suggestions -> Apply renames (in place, or copy/move
to a destination folder). Undo button reverses the last batch.
"""
import json, os, queue, shutil, threading, tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from tkinter import filedialog, messagebox, ttk

import ai_client, naming

__version__ = "1.0.0"

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
UNDO_PATH = os.path.join(HERE, "undo_history.json")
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
                   mode="rename", dest_dir="", recursive=True, parallel=3, prompt_style="")

@dataclass
class Item:
    path: str
    proposed: str = ""          # stem only, no extension
    status: str = "New"
    raw: str = field(default="", repr=False)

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
        self.geometry("1180x760"); self.minsize(950, 620)
        self.cfg = {**DEFAULT_CFG, **load_json(CONFIG_PATH, {})}
        self.items = []                       # list[Item]
        self.row_of = {}                      # path -> tree iid
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.last_dir = os.path.expanduser("~\\Pictures")
        self._thumb_img = None
        self._build(); self._apply_cfg_to_ui(); self._poll()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- config ----------
    def _collect_cfg(self):
        key = next(k for k, (lab, _, _) in PROVIDERS.items() if lab == self.provider_var.get())
        self.cfg.update(provider=key, base_url=self.base_var.get().strip(),
            model=self.model_var.get().strip(), api_key=self.key_var.get().strip(),
            sep=self.sep_var.get(), max_words=int(self.words_var.get() or 6),
            lower=bool(self.lower_var.get()), include_date=bool(self.date_var.get()),
            mode=next(k for k, lab in MODE_LABELS.items() if lab == self.mode_var.get()),
            dest_dir=self.dest_var.get().strip(), recursive=bool(self.rec_var.get()),
            parallel=int(self.par_var.get() or 1), prompt_style=self.style_var.get().strip())
        return self.cfg

    def _save_cfg(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self._collect_cfg(), f, indent=2)
        except Exception:
            pass

    def _on_close(self):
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
        self._on_provider_change(update_fields=False)

    # ---------- layout ----------
    def _build(self):
        style = ttk.Style(self)
        try: style.theme_use("clam")
        except Exception: pass
        root = ttk.Frame(self, padding=10); root.pack(fill="both", expand=True)

        # toolbar
        bar = ttk.Frame(root); bar.pack(fill="x", pady=(0, 8))
        for txt, cmd in [("＋ Add Files", self.add_files), ("＋ Add Folder", self.add_folder),
                         ("－ Remove Selected", self.remove_selected), ("Clear", self.clear_all)]:
            ttk.Button(bar, text=txt, command=cmd).pack(side="left", padx=(0, 6))
        self.rec_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Include subfolders", variable=self.rec_var).pack(side="left", padx=8)
        ttk.Button(bar, text="❓ Help", command=self.show_help).pack(side="right")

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

        self.preview = ttk.Label(right, text="Select an image\nto preview it here", anchor="center")
        self.preview.pack(fill="both", expand=True, pady=(0, 6))
        ttk.Label(right, text="New name (without extension):").pack(anchor="w")
        self.name_entry = ttk.Entry(right); self.name_entry.pack(fill="x", pady=2)
        ttk.Button(right, text="✓ Use this name for selected image", command=self._apply_entry).pack(fill="x")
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
        prow = ttk.Combobox(box, textvariable=self.provider_var, state="readonly", width=52,
                            values=[v[0] for v in PROVIDERS.values()])
        prow.pack(fill="x"); prow.bind("<<ComboboxSelected>>", lambda e: self._on_provider_change())
        def row(parent, label):
            f = ttk.Frame(parent); f.pack(fill="x", pady=2); ttk.Label(f, text=label, width=24).pack(side="left")
            return f
        f = row(box, "Base URL:"); ttk.Entry(f, textvariable=self.base_var).pack(side="left", fill="x", expand=True)
        f = row(box, "Model:"); ttk.Entry(f, textvariable=self.model_var).pack(side="left", fill="x", expand=True)
        f = row(box, "API key:"); ttk.Entry(f, textvariable=self.key_var, show="•").pack(side="left", fill="x", expand=True)
        self.key_row = f
        f = row(box, "Naming:")
        ttk.Combobox(f, textvariable=self.sep_var, state="readonly", width=4, values=["-", "_"]).pack(side="left")
        ttk.Label(f, text=" separator · max words").pack(side="left")
        ttk.Spinbox(f, from_=1, to=20, textvariable=self.words_var, width=4).pack(side="left")
        ttk.Checkbutton(f, text="lowercase", variable=self.lower_var).pack(side="left", padx=6)
        ttk.Checkbutton(f, text="prefix with photo date (YYYY-MM-DD)", variable=self.date_var).pack(side="left", padx=6)
        ttk.Label(f, text="parallel:").pack(side="left")
        ttk.Spinbox(f, from_=1, to=8, textvariable=self.par_var, width=3).pack(side="left")
        f = row(box, "Extra prompt (optional):")
        ttk.Entry(f, textvariable=self.style_var).pack(side="left", fill="x", expand=True)
        ttk.Button(f, text="Test connection", command=self.test_connection).pack(side="left", padx=6)

        f = row(box, "Destination:")
        ttk.Combobox(f, textvariable=self.mode_var, state="readonly", width=24,
                     values=list(MODE_LABELS.values())).pack(side="left")
        ttk.Entry(f, textvariable=self.dest_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(f, text="Browse…", command=self.pick_dest).pack(side="left")

        # actions + progress
        act = ttk.Frame(root); act.pack(fill="x", pady=(2, 6))
        self.btn_all = ttk.Button(act, text="🔍 Analyze All", command=lambda: self.analyze(False))
        self.btn_all.pack(side="left", padx=(0, 6))
        ttk.Button(act, text="🔍 Analyze Selected", command=lambda: self.analyze(True)).pack(side="left", padx=(0, 6))
        self.btn_apply = ttk.Button(act, text="✅ Apply Renames", command=self.apply_renames)
        self.btn_apply.pack(side="left", padx=(0, 6))
        ttk.Button(act, text="↩ Undo Last Batch", command=self.undo_last).pack(side="left", padx=(0, 6))
        ttk.Button(act, text="⛔ Cancel", command=lambda: self.cancel.set()).pack(side="left")
        self.progress = ttk.Progressbar(act, mode="determinate"); self.progress.pack(side="left", fill="x", expand=True, padx=10)
        self.count_lbl = ttk.Label(act, text="0 images"); self.count_lbl.pack(side="right")

        self.log = tk.Text(root, height=6, wrap="word", state="disabled")
        self.log.pack(fill="both", expand=False)

    def _on_provider_change(self, update_fields=True):
        key = next((k for k, (lab, _, _) in PROVIDERS.items() if lab == self.provider_var.get()), "ollama")
        if update_fields:
            _, base, model = PROVIDERS[key]
            self.base_var.set(base); self.model_var.set(model)
        for w in self.key_row.winfo_children():
            w.configure(state="disabled" if key == "ollama" else "normal")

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
                it = Item(p); iid = self.tree.insert("", "end", values=(os.path.basename(p), "", "New"))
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
        self.items.clear(); self.row_of.clear(); self.tree.delete(*self.tree.get_children())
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
                                 (f"\nAI said: {item.raw}" if item.raw and item.raw != item.proposed else ""))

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
        jobs = self._selected_items() if selected_only else list(self.items)
        jobs = [i for i in jobs]
        if not jobs:
            messagebox.showinfo("Nothing to analyze", "Add some images first (or select rows).", parent=self); return
        client = self._client()
        if not client: return
        self._save_cfg(); c = self.cfg
        prompt = ai_client.build_prompt(c["sep"], c["max_words"], c["prompt_style"])
        self.cancel.clear(); self.busy = True
        self.btn_all.configure(state="disabled"); self.btn_apply.configure(state="disabled")
        self.progress.configure(maximum=len(jobs), value=0)
        for it in jobs: it.status = "Analyzing…"; self._set_row(it, status="Analyzing…")
        def work():
            def one(it):
                if self.cancel.is_set(): return (it, None, "cancelled")
                try:
                    b64 = ai_client.encode_image(it.path)
                    raw = client.describe(b64, prompt)
                    stem = naming.sanitize(raw, c["sep"], c["max_words"], lower=c["lower"])
                    if not stem: return (it, None, f"AI reply unusable: {raw!r}")
                    if c["include_date"]:
                        d = naming.exif_date_str(it.path)
                        if d: stem = d + c["sep"] + stem
                    return (it, stem, raw)
                except Exception as e:
                    return (it, None, str(e))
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
        if not messagebox.askyesno("Confirm", f"{verb} {len(plan)} file(s)?\n\n" +
                "\n".join(f"{os.path.basename(s.path)}  →  {os.path.basename(d)}" for s, d in plan[:10]) +
                ("\n…" if len(plan) > 10 else ""), parent=self):
            return
        self._save_cfg(); self.busy = True
        def work():
            records = []
            for it, dst in plan:
                try:
                    if mode == "copy": shutil.copy2(it.path, dst)
                    elif mode == "move": shutil.move(it.path, dst)
                    else: os.rename(it.path, dst)
                    records.append({"src": it.path, "dst": dst, "mode": mode})
                    self.events.put(("renamed", (it, dst, mode)))
                except Exception as e:
                    self.events.put(("failed", (it, str(e))))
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
                    item, stem, info = payload
                    if stem:
                        item.proposed, item.raw, item.status = stem, info, "Ready ✓"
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
                elif kind == "done":
                    self.busy = False
                    self.btn_all.configure(state="normal"); self.btn_apply.configure(state="normal")
                    self._rebuild_rows(); self._update_count(); self._show_preview()
                    self.log_msg("Finished." if payload == "apply" else "Analysis finished — review names, then Apply.")
                    if payload == "apply": self._save_cfg()
        except queue.Empty:
            pass
        self.after(120, self._poll)

    def _update_count_refresh(self):
        self._update_count()

if __name__ == "__main__":
    App().mainloop()
