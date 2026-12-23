"""Визуальная лаборатория производственной линии и проигрыватель событий."""
# Отображение линии и диаграмм на холстах Tkinter. LineView выбирает снимок по времени и
# рисует оборудование, очереди и показатели.

import tkinter as tk
from tkinter.font import Font
from bisect import bisect_right
from math import cos, sin
from time import monotonic
from tkinter import ttk
from typing import Literal

from .models import TICKS_PER_MINUTE, to_ticks
from .playback import Recording
from .reporting import RunRecord
from .statistics import MachineState
from .theme import (
    BG, BLUE, BORDER, INK, MUTED, ORANGE, PANEL, RED, SURFACE, TEAL,
)

# Цвет каждого состояния оборудования на схеме.
COLORS = {
    MachineState.IDLE: "#8398af",
    MachineState.BUSY: TEAL,
    MachineState.BLOCKED: ORANGE,
    MachineState.DOWN: RED,
}
# Подписи состояний для пользователя.
LABELS = {
    MachineState.IDLE: "Ожидает партию",
    MachineState.BUSY: "Обработка",
    MachineState.BLOCKED: "Ожидает передачи",
    MachineState.DOWN: "Отказ / ремонт",
}


# Сокращает длинную подпись для отображения на схеме.
def short(text: str, limit: int = 27) -> str:
    """Ограничить подпись, сохраняя полное имя в редакторе и отчёте."""
    return text if len(text) <= limit else text[:limit - 1] + "…"


class LineView(ttk.Frame):
    """Проигрыватель точной записи и промышленная схема участка."""

    # Создаёт схему, элементы управления просмотром и область диаграмм.
    def __init__(self, parent: ttk.Frame, charts: ttk.Frame) -> None:
        """Подготовить управляющие элементы, показатели и холсты."""
        super().__init__(parent)
        # Результаты прогонов в том же порядке, что и записи снимков.
        self.records: tuple[RunRecord, ...] = ()
        # Записи снимков, по которым воспроизводится каждый прогон.
        self.recordings: tuple[Recording, ...] = ()
        # Текущая отметка просмотра в тактах.
        self.time = 0
        # Включено ли автоматическое воспроизведение.
        self._playing = False
        # Идентификатор следующего вызова таймера Tk; нужен для отмены.
        self._timer: str | None = None
        # Реальное время предыдущего обновления по монотонным часам.
        self._previous = 0.0
        # Дробный остаток продвижения. Не даёт терять доли такта при каждом обновлении.
        self._fractional_ticks = 0.0
        # Защита от обратного вызова при программном перемещении ползунка.
        self._updating_slider = False
        # Кэш шрифтов по размеру и начертанию для повторного рисования.
        self._fonts: dict[tuple[int, bool], Font] = {}

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(8, 12))
        ttk.Label(top, text="Просмотр").pack(side="left")
        # Выбор прогона для просмотра.
        self.selector = ttk.Combobox(top, state="readonly", width=25)
        self.selector.pack(side="left", padx=10)
        self.selector.bind("<<ComboboxSelected>>", self._select)
        # Кнопка запуска и паузы воспроизведения.
        self.play_button = ttk.Button(
            top, text="▶ Воспроизвести", style="Accent.TButton",
            command=self.toggle,
        )
        self.play_button.pack(side="left", padx=(0, 8))
        # Переход к следующему событию.
        self.step_button = ttk.Button(
            top, text="Следующее событие", command=self.step,
        )
        self.step_button.pack(side="left")
        ttk.Label(top, text="Скорость", style="Muted.TLabel").pack(
            side="left", padx=(20, 8),
        )
        # Множитель скорости воспроизведения модельного времени.
        self.speed = ttk.Combobox(
            top, state="readonly", values=("60", "300", "600", "1200"),
            width=6,
        )
        self.speed.set("600")
        self.speed.pack(side="left")
        ttk.Label(top, text="×", style="Muted.TLabel").pack(side="left")

        row = ttk.Frame(self)
        row.pack(fill="x", pady=(0, 10))
        # Строка текущего и конечного модельного времени.
        self.clock = tk.StringVar(value="0,00 / 0 мин")
        ttk.Label(row, textvariable=self.clock, width=26).pack(side="left")
        # Ползунок выбора момента просмотра.
        self.slider = ttk.Scale(row, from_=0, to=1, command=self._seek)
        self.slider.pack(side="left", fill="x", expand=True)
        self.slider.bind("<ButtonPress-1>", lambda _: self.pause())
        # Строка счётчиков поступления, ожидания и выпуска.
        self.counters = tk.StringVar()
        # Холст сводных показателей.
        self.summary = tk.Canvas(
            self, bg=BG, highlightthickness=0, height=87,
        )
        self.summary.pack(fill="x", pady=(0, 12))
        self.summary.bind("<Configure>", lambda _: self.draw())

        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        # Холст схемы оборудования и очередей.
        self.canvas = tk.Canvas(
            area, bg=BG, highlightthickness=0, height=390,
        )
        vertical = ttk.Scrollbar(
            area, orient="vertical", command=self.canvas.yview,
        )
        vertical.pack(side="right", fill="y")
        horizontal = ttk.Scrollbar(
            self, orient="horizontal", command=self.canvas.xview,
        )
        horizontal.pack(fill="x")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.configure(
            xscrollcommand=horizontal.set, yscrollcommand=vertical.set,
        )
        self.canvas.bind("<Configure>", lambda _: self.draw())
        ttk.Label(
            self, text="Передача между операциями мгновенная. "
                       "Прогресс обработки останавливается на время ремонта.",
            style="Muted.TLabel",
        ).pack(fill="x", pady=(7, 2))

        # Холст графиков результатов.
        self.chart = tk.Canvas(charts, bg=BG, highlightthickness=0)
        self.chart.pack(side="left", fill="both", expand=True)
        self.chart.bind("<Configure>", lambda _: self.draw_charts())
        self.bind("<Destroy>", self._destroyed)
        self.clear()

    # Останавливает просмотр и очищает данные предыдущего расчёта.
    def clear(self) -> None:
        """Остановить просмотр и сбросить данные и положение прокрутки."""
        self.pause()
        self.records = ()
        self.recordings = ()
        self.time = 0
        self.selector.configure(values=())
        self.selector.set("")
        self.slider.configure(to=1)
        self._move_slider(0)
        self.clock.set("0,00 / 0 мин")
        self.counters.set("")
        self.play_button.state(["disabled"])
        self.step_button.state(["disabled"])
        for canvas in (self.canvas, self.chart, self.summary):
            canvas.delete("all")
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
        self.canvas.create_text(
            40, 65, anchor="nw", fill=INK, font=("Segoe UI", 22, "bold"),
            text="Посмотрите, как работает ваш участок",
        )
        self.canvas.create_text(
            40, 122, anchor="nw", fill=MUTED, font=("Segoe UI", 12),
            text="Настройте оборудование в редакторе и нажмите "
                 "«Рассчитать участок».",
        )

    # Принимает результаты и записи, затем выбирает первый сценарий.
    def load(
        self, records: tuple[RunRecord, ...],
        recordings: tuple[Recording, ...],
    ) -> None:
        """Принять законченные прогоны с соответствующими снимками."""
        self.pause()
        self.records = records
        self.recordings = recordings
        self.selector.configure(values=tuple(r.filename for r in records))
        self.selector.current(0)
        self.play_button.state(["!disabled"])
        self.step_button.state(["!disabled"])
        self._select()

    # Останавливает воспроизведение и отменяет запланированный таймер.
    def pause(self) -> None:
        """Приостановить просмотр и отменить таймер."""
        self._playing = False
        if self._timer is not None:
            self.after_cancel(self._timer)
            self._timer = None
        self.play_button.configure(text="▶ Воспроизвести")

    # Запускает или приостанавливает воспроизведение с текущего времени.
    def toggle(self) -> None:
        """Продолжить воспроизведение или поставить его на паузу."""
        if self._playing:
            self.pause()
            return
        if not self.records or self._horizon() == 0:
            return
        # При повторном запуске просмотра возвращаемся к началу.
        if self.time >= self._horizon():
            self.time = 0
            self._move_slider(0)
        self._playing = True
        self.play_button.configure(text="Ⅱ Пауза")
        self._previous = monotonic()
        self._fractional_ticks = 0.0
        self._tick()

    # Переходим к следующему событию из записи, даже если между событиями большой промежуток.
    # Переходит к следующей сохранённой отметке события.
    def step(self) -> None:
        """Перейти к следующей точной событийной отметке."""
        self.pause()
        if self.recordings:
            times = self.recordings[self.selector.current()].times
            # Находим первую отметку строго после текущей, чтобы перейти к следующему событию.
            index = bisect_right(times, self.time)
            if index < len(times):
                self._set_time(times[index])

    # Выбирает снимок для текущего времени и рисует машины, очереди и счётчики.
    def draw(self) -> None:
        """Нарисовать показатели и оборудование по состоянию модели."""
        if not self.records:
            return
        # Индекс выбранного прогона используется и для результатов, и для записи снимков.
        selected = self.selector.current()
        # Берём исходные настройки и итоговые показатели выбранного прогона.
        record = self.records[selected]
        # Берём запись событий того же прогона.
        recording = self.recordings[selected]
        # Берём последний снимок не позже выбранного времени.
        frame = recording.frames[recording.index_at(self.time)]
        # Время после снимка нужно для отображения продвижения обработки между событиями.
        elapsed = self.time - frame.time
        self.clock.set(
            f"{self.time / TICKS_PER_MINUTE:.2f} / "
            f"{float(record.scenario.horizon):g} мин"
        )
        # Считаем партии в очередях и на станках. Партии перед линией учитываются отдельно.
        in_line = sum(m.queued + (m.batch is not None) for m in frame.machines)
        self.counters.set(
            f"Поступило  {frame.arrived}     Перед входом  "
            f"{frame.source_waiting}     В линии  {in_line}     "
            f"Выпущено  {frame.completed} партий / "
            f"{frame.completed * float(record.scenario.batch_mass):g} т"
        )
        self._metrics((
            ("ВЫПУСК", f"{frame.completed}", "партий",
             f"{frame.completed * float(record.scenario.batch_mass):g} т"),
            ("В ЛИНИИ", f"{in_line}", "партий", "на операциях и в буферах"),
            ("ПЕРЕД ВХОДОМ", f"{frame.source_waiting}", "партий",
             "ожидают допуска на участок"),
            ("ПОСТУПИЛО", f"{frame.arrived}", "партий",
             "с начала эксперимента"),
        ))
        canvas = self.canvas
        canvas.delete("all")
        # Число станков определяет количество элементов схемы.
        count = len(frame.machines)
        # Оставляем достаточно места для всех станков, даже если потребуется прокрутка.
        width = max(canvas.winfo_width(), 290 + count * 285)
        canvas.configure(scrollregion=(0, 0, width, 462))
        # Распределяем доступную ширину между операциями.
        pitch = (width - 260) / count
        # Условный цеховой пол помогает читать направление маршрута.
        for y in range(260, 428, 24):
            canvas.create_line(25, y, width - 25, y, fill="#101e30")
        for mesh_x in range(-200, width, 65):
            canvas.create_line(mesh_x, 260, mesh_x + 200, 428, fill="#101e30")
        self._text(57, 175, "СЫРЬЁ", size=9, color=MUTED)
        self._text(57, 213, str(frame.source_waiting), size=28)
        self._text(width - 56, 175, "ПРОДУКЦИЯ", size=9, color=MUTED)
        self._text(width - 56, 213, str(frame.completed), size=28, color=TEAL)
        for index, (machine, config) in enumerate(
            zip(frame.machines, record.scenario.stages)
        ):
            left = 130 + index * pitch
            right = left + pitch - 26
            center = (left + right) / 2
            # Цвет состояния помогает отличить работу, ожидание, блокировку и ремонт.
            color = COLORS[machine.state]
            self._round(canvas, left + 4, 23, right + 4, 398, "#070d17")
            self._round(canvas, left, 18, right, 391, PANEL, BORDER)
            canvas.create_line(
                left - 30, 213, left - 5, 213, arrow="last",
                fill="#4a667e", width=2,
            )
            self._text(
                center, 48,
                self._fit(config.name, right - left - 24, 14, True),
                size=14, bold=True,
            )
            self._round(
                canvas, center - 92, 71, center + 92, 98,
                "#172a3a", color,
            )
            self._text(center, 84, LABELS[machine.state], size=10, color=color)
            self._equipment(
                center, 172, config.name, color, machine.batch,
                machine.state == MachineState.BUSY,
            )
            # Вычисляем долю обработки с учётом времени после последнего снимка.
            progress = machine.progress(elapsed)
            self._text(left + 18, 249, "ГОТОВНОСТЬ", size=8,
                       color=MUTED, anchor="w")
            self._text(right - 18, 249, f"{progress:.0%}", size=11,
                       color=color, anchor="e")
            canvas.create_rectangle(
                left + 18, 267, right - 18, 273, fill=SURFACE, outline="",
            )
            canvas.create_rectangle(
                left + 18, 267, left + 18 + (right - left - 36) * progress,
                273, fill=color, outline="",
            )
            self._text(
                center, 295,
                f"Партия {machine.batch}" if machine.batch else "Свободно",
                size=11,
            )
            canvas.create_line(
                left + 18, 317, right - 18, 317, fill=BORDER,
            )
            self._text(left + 18, 339, "Накопитель", size=10,
                       color=MUTED, anchor="w")
            self._text(right - 18, 339,
                       f"{machine.queued} / {config.buffer_capacity}",
                       size=11, anchor="e")
            # На схеме показываем до десяти мест, чтобы большие накопители не растягивали
            # рисунок.
            slots = min(10, config.buffer_capacity)
            for slot in range(slots):
                x = left + 18 + slot * min(20, (pitch - 68) / 10)
                canvas.create_rectangle(
                    x, 361, x + 14, 372,
                    fill=ORANGE if slot < machine.queued else SURFACE,
                    outline="",
                )
            if not slots:
                self._text(left + 18, 367, "Прямая передача", size=9,
                           color=MUTED, anchor="w")
        canvas.create_line(
            width - 151, 213, width - 90, 213,
            fill="#4a667e", width=2, arrow="last",
        )
        for index, state in enumerate(MachineState):
            x = 32 + index * 239
            canvas.create_oval(
                x, 435, x + 9, 444, fill=COLORS[state], outline="",
            )
            self._text(x + 18, 439, LABELS[state], size=10,
                       color=MUTED, anchor="w")

    # Строит диаграммы выпуска и состояний по итогам расчёта.
    def draw_charts(self) -> None:
        """Показать выпуск, состояния оборудования и сравнение сценариев."""
        canvas = self.chart
        canvas.delete("all")
        if not self.records:
            return
        width = max(760, canvas.winfo_width())
        left, right = 190, width - 55
        record = self.records[self.selector.current()]
        # Длительность выбранного прогона нужна для масштаба оси времени.
        horizon = float(record.scenario.horizon)
        palette = (TEAL, BLUE, ORANGE, "#bd9cfa", RED)
        # Общий максимум задаёт масштаб выпуска для сравнения сценариев.
        ymax = max(1, *(r.result.completed for r in self.records))
        # Общий горизонт задаёт одинаковый масштаб времени для всех сценариев.
        domain = max(1.0, *(float(r.scenario.horizon) for r in self.records))
        self._round(canvas, 8, 10, width - 8, 315, PANEL, BORDER)
        canvas.create_text(
            30, 38, anchor="w", text="Накопленный выпуск",
            font=("Segoe UI", 16, "bold"), fill=INK,
        )
        canvas.create_text(
            right, 38, anchor="e", text="ПАРТИЙ",
            font=("Segoe UI", 9), fill=MUTED,
        )
        top, bottom = 80, 240
        for tick in range(5):
            y = bottom - tick / 4 * (bottom - top)
            canvas.create_line(left, y, right, y, fill=BORDER)
            canvas.create_text(left - 14, y, anchor="e",
                               text=f"{tick * ymax / 4:g}", fill=MUTED)
        for index, item in enumerate(self.records):
            color = palette[index % len(palette)]
            coordinates: list[float] = [left, bottom]
            # Моменты выпуска определяют ступени графика накопленного выпуска.
            exits = item.result.completed_at
            # Для длинного графика берём часть точек, чтобы ускорить отрисовку.
            stride = max(1, len(exits) // 1800)
            # Большие серии прореживаются только на графике. Полный список
            # выпусков остаётся в отчёте и точной записи проигрывателя.
            for number in range(0, len(exits), stride):
                x = left + (right - left) * exits[number] / domain
                coordinates.extend((x, bottom - number / ymax * 160))
                coordinates.extend((x, bottom - (number + 1) / ymax * 160))
            total = float(item.scenario.horizon)
            coordinates.extend((
                left + (right - left) * total / domain,
                bottom - item.result.completed / ymax * 160,
            ))
            canvas.create_line(coordinates, fill=color, width=2)
        for fraction in (0, .25, .5, .75, 1):
            canvas.create_text(
                left + (right - left) * fraction, bottom + 22,
                text=f"{domain * fraction:g} мин", fill=MUTED,
            )
        canvas.create_text(
            30, 291, anchor="w", fill=MUTED,
            text="Цвета сценариев соответствуют итоговой диаграмме ниже.",
        )
        canvas.create_text(
            30, 354, anchor="w",
            text=f"Состояния оборудования · {short(record.filename, 50)}",
            font=("Segoe UI", 15, "bold"), fill=INK,
        )
        canvas.create_text(
            right, 354, anchor="e", text="МИНУТЫ", fill=MUTED,
        )
        y = 392
        for stage in record.result.stages:
            canvas.create_text(
                left - 16, y + 14, anchor="e",
                text=self._fit(stage.name, 156, 10), fill=INK,
            )
            x = float(left)
            # Времена четырёх состояний используются для составной полосы загрузки.
            values = (stage.idle_time, stage.busy_time,
                      stage.blocked_time, stage.down_time)
            for state, value in zip(MachineState, values):
                end = x + (right - left) * value / horizon if horizon else x
                canvas.create_rectangle(
                    x, y, end, y + 28, fill=COLORS[state], outline="",
                )
                if end - x > 58:
                    canvas.create_text((x + end) / 2, y + 14,
                                       text=f"{value:g}", fill=BG)
                x = end
            y += 45
        for index, state in enumerate(MachineState):
            x = 30 + index * 235
            canvas.create_oval(
                x, y + 10, x + 9, y + 19, fill=COLORS[state], outline="",
            )
            canvas.create_text(x + 18, y + 14, anchor="w",
                               text=LABELS[state], fill=MUTED)
        y += 70
        canvas.create_text(
            30, y, anchor="w", text="Выпуск по сценариям",
            font=("Segoe UI", 15, "bold"), fill=INK,
        )
        y += 40
        for index, item in enumerate(self.records):
            color = palette[index % len(palette)]
            canvas.create_text(
                left - 16, y + 14, anchor="e",
                text=self._fit(item.filename, 156, 10), fill=color,
            )
            # Длина полосы пропорциональна числу выпущенных партий.
            end = left + (right - left - 60) * item.result.completed / ymax
            canvas.create_rectangle(
                left, y, end, y + 28, fill=color, outline="",
            )
            canvas.create_text(end + 12, y + 14, anchor="w",
                               text=str(item.result.completed), fill=INK)
            y += 43
        canvas.configure(scrollregion=(0, 0, width, y + 25))

    # Рисует условное оборудование и находящуюся на нём партию.
    def _equipment(
        self, x: float, y: float, name: str, color: str,
        batch: int | None, active: bool,
    ) -> None:
        canvas = self.canvas
        # По названию выбираем условное изображение печи, стана или другого оборудования.
        kind = name.casefold()
        # Объёмные формы — условные обозначения оборудования, привязанные
        # к состоянию модели. Температуру и геометрию проката они не кодируют.
        canvas.create_polygon(
            x - 78, y + 40, x + 66, y + 40, x + 88, y + 27,
            x - 56, y + 27, fill="#314961", outline="#49637b",
        )
        canvas.create_polygon(
            x + 66, y + 40, x + 88, y + 27, x + 88, y + 43,
            x + 66, y + 55, fill="#162538", outline=BORDER,
        )
        if "нагре" in kind or "печь" in kind:
            canvas.create_polygon(
                x - 51, y - 43, x + 39, y - 43, x + 55, y - 58,
                x - 35, y - 58, fill="#425976", outline="#617b96",
            )
            canvas.create_rectangle(
                x - 51, y - 43, x + 39, y + 28,
                fill="#263d57", outline="#617b96", width=2,
            )
            canvas.create_polygon(
                x + 39, y - 43, x + 55, y - 58, x + 55, y + 12,
                x + 39, y + 28, fill="#182b42", outline=BORDER,
            )
            canvas.create_rectangle(
                x - 35, y - 24, x + 24, y + 28,
                fill="#442c2d" if batch else "#0a1322", outline=ORANGE,
            )
            if batch:
                for i in range(4):
                    canvas.create_line(
                        x - 27 + i * 13, y - 17, x - 27 + i * 13, y + 5,
                        fill=ORANGE, width=3,
                    )
        elif "прокат" in kind or "стан" in kind:
            for dx in (-54, 48):
                canvas.create_rectangle(
                    x + dx - 6, y - 50, x + dx + 6, y + 32,
                    fill="#314c68", outline="#6484a3",
                )
            canvas.create_rectangle(
                x - 64, y - 55, x + 58, y - 41,
                fill="#425e7c", outline="#6484a3",
            )
            for cy in (y - 18, y + 18):
                canvas.create_oval(
                    x - 43, cy - 15, x + 39, cy + 15,
                    fill="#385571", outline="#7494ae", width=2,
                )
                canvas.create_line(
                    x - 30, cy - 5, x + 27, cy - 5,
                    fill="#8da8c1", width=2,
                )
        else:
            canvas.create_rectangle(
                x - 65, y - 53, x + 60, y - 42,
                fill="#2a4962", outline=BLUE,
            )
            for dx in (-57, 52):
                canvas.create_rectangle(
                    x + dx, y - 42, x + dx + 5, y + 29,
                    fill="#274258", outline="#46647e",
                )
            for nozzle in range(5):
                nx = x - 44 + nozzle * 21
                canvas.create_line(nx, y - 42, nx, y - 33, fill=BLUE, width=3)
                if active:
                    canvas.create_line(
                        nx, y - 28, nx - 5, y - 13, fill="#57b9db", width=2,
                    )
                    canvas.create_line(
                        nx + 2, y - 8, nx - 2, y + 4,
                        fill="#305c7e", width=2,
                    )
        if batch is not None:
            canvas.create_polygon(
                x - 56, y + 9, x + 44, y + 9, x + 58, y + 1,
                x - 42, y + 1, fill=ORANGE, outline="#ffd09a",
            )
            canvas.create_polygon(
                x - 56, y + 9, x + 44, y + 9, x + 44, y + 20,
                x - 56, y + 20, fill="#c87c42", outline="#e79a5c",
            )
        # Угол вращения роликов зависит от модельного времени только при работе оборудования.
        angle = self.time / TICKS_PER_MINUTE * 2 if active else 0
        for roller in range(6):
            cx = x - 65 + roller * 24
            cy = y + 43
            canvas.create_oval(
                cx - 7, cy - 7, cx + 7, cy + 7,
                fill="#294159", outline="#5c7a93",
            )
            canvas.create_line(
                cx - 4 * cos(angle), cy - 4 * sin(angle),
                cx + 4 * cos(angle), cy + 4 * sin(angle),
                fill=color, width=2,
            )

    # Обновляет карточки числовых показателей.
    def _metrics(self, data: tuple[tuple[str, str, str, str], ...]) -> None:
        canvas = self.summary
        canvas.delete("all")
        width = max(700, canvas.winfo_width())
        pitch = width / len(data)
        for index, (label, value, unit, note) in enumerate(data):
            x = index * pitch
            self._round(canvas, x + 2, 2, x + pitch - 12, 83, PANEL, BORDER)
            canvas.create_text(
                x + 18, 21, anchor="w", text=label, fill=MUTED,
                font=("Segoe UI", 8, "bold"),
            )
            canvas.create_text(
                x + 18, 50, anchor="w", text=value,
                font=("Segoe UI", 23, "bold"),
                fill=TEAL if index == 0 else INK,
            )
            canvas.create_text(
                x + pitch - 30, 48, anchor="e", text=unit, fill=MUTED,
            )
            canvas.create_text(
                x + 18, 72, anchor="w", text=note,
                font=("Segoe UI", 8), fill=MUTED,
            )

    # Рисует прямоугольник со скруглёнными углами на холсте.
    @staticmethod
    def _round(
        canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
        fill: str, outline: str = "",
    ) -> None:
        radius = 12
        points = (
            x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
            x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
            x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
        )
        canvas.create_polygon(
            points, smooth=True, splinesteps=16, fill=fill, outline=outline,
        )

    # Размещает подпись на холсте с выбранным шрифтом и цветом.
    def _text(
        self, x: float, y: float, text: str, *, size: int = 12,
        color: str = INK, bold: bool = False,
        anchor: Literal["center", "w", "e"] = "center",
    ) -> None:
        self.canvas.create_text(
            x, y, text=text, fill=color, anchor=anchor,
            font=("Segoe UI", size, "bold" if bold else "normal"),
        )

    # Подбирает подпись по доступной ширине, чтобы она не выходила за границы.
    def _fit(
        self, text: str, width: float, size: int, bold: bool = False,
    ) -> str:
        # Шрифт зависит от размера и начертания. Повторно используем его при измерении текста.
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = Font(
                root=self.canvas, family="Segoe UI", size=size,
                weight="bold" if bold else "normal",
            )
        font = self._fonts[key]
        if font.measure(text) <= width:
            return text
        low, high = 0, len(text)
        # Двоичным поиском подбираем самый длинный фрагмент подписи, который помещается на
        # холсте.
        while low < high:
            # Проверяем середину диапазона возможной длины подписи.
            middle = (low + high + 1) // 2
            if font.measure(text[:middle] + "…") <= width:
                low = middle
            else:
                high = middle - 1
        return text[:low] + "…"

    # Возвращает горизонт выбранного сценария в тактах.
    def _horizon(self) -> int:
        return to_ticks(self.records[self.selector.current()].scenario.horizon,
                        "horizon")

    # Переключает сценарий, сбрасывает положение просмотра и обновляет диаграммы.
    def _select(self, event: object = None) -> None:
        self.pause()
        self.slider.configure(to=self._horizon() / TICKS_PER_MINUTE)
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self.chart.yview_moveto(0)
        self._set_time(0)
        self.draw_charts()

    # Меняет модельное время, положение ползунка и изображение.
    def _set_time(self, ticks: int) -> None:
        self.time = ticks
        self._move_slider(ticks / TICKS_PER_MINUTE)
        self.draw()

    # Перемещает ползунок с защитой от повторного вызова обработчика.
    def _move_slider(self, minutes: float) -> None:
        # ttk.Scale.set синхронно вызывает command. Защита сохраняет
        # однократную перерисовку при программном продвижении времени.
        self._updating_slider = True
        self.slider.set(minutes)
        self._updating_slider = False

    # Переводим положение ползунка из минут в такты и выбираем снимок.
    # Обрабатывает ручное перемещение ползунка и выбирает соответствующее время.
    def _seek(self, value: str) -> None:
        if self.records and not self._updating_slider:
            # Переводим положение ползунка из минут в такты и ограничиваем горизонтом.
            self.time = min(self._horizon(), max(0, round(
                float(value) * TICKS_PER_MINUTE,
            )))
            self._previous = monotonic()
            self.draw()

    # Переводит прошедшее реальное время в модельные такты и назначает следующий кадр.
    def _tick(self) -> None:
        self._timer = None
        if not self._playing:
            return
        # Монотонные часы измеряют прошедшее реальное время без влияния перевода системных
        # часов.
        now = monotonic()
        # Находим реальное время с предыдущего обновления.
        delta = now - self._previous
        self._previous = now
        # Умножаем реальное время на скорость просмотра и переводим в модельные такты.
        ticks = (delta * float(self.speed.get()) * TICKS_PER_MINUTE / 60
                 + self._fractional_ticks)
        # Берём целые такты для продвижения модельных часов.
        advance = int(ticks)
        # Сохраняем дробный остаток для следующего обновления.
        self._fractional_ticks = ticks - advance
        self._set_time(min(self._horizon(), self.time + advance))
        if self.time >= self._horizon():
            self.pause()
        else:
            # Планируем следующее обновление окна через 40 миллисекунд.
            self._timer = self.after(40, self._tick)

    # Отменяет таймер воспроизведения при уничтожении виджета.
    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._playing = False
            if self._timer is not None:
                self.after_cancel(self._timer)
                self._timer = None

