"""Colour themes for the ttk GUI. Each theme is a dict of hex colours."""

THEMES = {
    "Light": dict(
        bg="#f2f2f2", panel="#ffffff", fg="#1a1a1a", muted="#666666",
        accent="#2563eb", accent_fg="#ffffff",
        entry_bg="#ffffff", entry_fg="#1a1a1a",
        select_bg="#2563eb", select_fg="#ffffff", border="#cccccc",
        log_bg="#ffffff", log_fg="#222222", header_bg="#e8eef7"),
    "Midnight (Dark)": dict(
        bg="#1e2430", panel="#262e3f", fg="#e8ecf3", muted="#9aa5b8",
        accent="#4f7cff", accent_fg="#ffffff",
        entry_bg="#161b26", entry_fg="#e8ecf3",
        select_bg="#3556a8", select_fg="#ffffff", border="#3a4459",
        log_bg="#141926", log_fg="#d7deeb", header_bg="#2c3549"),
    "Ocean": dict(
        bg="#dbeef5", panel="#eef8fc", fg="#07303f", muted="#4d7282",
        accent="#0a7aa8", accent_fg="#ffffff",
        entry_bg="#ffffff", entry_fg="#07303f",
        select_bg="#0a7aa8", select_fg="#ffffff", border="#a8cfdd",
        log_bg="#ffffff", log_fg="#0a3346", header_bg="#bfe2ef"),
    "Forest": dict(
        bg="#e3edda", panel="#f2f7ea", fg="#1e3315", muted="#5d7a52",
        accent="#3e7d2e", accent_fg="#ffffff",
        entry_bg="#ffffff", entry_fg="#1e3315",
        select_bg="#3e7d2e", select_fg="#ffffff", border="#b3cba4",
        log_bg="#ffffff", log_fg="#243d1a", header_bg="#d2e4c3"),
    "Sunset": dict(
        bg="#f7e3d3", panel="#fdf0e4", fg="#4a2410", muted="#96604a",
        accent="#d95f26", accent_fg="#ffffff",
        entry_bg="#ffffff", entry_fg="#4a2410",
        select_bg="#d95f26", select_fg="#ffffff", border="#e8bda1",
        log_bg="#fffaf4", log_fg="#4a2410", header_bg="#f5d3b5"),
    "Grape (Purple Dark)": dict(
        bg="#2b2135", panel="#372b45", fg="#f0e9f7", muted="#b3a3c7",
        accent="#9a5cff", accent_fg="#ffffff",
        entry_bg="#1f1728", entry_fg="#f0e9f7",
        select_bg="#6d3fd1", select_fg="#ffffff", border="#4d3d63",
        log_bg="#1b1424", log_fg="#e6dcf2", header_bg="#3f3154"),
}

def apply_theme(root, style, name):
    """Apply a theme to all ttk widgets + root/log handled by caller via return."""
    t = THEMES.get(name, THEMES["Light"])
    s = style
    try:
        s.theme_use("clam")
    except Exception:
        pass
    s.configure(".", background=t["bg"], foreground=t["fg"], fieldbackground=t["entry_bg"],
                font=("Segoe UI", 10))
    s.configure("TFrame", background=t["bg"])
    s.configure("TLabelframe", background=t["bg"], bordercolor=t["border"])
    s.configure("TLabelframe.Label", background=t["bg"], foreground=t["fg"], font=("Segoe UI", 10, "bold"))
    s.configure("TLabel", background=t["bg"], foreground=t["fg"])
    s.configure("Muted.TLabel", background=t["bg"], foreground=t["muted"])
    s.configure("TButton", background=t["panel"], foreground=t["fg"], bordercolor=t["border"],
                focusthickness=0, padding=5)
    s.map("TButton", background=[("active", t["border"]), ("pressed", t["accent"])],
                        foreground=[("pressed", t["accent_fg"])])
    s.configure("Accent.TButton", background=t["accent"], foreground=t["accent_fg"])
    s.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                bordercolor=t["border"], padding=3)
    s.configure("TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], padding=3)
    s.configure("TCheckbutton", background=t["bg"], foreground=t["fg"])
    s.map("TCheckbutton", background=[("active", t["bg"])], foreground=[("active", t["fg"])])
    s.configure("TSpinbox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], padding=3)
    s.configure("Treeview", background=t["panel"], foreground=t["fg"], fieldbackground=t["panel"],
                rowheight=26, bordercolor=t["border"])
    s.map("Treeview", background=[("selected", t["select_bg"])], foreground=[("selected", t["select_fg"])])
    s.configure("Treeview.Heading", background=t["header_bg"], foreground=t["fg"],
                relief="flat", padding=4, font=("Segoe UI", 10, "bold"))
    s.map("Treeview.Heading", background=[("active", t["header_bg"])])
    s.configure("TNotebook", background=t["bg"], borderwidth=0)
    s.configure("TNotebook.Tab", background=t["panel"], foreground=t["fg"], padding=(14, 6))
    s.map("TNotebook.Tab", background=[("selected", t["bg"])], foreground=[("selected", t["fg"])])
    s.configure("TProgressbar", background=t["accent"], troughcolor=t["panel"], bordercolor=t["border"])
    s.configure("TScrollbar", background=t["panel"], troughcolor=t["bg"], bordercolor=t["bg"])
    s.configure("Horizontal.TSeparator", background=t["border"])
    root.configure(background=t["bg"])
    return t
