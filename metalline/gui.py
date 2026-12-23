"""Настольная лаборатория настройки производственного участка."""
# Главное окно Tkinter. SimulationWindow связывает редактор, расчёт, просмотр и экспорт.
# Расчёт идёт в рабочем потоке, обновления окна выполняются в основном.

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import __version__
from .editor import ScenarioEditor
from .engine import simulate
from .models import Scenario, to_ticks
from .exporters import export_report
from .observers import EventLogObserver, Observers, ProgressObserver, RecordingObserver
from .persistence import save_scenario
from .playback import Recording
from .reporting import RunRecord, records_text
from .scenarios import load_scenario
from .theme import BG, BORDER, INK, MUTED, PANEL, TEAL, apply_theme
from .visuals import LineView

EXAMPLES = Path(__file__).resolve().parent.parent / "scenarios"
PRESETS = {
    "Базовый участок": "base",
    "Ускоренная прокатка": "faster_rolling",
    "Ремонт прокатного стана": "outage",
    "Без накопителей": "small_buffers",
    "Увеличенные накопители": "large_buffers",
    "Неравномерная обработка": "stochastic",
}


@dataclass(frozen=True)
class _VisualRuns:
    # Номер запуска. Помогает отличить актуальный результат от устаревшего.
    generation: int
    # Версия настроек редактора на момент запуска.
    revision: int
    # Результаты прогонов вместе с исходными сценариями.
    records: tuple[RunRecord, ...]
    # Записи снимков для визуализации каждого прогона.
    recordings: tuple[Recording, ...]
    # Строки журнала для отображения в окне.
    logs: tuple[str, ...] = ()


@dataclass(frozen=True)
class _RunFailure:
    # Номер запуска, в котором произошла ошибка.
    generation: int
    # Текст ошибки для интерфейса.
    message: str


class SimulationWindow:
    """Редактор, визуализация и сравнение воспроизводимых сценариев."""

    # Создаёт окно, вкладки, редактор, визуализацию и обработчики кнопок.
    def __init__(self, root: tk.Tk) -> None:
        """Создать рабочее пространство с уже загруженным базовым участком."""
        # Главное окно Tk, через которое планируются вызовы в потоке интерфейса.
        self._root = root
        # Пути открытых файлов сценариев, если расчёт запущен из файлов.
        self._paths: tuple[Path, ...] = ()
        # Готовые результаты последнего принятого расчёта.
        self._records: tuple[RunRecord, ...] = ()
        # Поток расчёта отправляет сюда проценты. Окно читает их в своём потоке.
        self._progress_queue: Queue[tuple[int, int]] = Queue()
        # Очередь готовых результатов или ошибок фонового расчёта.
        self._pending: Queue[_VisualRuns | _RunFailure] = Queue()
        # Нужно ли автоматически начать просмотр после расчёта.
        self._autoplay = False
        # Идёт ли расчёт. Управляет доступностью элементов управления.
        self._busy = False
        # Признак закрытия окна для прекращения опроса очереди.
        self._closed = False
        # Номер запуска. Позволяет не принимать результат более старого запуска.
        self._run_id = 0
        # Версия редактора. Нужна для проверки актуальности результата.
        self._revision = 0
        # Защита от обработки изменений во время заполнения редактора.
        self._loading_editor = True
        # Идентификатор запланированного вызова Tk для проверки очереди.
        self._poll: str | None = None
        # Название текущего участка для отображения и сохранения.
        self._current_name = "Базовый участок"
        apply_theme(root)
        root.title(f"Metalline {__version__} | Производственная лаборатория")
        # Выбираем ширину окна с учётом экрана и установленных границ размера.
        width = min(1440, max(1180, root.winfo_screenwidth() - 70))
        # Аналогично ограничиваем начальную высоту окна.
        height = min(980, max(780, root.winfo_screenheight() - 90))
        root.geometry(f"{width}x{height}")
        root.minsize(1120, 740)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Destroy>", self._destroyed)

        panel = ttk.Frame(root, padding=(22, 16))
        panel.pack(fill="both", expand=True)
        header = ttk.Frame(panel)
        header.pack(fill="x", pady=(0, 18))
        mark = tk.Canvas(header, width=46, height=46, bg=BG,
                         highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        mark.create_polygon(3, 12, 29, 2, 44, 11, 17, 22,
                            fill=TEAL, outline="")
        mark.create_polygon(3, 19, 17, 29, 44, 18, 44, 31, 17, 43, 3, 33,
                            fill="#218a82", outline="")
        title = ttk.Frame(header)
        title.pack(side="left")
        ttk.Label(title, text="METALLINE", style="Title.TLabel").pack(
            anchor="w",
        )
        ttk.Label(
            title, text="Производственная лаборатория",
            style="Muted.TLabel",
        ).pack(anchor="w")
        # Кнопка запуска расчёта.
        self._run_button = ttk.Button(
            header, text="▶ Рассчитать участок", style="Accent.TButton",
            command=self.run_selected,
        )
        self._run_button.pack(side="right")
        # Кнопка экспорта результатов расчёта.
        self._save_button = ttk.Button(
            header, text="Экспорт результатов", command=self.save,
        )
        self._save_button.pack(side="right", padx=8)
        self._save_button.state(["disabled"])
        # Кнопка сохранения настроек участка.
        self._scenario_save_button = ttk.Button(
            header, text="Сохранить участок", command=self.save_current,
        )
        self._scenario_save_button.pack(side="right")
        # Кнопка открытия файла участка.
        self._open_button = ttk.Button(
            header, text="Открыть участок", command=self.choose,
        )
        self._open_button.pack(side="right", padx=8)

        strip = ttk.Frame(panel)
        strip.pack(fill="x", pady=(0, 14))
        ttk.Label(strip, text="Начать с примера",
                  style="Muted.TLabel").pack(side="left")
        # Список готовых примеров настроек.
        self._preset = ttk.Combobox(
            strip, state="readonly", values=tuple(PRESETS), width=29,
        )
        self._preset.set("Базовый участок")
        self._preset.pack(side="left", padx=10)
        self._preset.bind("<<ComboboxSelected>>", self._load_preset)
        # Кнопка демонстрации сценария с ремонтом.
        self._demo_button = ttk.Button(
            strip, text="Демо с ремонтом", command=self.demo,
        )
        self._demo_button.pack(side="left")
        # Текст состояния расчёта в окне.
        self._status = tk.StringVar(
            value="Изменяйте параметры в редакторе и запускайте эксперимент."
        )
        ttk.Label(
            strip, textvariable=self._status, style="Muted.TLabel",
            wraplength=650,
        ).pack(side="left", padx=18)

        # Контейнер вкладок редактора, схемы, графиков и отчёта.
        self._tabs = ttk.Notebook(panel)
        ttk.Style(root).configure("Run.Horizontal.TProgressbar", background=TEAL,
                                  troughcolor=PANEL, borderwidth=0, thickness=5)
        # Индикатор продвижения фонового расчёта.
        self._progress = ttk.Progressbar(panel, style="Run.Horizontal.TProgressbar",
                                         mode="determinate", maximum=100)
        self._progress.pack(fill="x", pady=(0, 7))
        self._tabs.pack(fill="both", expand=True)
        editor_tab = ttk.Frame(self._tabs, padding=(12, 15))
        line_tab = ttk.Frame(self._tabs, padding=(12, 8))
        chart_tab = ttk.Frame(self._tabs, padding=(12, 8))
        report_tab = ttk.Frame(self._tabs, padding=12)
        # Вкладка настройки участка.
        self._editor_tab = editor_tab
        # Вкладка просмотра линии.
        self._line_tab = line_tab
        # Вкладка графиков результатов.
        self._chart_tab = chart_tab
        # Вкладка текстового отчёта.
        self._report_tab = report_tab
        self._tabs.add(editor_tab, text="Редактор участка")
        self._tabs.add(line_tab, text="Симуляция")
        self._tabs.add(chart_tab, text="Аналитика")
        self._tabs.add(report_tab, text="Отчёт")
        log_tab = ttk.Frame(self._tabs, padding=12)
        self._tabs.add(log_tab, text="Журнал")
        # Поле журнала событий.
        self._log = scrolledtext.ScrolledText(
            log_tab, wrap="none", state="disabled", padx=18, pady=10,
            bg=PANEL, fg=INK, relief="flat", font=("Consolas", 11),
        )
        self._log.pack(fill="both", expand=True)

        # Форма прокручивается на небольших экранах. Ширина окна холста
        # согласуется с доступной шириной, поэтому поля не обрезаются.
        editor_scroll = ttk.Scrollbar(editor_tab, orient="vertical")
        editor_scroll.pack(side="right", fill="y")
        # Область прокрутки редактора.
        self._editor_canvas = tk.Canvas(
            editor_tab, bg=BG, highlightthickness=0,
            yscrollcommand=editor_scroll.set,
        )
        self._editor_canvas.pack(side="left", fill="both", expand=True)
        editor_scroll.configure(command=self._editor_canvas.yview)
        # Редактор исходных параметров, создающий проверенный Scenario.
        self._editor = ScenarioEditor(
            self._editor_canvas, on_change=self._editor_changed,
        )
        # Размещаем редактор на прокручиваемом холсте.
        embedded = self._editor_canvas.create_window(
            0, 0, window=self._editor, anchor="nw",
        )
        self._editor.bind(
            "<Configure>",
            lambda _: self._editor_canvas.configure(
                scrollregion=self._editor_canvas.bbox("all")
            ),
        )
        self._editor_canvas.bind(
            "<Configure>",
            lambda event: self._editor_canvas.itemconfigure(
                embedded, width=max(840, event.width)
            ),
        )
        self._editor_canvas.bind(
            "<MouseWheel>",
            lambda event: self._editor_canvas.yview_scroll(
                -int(event.delta / 120), "units"
            ),
        )
        # Просмотрщик записанных снимков и графиков.
        self._visual = LineView(line_tab, chart_tab)
        self._visual.pack(fill="both", expand=True)
        chart_scroll = ttk.Scrollbar(
            chart_tab, orient="vertical", command=self._visual.chart.yview,
        )
        chart_scroll.pack(side="right", fill="y")
        self._visual.chart.configure(yscrollcommand=chart_scroll.set)
        # Поле для текста отчёта.
        self._display = scrolledtext.ScrolledText(
            report_tab, wrap="word", state="disabled", padx=20, pady=16,
            bg=PANEL, fg=INK, insertbackground=INK, relief="flat",
            borderwidth=0, selectbackground=BORDER, font=("Consolas", 11),
        )
        self._display.pack(fill="both", expand=True)
        ttk.Separator(panel).pack(fill="x", pady=(12, 7))
        ttk.Label(
            panel, text="Время — минуты     Масса — тонны     "
                        "Вместимость — партии",
            style="Muted.TLabel",
        ).pack(anchor="w")

        self._editor.load(load_scenario(EXAMPLES / "base.json"))
        self._editor.name_var.set(self._current_name)
        self._loading_editor = False
        self._tabs.select(  # type: ignore[no-untyped-call]
                    self._editor_tab
                )

    # Останавливает таймеры и закрывает окно, помечая текущий запуск устаревшим.
    def close(self) -> None:
        """Завершить таймеры окна, не обращаясь к Tk из рабочего потока."""
        if self._closed:
            return
        self._closed = True
        # Новый номер позволяет отбросить сообщения предыдущего запуска.
        self._run_id += 1
        if self._poll is not None:
            self._root.after_cancel(self._poll)
            self._poll = None
        self._visual.pause()
        self._root.destroy()

    # Загружает пример с остановкой и запускает его воспроизведение после расчёта.
    def demo(self) -> None:
        """Загрузить пример с ремонтами и начать его воспроизведение."""
        if self._busy:
            return
        self._load_configuration(
            load_scenario(EXAMPLES / "outage.json"),
            "Ремонт прокатного стана",
        )
        self._preset.set("Ремонт прокатного стана")
        self._autoplay = True
        self.run_selected()

    # Открывает файл или набор сценариев для сравнения.
    def choose(self) -> None:
        """Открыть сохранённый участок или сравнить несколько вариантов."""
        if self._busy:
            return
        chosen = filedialog.askopenfilenames(
            parent=self._root, title="Открыть участок или сравнить варианты",
            initialdir=EXAMPLES,
            filetypes=(("Участки Metalline", "*.metalline *.json"),
                       ("Все файлы", "*")),
        )
        if not chosen:
            return
        self._autoplay = False
        # Сохраняем пути выбранных файлов как объекты Path.
        paths = tuple(Path(name) for name in chosen)
        try:
            scenario = load_scenario(paths[0])
        except (ValueError, OSError, RecursionError):
            # Сообщение с именем файла выдаётся общим обработчиком прогона.
            self._paths = paths
            self._records = ()
            self._visual.clear()
            self._save_button.state(["disabled"])
            self._status.set("Файл требует проверки. Нажмите «Рассчитать».")
            return
        self._load_configuration(scenario, paths[0].stem)
        if len(paths) > 1:
            self._paths = paths
            self._status.set(
                f"Выбрано вариантов для сравнения: {len(paths)}. "
                "Изменение формы переключит расчёт на текущий участок."
            )

    # Проверяет форму, фиксирует параметры и запускает рабочий поток.
    def run_selected(self) -> None:
        """Рассчитать снимок настроек формы либо выбранное сравнение."""
        if self._busy or self._closed:
            return
        jobs: tuple[tuple[str, Scenario], ...] = ()
        if not self._paths:
            try:
                # Перед запуском проверяем форму и получаем неизменяемый сценарий.
                scenario = self._editor.scenario()
            except ValueError:
                self._tabs.select(  # type: ignore[no-untyped-call]
                    self._editor_tab
                )
                self._status.set("Проверьте отмеченные поля в редакторе.")
                return
            name = self._editor.name_var.get().strip() or "Мой участок"
            jobs = ((name, scenario),)
        self._visual.clear()
        self._records = ()
        self._progress["value"] = 0
        self._show_log(())
        self._show("")
        self._busy = True
        self._run_id += 1
        # Новый номер связывает сообщения фонового расчёта с текущим запуском.
        generation = self._run_id
        self._set_busy(True)
        self._status.set("Рассчитываю участок и записываю события…")
        # Расчёт выполняется в отдельном потоке, чтобы окно продолжало отвечать на действия.
        worker = Thread(
            target=self._calculate,
            args=(generation, self._revision, self._paths, jobs),
            name="metalline-simulation", daemon=True,
        )
        worker.start()
        # Планируем проверку очереди в потоке Tk. Фоновый поток не изменяет виджеты напрямую.
        self._poll = self._root.after(30, self._collect)

    # Проверяет текущую форму и сохраняет её как сценарий.
    def save_current(self) -> None:
        """Проверить форму и сохранить настройки участка."""
        if self._busy:
            return
        try:
            scenario = self._editor.scenario()
        except ValueError:
            self._tabs.select(  # type: ignore[no-untyped-call]
                    self._editor_tab
                )
            self._status.set("Перед сохранением проверьте отмеченные поля.")
            return
        path = filedialog.asksaveasfilename(
            parent=self._root, title="Сохранить участок",
            initialfile="Мой участок.metalline",
            defaultextension=".metalline",
            filetypes=(("Участки Metalline", "*.metalline"),
                       ("JSON", "*.json")),
        )
        if path:
            try:
                save_scenario(path, scenario)
            except (OSError, ValueError) as error:
                messagebox.showerror(
                    "Ошибка сохранения участка", str(error), parent=self._root,
                )
            else:
                self._status.set(f"Участок сохранён · {Path(path).name}")

    # Экспорт использует сохранённые результаты запуска, даже если пользователь уже изменил форму.
    # Экспортирует сохранённые результаты расчёта, связанные с исходными параметрами.
    def save(self) -> None:
        """Экспортировать результаты именно рассчитанного снимка настроек."""
        if not self._records:
            return
        path = filedialog.asksaveasfilename(
            parent=self._root, title="Экспорт результатов",
            initialfile="results", defaultextension=".json",
            filetypes=(("JSON", "*.json"), ("CSV", "*.csv"), ("Текст", "*.txt")),
        )
        if path:
            try:
                export_report(self._records, Path(path))
            except (OSError, ValueError) as error:
                messagebox.showerror(
                    "Ошибка записи", str(error), parent=self._root,
                )
            else:
                self._status.set(f"Результаты сохранены · {Path(path).name}")

    # Загружает выбранный встроенный пример.
    def _load_preset(self, event: object = None) -> None:
        if self._busy:
            return
        name = self._preset.get()
        self._autoplay = False
        self._load_configuration(
            load_scenario(EXAMPLES / f"{PRESETS[name]}.json"), name,
        )

    # Загрузка примера сбрасывает старое отображение и увеличивает номер редакции.
    # Заполняет редактор и очищает отображение прежнего запуска.
    def _load_configuration(self, scenario: Scenario, name: str) -> None:
        # Подавляем обработчики ручных правок на время загрузки.
        self._loading_editor = True
        try:
            self._editor.load(scenario)
            self._editor.name_var.set(name)
        finally:
            self._loading_editor = False
        self._paths = ()
        self._progress["value"] = 0
        self._show_log(())
        self._current_name = name
        # Новые настройки получают новую версию. Старые результаты больше к ним не относятся.
        self._revision += 1
        self._visual.clear()
        self._records = ()
        self._save_button.state(["disabled"])
        self._show("")
        self._status.set(
            "Участок открыт. Параметры можно изменить в редакторе."
        )
        self._tabs.select(  # type: ignore[no-untyped-call]
                    self._editor_tab
                )

    # Отмечает новую редакцию формы и предупреждает об устаревших результатах.
    def _editor_changed(self) -> None:
        if self._loading_editor:
            return
        # Каждая правка меняет версию настроек и останавливает автоматический просмотр.
        self._revision += 1
        self._paths = ()
        self._autoplay = False
        self._visual.pause()
        if self._records:
            self._status.set(
                "Настройки изменены. Показаны результаты прежнего расчёта. "
                "Рассчитайте участок заново."
            )
        else:
            self._status.set("Настройки изменены. Готово к расчёту.")

    # На время расчёта отключаем действия, которые запускают или меняют сценарий.
    # Блокирует действия, которые нельзя выполнять во время расчёта.
    def _set_busy(self, busy: bool) -> None:
        state = ["disabled"] if busy else ["!disabled"]
        for button in (self._open_button, self._run_button,
                       self._demo_button, self._scenario_save_button):
            button.state(state)
        self._preset.configure(state="disabled" if busy else "readonly")
        # Пока идёт расчёт, поля формы недоступны для изменения.
        self._editor.set_enabled(not busy)
        if busy:
            self._save_button.state(["disabled"])

    # В рабочем потоке выполняет сценарии и кладёт результаты в потокобезопасную очередь.
    def _calculate(
        self, generation: int, revision: int, paths: tuple[Path, ...],
        jobs: tuple[tuple[str, Scenario], ...],
    ) -> None:
        # Работник получает только неизменяемые настройки. Обращения к Tk
        # выполняются исключительно в основном потоке.
        name = "Текущий участок"
        try:
            if paths:
                # При запуске из файлов сначала загружаем все сценарии.
                loaded = []
                for path in paths:
                    name = str(path)
                    loaded.append((name, load_scenario(path)))
                jobs = tuple(loaded)
            records: list[RunRecord] = []
            recordings: list[Recording] = []
            logs: list[str] = []
            for index, (name, scenario) in enumerate(jobs):
                # Для каждого прогона создаём отдельную запись снимков.
                recording = Recording()
                log = EventLogObserver()
                # Подписчик отправляет процент через потокобезопасную очередь вместе с номером
                # запуска.
                progress = ProgressObserver(
                    to_ticks(scenario.horizon, "horizon"),
                    lambda value: self._progress_queue.put((generation, value)),
                    index, len(jobs),
                )
                # Объединяем запись снимков, прогресс и журнал в одного получателя событий.
                observers = Observers(RecordingObserver(recording), progress, log)
                # Движок считает сценарий и вызывает подписчиков на модельных отметках.
                result = simulate(scenario, observer=observers)
                logs.append((Path(name).name if paths else name) +
                            "\n    Время, мин  Поступило  Перед линией    В линии   Выпущено\n" +
                            "\n".join(log.lines))
                # Для отчёта используем имя файла или название введённого участка.
                label = Path(name).name if paths else name
                records.append(RunRecord(label, scenario, result))
                recordings.append(recording)
        except (ValueError, RuntimeError, OSError, RecursionError) as error:
            # Передаём ошибку в очередь, чтобы показать её в основном потоке.
            self._pending.put(_RunFailure(
                generation, f"{name}: {error}",
            ))
        else:
            self._pending.put(_VisualRuns(
                generation, revision, tuple(records), tuple(recordings), tuple(logs),
            ))

    # По таймеру получает сообщения рабочего потока и обновляет окно в основном потоке.
    def _collect(self) -> None:
        self._poll = None
        if self._closed:
            return
        try:
            while True:
                run_id, percent = self._progress_queue.get_nowait()
                if run_id == self._run_id:
                    self._progress["value"] = min(99, percent)
                    self._status.set(f"Пройдено модельного времени: {min(99, percent)} %")
        except Empty:
            pass
        try:
            # Читаем готовый результат без ожидания, чтобы не остановить интерфейс.
            outcome = self._pending.get_nowait()
            # Устаревшие результаты пропускаем: они относятся к другому запуску.
            while outcome.generation != self._run_id:
                # Читаем готовый результат без ожидания, чтобы не остановить интерфейс.
                outcome = self._pending.get_nowait()
        except Empty:
            # Если результата пока нет, назначаем следующую проверку очереди.
            self._poll = self._root.after(30, self._collect)
            return
        self._busy = False
        self._set_busy(False)
        if isinstance(outcome, _RunFailure):
            self._progress["value"] = 0
            self._records = ()
            self._status.set("Ошибка сценария")
            self._show(outcome.message)
            self._tabs.select(  # type: ignore[no-untyped-call]
                self._report_tab
            )
            return
        self._progress["value"] = 100
        self._show_log(outcome.logs)
        self._records = outcome.records
        # Экспорт разрешён после получения готовых результатов.
        self._save_button.state(["!disabled"])
        self._show(records_text(self._records))
        self._visual.load(outcome.records, outcome.recordings)
        self._tabs.select(self._line_tab)  # type: ignore[no-untyped-call]
        # Если настройки успели измениться, предупреждаем, к какой версии относится результат.
        if outcome.revision != self._revision:
            self._status.set(
                "Настройки изменены во время расчёта. "
                "Результат относится к параметрам на момент запуска."
            )
        else:
            self._status.set(
                f"Выполнено сценариев: {len(self._records)}. "
                "Можно воспроизвести события или открыть аналитику."
            )
        if self._autoplay:
            self._visual.toggle()

    # Обновляет вкладку журнала, временно разрешая запись в текстовое поле.
    def _show_log(self, logs: tuple[str, ...]) -> None:
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        if logs:
            self._log.insert("end", "Последние 250 отметок каждого сценария\n\n" +
                             "\n\n".join(logs))
        self._log.configure(state="disabled")

    # Заменяет текст отчёта полученным содержимым.
    def _show(self, content: str) -> None:
        self._display.configure(state="normal")
        self._display.delete("1.0", "end")
        self._display.insert("1.0", content)
        self._display.configure(state="disabled")

    # При уничтожении окна отменяет опрос очереди и помечает запуск завершённым.
    def _destroyed(self, event: tk.Event) -> None:
        if event.widget is self._root:
            self._closed = True
            self._run_id += 1
            if self._poll is not None:
                self._root.after_cancel(self._poll)
                self._poll = None


# Создаёт корневое окно Tk и запускает обработку событий интерфейса.
def launch() -> None:
    """Открыть лабораторию и выполнять цикл окна до закрытия пользователем."""
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise RuntimeError(str(error)) from error
    SimulationWindow(root)
    root.mainloop()

