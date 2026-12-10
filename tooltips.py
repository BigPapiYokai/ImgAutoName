"""Hover tooltips for Tk widgets: appear after a short delay, vanish on leave.

Usage:  ToolTip(widget, "text", delay=600)
Requires the widget's root to exist; safe with ttk widgets.
"""
import tkinter as tk

class ToolTip:
    _active = None  # only one tooltip visible at a time

    def __init__(self, widget, text, delay=600):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.enabled = True
        self._after = None
        self._window = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, event=None):
        if not self.enabled:
            return
        self._cancel()
        self._after = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._after:
            try: self.widget.after_cancel(self._after)
            except Exception: pass
            self._after = None

    def _show(self):
        self._after = None
        if ToolTip._active is not None and ToolTip._active is not self:
            ToolTip._active._hide()
        ToolTip._active = self
        if self._window or not self.widget.winfo_exists():
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        win = tk.Toplevel(self.widget)
        win.wm_overrideredirect(True)
        # keep on screen
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{min(x, sw - 320)}+{min(y, sh - 90)}")
        lbl = tk.Label(win, text=self.text, justify="left", wraplength=300,
                       background="#ffffe0", foreground="#222222",
                       relief="solid", borderwidth=1, padx=8, pady=5,
                       font=("Segoe UI", 9))
        lbl.pack()
        self._window = win

    def _hide(self, event=None):
        self._cancel()
        if ToolTip._active is self:
            ToolTip._active = None
        if self._window:
            try: self._window.destroy()
            except Exception: pass
            self._window = None

def attach(widget, text, delay=600):
    """Convenience: create a tooltip and return it (keeps a reference alive)."""
    return ToolTip(widget, text, delay)
