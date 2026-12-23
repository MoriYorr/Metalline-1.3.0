"""Единая палитра и стили настольной производственной лаборатории."""
# Цвета и оформление виджетов Tkinter. apply_theme применяет общие стили к окну.

import tkinter as tk
from tkinter import ttk

# Основной фон окна.
BG = "#0b1220"
# Фон панелей.
PANEL = "#101e30"
# Фон элементов управления.
SURFACE = "#17283d"
# Цвет границ.
BORDER = "#293f57"
# Основной цвет текста.
INK = "#edf4fb"
# Цвет второстепенного текста.
MUTED = "#93a9be"
# Акцентный цвет и цвет обработки.
TEAL = "#36d6b0"
# Цвет ожидания передачи.
ORANGE = "#f8ac62"
# Дополнительный цвет схемы.
BLUE = "#6aaeff"
# Цвет ошибки или недоступности.
RED = "#fb7890"


# Один набор цветов применяется к стандартным элементам окна.
# Настраивает общие цвета, шрифты и состояния виджетов Tkinter.
def apply_theme(root: tk.Tk) -> None:
    """Настроить предсказуемый тёмный стиль стандартных виджетов Tk."""
    root.configure(background=BG)
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", INK)
    root.option_add("*TCombobox*Listbox.selectBackground", BORDER)
    # Через объект стилей задаём внешний вид стандартных элементов Tk.
    style = ttk.Style(root)
    # Выбираем тему, настройки которой затем переопределяем.
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=INK,
                    font=("Segoe UI", 10), bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER,
                    troughcolor=PANEL, focuscolor=TEAL)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=PANEL)
    style.configure("TLabel", background=BG, foreground=INK)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Title.TLabel", font=("Segoe UI", 21, "bold"))
    style.configure("Heading.TLabel", font=("Segoe UI", 13, "bold"))
    style.configure("Error.TLabel", foreground=RED)
    style.configure("TButton", background=SURFACE, foreground=INK,
                    padding=(14, 9), relief="flat", borderwidth=0)
    style.map("TButton", background=[("active", BORDER)],
              foreground=[("disabled", "#526980")])
    style.configure("Accent.TButton", background=TEAL, foreground=BG,
                    font=("Segoe UI", 10, "bold"))
    style.map("Accent.TButton", background=[("active", "#68e7c8"),
                                             ("disabled", "#224e4c")],
              foreground=[("disabled", MUTED)])
    style.configure("TEntry", fieldbackground=SURFACE, foreground=INK,
                    insertcolor=INK, padding=7)
    # Цвет поля меняется при ошибке ввода или блокировке.
    style.map("TEntry", fieldbackground=[("invalid", "#4a2835"),
                                          ("disabled", PANEL)],
              foreground=[("disabled", MUTED)])
    style.configure("TSpinbox", fieldbackground=SURFACE, foreground=INK,
                    arrowcolor=MUTED, padding=6)
    style.configure("TCombobox", fieldbackground=SURFACE, foreground=INK,
                    arrowcolor=TEAL, padding=6)
    style.map("TCombobox", fieldbackground=[("readonly", SURFACE)],
              foreground=[("readonly", INK)])
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=BG, foreground=MUTED,
                    padding=(22, 12), borderwidth=0)
    # Цвет вкладки зависит от выбора и наведения.
    style.map("TNotebook.Tab", background=[("selected", PANEL),
                                           ("active", SURFACE)],
              foreground=[("selected", TEAL), ("active", INK)])
    style.configure("TLabelframe", background=BG, bordercolor=BORDER,
                    relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", foreground=INK, background=BG,
                    font=("Segoe UI", 11, "bold"))
    style.configure("TCheckbutton", foreground=INK, background=BG,
                    indicatorbackground=SURFACE, indicatorforeground=TEAL)
    style.map("TCheckbutton", background=[("active", BG)])
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                    foreground=INK, rowheight=34, borderwidth=0)
    style.configure("Treeview.Heading", background=SURFACE,
                    foreground=MUTED, padding=8, relief="flat")
    style.map("Treeview", background=[("selected", "#234a57")],
              foreground=[("selected", INK)])
    style.configure("Horizontal.TScale", background=TEAL,
                    troughcolor=SURFACE, borderwidth=0,
                    lightcolor=TEAL, darkcolor=TEAL, bordercolor=BG,
                    sliderlength=18, gripcount=0)
    style.configure("TScrollbar", background=BORDER, troughcolor=BG,
                    arrowcolor=MUTED, borderwidth=0)
    for orientation in ("Vertical", "Horizontal"):
        style.configure(
            f"{orientation}.TScrollbar", background=SURFACE,
            troughcolor=BG, arrowcolor=MUTED, bordercolor=BG,
            lightcolor=BG, darkcolor=BG, borderwidth=0,
            arrowsize=11,
        )
        style.map(f"{orientation}.TScrollbar",
                  background=[("active", BORDER)])
    style.configure("TSeparator", background=BORDER)
