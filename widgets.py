"""Shared widgets: the phase bar, the hover hint, and the location picker.

Lifted out of main.py unchanged, with one mechanical difference: every theme colour, font helper and
i18n helper is read through `host` instead of being a bare global. main.py sets `host` to itself, so
a test that patches main.SANS or main.t now affects these widgets too.

Those colours are what the high-contrast theme swaps, so they must be looked up when a widget is
built - capturing them at import time would leave this file rendering the dark palette for ever.
"""

import customtkinter as ctk


host = None     # set by main.py to the main module itself

# Chrome helpers. Every palette entry and font helper is read through `host` at CALL time, not
# captured in a default argument: `color=TEXT` in a def binds once, so the high-contrast theme
# could never reach it. main.py owns those names and re-exports these functions.

_FONT_CACHE = {}


def measure(font, text):
    """Pixel width of text in a CustomTkinter font tuple (CustomTkinter sizes fonts in scaled pixels)."""
    font = tuple(font or (host.SANS, 13))
    # host.SCALE, not this module's copy: App.__init__ writes main.SCALE once the window exists,
    # and the local default of 1.0 meant every measurement ignored display scaling entirely.
    scale = host.SCALE
    key = font + (scale,)      # part of the key: the same font at another scale is a new Font
    f = _FONT_CACHE.get(key)
    if f is None:
        f = host.tkfont.Font(family=font[0], size=-round(font[1] * scale),
                        weight="bold" if "bold" in font[2:] else "normal")
        _FONT_CACHE[key] = f
    return f.measure(text)


def display_text(text, wraplength=0, font=None, px_width=None):
    """Text as it should be handed to Tk: Farsi is wrapped in reading order, then put in display order."""
    if not host.i18n.RTL or not isinstance(text, str) or not text:
        return text
    width = px_width or (wraplength * host.SCALE if wraplength else 0)
    if width:
        text = host.i18n.wrap(text, lambda s: measure(font, s), width)
    return host.vis(text)


def _hook_text(cls, keys=("text",)):
    """Runs every text a widget class displays through display_text(), so call sites pass plain strings."""
    original_init, original_configure = cls.__init__, cls.configure

    def __init__(self, *args, **kw):
        wrap_len = kw.get("wraplength", 0)
        if host.i18n.RTL:
            for key in keys:
                if key in kw:
                    kw[key] = display_text(kw[key], wrap_len, kw.get("font"))
            if wrap_len:
                kw["wraplength"] = 0  # already wrapped; Tk would re-wrap the display-order text from the wrong end
        original_init(self, *args, **kw)
        self._i18n_wrap, self._i18n_font = wrap_len, kw.get("font")

    def configure(self, require_redraw=False, **kw):
        if host.i18n.RTL:
            if "font" in kw:
                self._i18n_font = kw["font"]
            for key in keys:
                if key in kw:
                    kw[key] = display_text(kw[key], getattr(self, "_i18n_wrap", 0), getattr(self, "_i18n_font", None))
        return original_configure(self, require_redraw=require_redraw, **kw)

    cls.__init__, cls.configure = __init__, configure



# The hooks are installed by main.py, not here: this module is imported before `host` is set,
# and the classes it would wrap live on host.ctk.


# Layout direction. Farsi mirrors the whole window, so every "left"/"right" goes through these.
def start():
    return "right" if host.i18n.RTL else "left"


def end():
    return "left" if host.i18n.RTL else "right"


def a_start():
    return "e" if host.i18n.RTL else "w"


def a_end():
    return "w" if host.i18n.RTL else "e"


def pads(first, second):
    """(start, end) padding, mirrored for RTL."""
    return (second, first) if host.i18n.RTL else (first, second)


def gcol(i, n):
    return n - 1 - i if host.i18n.RTL else i


def justify():
    return "right" if host.i18n.RTL else "left"


def frame(parent, **kw):
    kw.setdefault("fg_color", "transparent")
    return host.ctk.CTkFrame(parent, corner_radius=kw.pop("corner_radius", 0), **kw)


def card(parent, **kw):
    return host.ctk.CTkFrame(parent, fg_color=kw.pop("fg_color", host.CARD), corner_radius=kw.pop("corner_radius", 14),
                        border_width=1, border_color=kw.pop("border_color", host.BORDER), **kw)


def caps(parent, text, color=None):
    return host.ctk.CTkLabel(parent, text=text.upper(), font=host.sans(10, True),
                        text_color=host.MUTED if color is None else color, anchor=a_start())


def label(parent, text="", size=12, color=None, bold=False, font=None, **kw):
    kw.setdefault("justify", justify())
    return host.ctk.CTkLabel(parent, text=text, font=font or host.sans(size, bold),
                        text_color=kw.pop("text_color", host.TEXT if color is None else color),
                        anchor=kw.pop("anchor", a_start()), **kw)


def divider(parent):
    return host.ctk.CTkFrame(parent, fg_color=host.BORDER, height=1, corner_radius=0)


def ghost_button(parent, text, command, width=70, height=32, font=None, **kw):
    return host.ctk.CTkButton(parent, text=text, command=command, width=width, height=height,
                         corner_radius=kw.pop("corner_radius", 8), fg_color=kw.pop("fg_color", host.CARD),
                         border_width=1, border_color=kw.pop("border_color", host.BORDER_2), hover_color=host.HOVER,
                         text_color=kw.pop("text_color", host.TEXT), text_color_disabled=host.DIM,
                         font=font or host.sans(12), **kw)


def icon_button(parent, name, command, size=32, icon_size=13, **kw):
    return ghost_button(parent, host.icon(name), command, width=size, height=size, font=host.icon_font(icon_size), **kw)


def primary_button(parent, text, command, width=140, height=40, **kw):
    return host.ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=9,
                         fg_color=host.ACCENT, hover_color=host.ACCENT_HOVER, text_color=host.ON_ACCENT,
                         text_color_disabled="#3B5870", font=host.sans(13, True), **kw)


def chip(parent, text=""):
    return host.ctk.CTkLabel(parent, text=f" {text} ", font=host.mono(11), fg_color=host.CHIP, text_color=host.CHIP_TEXT,
                        corner_radius=6, height=22)


def entry(parent, height=34, size=12, rtl_text=True, **kw):
    """Entry box; text the user types in their language is right-aligned in Farsi, paths and numbers are not."""
    return host.ctk.CTkEntry(parent, height=height, fg_color=kw.pop("fg_color", host.INPUT), border_color=host.BORDER_2,
                        font=host.sans(size), justify="right" if host.i18n.RTL and rtl_text else "left", **kw)


def make_dot(color, size=14, radius=4.0):
    img = host.tk.PhotoImage(width=size, height=size)
    c = (size - 1) / 2
    for y in range(size):
        for x in range(size):
            if (x - c) ** 2 + (y - c) ** 2 <= radius ** 2:
                img.put(color, (x, y))
    return img


def bind_click(widgets, command):
    for w in widgets:
        w.bind("<Button-1>", lambda _e: command(), add="+")


def ask_yes_no(parent, title, message):
    message = display_text(message, px_width=380, font=(host.SANS, 12)) if host.i18n.RTL else message
    return host.messagebox.askyesno(host.vis(title), message, parent=parent)


def place_dialog(dialog, app, w, h, top=80, grab=True):
    x = app.winfo_rootx() + max(0, (app.winfo_width() - w) // 2)
    if top is None:
        y = app.winfo_rooty() + max(24, (app.winfo_height() - h) // 2)
    else:
        y = app.winfo_rooty() + top
    dialog.geometry(f"{w}x{h}+{x}+{y}")
    dialog.configure(fg_color=host.BG)
    dialog.transient(app)

    def grab_focus():
        try:
            if not dialog.winfo_exists():
                return
            dialog.focus()
            if grab:
                dialog.grab_set()
        except host.tk.TclError:
            pass

    dialog.after(150, grab_focus)


def tree_heading(tree, key, text, anchor):
    tree.heading(key, text=host.vis(text), anchor=anchor)


class Bar(ctk.CTkProgressBar):
    """Progress bar that fills from the right in Farsi (by swapping the fill and track colours)."""

    def __init__(self, parent, track, fill, **kw):
        self._track, self._fill, self._value = track, fill, 0.0
        super().__init__(parent, fg_color=track, progress_color=fill, **kw)
        self.show(0.0, fill)

    def show(self, value, color=None):
        self.stop()
        self.configure(mode="determinate")
        self._fill = color or self._fill
        self._value = value
        if host.i18n.RTL:
            self.configure(fg_color=self._fill, progress_color=self._track)
            self.set(1.0 - value)
        else:
            self.configure(fg_color=self._track, progress_color=self._fill)
            self.set(value)

    def busy(self, color):
        self.configure(mode="indeterminate", fg_color=self._track, progress_color=color)
        self.start()



class Tooltip:
    """Small hover hint. Works with plain Tk and CustomTkinter widgets."""

    def __init__(self, widget, text, delay=450):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = None
        self.job = None
        for sequence, handler in (("<Enter>", self._schedule), ("<Leave>", self._hide),
                                 ("<ButtonPress>", self._hide),
                                 # A hint that only appears on hover does not exist for anyone
                                 # navigating by keyboard. Focus shows it, leaving or Escape
                                 # dismisses it - the same contract as a native tooltip.
                                 ("<FocusIn>", self._schedule), ("<FocusOut>", self._hide),
                                 ("<Escape>", self._hide)):
            try:
                widget.bind(sequence, handler, add="+")
            except Exception:
                pass        # a widget type that refuses a sequence must still get the others

    def _schedule(self, _=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self.job:
            try:
                self.widget.after_cancel(self.job)
            except host.tk.TclError:
                pass        # the widget is gone; there is nothing left to cancel
            self.job = None

    def _show(self):
        if self.tip or not self.text:
            return
        # A scheduled callback can outlive the widget: focus moved, the window closed, or the
        # row was re-rendered between the timer firing and it running.
        try:
            if not self.widget.winfo_exists():
                return
        except host.tk.TclError:
            return
        self.tip = host.tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        self.tip.configure(bg=host.BORDER_2)
        width = int(280 * host.SCALE)
        text = host.display_text(self.text, px_width=width, font=(host.SANS, 12)) if host.i18n.RTL else self.text
        host.tk.Label(self.tip, text=text, bg=host.INPUT, fg=host.TEXT, font=host.sans(9), justify=host.justify(),
                 wraplength=0 if host.i18n.RTL else width, padx=9, pady=6).pack(padx=1, pady=1)
        self.tip.update_idletasks()
        x = self.widget.winfo_rootx() + 10
        if host.i18n.RTL:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() - self.tip.winfo_reqwidth() - 10
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip.wm_geometry(f"+{max(0, x)}+{y}")

    def _hide(self, _=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None



class LocationPicker(ctk.CTkToplevel):
    def __init__(self, app, locations, selected, on_done):
        super().__init__(app)
        self.app, self.on_done = app, on_done
        self.selected = set(selected)
        self.region = "All"
        self.item_keys = {}
        self.country_items = set()
        self._flag_imgs = []
        self._all_expanded = False
        # Starred servers live on the app (they outlive this dialog). Only the server part is used here:
        # the picker filters locations, it has no protocol or port to show.
        self.favourites = app.starred_keys() | set(getattr(app, "client_favs", set()))

        self.title(host.vis(host.t("choose_locations")))
        host.place_dialog(self, app, 600, 720, top=34)
        self.minsize(480, 540)
        tinter = getattr(host, "tint_titlebar", None)
        if callable(tinter):
            tinter(self)
            self.after(240, lambda: self.winfo_exists() and tinter(self))

        head = host.frame(self)
        head.pack(fill="x", padx=22, pady=(18, 0))
        title_row = host.frame(head)
        title_row.pack(fill="x")
        host.label(title_row, host.t("choose_locations"), 18, bold=True).pack(side=host.start())
        self.btn_update = host.ghost_button(title_row, host.t("update_list"), app.update_locations,
                                       width=app.text_width(host.t("updating"), host.sans(12)) + 28, height=30)
        self.btn_update.pack(side=host.end())
        Tooltip(self.btn_update, host.t("update_tip"))
        host.label(head, host.t("picker_hint"), 11, host.MUTED, wraplength=500).pack(anchor=host.a_start(), fill="x", pady=(2, 0))

        self.entry = host.entry(self, height=40, size=13, placeholder_text=host.t("search_locations"))
        self.entry.pack(fill="x", padx=22, pady=(14, 0))
        self.entry.bind("<KeyRelease>", self._on_search)
        self.entry.bind("<Down>", lambda _e: self._focus_tree())
        self.entry.bind("<Return>", lambda _e: self.done())

        # --- filters: free-only and favourites-only. Both are view filters; they never change the
        # selection, so ticking one and then unticking it brings the full list back untouched.
        filters = host.frame(self)
        filters.pack(fill="x", padx=22, pady=(8, 0))
        # Free servers are no longer a user-facing filter: the account type is detected from
        # the client and paid servers are skipped only where the account cannot use them.
        self.var_fav = host.ctk.BooleanVar(value=app.last_settings.get("show_favourites", False))
        for var, text, key in ((self.var_fav, host.t("filter_favourites"), "show_favourites"),):
            cb = host.ctk.CTkCheckBox(filters, text=text, variable=var, font=host.sans(12), checkbox_width=18,
                                 checkbox_height=18, corner_radius=4, border_width=2,
                                 fg_color=host.ACCENT, hover_color=host.ACCENT_HOVER,
                                 border_color=host.DIM, checkmark_color=host.ON_ACCENT,
                                 text_color=host.TEXT_2, command=lambda k=key: self._on_filter(k))
            cb.pack(side=host.start(), padx=host.pads(0, 14))
        self.btn_fav = host.ghost_button(filters, host.t("refresh_favourites"), self.refresh_favourites,
                                    width=app.text_width(host.t("refresh_favourites"), host.sans(12)) + 28, height=28)
        self.btn_fav.pack(side=host.end())
        self.btn_expand = host.ghost_button(
            filters, host.t("expand_all"), self.toggle_expand_all,
            width=max(96, app.text_width(host.t("collapse_all"), host.sans(11)) + 26), height=28,
            font=host.sans(11),
        )
        self.btn_expand.pack(side=host.end(), padx=host.pads(0, 6))

        self.chips = host.frame(self)
        self.chips.pack(fill="x", padx=22, pady=(10, 0))
        self.region_buttons = {}

        box = host.card(self, corner_radius=12)
        box.pack(fill="both", expand=True, padx=22, pady=(8, 0))
        box.grid_columnconfigure(host.gcol(0, 2), weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.tree = host.ttk.Treeview(box, columns=("sel",), show="tree", style="Pick.Treeview",
                                 selectmode="extended")
        self.tree.column("#0", width=380, stretch=True, anchor=host.a_start())
        self.tree.column("sel", width=88 if host.i18n.RTL else 108, anchor="e", stretch=False)
        self.tree.tag_configure("country", font=host.sans(11, True))
        self.tree.tag_configure("server", font=host.sans(10), foreground=host.TEXT_2)
        self.tree.tag_configure("server_alt", font=host.sans(10), foreground=host.TEXT_2, background=host.ROW_ALT)
        self.tree.tag_configure("on", foreground=host.ACCENT)
        self.tree.tag_configure("empty", foreground=host.MUTED)
        sb = host.ctk.CTkScrollbar(box, command=self.tree.yview, button_color=host.BORDER_2, button_hover_color=host.HOVER)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=host.gcol(0, 2), sticky="nsew", padx=host.pads(8, 0), pady=8)
        sb.grid(row=0, column=host.gcol(1, 2), sticky="ns", padx=host.pads(0, 4), pady=8)
        # focus_set is bound FIRST and _on_click second. Tk stops a binding sequence at the first
        # handler that returns "break", and _on_click always does: with the orders swapped the click
        # never gave the tree the keyboard, so <space> and <Control-a> were dead until a second click.
        self.tree.bind("<Button-1>", lambda _e: self.tree.focus_set())
        self.tree.bind("<Button-1>", self._on_click, add="+")
        self.tree.bind("<Double-1>", lambda _e: "break")
        self.tree.bind("<space>", lambda _e: self._toggle_focused())
        self.tree.bind("<Return>", lambda _e: self.done())
        self.tree.bind("<Control-a>", lambda _e: self.select_all_shown())
        self.tree.bind("<Control-A>", lambda _e: self.select_all_shown())
        # On the dialog too, but it must not steal Ctrl+A from the search box: in an entry the key
        # means "select the text I typed", not "select every server in the list".
        self.bind("<Control-a>", self._on_ctrl_a)
        self.bind("<Control-A>", self._on_ctrl_a)
        self.bind("<KeyPress>", self._on_ctrl_a, add="+")   # layout-independent
        if getattr(host, "IS_LINUX", False):
            self.tree.bind("<Button-3>", lambda _e: "break")
            self.tree.bind("<ButtonRelease-3>", self._on_right_click)
        else:
            self.tree.bind("<Button-3>", self._on_right_click)
        if host.platform.system() == "Darwin":
            self.tree.bind("<Button-2>", self._on_right_click)

        count_pill = host.ctk.CTkFrame(
            self, fg_color=host.INPUT, corner_radius=8, border_width=1, border_color=host.BORDER, height=34
        )
        count_pill.pack(fill="x", padx=22, pady=(10, 0))
        count_pill.pack_propagate(False)
        self.lbl_count = host.label(count_pill, "", 11, host.TEXT_2)
        self.lbl_count.pack(anchor=host.a_start(), padx=12, pady=6)
        foot = host.frame(self)
        foot.pack(fill="x", padx=22, pady=(10, 18))
        host.ghost_button(foot, host.t("select_shown"), self.select_shown,
                     width=app.text_width(host.t("select_shown"), host.sans(12)) + 28, height=36).pack(side=host.start())
        host.ghost_button(foot, host.t("clear"), self.clear, width=70, height=36).pack(side=host.start(), padx=host.pads(6, 0))
        host.primary_button(foot, host.t("done"), self.done, width=100, height=36).pack(side=host.end())
        host.ghost_button(foot, host.t("cancel"), self.close, width=80, height=36).pack(side=host.end(), padx=host.pads(0, 8))

        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(200, lambda: self.winfo_exists() and self.entry.winfo_exists() and self.entry.focus_set())
        self.set_locations(locations)

    def set_locations(self, locations):
        """(Re)loads the server list, e.g. after it was downloaded again."""
        self.total = len(locations)
        self.by_country = {}
        for l in sorted(locations, key=lambda l: (l["country"].lower(), l["city"].lower(), l["location"].lower())):
            self.by_country.setdefault(l["country"], []).append(l)
        self.selected &= {host.loc_key(l) for l in locations}

        for w in self.chips.winfo_children():
            w.destroy()
        self.region_buttons = {}
        regions = ["All"] + sorted({l["continent"] for l in locations})
        if any(l["country"].startswith("US ") for l in locations):
            regions.append("USA")
        line = None
        for i, region in enumerate(regions):
            if i % 5 == 0:
                line = host.frame(self.chips)
                line.pack(fill="x", pady=(0, 5))
            name = host.i18n.region_name(region)
            b = host.ctk.CTkButton(line, text=name, height=25, width=self.app.text_width(name, host.sans(11)) + 22,
                              corner_radius=12, border_width=1, font=host.sans(11), hover_color=host.HOVER,
                              command=lambda r=region: self.set_region(r))
            b.pack(side=host.start(), padx=host.pads(0, 5))
            self.region_buttons[region] = b
        self.set_region(self.region if self.region in self.region_buttons else "All")

    # -- data --
    def _matches(self):
        tokens = self.entry.get().lower().split()
        out = []
        for country, locs in self.by_country.items():
            locs = [l for l in locs if host.matches_region(l, self.region)]
            if self.var_fav.get():
                locs = [l for l in locs if host.loc_key(l) in self.favourites]
            if not locs:
                continue
            if tokens:
                country_hay = f"{country} {locs[0]['continent']} {host.i18n.region_name(locs[0]['continent'])}".lower()
                if not all(tok in country_hay for tok in tokens):
                    locs = [l for l in locs if all(
                        tok in f"{country} {l['continent']} {l['city']} {l['location']}".lower() for tok in tokens)]
            if locs:
                out.append((country, locs))
        return out, bool(tokens)

    def _on_filter(self, key):
        """Persist the tick and re-render. The selection is untouched by design."""
        self.app.config_data.setdefault("last_settings", {})[key] = bool(self.var_fav.get())
        self.render()

    def refresh_favourites(self):
        """Re-read the favourites from the client and re-render."""
        self.btn_fav.configure(state="disabled", text=host.t("updating"))
        self.app.worker.refresh_favourites_async(self.app, self._favourites_loaded)

    def _favourites_loaded(self, favourites, error):
        if not self.winfo_exists():
            return
        self.btn_fav.configure(state="normal", text=host.t("refresh_favourites"))
        if error:
            self.app.toast(host.t("favourites_failed", e=error), "warn")
            return
        self.favourites = set(favourites) | set(self.favourites)
        # Synced servers stay visible in the Starred tab as protocol-less entries; Test Starred is
        # what gives them a route. client_favs is the durable copy of the same set.
        # Merge, not replace: the client reports its own favourites, and a server starred from this
        # dialog (star_selected_servers) is not in that reply. Overwriting dropped it from the durable
        # list, so it vanished from the filter on the next start.
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) | set(favourites)
        have = {(r["country"], r["city"], r["node"]) for r in self.app.starred}
        for key in self.favourites:
            # loc_key() is the only producer of these keys and always has three parts, but a stray
            # value must not take the whole sync down with a ValueError: skip it and say so.
            parts = key.split("|")
            if len(parts) != 3:
                continue
            country, city, node = parts
            if (country, city, node) not in have:
                self.app.starred.append({"city": city, "node": node, "country": country,
                                         "proto": "", "port": 0, "ping": None})
        self.app.save_all_config()
        self.render()
        self.app.render_starred()
        self.app.toast(host.t("favourites_loaded", n=host.num(len(self.favourites))), "success", ms=2200)

    def toggle_expand_all(self):
        self._all_expanded = not self._all_expanded
        for cid in self.country_items:
            try:
                self.tree.item(cid, open=self._all_expanded)
            except Exception:
                pass
        if hasattr(self, "btn_expand"):
            self.btn_expand.configure(text=host.t("collapse_all" if self._all_expanded else "expand_all"))

    # -- rendering --
    def render(self):
        self.tree.delete(*self.tree.get_children())
        self.item_keys.clear()
        self.country_items.clear()
        self._flag_imgs = []
        self._server_row_tags = {}
        matches, searching = self._matches()
        pad = "" if host.i18n.RTL else "  "
        get_flag = getattr(self.app, "get_flag_image", None)
        for country, locs in matches:
            flag_img = ""
            if callable(get_flag):
                try:
                    img = get_flag(country, small=True)
                    if img:
                        self._flag_imgs.append(img)
                        flag_img = img
                except Exception:
                    flag_img = ""
            is_open = bool(searching or self._all_expanded or len(matches) == 1)
            row_text = f"{country}  " if (host.i18n.RTL and flag_img) else f"{pad}{country}"
            cid = self.tree.insert(
                "", "end", text=row_text, image=flag_img, open=is_open, tags=("country",)
            )
            self.country_items.add(cid)
            self.item_keys[cid] = [host.loc_key(l) for l in locs]
            for idx_srv, l in enumerate(locs):
                row_tag = "server_alt" if idx_srv % 2 else "server"
                iid = self.tree.insert(
                    cid, "end", text=f"{pad}{host.loc_name(l['city'], l['location'])}", tags=(row_tag,)
                )
                self.item_keys[iid] = [host.loc_key(l)]
                self._server_row_tags[iid] = row_tag
        if not matches:
            self.tree.insert("", "end", text=f"{pad}{host.vis(host.t('no_match_locations'))}", tags=("empty",))
        self.refresh_marks()

    def refresh_marks(self):
        row_tags = self.__dict__.setdefault("_server_row_tags", {})
        for iid, keys in self.item_keys.items():
            n = sum(k in self.selected for k in keys)
            if iid in self.country_items:
                mark = "◉" if n == len(keys) else "◐" if n else "○"
                count = f"{n}/{len(keys)}" if n else str(len(keys))
                text = f"{mark}  {count}  " if host.i18n.RTL else f"{count:>5}   {mark}  "
                self.tree.item(iid, values=(text,), tags=("country", "on") if n else ("country",))
            else:
                base_tag = row_tags.get(iid, "server")
                mark = "◉" if n else "○"
                self.tree.item(
                    iid, values=(f"{mark}  " if host.i18n.RTL else f"{mark}  ",),
                    tags=(base_tag, "on") if n else (base_tag,),
                )
        n = len(self.selected)
        shown = sum(len(locs) for _, locs in self._matches()[0])
        if self.var_fav.get() or self.entry.get().strip():
            # With a filter active, "199 selected" alone is confusing: say how many of them the
            # filter is actually showing, and when 0 are ticked clarify that Select shown picks them.
            key = "n_shown_selected" if n else "n_shown_none"
            self.lbl_count.configure(text=host.t(key, shown=host.num(shown), n=host.num(n)))
        else:
            self.lbl_count.configure(text=host.t("n_selected", n=host.num(n), total=host.num(self.total)) if n
                                     else host.t("nothing_selected", total=host.num(self.total)))

    def set_region(self, region):
        self.region = region
        for name, b in self.region_buttons.items():
            active = name == region
            b.configure(fg_color=host.ACCENT_SOFT if active else "transparent",
                        border_color=host.ACCENT_LINE if active else host.BORDER_2,
                        text_color=host.TEXT if active else host.TEXT_2)
        self.render()

    # -- interaction --
    def _on_search(self, event):
        if event.keysym in ("Down", "Return", "Escape"):
            return
        self.render()

    def _focus_tree(self):
        children = self.tree.get_children()
        if children:
            self.tree.focus_set()
            self.tree.focus(children[0])
            self.tree.selection_set(children[0])

    def _on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self.item_keys:
            return None
        if "indicator" in self.tree.identify_element(event.x, event.y):
            return None  # let the tree expand/collapse
        if iid in self.country_items and self.tree.identify_column(event.x) == "#0":
            self.tree.item(iid, open=not self.tree.item(iid, "open"))
        else:
            self.toggle(iid)
        self.tree.focus(iid)
        if event.state & 0x0004:      # Ctrl: add/remove this row from the selection
            sel = set(self.tree.selection())
            self.tree.selection_set(tuple(sel ^ {iid}))
        elif event.state & 0x0001:    # Shift: extend from the anchor
            self.tree.selection_add(iid)
            self.tree.see(iid)
        else:
            self.tree.selection_set(iid)
        return "break"

    def _on_right_click(self, event):
        """Star/unstar menu on the selected server rows."""
        iid = self.tree.identify_row(event.y)
        if iid and iid in self.item_keys and iid not in self.tree.selection():
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        menu = host.tk.Menu(self, tearoff=0, bg=host.INPUT, fg=host.TEXT, activebackground=host.SELECTED,
                       activeforeground=host.TEXT, bd=0, font=host.sans(10))
        menu.add_command(label=host.vis(host.t("picker_star")), command=self.star_selected_servers)
        menu.add_command(label=host.vis(host.t("picker_unstar")), command=self.unstar_selected_servers)
        offset = 6 if getattr(host, "IS_LINUX", False) else 0
        try:
            menu.tk_popup(getattr(event, "x_root", 0) + offset,
                          getattr(event, "y_root", 0) + offset)
        finally:
            menu.grab_release()
        return "break"

    VK_A = 65          # the A key on every Windows layout, whatever the layout types for it

    def _on_ctrl_a(self, event):
        """Ctrl+A on the dialog: leave the entry alone, otherwise select every visible server.

        Matched by virtual-key code: under a Persian or Russian keyboard Tk resolves <Control-a>
        against a different character and a keysym binding never fires.
        """
        if event.keycode != self.VK_A or not (event.state & 0x4):
            return None
        # self.entry is a CTkEntry; the widget that reports the key is the inner tkinter.Entry, so
        # an identity check against self.entry never matched and Ctrl+A in the search box selected
        # servers instead of the text.
        if host.is_text_widget(event.widget):
            return None      # let the entry do its own select-all
        self.select_all_shown()
        return "break"

    def select_all_shown(self):
        """Ctrl+A: select every visible server row (countries are containers, so they are skipped)."""
        rows = [iid for iid in self.tree.get_children("")
                for iid in ([iid] + list(self.tree.get_children(iid)))
                if iid in self.item_keys and iid not in self.country_items]
        if rows:
            self.tree.selection_set(tuple(rows))
        return "break"

    def _toggle_focused(self):
        """Space toggles the test checkbox of every selected row, not just the focused one."""
        rows = [iid for iid in self.tree.selection() if iid in self.item_keys]
        if not rows:
            rows = [self.tree.focus()] if self.tree.focus() in self.item_keys else []
        if rows:
            # One decision for the whole selection: if any is unchecked, check them all, else clear.
            uncheck = all(all(k in self.selected for k in self.item_keys[iid]) for iid in rows)
            for iid in rows:
                keys = self.item_keys[iid]
                if uncheck:
                    self.selected.difference_update(keys)
                else:
                    self.selected.update(keys)
            self.refresh_marks()
        return "break"

    def star_selected_servers(self):
        """Add every selected server as a client favourite (no proto/port: it was never tested here)."""
        keys = set()
        for iid in self.tree.selection():
            keys |= self.item_keys.get(iid, set())
        if not keys:
            return
        self.favourites |= keys
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) | keys
        # The Starred tab reads self.app.starred, not client_favs, so a server starred here has to get
        # its routeless entry too - otherwise it shows up in the filter but not in the list, and the two
        # views disagree about what is starred.
        have = {f"{r['country']}|{r['city']}|{r['node']}" for r in self.app.starred}
        for key in keys - have:
            parts = key.split("|")
            if len(parts) != 3:
                continue
            country, city, node = parts
            self.app.starred.append({"city": city, "node": node, "country": country,
                                     "proto": "", "port": 0, "ping": None})
        self.app.save_all_config()
        self.app.render_starred()
        if not self.app.worker_running():
            self.app.update_scope_preview()
        self.render()
        self.app.toast(host.t("favourites_loaded", n=host.num(len(keys))), "success", ms=2200)

    def unstar_selected_servers(self):
        keys = set()
        for iid in self.tree.selection():
            keys |= self.item_keys.get(iid, set())
        if not keys:
            return
        self.favourites -= keys
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) - keys
        # and the matching Starred rows, which is where the same server is actually listed
        self.app.starred = [r for r in self.app.starred
                            if f"{r['country']}|{r['city']}|{r['node']}" not in keys]
        self.app.save_all_config()
        self.app.render_starred()
        if not self.app.worker_running():
            self.app.update_scope_preview()
        self.render()
        self.app.toast(host.t("favourite_removed", name=host.num(len(keys))), "info", ms=2200)

    def toggle(self, iid):
        keys = self.item_keys[iid]
        if all(k in self.selected for k in keys):
            self.selected.difference_update(keys)
        else:
            self.selected.update(keys)
        self.refresh_marks()

    def select_shown(self):
        for iid in self.country_items:
            self.selected.update(self.item_keys[iid])
        self.refresh_marks()

    def clear(self):
        self.selected.clear()
        self.refresh_marks()

    def done(self):
        """Close with the chosen servers.

        Refusing an empty selection here, not only in the caller, because closing the dialog and
        then complaining in a toast leaves the user looking at a picker that shut with nothing
        chosen - and an empty set is indistinguishable from "no selection yet" once it is stored.
        """
        if not self.selected:
            self.app.toast(host.t("picker_needs_one"), "warn", ms=3200)
            return
        self.on_done(set(self.selected))
        self.close()

    def close(self):
        try:
            self.grab_release()
        except host.tk.TclError:
            pass
        self.destroy()


class ModernSelect(ctk.CTkFrame):
    """Compact pill trigger paired with a borderless rounded popover instead of Win95 tk.Menu."""

    _MASK_BG = "#010203"

    def __init__(self, parent, values=(), command=None, width=124, height=28,
                 font=None, dropdown_font=None, corner_radius=6,
                 fg_color=None, hover_color=None, border_width=0, border_color=None,
                 text_color=None, swatches=None, popup_min_width=176,
                 empty_text="", prefer_up=False, show_active_dot=False):
        self._fg = fg_color or host.INPUT
        self._hover = hover_color or host.HOVER
        self._border_col = border_color or host.BORDER_2
        self._text_col = text_color or host.TEXT
        self._font = font or host.sans(11)
        self._drop_font = dropdown_font or self._font
        self._values = list(values)
        self._command = command
        self._swatches = dict(swatches) if swatches else None
        self._popup_min_w = int(popup_min_width)
        self._empty_text = empty_text
        self._prefer_up = bool(prefer_up)
        self._show_dot = bool(show_active_dot and self._swatches)
        self._value = self._values[0] if self._values else ""
        self._popup = None
        self._outside_bind = None
        self._move_bind = None

        super().__init__(
            parent, width=width, height=height, corner_radius=corner_radius,
            fg_color=self._fg, border_width=border_width, border_color=self._border_col,
            cursor="hand2",
        )
        self.pack_propagate(False)

        self._dot = None
        if self._show_dot:
            self._dot = host.ctk.CTkFrame(
                self, width=11, height=11, corner_radius=6, border_width=2,
                fg_color=host.BG, border_color=host.ACCENT, cursor="hand2",
            )
            self._dot.pack(side=start(), padx=pads(8, 2))
        self._lbl = host.ctk.CTkLabel(
            self, text="", font=self._font, text_color=self._text_col,
            anchor=a_start(), fg_color="transparent", cursor="hand2",
        )
        self._lbl.pack(side=start(), fill="x", expand=True, padx=pads(4 if self._show_dot else 10, 4))
        self._arrow = host.ctk.CTkLabel(
            self, text="▾", font=host.sans(10), text_color=host.MUTED,
            fg_color="transparent", cursor="hand2",
        )
        self._arrow.pack(side=end(), padx=pads(0, 8))

        for w in [self] + ([self._dot] if self._dot else []) + [self._lbl, self._arrow]:
            w.bind("<Button-1>", self._toggle_popup, add="+")
            w.bind("<Enter>", lambda _e: self._set_hovered(True), add="+")
            w.bind("<Leave>", lambda _e: self._set_hovered(False), add="+")
        self._sync_display()

    def _set_hovered(self, hovered):
        if self._popup is not None:
            return
        try:
            super().configure(fg_color=self._hover if hovered else self._fg)
        except Exception:
            pass

    def _swatch_pair(self, val):
        raw = self._swatches.get(val, host.ACCENT) if self._swatches else host.ACCENT
        if isinstance(raw, (tuple, list)) and len(raw) >= 2:
            return raw[0], raw[1]
        return raw, raw

    def _sync_display(self):
        self._lbl.configure(text=self._value)
        if self._dot is not None and self._swatches:
            fill, ring = self._swatch_pair(self._value)
            self._dot.configure(fg_color=fill, border_color=ring)

    def get(self):
        return self._value

    def set(self, value):
        self._value = str(value)
        self._sync_display()

    def configure(self, require_redraw=False, **kw):
        if "values" in kw:
            self._values = list(kw.pop("values") or ())
        if "swatches" in kw:
            sw = kw.pop("swatches")
            self._swatches = dict(sw) if sw else None
            self._sync_display()
        if "command" in kw:
            self._command = kw.pop("command")
        if "fg_color" in kw:
            self._fg = kw["fg_color"]
        if kw:
            return super().configure(require_redraw=require_redraw, **kw)
        return None

    def _toggle_popup(self, _event=None):
        if self._popup is not None:
            self.close_popup()
        else:
            self._open_popup()
        return "break"

    def _open_popup(self):
        self.close_popup()
        pop = host.tk.Toplevel(self)
        pop.wm_overrideredirect(True)
        pop.attributes("-topmost", True)
        transparent = False
        if getattr(host, "IS_WINDOWS", False):
            try:
                pop.configure(bg=self._MASK_BG)
                pop.attributes("-transparentcolor", self._MASK_BG)
                transparent = True
            except host.tk.TclError:
                pop.configure(bg=host.BORDER_2)
        else:
            pop.configure(bg=host.BORDER_2)

        card_bg_wrap = self._MASK_BG if transparent else host.BORDER_2
        box = host.ctk.CTkFrame(
            pop, fg_color=host.CARD, bg_color=card_bg_wrap,
            corner_radius=10, border_width=1, border_color=host.ACCENT_LINE,
        )
        box.pack(fill="both", expand=True)
        inner = host.ctk.CTkFrame(box, fg_color="transparent", corner_radius=0)
        inner.pack(fill="both", expand=True, padx=6, pady=6)

        if not self._values:
            host.ctk.CTkLabel(
                inner, text=self._empty_text or "–", font=self._drop_font,
                text_color=host.MUTED, anchor=a_start(), padx=8, pady=6,
            ).pack(fill="x")
        else:
            for val in self._values:
                selected = val == self._value
                row = host.ctk.CTkFrame(
                    inner, height=30, corner_radius=7, cursor="hand2",
                    fg_color=host.ACCENT_SOFT if selected else "transparent",
                    border_width=1 if selected else 0,
                    border_color=host.ACCENT_LINE if selected else host.CARD,
                )
                row.pack(fill="x", pady=1)
                row.pack_propagate(False)
                parts = [row]
                if self._swatches:
                    fill, ring = self._swatch_pair(val)
                    dot = host.ctk.CTkFrame(
                        row, width=12, height=12, corner_radius=6, border_width=2,
                        fg_color=fill, border_color=ring, cursor="hand2",
                    )
                    dot.pack(side=start(), padx=pads(10, 8))
                    parts.append(dot)
                txt = host.ctk.CTkLabel(
                    row, text=val, font=self._drop_font, anchor=a_start(),
                    text_color=host.TEXT if selected else host.TEXT_2,
                    fg_color="transparent", cursor="hand2",
                )
                txt.pack(side=start(), fill="x", expand=True,
                         padx=pads(0 if self._swatches else 8, 8))
                parts.append(txt)
                if selected:
                    chk = host.ctk.CTkLabel(
                        row, text="✓", font=host.sans(11, True),
                        text_color=host.ACCENT, fg_color="transparent", cursor="hand2",
                    )
                    chk.pack(side=end(), padx=pads(4, 8))
                    parts.append(chk)

                def on_pick(_e=None, chosen=val):
                    self.close_popup()
                    self.set(chosen)
                    if self._command is not None:
                        self._command(chosen)

                def on_enter(_e=None, r=row, is_sel=selected):
                    if not is_sel:
                        r.configure(fg_color=host.HOVER)

                def on_leave(_e=None, r=row, is_sel=selected):
                    if not is_sel:
                        r.configure(fg_color="transparent")

                for widget in parts:
                    widget.bind("<Button-1>", on_pick, add="+")
                    widget.bind("<Enter>", on_enter, add="+")
                    widget.bind("<Leave>", on_leave, add="+")

        pop.update_idletasks()
        scale = getattr(host, "SCALE", 1.0)
        pw = max(self.winfo_width(), int(round(self._popup_min_w * scale)), pop.winfo_reqwidth() + 8)
        ph = pop.winfo_reqheight()
        scr_w, scr_h = pop.winfo_screenwidth(), pop.winfo_screenheight()
        rx, ry = self.winfo_rootx(), self.winfo_rooty()
        rw, rh = self.winfo_width(), self.winfo_height()
        if host.i18n.RTL:
            px = rx + rw - pw
        else:
            px = rx if (rx + pw <= scr_w - 8) else (rx + rw - pw)
        px = max(8, min(scr_w - pw - 8, px))

        has_below = (ry + rh + 6 + ph) <= (scr_h - 12)
        has_above = (ry - 6 - ph) >= 8
        if (self._prefer_up and has_above) or (not has_below and has_above):
            py = ry - ph - 6
        else:
            py = min(scr_h - ph - 8, ry + rh + 6)
        pop.wm_geometry(f"{pw}x{ph}+{px}+{py}")
        self._popup = pop
        self._arrow.configure(text="▴")
        pop.bind("<Escape>", lambda _e: self.close_popup(), add="+")
        top = self.winfo_toplevel()
        self._top_geom = (
            top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height(),
        )
        self._outside_bind = top.bind("<Button-1>", self._on_top_click, add="+")
        self._move_bind = top.bind("<Configure>", self._on_top_configure, add="+")

    def _on_top_configure(self, event):
        try:
            top = self.winfo_toplevel()
            if event.widget is not top:
                return
            cur = (top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height())
            if cur == getattr(self, "_top_geom", None):
                return
            self.close_popup()
        except Exception:
            self.close_popup()

    def _on_top_click(self, event):
        pop = self._popup
        if pop is None:
            return
        try:
            rx, ry = event.x_root, event.y_root
            px0, py0 = pop.winfo_rootx(), pop.winfo_rooty()
            px1, py1 = px0 + pop.winfo_width(), py0 + pop.winfo_height()
            tx0, ty0 = self.winfo_rootx(), self.winfo_rooty()
            tx1, ty1 = tx0 + self.winfo_width(), ty0 + self.winfo_height()
        except Exception:
            self.close_popup()
            return
        if not ((px0 <= rx <= px1 and py0 <= ry <= py1) or (tx0 <= rx <= tx1 and ty0 <= ry <= ty1)):
            self.close_popup()

    def close_popup(self):
        top = None
        try:
            top = self.winfo_toplevel()
        except Exception:
            pass
        if top is not None:
            for seq, bid_attr in (("<Button-1>", "_outside_bind"), ("<Configure>", "_move_bind")):
                bid = getattr(self, bid_attr, None)
                if bid:
                    try:
                        top.unbind(seq, bid)
                    except Exception:
                        pass
                setattr(self, bid_attr, None)
        pop = self._popup
        self._popup = None
        if pop is not None:
            try:
                pop.destroy()
            except Exception:
                pass
        try:
            self._arrow.configure(text="▾")
            super().configure(fg_color=self._fg)
        except Exception:
            pass
