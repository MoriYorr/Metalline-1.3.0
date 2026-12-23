"""Редактор сценария с сохранением незавершённых правок в черновиках."""
# Редактор сценария. Поля хранят текстовый черновик, поэтому можно переключать операции даже с
# незавершённым вводом. Метод scenario проверяет черновик и создаёт Scenario.

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Callable
from tkinter import ttk

from .models import Outage, Scenario, StageConfig, to_ticks


@dataclass
class _StageDraft:
    """Текст операции до проверки, включая промежуточно неверный ввод."""

    # Текст полей операции до проверки и преобразования в StageConfig.
    values: dict[str, str]
    # Редактируемые пары строк «начало, конец» простоя.
    outages: list[list[str]] = field(default_factory=list)


# Читает введённое десятичное число, в том числе с запятой, и сообщает об ошибке поля.
def _decimal(text: str, label: str) -> Decimal:
    try:
        # Разрешаем десятичную запятую и читаем число без двоичного округления.
        value = Decimal(text.strip().replace(",", "."))
    except InvalidOperation as error:
        raise ValueError(f"{label} — введите число") from error
    if not value.is_finite():
        raise ValueError(f"{label} — требуется конечное число")
    return value


# Проверяет ввод целого числа для количества партий или мест.
def _integer(text: str, label: str) -> int:
    value = text.strip()
    if not value or value.lstrip("+-").isdigit() is False:
        raise ValueError(f"{label} — введите целое число")
    return int(value)


class ScenarioEditor(ttk.Frame):
    """Форма параметров поставок, маршрута и календаря недоступности."""

    # Создаёт редактор, переменные полей и черновики операций.
    def __init__(
        self,
        parent: tk.Misc,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        """Создать форму и пустой редактируемый сценарий."""
        super().__init__(parent)
        # Обратный вызов окна. Сообщает, что настройки изменились и старый результат может
        # устареть.
        self._on_change = on_change
        # Во время программного заполнения полей подавляет обработчики изменений.
        self._loading = False
        # Разрешено ли редактировать поля, например пока расчёт не запущен.
        self._enabled = True
        # Индекс операции, которую сейчас показываем в полях.
        self._selected_stage = 0
        # Индекс выбранного простоя или None, если строка не выбрана.
        self._selected_outage: int | None = None
        # Черновики всех операций. Храним текст, чтобы пользователь мог закончить ввод числа.
        self._drafts: list[_StageDraft] = []
        # Поля ввода по ключам. Позволяют менять доступность отдельных полей.
        self._entries: dict[str, ttk.Entry] = {}
        # Связанное с Tk поле названия участка.
        self.name_var = tk.StringVar(self, "Мой участок")
        # Текст ошибки проверки введённых параметров для пользователя.
        self.error_var = tk.StringVar(self)
        # Флажок поставок без ограничения числа партий.
        self.unlimited_var = tk.BooleanVar(self, True)
        # Текстовые поля общих параметров участка по имени параметра.
        self.global_vars = {
            key: tk.StringVar(self, value)
            for key, value in {
                "horizon": "480", "interarrival": "8",
                "batch_mass": "12", "batch_limit": "60",
                "seed": "1729", "first_arrival": "0",
            }.items()
        }
        # Текстовые поля выбранной операции. При выборе другой заполняются из её черновика.
        self.stage_vars = {
            key: tk.StringVar(self)
            for key in ("name", "duration", "duration_jitter",
                        "buffer_capacity")
        }
        # Текстовые поля начала и конца выбранного простоя.
        self.outage_vars = {
            key: tk.StringVar(self) for key in ("start", "end")
        }
        self._build()
        for variable in (self.name_var, self.unlimited_var,
                         *self.global_vars.values()):
            variable.trace_add("write", self._global_changed)
        for key, variable in self.stage_vars.items():
            variable.trace_add(
                "write", lambda *_args, key=key: self._stage_changed(key)
            )
        for key, variable in self.outage_vars.items():
            variable.trace_add(
                "write", lambda *_args, key=key: self._outage_changed(key)
            )
        self.load(Scenario(480, 8, (
            StageConfig("Нагрев", 6, 0),
            StageConfig("Прокатка", 10, 3),
            StageConfig("Охлаждение", 7, 2),
        ), batch_mass=12, seed=1729))

    # Размещает поля, списки операций и интервалы простоя, связывает их с обработчиками.
    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        identity = ttk.Frame(self)
        identity.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        identity.columnconfigure(1, weight=1)
        ttk.Label(identity, text="Название сценария").grid(
            row=0, column=0, padx=(0, 12)
        )
        ttk.Entry(identity, textvariable=self.name_var).grid(
            row=0, column=1, sticky="ew"
        )
        globals_frame = ttk.LabelFrame(self, text="Поставки и горизонт")
        globals_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        labels = {
            "horizon": "Горизонт, мин", "interarrival": "Интервал, мин",
            "batch_mass": "Масса партии, т",
            "first_arrival": "Первый приход, мин",
            "seed": "Начальное число (seed)", "batch_limit": "Число партий",
        }
        for index, (key, label) in enumerate(labels.items()):
            column = index % 3
            row = (index // 3) * 2
            globals_frame.columnconfigure(column, weight=1)
            ttk.Label(globals_frame, text=label).grid(
                row=row, column=column, sticky="w", padx=10, pady=(8, 2)
            )
            self._entry(globals_frame, key, self.global_vars[key]).grid(
                row=row + 1, column=column, sticky="ew", padx=10
            )
        # Элемент интерфейса для переключения ограничения числа поставок.
        self._unlimited = ttk.Checkbutton(
            globals_frame, text="Поставки до конца горизонта",
            variable=self.unlimited_var,
        )
        self._unlimited.grid(
            row=4, column=0, columnspan=3, sticky="w", padx=10, pady=10
        )

        route = ttk.LabelFrame(self, text="Маршрут и операции")
        route.grid(row=2, column=0, sticky="nsew")
        route.columnconfigure(1, weight=1)
        left = ttk.Frame(route, padding=10)
        left.grid(row=0, column=0, sticky="ns")
        stage_list = ttk.Frame(left)
        stage_list.pack(fill="x", expand=False)
        # Список операций в порядке маршрута; выбор определяет редактируемую операцию.
        self.stage_tree = ttk.Treeview(
            stage_list, show="tree", selectmode="browse", height=6
        )
        self.stage_tree.column("#0", width=155, minwidth=110)
        stage_scroll = ttk.Scrollbar(
            stage_list, orient="vertical", command=self.stage_tree.yview
        )
        stage_scroll.pack(side="right", fill="y")
        self.stage_tree.configure(yscrollcommand=stage_scroll.set)
        self.stage_tree.pack(side="left", fill="x", expand=True)
        self.stage_tree.bind("<<TreeviewSelect>>", self._select_stage)
        buttons = ttk.Frame(left)
        buttons.pack(fill="x", pady=(8, 0))
        for text, command in (
            ("+", self.add_stage), ("Копия", self.duplicate_stage),
            ("−", self.delete_stage),
        ):
            ttk.Button(buttons, text=text, width=6, command=command).pack(
                side="left", padx=(0, 3)
            )
        order = ttk.Frame(left)
        order.pack(fill="x", pady=(5, 0))
        ttk.Button(order, text="Выше", command=lambda: self.move_stage(-1)
                   ).pack(side="left", fill="x", expand=True)
        ttk.Button(order, text="Ниже", command=lambda: self.move_stage(1)
                   ).pack(side="left", fill="x", expand=True)

        details = ttk.Frame(route, padding=10)
        details.grid(row=0, column=1, sticky="nsew")
        details.columnconfigure(1, weight=1)
        for row, (key, label) in enumerate((
            ("name", "Название операции"),
            ("duration", "Обработка, мин"),
            ("duration_jitter", "Разброс ±, мин"),
            ("buffer_capacity", "Мест перед операцией"),
        )):
            ttk.Label(details, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 10), pady=4
            )
            self._entry(details, key, self.stage_vars[key]).grid(
                row=row, column=1, sticky="ew", pady=4
            )
        # Подсказка о вместимости накопителя выбранной операции.
        self._buffer_note = ttk.Label(
            details, text="", wraplength=330, style="Muted.TLabel"
        )
        self._buffer_note.grid(row=4, column=0, columnspan=2, sticky="w")
        ttk.Label(details, text="Недоступность оборудования, мин").grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(12, 5)
        )
        outage_list = ttk.Frame(details)
        outage_list.grid(row=6, column=0, columnspan=2, sticky="ew")
        # Таблица интервалов простоя выбранной операции.
        self.outage_tree = ttk.Treeview(
            outage_list, columns=("start", "end"), show="headings",
            height=3, selectmode="browse",
        )
        for column_name, title in (("start", "Начало"), ("end", "Окончание")):
            self.outage_tree.heading(column_name, text=title)
            self.outage_tree.column(column_name, width=90, stretch=True)
        outage_scroll = ttk.Scrollbar(
            outage_list, orient="vertical", command=self.outage_tree.yview
        )
        outage_scroll.pack(side="right", fill="y")
        self.outage_tree.configure(yscrollcommand=outage_scroll.set)
        self.outage_tree.pack(side="left", fill="x", expand=True)
        self.outage_tree.bind("<<TreeviewSelect>>", self._select_outage)
        times = ttk.Frame(details)
        times.grid(row=7, column=0, columnspan=2, sticky="ew", pady=5)
        for column, key in enumerate(("start", "end")):
            times.columnconfigure(column, weight=1)
            self._entry(times, key, self.outage_vars[key]).grid(
                row=0, column=column, sticky="ew", padx=(0, 5)
            )
        actions = ttk.Frame(details)
        actions.grid(row=8, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Button(actions, text="Добавить интервал", command=self.add_outage
                   ).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Удалить интервал", command=self.delete_outage
                   ).pack(side="left")
        ttk.Label(
            self, textvariable=self.error_var, style="Error.TLabel",
            wraplength=680,
        ).grid(row=3, column=0, sticky="ew", pady=(8, 0))

    # Создаёт поле ввода и регистрирует его для проверки и отключения.
    def _entry(
        self, parent: tk.Misc, key: str, variable: tk.StringVar
    ) -> ttk.Entry:
        entry = ttk.Entry(parent, textvariable=variable, width=15)
        self._entries[key] = entry
        return entry

    # Сбрасывает старые отметки ошибок и уведомляет окно об изменении формы.
    def _changed(self) -> None:
        if self._loading:
            return
        self.error_var.set("")
        for entry in self._entries.values():
            entry.state(["!invalid"])
        if self._on_change:
            self._on_change()

    # Обновляет доступность общих полей после изменения значения.
    def _global_changed(self, *_args: str) -> None:
        self._refresh_enabled()
        self._changed()

    # Сохраняет введённый текст в черновик выбранной операции.
    def _stage_changed(self, key: str) -> None:
        # Программное заполнение полей не должно считаться вводом пользователя.
        if self._loading or not self._drafts:
            return
        # У первой операции нет внутреннего накопителя.
        if key == "buffer_capacity" and self._selected_stage == 0:
            return
        # Сохраняем введённый текст в черновике текущей операции.
        value = self.stage_vars[key].get()
        self._drafts[self._selected_stage].values[key] = value
        if key == "name":
            self.stage_tree.item(str(self._selected_stage), text=value or "…")
        self._changed()

    # Обновляет начало или конец простоя в черновике выбранной операции.
    def _outage_changed(self, key: str) -> None:
        if self._loading or self._selected_outage is None:
            return
        # Находим редактируемый интервал в черновике выбранной операции.
        row = self._drafts[self._selected_stage].outages[self._selected_outage]
        row[("start", "end").index(key)] = self.outage_vars[key].get()
        self.outage_tree.item(str(self._selected_outage), values=row)
        self._changed()

    # Реагирует на выбор другой операции в списке.
    def _select_stage(self, _event: tk.Event | None = None) -> None:
        selection = self.stage_tree.selection()
        if selection and int(selection[0]) != self._selected_stage:
            self._show_stage(int(selection[0]))

    # Заполняет форму данными операции и её простоями, временно подавляя обработчики ввода.
    def _show_stage(self, index: int) -> None:
        # Не обрабатываем программное заполнение полей как ввод пользователя.
        self._loading = True
        self._selected_stage = index
        # Берём сохранённый текст выбранной операции для заполнения формы.
        draft = self._drafts[index]
        for key, variable in self.stage_vars.items():
            variable.set("0" if key == "buffer_capacity" and index == 0
                         else draft.values[key])
        self.stage_tree.selection_set(str(index))
        self.stage_tree.see(str(index))
        self._selected_outage = None
        self.outage_tree.delete(*self.outage_tree.get_children())
        for row, values in enumerate(draft.outages):
            self.outage_tree.insert("", "end", iid=str(row), values=values)
        if draft.outages:
            self._show_outage(0)
        else:
            for variable in self.outage_vars.values():
                variable.set("")
        self._buffer_note.configure(text=(
            "Первая операция получает партии из внешней очереди. "
            "Её внутренний накопитель равен 0."
            if index == 0 else "Вместимость в ожидающих партиях."
        ))
        self._loading = False
        self._refresh_enabled()

    # Реагирует на выбор интервала простоя.
    def _select_outage(self, _event: tk.Event | None = None) -> None:
        selection = self.outage_tree.selection()
        if selection and int(selection[0]) != self._selected_outage:
            self._show_outage(int(selection[0]))

    # Показывает границы выбранного интервала в полях ввода.
    def _show_outage(self, index: int) -> None:
        previous = self._loading
        self._loading = True
        self._selected_outage = index
        # Берём границы простоя выбранной операции.
        row = self._drafts[self._selected_stage].outages[index]
        for key, value in zip(("start", "end"), row):
            self.outage_vars[key].set(value)
        self.outage_tree.selection_set(str(index))
        self._loading = previous
        self._refresh_enabled()

    # Перестраивает список операций после добавления, удаления или перестановки.
    def _rebuild(self, selected: int) -> None:
        self.stage_tree.delete(*self.stage_tree.get_children())
        for index, draft in enumerate(self._drafts):
            self.stage_tree.insert(
                "", "end", iid=str(index), text=draft.values["name"] or "…"
            )
        self._show_stage(selected)

    # Подбирает свободное название операции, добавляя номер при совпадении.
    def _unique_name(self, base: str) -> str:
        # Сравниваем имена без регистра и пробелов по краям.
        names = {item.values["name"].strip().casefold()
                 for item in self._drafts}
        candidate = base
        number = 2
        # Подбираем свободный номер, чтобы копии операций имели разные имена.
        while candidate.strip().casefold() in names:
            candidate = f"{base} {number}"
            number += 1
        return candidate

    # Добавляет черновик операции с начальными параметрами.
    def add_stage(self) -> None:
        """Добавить операцию с отдельными настройками и уникальным именем."""
        if not self._enabled:
            return
        self._drafts.append(_StageDraft({
            "name": self._unique_name("Новая операция"), "duration": "5",
            "duration_jitter": "0", "buffer_capacity": "1",
        }))
        self._rebuild(len(self._drafts) - 1)
        self._changed()

    # Копируем также интервалы простоя, чтобы изменения копии не затронули исходную операцию.
    # Копирует поля и интервалы выбранной операции в отдельный черновик.
    def duplicate_stage(self) -> None:
        """Скопировать выбранную операцию, сохраняя незавершённые правки."""
        if not self._enabled:
            return
        draft = self._drafts[self._selected_stage]
        # Копируем словарь, чтобы изменения копии не затронули исходную операцию.
        values = dict(draft.values)
        # Копии нужно отдельное имя для проверки уникальности.
        values["name"] = self._unique_name(values["name"] + " копия")
        index = self._selected_stage + 1
        # Копируем также вложенные интервалы простоя и вставляем после выбранной операции.
        self._drafts.insert(index, _StageDraft(
            values, [list(row) for row in draft.outages]
        ))
        self._rebuild(index)
        self._changed()

    # Удаляет выбранную операцию, оставляя в маршруте хотя бы одну.
    def delete_stage(self) -> None:
        """Удалить выбранную операцию, сохраняя хотя бы одну в маршруте."""
        if not self._enabled:
            return
        # Пустой маршрут недопустим.
        if len(self._drafts) == 1:
            self.error_var.set(
                "В маршруте должна остаться хотя бы одна операция."
            )
            return
        self._drafts.pop(self._selected_stage)
        self._rebuild(min(self._selected_stage, len(self._drafts) - 1))
        self._changed()

    # Переставляет черновик вместе с его настройками и простоями.
    def move_stage(self, direction: int) -> None:
        """Переместить операцию на соседнюю позицию маршрута."""
        # Направление задаёт смещение позиции в маршруте.
        target = self._selected_stage + direction
        if not self._enabled or not 0 <= target < len(self._drafts):
            return
        item = self._drafts.pop(self._selected_stage)
        self._drafts.insert(target, item)
        self._rebuild(target)
        self._changed()

    # Добавляет интервал после последнего простоя и открывает его для редактирования.
    def add_outage(self) -> None:
        """Добавить интервал и сразу открыть поля его редактирования."""
        if not self._enabled:
            return
        draft = self._drafts[self._selected_stage]
        start = Decimal(0)
        if draft.outages:
            try:
                # Новый простой начинаем после последнего интервала, если его конец можно
                # прочитать.
                start = _decimal(draft.outages[-1][1], "Окончание")
                to_ticks(start, "Окончание")
            except ValueError:
                start = Decimal(0)
        draft.outages.append([str(start), str(start + 10)])
        self._show_stage(self._selected_stage)
        self._show_outage(len(draft.outages) - 1)
        self._changed()

    # Удаляет выбранный интервал только у текущей операции.
    def delete_outage(self) -> None:
        """Удалить только выбранный интервал недоступности."""
        if not self._enabled or self._selected_outage is None:
            return
        draft = self._drafts[self._selected_stage]
        selected = self._selected_outage
        draft.outages.pop(selected)
        self._show_stage(self._selected_stage)
        if draft.outages:
            self._show_outage(min(selected, len(draft.outages) - 1))
        self._changed()

    # При загрузке сохраняем числа как текст, чтобы поля могли редактироваться отдельно от готового сценария.
    # Заполняет форму и черновики значениями готового сценария.
    def load(self, scenario: Scenario) -> None:
        """Загрузить все параметры модели без округления и изменения имени."""
        # При заполнении формы не считаем каждое изменение поля ручной правкой.
        self._loading = True
        for key, variable in self.global_vars.items():
            value = getattr(scenario, key)
            variable.set("60" if value is None else str(value))
        self.unlimited_var.set(scenario.batch_limit is None)
        # Преобразуем числовые настройки в текстовые черновики для редактирования.
        self._drafts = [
            _StageDraft(
                {key: str(getattr(stage, key)) for key in self.stage_vars},
                [[str(outage.start), str(outage.end)]
                 for outage in stage.outages],
            ) for stage in scenario.stages
        ]
        self._rebuild(0)
        self.error_var.set("")
        self._loading = False
        self._refresh_enabled()

    # Преобразуем текст поля в число и отмечаем поле при ошибке.
    # Преобразует текст поля в число. При ошибке отмечает соответствующее поле.
    def _read(self, key: str, integer: bool = False) -> Decimal | int:
        # Ищем поле сначала среди общих параметров, затем среди полей операции.
        variable = self.global_vars.get(key, self.stage_vars.get(key))
        assert variable is not None
        try:
            # Для вместимости и счётчиков нужны целые числа, для времени допускаются дроби.
            parse = _integer if integer else _decimal
            # Человеческие названия полей нужны для понятных сообщений об ошибках.
            labels = {
                "horizon": "Горизонт", "interarrival": "Интервал поставок",
                "first_arrival": "Первый приход", "batch_mass": "Масса партии",
                "batch_limit": "Число партий", "seed": "Начальное число",
                "duration": "Обработка", "duration_jitter": "Разброс",
                "buffer_capacity": "Вместимость накопителя",
            }
            return parse(variable.get(), labels.get(key, key))
        except ValueError:
            self._entries[key].state(["invalid"])
            raise

    # Проверяет общие поля и операции, затем создаёт неизменяемый Scenario для расчёта.
    def scenario(self) -> Scenario:
        """Проверить черновик и вернуть точные числовые параметры."""
        for entry in self._entries.values():
            entry.state(["!invalid"])
        # Запоминаем выбранные строки, потому что проверка временно открывает каждую операцию.
        original_stage = self._selected_stage
        original_outage = self._selected_outage
        scope = "Поставки и горизонт"
        invalid_keys = tuple(self.global_vars)
        try:
            # Читаем общие поля формы и преобразуем текст в числа.
            globals_values = {
                key: self._read(key, key == "seed")
                for key in self.global_vars if key != "batch_limit"
            }
            # При неограниченных поставках передаём None вместо количества.
            limit = (None if self.unlimited_var.get()
                     else int(self._read("batch_limit", True)))
            # Проверяем общие поля до обхода операций. Ошибка горизонта
            # не должна переносить пользователя на другую операцию.
            # Сначала проверяем общие поля на временном сценарии, чтобы ошибка не переключала
            # операцию.
            # Проверяем общие параметры временным корректным маршрутом, прежде чем проверять
            # операции.
            Scenario(
                horizon=globals_values["horizon"],
                interarrival=globals_values["interarrival"],
                batch_mass=globals_values["batch_mass"],
                first_arrival=globals_values["first_arrival"],
                seed=int(globals_values["seed"]), batch_limit=limit,
                stages=(StageConfig("Проверка", 1, 0),),
            )
            stages = []
            # Множество позволяет обнаружить повторяющиеся названия.
            names: set[str] = set()
            for index, draft in enumerate(self._drafts):
                self._show_stage(index)
                scope = f"Операция {index + 1} · {draft.values['name']}"
                invalid_keys = tuple(self.stage_vars)
                # Нормализуем название для проверки повторов.
                name_key = draft.values["name"].strip().casefold()
                # Сравниваем имена без учёта регистра и крайних пробелов.
                if name_key in names:
                    self._entries["name"].state(["invalid"])
                    raise ValueError("Названия операций должны различаться")
                names.add(name_key)
                outages = []
                for row, values in enumerate(draft.outages):
                    self._show_outage(row)
                    scope = (f"Операция {index + 1} · "
                             f"интервал недоступности {row + 1}")
                    invalid_keys = ("start", "end")
                    # Преобразуем текстовые границы простоя в проверяемый объект Outage.
                    outages.append(Outage(
                        _decimal(values[0], "Начало простоя"),
                        _decimal(values[1], "Окончание простоя"),
                    ))
                    # Проверяем порядок соседних интервалов до создания операции.
                    if len(outages) > 1 and (
                        outages[-1].start < outages[-2].end
                    ):
                        raise ValueError(
                            "Интервалы должны идти по времени без пересечений"
                        )
                scope = f"Операция {index + 1} · {draft.values['name']}"
                invalid_keys = tuple(self.stage_vars)
                # Собираем настройки операции из формы и уже проверенных простоев.
                stages.append(StageConfig(
                    name=draft.values["name"],
                    duration=self._read("duration"),
                    duration_jitter=self._read("duration_jitter"),
                    buffer_capacity=int(self._read("buffer_capacity", True)),
                    outages=tuple(outages),
                ))
            # Создаём итоговый сценарий. Его конструктор проверяет общие ограничения маршрута.
            result = Scenario(
                horizon=globals_values["horizon"],
                interarrival=globals_values["interarrival"],
                batch_mass=globals_values["batch_mass"],
                first_arrival=globals_values["first_arrival"],
                seed=int(globals_values["seed"]),
                stages=tuple(stages), batch_limit=limit,
            )
        # При ошибке отмечаем соответствующие поля и показываем, где её исправить.
        except ValueError as error:
            if not any(entry.instate(["invalid"])
                       for entry in self._entries.values()):
                for key in invalid_keys:
                    self._entries[key].state(["invalid"])
            self.error_var.set(f"{scope}. {error}")
            # Ошибочные поля остаются перед пользователем. Весь введённый
            # текст хранится в черновиках, сохраняя незавершённые правки.
            for entry in self._entries.values():
                if entry.instate(["invalid"]):
                    entry.focus_set()
                    break
            raise
        self._show_stage(original_stage)
        if original_outage is not None:
            self._show_outage(original_outage)
        self.error_var.set("")
        return result

    # Включает или отключает редактирование формы на время расчёта.
    def set_enabled(self, enabled: bool) -> None:
        """Включить или отключить редактирование во время расчёта."""
        self._enabled = enabled

        # Обходит дочерние виджеты и меняет доступность полей формы.
        def update(widget: tk.Misc) -> None:
            if isinstance(widget, (ttk.Entry, ttk.Button, ttk.Checkbutton)):
                widget.state(["!disabled"] if enabled else ["disabled"])
            for child in widget.winfo_children():
                update(child)

        update(self)
        self._refresh_enabled()

    # Настраивает доступность полей и кнопок с учётом выбора операции и режима редактора.
    def _refresh_enabled(self) -> None:
        if not hasattr(self, "stage_tree"):
            return
        # У первой операции нет входного накопителя. Остальные поля зависят от выбора и режима
        # формы.
        for key, disabled in (
            ("buffer_capacity", self._selected_stage == 0),
            ("batch_limit", self.unlimited_var.get()),
            ("start", self._selected_outage is None),
            ("end", self._selected_outage is None),
        ):
            self._entries[key].state(
                ["disabled"] if disabled or not self._enabled
                else ["!disabled"]
            )
