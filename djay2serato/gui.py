"""The djay2serato window: see which tracks need updating, check the changes, write them.

Start it with djay2serato.cmd, `djay2serato-gui`, `py -m djay2serato --gui`, or from the
right-click menu ("Write djay info to file"), which passes the clicked files/folders.
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback

if __package__ in (None, ""):        # run as a script (right-click menu, ZIP download)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk
from tkinter import messagebox, ttk

from djay2serato import __version__, djay, shell_menu, shortcuts, sync, tags

APP_TITLE = "djay2serato: djay Pro to Serato DJ"

STATUS_TEXT = {
    sync.CHANGE: "Needs update",
    sync.SAME: "Up to date",
    sync.MISSING: "File not found",
    sync.UNSUPPORTED: "Type not supported",
    sync.ERROR: "Can't read tags",
    "written": "Written",
    "failed": "Write failed",
}
SHOW_CHOICES = ["Needs update", "All tracks", "Problems"]
CUE_CHOICES = {"Merge with Serato's cues": "merge",
               "Replace Serato's cues": "replace",
               "Don't copy cues": "skip"}


# A track whose write failed can be written again (its file was put back as it was).
WRITABLE = (sync.CHANGE, "failed")

# Look: the Sun Valley ttk theme (Windows 11 style, MIT licence, vendored in _theme/ so the
# ZIP and the .exe need nothing extra). Without it the app falls back to the plain ttk look.
THEME_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_theme")
THEME_CHOICES = {"system": "Match Windows", "light": "Light", "dark": "Dark"}
PALETTE = {
    "light": {"muted": "#5f5f5f", "change": "#9d5d00", "same": "#6e6e6e", "problem": "#c42b1c",
              "written": "#0f7b0f", "surface": "#ffffff", "text": "#1c1c1c", "border": "#e5e5e5",
              "hint": "#8a8a8a", "field": "#fdfdfd",
              "bar": "#f0f0f0", "bar_fg": "#1c1c1c", "bar_active": "#dcdcdc"},
    "dark": {"muted": "#a8a8a8", "change": "#fcb44b", "same": "#9a9a9a", "problem": "#ff99a4",
             "written": "#6ccb5f", "surface": "#272727", "text": "#f3f3f3", "border": "#3a3a3a",
             "hint": "#8a8a8a", "field": "#292929",
             "bar": "#202020", "bar_fg": "#f3f3f3", "bar_active": "#3a3a3a"},
}
# Sun Valley sizes its fonts in pixels, which don't grow with Windows display scaling;
# points do. (name, points)
THEME_FONTS = (("SunValleyCaptionFont", 9), ("SunValleyBodyFont", 10), ("SunValleyBodyStrongFont", 10),
               ("SunValleyBodyLargeFont", 13), ("SunValleySubtitleFont", 15), ("SunValleyTitleFont", 21))


def system_theme() -> str:
    """"dark" when Windows is set to dark mode for apps, otherwise "light"."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except (ImportError, OSError):
        return "light"


def theme_mode(choice: str) -> str:
    return system_theme() if choice not in ("light", "dark") else choice


def _dark_title_bar(win: tk.Misc, dark: bool) -> None:
    """Match the Windows title bar to the theme (Windows 10 20H1+ and 11; ignored elsewhere)."""
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):    # DWMWA_USE_IMMERSIVE_DARK_MODE (19 on older Windows 10)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                break
        # Windows 10 only repaints the title bar when the frame changes.
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:
        pass


def _dark_menus(dark: bool) -> None:
    """Draw the drop-down menus dark or light (uxtheme SetPreferredAppMode / FlushMenuThemes,
    the calls Windows' own apps use; ignored where they don't exist)."""
    try:
        import ctypes
        ux = ctypes.WinDLL("uxtheme")
        set_mode = ux[135]               # SetPreferredAppMode (Windows 10 1903+)
        set_mode.argtypes, set_mode.restype = [ctypes.c_int], ctypes.c_int
        set_mode(2 if dark else 3)       # ForceDark / ForceLight
        ux[136]()                        # FlushMenuThemes
    except Exception:
        pass


def summary(r: sync.Result) -> str:
    if r.status == sync.ERROR:
        return r.error
    if r.status != sync.CHANGE or not r.write:
        return ""
    parts = []
    cues = r.new_cues
    if cues:
        named = [f'"{c.name}"' for c in cues if c.name.strip()]
        if len(cues) == 1:
            parts.append(f"cue {cues[0].slot + 1} {named[0]}" if named else f"cue {cues[0].slot + 1}")
        else:
            text = f"{len(cues)} cues"
            if named:
                text += " (" + ", ".join(named[:3]) + (", ..." if len(named) > 3 else "") + ")"
            parts.append(text)
    elif sync.MARKERS1_FIX in r.changes:
        parts.append("fix cues for Serato")
    elif any(c.startswith("  cue") for c in r.changes):
        parts.append("remove cues")
    colour = next((c for c in r.changes if c.startswith("  track colour: ")), None)
    if colour:
        parts.append("colour " + colour.split("-> ")[-1])
    grid = next((c for c in r.changes if c.startswith("  beatgrid: ")), None)
    if grid:
        parts.append(grid.split("-> ")[-1].split(",")[0] + " beatgrid")
    if r.write["bpm"] is not None:
        parts.append(f"BPM {tags._bpm_text(r.write['bpm'])}")
    if r.write["key"]:
        parts.append(f"key {r.write['key']}")
    return ", ".join(parts)


class App(tk.Tk):
    def __init__(self, paths=None, db=djay.DEFAULT_DB, backup_dir=sync.DEFAULT_BACKUP_DIR):
        super().__init__()
        self.paths = list(paths or [])
        self.db = db
        self.backup_dir = backup_dir
        self.tracks: list[djay.Track] = []
        self.results: list[sync.Result] = []
        self.unknown: list[str] = []
        self.busy = False
        self.events: queue.Queue = queue.Queue()
        self.sort_col, self.sort_rev = None, False

        self.title(APP_TITLE)
        icon = _icon_path()
        if icon:
            try:
                self.iconbitmap(default=icon)
            except tk.TclError:
                pass
        self.k = max(1.0, self.winfo_fpixels("1i") / 96)     # display scaling (125%, 150% ...)
        self.geometry(f"{self._px(1120)}x{self._px(740)}")
        self.minsize(self._px(820), self._px(520))
        self.theme_choice = tk.StringVar(value=_saved_theme())
        self.themed = self._load_theme()
        self._recolor_pending = False
        self.bind("<<ThemeChanged>>", self._on_theme_changed, add="+")
        self.report_callback_exception = self._on_error
        self._build()
        self.apply_theme()
        self.bind("<Map>", self._on_first_map, add="+")
        self.after(50, self._poll)
        self.after(100, self.reload)

    def _px(self, n: float) -> int:
        return int(n * self.k)

    # ---------- layout ----------
    def _build(self):
        # Windows draws a native menu bar white whatever the theme, so the menu bar is a row of
        # buttons the theme can colour. Alt+F etc. still open them (underlined letters).
        self.menubar = tk.Frame(self, bd=0, highlightthickness=0)
        self.menubar.pack(side="top", fill="x")
        self.menu_buttons: list[tk.Menubutton] = []
        self.menus: list[tk.Menu] = []

        def menu(label: str) -> tk.Menu:
            b = tk.Menubutton(self.menubar, text=label, underline=0, relief="flat", bd=0,
                              padx=self._px(10), pady=self._px(4), takefocus=False)
            b.pack(side="left")
            m = tk.Menu(b, tearoff=False)
            b.configure(menu=m)
            self.menu_buttons.append(b)
            self.menus.append(m)
            return m
        m_file = menu("File")
        m_file.add_command(label="Reload djay library", command=self.reload, accelerator="F5")
        m_file.add_command(label="Show whole library", command=self.show_all_library)
        m_file.add_command(label="Open backups folder", command=self.open_backups)
        m_file.add_command(label="Undo a write (restore tags from a backup)...", command=self.undo_write)
        m_file.add_command(label="Delete song copies from backups...", command=self.clean_backups)
        m_file.add_command(label="Add shortcuts to Desktop and Start menu", command=self.make_shortcuts)
        m_file.add_separator()
        m_file.add_command(label="Exit", command=self.destroy)
        self.m_tools = menu("Right-click menu")
        self.m_tools.add_command(label="Add \"Write djay info to file\" to the right-click menu",
                                 command=self.install_menu)
        self.m_tools.add_command(label="Remove it from the right-click menu", command=self.uninstall_menu)
        m_view = menu("Theme")
        for value, label in THEME_CHOICES.items():
            m_view.add_radiobutton(label=label, value=value, variable=self.theme_choice, command=self.set_theme)
        m_help = menu("Help")
        m_help.add_command(label="How it works", command=self.show_help)
        m_help.add_command(label="About", command=lambda: messagebox.showinfo(
            "About", f"djay2serato {__version__}\n\nCopies hot cues, BPM and key from djay Pro "
                     "into the tags Serato DJ reads.\nNot affiliated with Algoriddim or Serato.",
            parent=self))
        self.bind("<F5>", lambda e: self.reload())

        P = self._px
        header = ttk.Frame(self, padding=(P(18), P(14), P(18), P(10)))
        header.pack(fill="x")
        header.columnconfigure(0, weight=1)
        self.headline = ttk.Label(header, text="Loading djay library...", style="Headline.TLabel")
        self.headline.grid(row=0, column=0, sticky="w")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.refresh())
        entry = ttk.Entry(header, textvariable=self.search, width=32)
        entry.grid(row=0, column=1, sticky="e")
        self._placeholder(entry, self.search, "Search title, artist or file")
        self.show = tk.StringVar(value=SHOW_CHOICES[0])
        cb = ttk.Combobox(header, textvariable=self.show, values=SHOW_CHOICES, state="readonly", width=14)
        cb.grid(row=0, column=2, sticky="e", padx=(P(8), 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.scope = ttk.Label(header)
        self.scope.grid(row=1, column=0, columnspan=3, sticky="w", pady=(P(4), 0))

        # The bottom rows are packed first so a small window shrinks the table, not the buttons.
        bottom = ttk.Frame(self, padding=(P(18), P(12), P(18), P(14)))
        bottom.pack(side="bottom", fill="x")
        ttk.Separator(self).pack(side="bottom", fill="x", padx=P(18), pady=(P(14), 0))
        opts = ttk.Frame(self, padding=(P(18), P(12), P(18), 0))
        opts.pack(side="bottom", fill="x")

        body = ttk.PanedWindow(self, orient="vertical")
        body.pack(fill="both", expand=True, padx=P(18))

        table = ttk.Frame(body)
        cols = ("status", "title", "artist", "changes", "file")
        self.tree = ttk.Treeview(table, columns=cols, show="headings", selectmode="extended")
        for col, text, width, stretch in (("status", "Status", 135, False), ("title", "Title", 260, True),
                                          ("artist", "Artist", 170, True), ("changes", "Will write", 200, True),
                                          ("file", "File", 300, True)):
            self.tree.heading(col, text=text, anchor="w", command=lambda c=col: self.sort_by(c))
            self.tree.column(col, width=self._px(width), stretch=stretch, anchor="w")
        ysb = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns", padx=(P(2), 0))
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.tree.bind("<Double-1>", lambda e: self.write_selected())
        body.add(table, weight=3)

        detail = ttk.Frame(body, padding=(0, P(12), 0, 0))
        ttk.Label(detail, text="Selected track", style="Section.TLabel").pack(anchor="w", pady=(0, P(6)))
        self.detail_box = tk.Frame(detail, highlightthickness=1, bd=0)
        self.detail_box.pack(fill="both", expand=True)
        self.details = tk.Text(self.detail_box, height=9, wrap="word", relief="flat", bd=0,
                               font=("Consolas", 10), padx=P(12), pady=P(8), highlightthickness=0)
        dsb = ttk.Scrollbar(self.detail_box, orient="vertical", command=self.details.yview)
        self.details.configure(yscrollcommand=dsb.set)
        dsb.pack(side="right", fill="y", padx=P(2), pady=P(2))
        self.details.pack(side="left", fill="both", expand=True)
        self.details.configure(state="disabled")
        body.add(detail, weight=2)

        self.write_bpm = tk.BooleanVar(value=True)
        self.write_key = tk.BooleanVar(value=True)
        self.overwrite = tk.BooleanVar(value=False)
        self.write_color = tk.BooleanVar(value=True)
        self.write_grid = tk.BooleanVar(value=True)
        self.full_backup = tk.BooleanVar(value=False)
        row1 = ttk.Frame(opts)
        row1.pack(fill="x")
        ttk.Label(row1, text="Write", style="Section.TLabel", width=6).pack(side="left")
        for text, var in (("BPM", self.write_bpm), ("Key", self.write_key),
                          ("Track colour", self.write_color), ("Beatgrid", self.write_grid)):
            ttk.Checkbutton(row1, text=text, variable=var, command=self.reanalyze,
                            style=self._switch).pack(side="left", padx=(0, P(20)))
        row2 = ttk.Frame(opts)
        row2.pack(fill="x", pady=(P(8), 0))
        ttk.Label(row2, text="Cues", style="Section.TLabel", width=6).pack(side="left")
        self.cue_mode = tk.StringVar(value=next(iter(CUE_CHOICES)))
        cm = ttk.Combobox(row2, textvariable=self.cue_mode, values=list(CUE_CHOICES),
                          state="readonly", width=24)
        cm.pack(side="left", padx=(0, P(20)))
        cm.bind("<<ComboboxSelected>>", lambda e: self.reanalyze())
        ttk.Checkbutton(row2, text="Replace BPM/key the file already has", variable=self.overwrite,
                        command=self.reanalyze).pack(side="left", padx=(0, P(20)))
        ttk.Checkbutton(row2, text="Also keep full copies of the files", variable=self.full_backup
                        ).pack(side="left")

        self.btn_all = ttk.Button(bottom, text="Write all", command=self.write_all, style=self._accent)
        self.btn_all.pack(side="right")
        self.btn_sel = ttk.Button(bottom, text="Write selected", command=self.write_selected)
        self.btn_sel.pack(side="right", padx=P(8))
        self.progress = ttk.Progressbar(bottom, length=P(180), mode="determinate")
        self.progress.pack(side="left")
        self.status = ttk.Label(bottom, text="")
        self.status.pack(side="left", padx=P(12))
        self._muted = (self.scope, self.status)

    # ---------- look ----------
    @property
    def _switch(self) -> str:
        return "Switch.TCheckbutton" if self.themed else "TCheckbutton"

    @property
    def _accent(self) -> str:
        return "Accent.TButton" if self.themed else "TButton"

    def _load_theme(self) -> bool:
        try:
            self.tk.call("source", os.path.join(THEME_DIR, "sv.tcl"))
        except tk.TclError:
            return False
        for name, size in THEME_FONTS:
            self.tk.call("font", "configure", name, "-size", size)
        return True

    def apply_theme(self):
        mode = theme_mode(self.theme_choice.get())
        style = ttk.Style(self)
        if self.themed:
            style.theme_use(f"sun-valley-{mode}")
            head, section = "SunValleySubtitleFont", "SunValleyBodyStrongFont"
        else:
            mode, head, section = "light", ("Segoe UI", 14, "bold"), ("Segoe UI", 9, "bold")
        p, P = PALETTE[mode], self._px
        from tkinter import font as tkfont
        body_font = "SunValleyBodyFont" if self.themed else "TkDefaultFont"
        line = tkfont.Font(self, font=body_font).metrics("linespace")
        style.configure("Treeview", rowheight=int(line * 1.75))
        style.configure("Headline.TLabel", font=head)
        style.configure("Section.TLabel", font=section)
        if self.themed:
            style.configure("Heading", padding=(P(6), P(3)))
        for tag in (sync.CHANGE, sync.SAME, "problem", "written"):
            self.tree.tag_configure(tag, foreground=p[tag])
        self.mode = mode
        self._recolor()
        _dark_menus(mode == "dark")
        if self.winfo_ismapped():
            _dark_title_bar(self, mode == "dark")

    def _on_first_map(self, event):
        if event.widget is self and not getattr(self, "_title_bar_done", False):
            self._title_bar_done = True
            _dark_title_bar(self, self.mode == "dark")

    def _on_theme_changed(self, event):
        # Sun Valley calls tk_setPalette when the theme changes, which gives every widget
        # its own foreground/background; put the app's colours back once that is done.
        if event.widget is self and not self._recolor_pending:
            self._recolor_pending = True
            self.after_idle(self._recolor)

    def _recolor(self):
        self._recolor_pending = False
        p = PALETTE[self.mode]
        for w in self._muted:
            w.configure(foreground=p["muted"])
        self._hint.configure(foreground=p["hint"], background=p["field"])
        self.detail_box.configure(background=p["surface"], highlightbackground=p["border"],
                                  highlightcolor=p["border"])
        self.details.configure(background=p["surface"], foreground=p["text"],
                               selectbackground="#2f60d8", selectforeground="#ffffff",
                               insertbackground=p["text"])
        self.menubar.configure(background=p["bar"])
        for b in self.menu_buttons:
            b.configure(background=p["bar"], foreground=p["bar_fg"], activebackground=p["bar_active"],
                        activeforeground=p["bar_fg"])
        if sys.platform != "win32":     # Windows draws the drop-down menus itself (see _dark_menus)
            for m in self.menus:
                m.configure(background=p["surface"], foreground=p["text"], activebackground=p["bar_active"],
                            activeforeground=p["text"], selectcolor=p["text"], relief="solid", bd=1)

    def set_theme(self):
        self.apply_theme()
        settings = shortcuts.load_settings()
        settings["theme"] = self.theme_choice.get()
        try:
            shortcuts.save_settings(settings)
        except OSError:
            pass

    def _placeholder(self, entry: ttk.Entry, var: tk.StringVar, text: str):
        """Grey hint text inside an empty entry (a label on top, so the variable stays empty)."""
        hint = self._hint = ttk.Label(entry, text=text, cursor="xterm")
        hint.bind("<Button-1>", lambda e: entry.focus_set())

        def update(*_):
            if var.get() or entry.focus_get() is entry:
                hint.place_forget()
            else:
                hint.place(x=8, rely=0.5, anchor="w")
        var.trace_add("write", update)
        entry.bind("<FocusIn>", update, add="+")
        entry.bind("<FocusOut>", update, add="+")
        entry.after_idle(update)

    # ---------- background work ----------
    def _run_bg(self, fn, *args):
        self.busy = True
        self._update_buttons()

        def target():
            try:
                fn(*args)
            except Exception as e:  # report in the window
                self.events.put(("error", f"{e}\n\n{traceback.format_exc()}"))
            finally:
                self.events.put(("idle", None))
        threading.Thread(target=target, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                getattr(self, "_ev_" + kind)(data)
        except queue.Empty:
            pass
        self.after(50, self._poll)

    def _ev_progress(self, data):
        done, total, text = data
        self.progress.configure(maximum=max(total, 1), value=done)
        self.status.configure(text=text)

    def _ev_loaded(self, data):
        self.tracks, self.results, self.unknown = data
        if not getattr(self, "_offered", False):
            self._offered = True
            self.after(300, self.offer_shortcuts)
        self.refresh()

    def _ev_row(self, data):
        idx, status, error = data
        r = self.results[idx]
        r.status = status
        if error:
            r.error = error
        self._update_row(idx)

    def _ev_done_writing(self, data):
        ok, failed, backup_root = data
        self.refresh()
        msg = f"{ok} file(s) updated."
        if failed:
            msg += (f"\n{failed} file(s) failed (see Show: Problems). A file that failed was put back "
                    "as it was.")
        if ok:
            msg += ("\n\nIn Serato DJ, select these tracks and choose Files > Rescan ID3 Tags "
                    "(or remove and re-add them) to see the new cues, BPM and key."
                    f"\n\nOriginal tags saved in: {backup_root}\n(File > Undo a write puts them back.)")
        (messagebox.showwarning if failed else messagebox.showinfo)("Done", msg, parent=self)
        sync.remove_empty_folders(self.backup_dir)
        if not self.full_backup.get():
            self.clean_backups(skip=backup_root, quiet=True)

    def clean_backups(self, skip=None, quiet=False):
        """Offer to delete whole-song copies from the backups; tags-backup.json files stay for Undo."""
        n, size, _ = sync.backup_copies(self.backup_dir, skip)
        if not n:
            sync.remove_empty_folders(self.backup_dir)
            if not quiet:
                messagebox.showinfo("Backups", "There are no song copies in the backups folder.", parent=self)
            return
        if not messagebox.askyesno(
                "Backups", f"The backups folder has {n} full song cop{'y' if n == 1 else 'ies'} "
                f"({size / 2**30:.1f} GB) from earlier writes.\n\nDelete them and the empty folders? "
                "The saved tags stay, so File > Undo a write still works for runs that have them.",
                parent=self):
            return
        deleted, freed = sync.clean_backups(self.backup_dir, skip)
        messagebox.showinfo("Backups", f"Deleted {deleted} file(s), freed {freed / 2**30:.1f} GB.", parent=self)

    def _ev_undo_done(self, data):
        msg, failed = data
        (messagebox.showwarning if failed else messagebox.showinfo)("Undo", msg, parent=self)
        self.after(100, self.reload)

    def _ev_error(self, text):
        messagebox.showerror("Error", text, parent=self)

    def _ev_idle(self, _):
        self.busy = False
        self._update_buttons()

    # ---------- actions ----------
    def options(self) -> sync.Options:
        return sync.Options(cues=CUE_CHOICES[self.cue_mode.get()], overwrite_tags=self.overwrite.get(),
                            no_bpm=not self.write_bpm.get(), no_key=not self.write_key.get(),
                            no_color=not self.write_color.get(), no_beatgrid=not self.write_grid.get())

    def reload(self):
        if self.busy:
            return
        self.headline.configure(text="Loading djay library...")
        self._run_bg(self._load, self.options())

    def _load(self, opts):
        self.events.put(("progress", (0, 1, "Reading djay library...")))
        try:
            tracks = djay.load_tracks(self.db)
        except FileNotFoundError as e:
            self.events.put(("error", f"{e}\n\nIs djay Pro installed and has it been opened once?"))
            tracks = []
        tracks, unknown = sync.select(tracks, None, self.paths)
        self.events.put(("loaded", (tracks, self._analyze_all(tracks, opts), unknown)))

    def _analyze_all(self, tracks, opts):
        results = []
        for i, t in enumerate(tracks):
            if i % 10 == 0:
                self.events.put(("progress", (i, len(tracks), f"Checking files... {i}/{len(tracks)}")))
            results.append(sync.analyze(t, opts))
        self.events.put(("progress", (0, 1, f"Checked {len(tracks)} tracks. Nothing is written until you press Write.")))
        return results

    def reanalyze(self):
        if self.busy or not self.tracks:
            return
        tracks, unknown = self.tracks, self.unknown
        opts = self.options()
        self._run_bg(lambda: self.events.put(("loaded", (tracks, self._analyze_all(tracks, opts), unknown))))

    def show_all_library(self):
        self.paths = []
        self.reload()

    def visible(self, r: sync.Result) -> bool:
        show = self.show.get()
        if show == "Needs update" and r.status not in (sync.CHANGE, "written", "failed"):
            return False
        if show == "Problems" and r.status not in (sync.MISSING, sync.UNSUPPORTED, sync.ERROR, "failed"):
            return False
        q = self.search.get().strip().lower()
        if q:
            t = r.track
            hay = f"{t.title} {t.artist} {t.path or ''}".lower()
            return all(w in hay for w in q.split())
        return True

    def _row_values(self, r: sync.Result):
        t = r.track
        title = t.title or (os.path.splitext(os.path.basename(t.path))[0] if t.path else "")
        return (STATUS_TEXT.get(r.status, r.status), title, t.artist, summary(r), t.path or "")

    def _row_tag(self, r: sync.Result) -> str:
        if r.status in (sync.MISSING, sync.UNSUPPORTED, sync.ERROR, "failed"):
            return "problem"
        return r.status

    def _update_row(self, idx: int):
        iid = str(idx)
        if self.tree.exists(iid):
            r = self.results[idx]
            self.tree.item(iid, values=self._row_values(r), tags=(self._row_tag(r),))
        self._update_buttons()

    def refresh(self):
        selected = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        order = list(range(len(self.results)))
        if self.sort_col:
            ci = ("status", "title", "artist", "changes", "file").index(self.sort_col)
            order.sort(key=lambda i: str(self._row_values(self.results[i])[ci]).lower(), reverse=self.sort_rev)
        for i in order:
            r = self.results[i]
            if self.visible(r):
                self.tree.insert("", "end", iid=str(i), values=self._row_values(r), tags=(self._row_tag(r),))
        keep = [i for i in selected if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)

        n_change = sum(r.status == sync.CHANGE for r in self.results)
        n_same = sum(r.status == sync.SAME for r in self.results)
        n_prob = len(self.results) - n_change - n_same - sum(r.status == "written" for r in self.results)
        self.headline.configure(text=f"{n_change} of {len(self.results)} tracks need updating")
        scope = ("Showing the tracks you chose: " + "; ".join(self.paths)) if self.paths \
            else f"Whole djay library ({self.db})"
        extra = []
        if n_same:
            extra.append(f"{n_same} up to date")
        if n_prob > 0:
            extra.append(f"{n_prob} with problems (Show: Problems)")
        if self.unknown:
            extra.append(f"{len(self.unknown)} chosen file(s) not in djay")
        self.scope.configure(text=scope + ("   |   " + ", ".join(extra) if extra else ""))
        self._update_buttons()
        self.on_select()

    def sort_by(self, col):
        self.sort_rev = not self.sort_rev if self.sort_col == col else False
        self.sort_col = col
        self.refresh()

    def _selected_changes(self) -> list[int]:
        return [int(i) for i in self.tree.selection() if self.results[int(i)].status in WRITABLE]

    def _update_buttons(self):
        n_sel = len(self._selected_changes()) if self.results else 0
        n_all = sum(r.status in WRITABLE for r in self.results)
        self.btn_sel.configure(text=f"Write selected ({n_sel})",
                               state="normal" if n_sel and not self.busy else "disabled")
        self.btn_all.configure(text=f"Write all that need updating ({n_all})",
                               state="normal" if n_all and not self.busy else "disabled")

    def on_select(self):
        self._update_buttons()
        sel = self.tree.selection()
        lines = []
        if len(sel) == 1:
            r = self.results[int(sel[0])]
            t = r.track
            lines.append(f"{t.artist} - {t.title}".strip(" -"))
            lines.append(t.path or "(no file path in djay)")
            lines.append("")
            if r.status == sync.CHANGE:
                lines.append("Will write:")
            elif r.status == sync.SAME:
                lines.append("Nothing to write: the file already matches djay.")
            elif r.status == "written":
                lines.append("Written.")
            elif r.status == sync.MISSING:
                lines.append("djay's file path doesn't exist on this PC (moved, renamed or drive not connected).")
            elif r.status == sync.UNSUPPORTED:
                lines.append("Only MP3, WAV, AIFF, FLAC and MP4/M4A files are supported.")
            if r.error:
                lines.append(r.error)
            lines += [c.strip() for c in r.changes]
            if t.cues:
                lines += ["", "Hot cues in djay (slot, time, name):"]
                lines += [f"  {c.slot + 1}  {sync.fmt_time(int(round(c.time * 1000)))}  "
                          f"{c.name if c.name.strip() else '(no name)'}" for c in t.cues]
        elif len(sel) > 1:
            lines.append(f"{len(sel)} tracks selected, {len(self._selected_changes())} of them need updating.")
        else:
            lines.append("Click a track to see what will be written. Ctrl+click or Shift+click to select several.")
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", "\n".join(lines))
        self.details.configure(state="disabled")

    def write_selected(self):
        self._write(self._selected_changes())

    def write_all(self):
        self._write([i for i, r in enumerate(self.results) if r.status in WRITABLE])

    def _write(self, idxs: list[int]):
        if self.busy or not idxs:
            return
        n = len(idxs)
        if not messagebox.askyesno(
                "Write to files",
                f"Write djay's cues, BPM and key into {n} file{'s' if n > 1 else ''}?\n\n"
                + (f"Each file is copied to\n{self.backup_dir}\nbefore it is changed (needs as much free space "
                   "as the files)." if self.full_backup.get() else
                   f"The original tags are saved in\n{self.backup_dir}\nfirst, so File > Undo a write "
                   "can put them back."), icon="warning", parent=self):
            return
        self._run_bg(self._write_bg, idxs, self.full_backup.get())

    def _write_bg(self, idxs, full_backup=False):
        backup_root = sync.new_backup_root(self.backup_dir)
        ok = failed = 0
        for k, i in enumerate(idxs):
            r = self.results[i]
            self.events.put(("progress", (k, len(idxs), f"Writing {k + 1}/{len(idxs)}: "
                                                        f"{os.path.basename(r.track.path)}")))
            try:
                sync.write_track(r.track.path, r.write, backup_root, full_backup=full_backup)
                ok += 1
                self.events.put(("row", (i, "written", "")))
            except Exception as e:
                failed += 1
                self.events.put(("row", (i, "failed", f"Write failed: {e}")))
        self.events.put(("progress", (len(idxs), len(idxs), f"Done: {ok} written, {failed} failed")))
        self.events.put(("done_writing", (ok, failed, backup_root)))

    def undo_write(self):
        if self.busy:
            return
        from tkinter import filedialog
        os.makedirs(self.backup_dir, exist_ok=True)
        folder = filedialog.askdirectory(parent=self, initialdir=self.backup_dir, mustexist=True,
                                         title="Choose the backup folder (date and time) of the write to undo")
        if not folder:
            return
        if not os.path.exists(os.path.join(folder, sync.TAG_BACKUP)):
            messagebox.showerror("Undo", f"That folder has no {sync.TAG_BACKUP}. Pick one of the dated "
                                 "folders inside the backups folder.", parent=self)
            return
        n = len(sync.load_tag_backup(folder))
        if messagebox.askyesno("Undo", f"Put back the original tags of {n} file(s) from\n{folder}?", parent=self):
            self._run_bg(self._undo_bg, folder)

    def _undo_bg(self, folder):
        ok, failed = sync.restore_tags(folder, lambda k, n, p: self.events.put(
            ("progress", (k, n, f"Restoring {k + 1}/{n}: {os.path.basename(p)}"))))
        msg = f"{ok} file(s) restored." + (f"\n{len(failed)} failed:\n" + "\n".join(failed[:10]) if failed else "")
        self.events.put(("progress", (1, 1, f"Undo: {ok} restored, {len(failed)} failed")))
        self.events.put(("undo_done", (msg, bool(failed))))

    def open_backups(self):
        os.makedirs(self.backup_dir, exist_ok=True)
        os.startfile(self.backup_dir)

    def offer_shortcuts(self):
        """Point existing shortcuts and the right-click menu at this copy (a newer download
        should replace the old one); on first run, offer to add shortcuts."""
        moved = []
        try:
            moved = shortcuts.update_existing()
        except OSError:
            pass
        try:
            if shell_menu.refresh():
                moved.append("Right-click menu")
        except OSError:
            pass
        if moved:
            self.status.configure(text="Now opening this copy of djay2serato: " +
                                  ", ".join(os.path.basename(m) if m.endswith(".lnk") else m for m in moved))
        settings = shortcuts.load_settings()
        if settings.get("shortcut_offered") or shortcuts.desktop_shortcut_exists():
            return
        settings["shortcut_offered"] = True
        try:
            shortcuts.save_settings(settings)
        except OSError:
            pass
        if messagebox.askyesno("Shortcuts", "Add a djay2serato shortcut to your Desktop and Start menu?\n\n"
                               "You can also do this later from File > Add shortcuts.", parent=self):
            self.make_shortcuts()

    def make_shortcuts(self):
        try:
            made = shortcuts.create()
        except OSError as e:
            messagebox.showerror("Shortcuts", f"Could not create the shortcuts: {e}", parent=self)
            return
        messagebox.showinfo("Shortcuts", "Added:\n" + "\n".join(made) +
                            "\n\nIf you move djay2serato later, add them again from the File menu.", parent=self)

    def install_menu(self):
        try:
            shell_menu.install()
        except OSError as e:
            messagebox.showerror("Right-click menu", f"Could not add it: {e}", parent=self)
            return
        messagebox.showinfo(
            "Right-click menu",
            "Added. Right-click MP3/M4A/MP4 files or a folder and choose \"Write djay info to file\".\n\n"
            "On Windows 11 it is under \"Show more options\" (or Shift+right-click).\n\n"
            "If you move this djay2serato folder, add it again from here.", parent=self)

    def uninstall_menu(self):
        shell_menu.uninstall()
        messagebox.showinfo("Right-click menu", "Removed from the right-click menu.", parent=self)

    def show_help(self):
        messagebox.showinfo("How it works", (
            "djay keeps cues, BPM and key in its own library, so Serato never sees them. "
            "This app writes them into the music files, where Serato reads them.\n\n"
            "1. Tracks marked \"Needs update\" have djay info that the file doesn't have yet. "
            "Click one to see exactly what will be written.\n"
            "2. Select tracks and press Write selected, or Write all.\n"
            "3. In Serato DJ, select the tracks and choose Files > Rescan ID3 Tags.\n\n"
            "The original tags are saved before a file is changed (File > Undo a write). "
            "Only tags change; the audio stays the same. djay's own library is only read."), parent=self)

    def _on_error(self, exc, val, tb):
        messagebox.showerror("Error", "".join(traceback.format_exception(exc, val, tb)), parent=self)


# ---------- right-click menu: many selected files arrive as many launches ----------

def collect_menu_paths(paths: list[str], wait: float = 0.7) -> list[str] | None:
    """Explorer starts one process per selected file. The first one gathers all the
    paths and opens the window; the others hand over their path and exit (None)."""
    qdir = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "djay2serato")
    os.makedirs(qdir, exist_ok=True)
    qfile, lock = os.path.join(qdir, "selected.txt"), os.path.join(qdir, "selected.lock")
    for _ in range(20):
        try:
            with open(qfile, "a", encoding="utf-8") as f:
                f.write("".join(p + "\n" for p in paths))
            break
        except PermissionError:
            time.sleep(0.05)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(lock) > 15:   # left over from a crash
                os.remove(lock)
                return collect_menu_paths([], wait)
        except OSError:
            pass
        return None
    os.close(fd)
    try:
        time.sleep(wait)
        got: list[str] = []
        for _ in range(20):
            try:
                with open(qfile, encoding="utf-8") as f:
                    got = f.read().splitlines()
                os.remove(qfile)
                break
            except PermissionError:
                time.sleep(0.05)
            except FileNotFoundError:
                break
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass
    seen, out = set(), []
    for p in got:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _dpi_aware():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def main(paths=None, db=djay.DEFAULT_DB, backup_dir=sync.DEFAULT_BACKUP_DIR, from_menu=False) -> int:
    paths = list(paths or [])
    if from_menu:
        paths = collect_menu_paths(paths)
        if paths is None:
            return 0
    _dpi_aware()
    App(paths, db, backup_dir).mainloop()
    return 0


def cli(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="djay2serato-gui", add_help=False)
    p.add_argument("--from-menu", action="store_true")
    p.add_argument("--db", default=djay.DEFAULT_DB)
    p.add_argument("--backup-dir", default=sync.DEFAULT_BACKUP_DIR)
    p.add_argument("paths", nargs="*")
    a, _ = p.parse_known_args(argv)
    return main(a.paths, db=a.db, backup_dir=a.backup_dir, from_menu=a.from_menu)


def _saved_theme() -> str:
    choice = os.environ.get("DJAY2SERATO_THEME") or shortcuts.load_settings().get("theme", "system")
    return choice if choice in THEME_CHOICES else "system"


def _icon_path() -> str | None:
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packaging"))
    p = os.path.join(base, "djay2serato.ico")
    return p if os.path.exists(p) else None


if __name__ == "__main__":
    sys.exit(cli())
