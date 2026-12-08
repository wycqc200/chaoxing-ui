# -*- coding: utf-8 -*-
"""现代化 UI 组件层：全部基于 tk.Canvas / tk.Frame 自绘，不依赖 ttk 主题。

提供：圆角卡片、按钮、复选框（✓）、开关、胶囊标签、进度条、输入框、标签页、滚动区、侧栏行。
"""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

# ------------------------------------------------------------------ 调色板
BG = "#f5f6fa"
SURFACE = "#ffffff"
SURFACE_ALT = "#f8fafc"
SIDEBAR = "#0f172a"
SIDEBAR_HOVER = "#1e293b"
SIDEBAR_ACTIVE = "#312e81"
SIDEBAR_TEXT = "#cbd5e1"
SIDEBAR_MUTED = "#64748b"
BORDER = "#e5e7eb"
BORDER_STRONG = "#cbd5e1"
TEXT = "#0f172a"
TEXT_MUTED = "#64748b"
TEXT_FAINT = "#94a3b8"
PRIMARY = "#4f46e5"
PRIMARY_HOVER = "#4338ca"
PRIMARY_SOFT = "#eef2ff"
SUCCESS = "#16a34a"
SUCCESS_SOFT = "#ecfdf5"
WARN = "#d97706"
WARN_SOFT = "#fffbeb"
DANGER = "#dc2626"
DANGER_SOFT = "#fef2f2"
INFO = "#2563eb"
INFO_SOFT = "#eff6ff"
NEUTRAL = "#94a3b8"
NEUTRAL_SOFT = "#f1f5f9"

FAMILY = "Microsoft YaHei UI"
FONT = (FAMILY, 9)
FONT_SM = (FAMILY, 8)
FONT_LG = (FAMILY, 11, "bold")
FONT_XL = (FAMILY, 17, "bold")
FONT_MONO = ("Consolas", 9)

_measure_root = None


def enable_dpi_awareness():
    """让窗口在高 DPI 屏幕下按物理像素渲染，避免发虚（必须在 Tk() 之前调用）。"""
    import os
    if os.name != "nt":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor v2
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def measure(text, font=FONT):
    global _measure_root
    try:
        return tkfont.Font(font=font).measure(text)
    except Exception:
        if _measure_root is None:
            _measure_root = tk.Tk()
            _measure_root.withdraw()
        return tkfont.Font(root=_measure_root, font=font).measure(text)


def dpi_scale(widget):
    """当前窗口的 DPI 缩放比例（96dpi = 1.0）。"""
    try:
        return max(1.0, widget.winfo_fpixels("1i") / 96.0)
    except Exception:
        return 1.0


def scaled(widget, value):
    return int(round(value * dpi_scale(widget)))


def round_rect(canvas, x1, y1, x2, y2, radius=10, **kwargs):
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def _bg_of(widget, fallback):
    try:
        return widget.cget("bg") or fallback
    except tk.TclError:
        return fallback


def label(master, text, font=FONT, fg=TEXT, bg=None, **kwargs):
    return tk.Label(master, text=text, font=font, fg=fg,
                    bg=bg or _bg_of(master, BG), **kwargs)


# ------------------------------------------------------------------ 卡片
class Surface(tk.Canvas):
    """圆角卡片：内部 body 放任意控件；高度默认跟随内容。"""

    def __init__(self, master, bg=SURFACE, radius=14, padding=(16, 14),
                 border=BORDER, outer=None, height=None, width=1, autosize=False,
                 stretch=False, **kwargs):
        self._outer = outer or _bg_of(master, BG)
        super().__init__(master, bg=self._outer, highlightthickness=0, bd=0,
                         width=width, height=height or 1, **kwargs)
        self._bg = bg
        self._radius = radius
        self._padding = padding
        self._border = border
        self._autosize = autosize
        self._stretch = stretch
        self.body = tk.Frame(self, bg=bg)
        self._win = self.create_window(padding[0], padding[1], window=self.body, anchor="nw")
        self.bind("<Configure>", self._on_configure)

    def fit_content(self, extra=0):
        """按内部内容高度设定卡片高度（用于放进滚动区的卡片）。"""
        self.body.update_idletasks()
        height = self.body.winfo_reqheight() + self._padding[1] * 2 + extra
        self.configure(height=max(1, height))
        return height

    def _on_configure(self, event):
        self.delete("card")
        round_rect(self, 0, 0, event.width - 1, event.height - 1, self._radius,
                   fill=self._bg, outline=self._border or self._bg, tags="card")
        self.tag_lower("card")
        pad_x, pad_y = self._padding
        inner_width = max(1, event.width - pad_x * 2)
        if self._stretch:
            self.itemconfigure(self._win, width=inner_width,
                               height=max(1, event.height - pad_y * 2))
        else:
            self.itemconfigure(self._win, width=inner_width)
        self.coords(self._win, pad_x, pad_y)


# ------------------------------------------------------------------ 按钮
class Btn(tk.Canvas):
    VARIANTS = {
        "primary": (PRIMARY, PRIMARY_HOVER, "#ffffff"),
        "secondary": (SURFACE, SURFACE_ALT, TEXT),
        "ghost": (None, NEUTRAL_SOFT, TEXT),
        "danger": (DANGER, "#b91c1c", "#ffffff"),
        "soft": (PRIMARY_SOFT, "#e0e7ff", PRIMARY),
        "sidebar": (SIDEBAR, SIDEBAR_HOVER, SIDEBAR_TEXT),
    }

    def __init__(self, master, text, command=None, kind="secondary", height=34,
                 radius=10, padx=16, font=FONT, outer=None, width=None):
        self._fill, self._hover, self._fg = self.VARIANTS.get(kind, self.VARIANTS["secondary"])
        self._outer = outer or _bg_of(master, BG)
        self._fill = self._fill or self._outer
        total = width or (measure(text, font) + padx * 2)
        super().__init__(master, width=total, height=height, bg=self._outer,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._radius = radius
        self._height = height
        self._font = font
        self._enabled = True
        self._inside = False
        self._pressed = False
        self._wpx = total
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _draw(self):
        self.delete("all")
        fill = self._fill
        if not self._enabled:
            fill = NEUTRAL_SOFT
        elif self._pressed or self._inside:
            fill = self._hover
        fg = self._fg if self._enabled else TEXT_FAINT
        round_rect(self, 0, 0, self._wpx - 1, self._height - 1, self._radius,
                   fill=fill, outline=fill)
        self.create_text(self._wpx / 2, self._height / 2 + 1, text=self._text,
                         fill=fg, font=self._font)

    def set_text(self, text):
        self._text = text
        self._wpx = max(self._wpx, measure(text, self._font) + 28)
        self.configure(width=self._wpx)
        self._draw()

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _on_enter(self, _event=None):
        self._inside = True
        self._draw()

    def _on_leave(self, _event=None):
        self._inside = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None):
        if not self._enabled:
            return
        self._pressed = True
        self._draw()

    def _on_release(self, _event=None):
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self._enabled and self._command:
            self._command()


# ------------------------------------------------------------------ 复选框（✓）
class Check(tk.Canvas):
    """自绘复选框：勾选时画 ✓，未选是空心圆角框。"""

    def __init__(self, master, variable=None, text="", command=None, size=18,
                 outer=None, font=FONT, fg=TEXT):
        self._outer = outer or _bg_of(master, SURFACE)
        text_width = measure(text, font) if text else 0
        width = size + (10 + text_width if text else 0)
        super().__init__(master, width=width, height=size + 6, bg=self._outer,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.variable = variable or tk.BooleanVar(value=False)
        self._text = text
        self._font = font
        self._fg = fg
        self._size = size
        self._command = command
        self._draw()
        self.variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda _e: self._draw(hover=True))
        self.bind("<Leave>", lambda _e: self._draw(hover=False))

    def _draw(self, hover=False):
        self.delete("all")
        size = self._size
        checked = bool(self.variable.get())
        if checked:
            round_rect(self, 1, 4, size, size + 3, 5, fill=PRIMARY, outline=PRIMARY)
            self.create_line(5, size / 2 + 4, size * 0.44, size + 0.5, size - 4, 7,
                             fill="#ffffff", width=2, capstyle="round", joinstyle="round")
        else:
            border = PRIMARY if hover else BORDER_STRONG
            round_rect(self, 1, 4, size, size + 3, 5, fill=SURFACE, outline=border)
        if self._text:
            self.create_text(size + 8, (size + 6) / 2, text=self._text, anchor="w",
                             fill=self._fg, font=self._font)

    def _toggle(self, _event=None):
        self.variable.set(not self.variable.get())
        if self._command:
            self._command()


# ------------------------------------------------------------------ 开关
class Switch(tk.Canvas):
    def __init__(self, master, variable=None, command=None, width=42, height=24,
                 outer=None):
        self._outer = outer or _bg_of(master, SURFACE)
        super().__init__(master, width=width, height=height, bg=self._outer,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.variable = variable or tk.BooleanVar(value=False)
        self._command = command
        self._wpx, self._hpx = width, height
        self._pos = 1.0 if self.variable.get() else 0.0
        self._target = self._pos
        self._draw()
        self.bind("<Button-1>", self._toggle)
        self.variable.trace_add("write", lambda *_: self._animate())

    def _draw(self):
        self.delete("all")
        w, h = self._wpx, self._hpx
        on = self._pos > 0.5
        track = PRIMARY if on else "#cbd5e1"
        round_rect(self, 0, 0, w - 1, h - 1, h / 2, fill=track, outline=track)
        pad = 3
        diameter = h - pad * 2
        x = pad + (w - pad * 2 - diameter) * self._pos
        self.create_oval(x, pad, x + diameter, pad + diameter, fill="#ffffff", outline="#ffffff")

    def _animate(self):
        self._target = 1.0 if self.variable.get() else 0.0
        self._step()

    def _step(self):
        diff = self._target - self._pos
        if abs(diff) < 0.05:
            self._pos = self._target
            self._draw()
            return
        self._pos += diff * 0.35
        self._draw()
        self.after(16, self._step)

    def _toggle(self, _event=None):
        self.variable.set(not self.variable.get())
        if self._command:
            self._command()


# ------------------------------------------------------------------ 胶囊标签
class Pill(tk.Canvas):
    COLORS = {
        "success": (SUCCESS_SOFT, SUCCESS),
        "warn": (WARN_SOFT, WARN),
        "danger": (DANGER_SOFT, DANGER),
        "info": (INFO_SOFT, INFO),
        "neutral": (NEUTRAL_SOFT, TEXT_MUTED),
        "primary": (PRIMARY_SOFT, PRIMARY),
    }

    def __init__(self, master, text="", tone="neutral", outer=None, font=FONT_SM,
                 height=22, padx=10):
        self._outer = outer or _bg_of(master, SURFACE)
        super().__init__(master, width=60, height=height, bg=self._outer,
                         highlightthickness=0, bd=0)
        self._font = font
        self._hpx = height
        self._padx = padx
        self._tone = tone
        self._text = text
        self.set(text, tone)

    def set(self, text, tone=None):
        if tone:
            self._tone = tone
        self._text = text
        bg, fg = self.COLORS.get(self._tone, self.COLORS["neutral"])
        width = max(40, measure(text, self._font) + self._padx * 2)
        self.configure(width=width)
        self.delete("all")
        round_rect(self, 0, 0, width - 1, self._hpx - 1, self._hpx / 2, fill=bg, outline=bg)
        self.create_text(width / 2, self._hpx / 2, text=text, fill=fg, font=self._font)


# ------------------------------------------------------------------ 进度条
class Bar(tk.Canvas):
    def __init__(self, master, height=8, outer=None, color=PRIMARY, track="#e5e7eb",
                 width=200):
        self._outer = outer or _bg_of(master, SURFACE)
        super().__init__(master, width=width, height=height, bg=self._outer,
                         highlightthickness=0, bd=0)
        self._hpx = height
        self._color = color
        self._track = track
        self._value = 0.0
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value, color=None):
        self._value = max(0.0, min(1.0, float(value)))
        if color:
            self._color = color
        self._draw()

    def _draw(self):
        self.delete("all")
        w = max(1, self.winfo_width())
        h = self._hpx
        round_rect(self, 0, 0, w, h, h / 2, fill=self._track, outline=self._track)
        if self._value > 0:
            filled = max(h, w * self._value)
            round_rect(self, 0, 0, filled, h, h / 2, fill=self._color, outline=self._color)


# ------------------------------------------------------------------ 输入框
class Field(tk.Frame):
    def __init__(self, master, textvariable=None, width=30, show=None, bg=SURFACE,
                 placeholder="", font=FONT):
        super().__init__(master, bg=bg, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=PRIMARY)
        self.entry = tk.Entry(self, textvariable=textvariable, relief="flat", bd=0,
                              bg=bg, fg=TEXT, insertbackground=TEXT, font=font,
                              width=width, show=show or "")
        self.entry.pack(fill="x", padx=8, pady=6)
        self.entry.bind("<FocusIn>", lambda _e: self.configure(highlightbackground=PRIMARY))
        self.entry.bind("<FocusOut>", lambda _e: self.configure(highlightbackground=BORDER))
        self._placeholder = placeholder

    def get_entry(self):
        return self.entry


# ------------------------------------------------------------------ 标签页
class TabBar(tk.Frame):
    def __init__(self, master, tabs, command=None, bg=BG):
        super().__init__(master, bg=bg)
        self._command = command
        self._buttons = {}
        self._current = None
        self._current_key = None
        for key, text in tabs:
            btn = tk.Canvas(self, width=measure(text, FONT) + 34, height=32, bg=bg,
                            highlightthickness=0, bd=0, cursor="hand2")
            btn.pack(side="left", padx=(0, 6))
            btn.bind("<Button-1>", lambda _e, k=key: self.select(k))
            btn._label = text
            self._buttons[key] = btn
            self._paint(btn, selected=False)
        if tabs:
            self.select(tabs[0][0], notify=False)

    def _paint(self, btn, selected, hover=False):
        btn.delete("all")
        w = int(btn.cget("width"))
        h = int(btn.cget("height"))
        if selected:
            round_rect(btn, 0, 0, w, h, 9, fill=SURFACE, outline=SURFACE)
            fg = TEXT
        elif hover:
            round_rect(btn, 0, 0, w, h, 9, fill=NEUTRAL_SOFT, outline=NEUTRAL_SOFT)
            fg = TEXT
        else:
            fg = TEXT_MUTED
        btn.create_text(w / 2, h / 2, text=btn._label, fill=fg,
                        font=(FAMILY, 9, "bold" if selected else "normal"))
        btn.bind("<Enter>", lambda _e, b=btn: self._paint(b, b is self._current, hover=True))
        btn.bind("<Leave>", lambda _e, b=btn: self._paint(b, b is self._current))

    def select(self, key, notify=True):
        if key not in self._buttons:
            return
        for button_key, btn in self._buttons.items():
            self._paint(btn, selected=(button_key == key))
        self._current = self._buttons[key]
        self._current_key = key
        if notify and self._command:
            self._command(key)

    def current(self):
        return self._current_key


# ------------------------------------------------------------------ 滚动区
class ScrollArea(tk.Frame):
    def __init__(self, master, bg=BG, **kwargs):
        super().__init__(master, bg=bg, **kwargs)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, width=1, height=1)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.bind("<Configure>", self._on_configure)
        self.body.bind("<Configure>", self._on_body)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_body(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._draw_thumb()

    def _on_configure(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        self._draw_thumb()

    def _draw_thumb(self):
        self.canvas.delete("thumb")
        total = self.body.winfo_height()
        view = self.canvas.winfo_height()
        if total <= view or total <= 0 or view <= 0:
            return
        first, last = self.canvas.yview()
        top = first * view
        bottom = last * view
        width = self.canvas.winfo_width()
        self.canvas.create_rectangle(width - 6, top + 2, width - 2,
                                     max(bottom - 2, top + 14),
                                     fill="#cbd5e1", outline="", tags="thumb")
        self.canvas.tag_raise("thumb")

    def _bind_wheel(self, _event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _event=None):
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        self._draw_thumb()

    def scroll_to_top(self):
        self.canvas.yview_moveto(0)


# ------------------------------------------------------------------ 侧栏任务行
class NavRow(tk.Frame):
    def __init__(self, master, title, subtitle="", tag="", command=None):
        super().__init__(master, bg=SIDEBAR, cursor="hand2")
        self._command = command
        self._selected = False
        self._left = tk.Frame(self, bg=SIDEBAR, width=3)
        self._left.pack(side="left", fill="y")
        inner = tk.Frame(self, bg=SIDEBAR, padx=10, pady=8)
        inner.pack(side="left", fill="both", expand=True)
        self.title_label = tk.Label(inner, text=title, bg=SIDEBAR, fg=SIDEBAR_TEXT,
                                    font=(FAMILY, 9, "bold"), anchor="w", justify="left")
        self.title_label.pack(anchor="w")
        self.sub_label = tk.Label(inner, text=subtitle, bg=SIDEBAR, fg=SIDEBAR_MUTED,
                                  font=FONT_SM, anchor="w", justify="left")
        self.sub_label.pack(anchor="w")
        for widget in (self, inner, self.title_label, self.sub_label, self._left):
            widget.bind("<Button-1>", self._click)
            widget.bind("<Enter>", lambda _e: self._paint(hover=True))
            widget.bind("<Leave>", lambda _e: self._paint(hover=False))

    def _click(self, event=None):
        if not self._command:
            return
        try:
            self._command(event)
        except TypeError:
            self._command()

    def set_selected(self, selected):
        self._selected = bool(selected)
        self._paint()

    def set_content(self, title, subtitle, tag=""):
        self.title_label.configure(text=title)
        self.sub_label.configure(text=f"{subtitle}　{tag}".strip())

    def _paint(self, hover=False):
        bg = SIDEBAR_ACTIVE if self._selected else (SIDEBAR_HOVER if hover else SIDEBAR)
        self.configure(bg=bg)
        for child in self.winfo_children():
            child.configure(bg=bg)
            for sub in child.winfo_children():
                try:
                    sub.configure(bg=bg)
                except tk.TclError:
                    pass
        self._left.configure(bg=PRIMARY if self._selected else bg)
        self.title_label.configure(fg="#ffffff" if self._selected else SIDEBAR_TEXT)


# ------------------------------------------------------------------ ttk 拉平
def style_ttk(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        return style
    style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE,
                    foreground=TEXT, rowheight=27, borderwidth=0, relief="flat",
                    font=FONT)
    style.configure("Treeview.Heading", background=SURFACE_ALT, foreground=TEXT_MUTED,
                    relief="flat", borderwidth=0, font=FONT_SM, padding=(8, 6))
    style.map("Treeview.Heading", background=[("active", SURFACE_ALT)])
    style.map("Treeview", background=[("selected", PRIMARY_SOFT)],
              foreground=[("selected", TEXT)])
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE,
                    foreground=TEXT, arrowcolor=TEXT_MUTED, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE)],
              foreground=[("readonly", TEXT)])
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=SURFACE,
                    bordercolor=SURFACE, arrowcolor=TEXT_FAINT, borderwidth=0, width=10)
    style.map("Vertical.TScrollbar", background=[("active", BORDER_STRONG)])
    return style
