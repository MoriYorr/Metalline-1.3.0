"""Independent integration and lifecycle checks for the simulation studio."""
# Проверки совместной работы редактора и окна. Особое внимание уделено сохранению настроек и
# принадлежности результатов тому запуску, для которого они рассчитаны.

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


# Проверяет завершение расчёта после изменения простоя в редакторе.
def test_outage_editor_event_queue_finishes() -> None:
    """Selecting outage rows must not recursively reschedule selection forever."""
    code = """
import tkinter as tk
from metalline.editor import ScenarioEditor
root = tk.Tk()
root.withdraw()
editor = ScenarioEditor(root)
editor.add_outage()
root.update()
editor.outage_vars['end'].set('1e999999999')
editor.add_outage()
root.update()
assert len(editor.outage_tree.get_children()) == 2
root.destroy()
print('editor-responsive')
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=False,
    )
    if "Can't find a usable init.tcl" in result.stderr:
        pytest.skip("Tcl/Tk недоступен в этой поставке Python")
    # Проверяем завершение обработки событий редактора простоя.
    assert result.returncode == 0, result.stderr
    assert "editor-responsive" in result.stdout

# Создаёт корневое окно для интеграционных проверок.
@pytest.fixture(scope="module")
def studio_root():
    """Reuse one Tcl interpreter to avoid platform library reload issues."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    root.withdraw()
    yield root
    root.destroy()


# Создаёт окно приложения с тестовым корнем Tk.
@pytest.fixture
def studio(studio_root):
    """Create isolated windows while retaining the module Tcl interpreter."""
    from metalline.gui import SimulationWindow

    window = SimulationWindow(studio_root)
    errors = []
    studio_root.report_callback_exception = lambda *args: errors.append(args)
    yield window, studio_root
    if window._poll is not None:
        studio_root.after_cancel(window._poll)
        window._poll = None
    window._closed = True
    window._visual.pause()
    for child in studio_root.winfo_children():
        child.destroy()
    studio_root.update()
    assert errors == []


# В тесте обрабатываем события Tk, пока фоновый расчёт не завершится.
# Обрабатывает события окна до завершения фонового расчёта.
def finish_run(window, root) -> None:
    """Drive the real event loop until the asynchronous run has completed."""
    from time import monotonic, sleep

    deadline = monotonic() + 5
    while window._busy and monotonic() < deadline:
        root.update()
        sleep(0.01)
    assert not window._busy
    assert window._records


# Проверяет запуск из формы и экспорт параметров именно рассчитанного сценария.
def test_form_runs_without_file_and_export_keeps_calculated_snapshot(
    studio, tmp_path, monkeypatch
) -> None:
    """Current values drive calculation and later edits cannot rewrite results."""
    import json
    from decimal import Decimal
    from metalline import gui

    window, root = studio
    window._editor.name_var.set("Исследование медного участка")
    window._editor.global_vars["horizon"].set("80")
    window.run_selected()
    finish_run(window, root)
    original = window._records[0]
    # Расчёт формы не требует файла, экспорт использует рассчитанные настройки.
    assert original.filename == "Исследование медного участка"
    assert original.scenario.horizon == 80
    assert original.result.horizon == 80
    window._editor.global_vars["horizon"].set("90,000001")
    assert "прежнего расчёта" in window._status.get()
    assert window._editor.scenario().horizon == Decimal("90.000001")
    output = tmp_path / "итоги.json"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_: str(output))
    window.save()
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["scenario"]["horizon"] == data["result"]["horizon"] == 80
    assert window._records[0] is original


# Проверяет сохранение и повторную загрузку параметров формы.
def test_current_form_save_and_reload_preserves_all_parameters(
    studio, tmp_path, monkeypatch
) -> None:
    """A saved editable file round-trips modified globals, route and outages."""
    from metalline import gui, load_scenario

    window, root = studio
    editor = window._editor
    editor.global_vars["horizon"].set("120,000001")
    editor.global_vars["batch_mass"].set("0,125")
    editor.global_vars["first_arrival"].set("1,000001")
    editor.global_vars["batch_limit"].set("0")
    editor.unlimited_var.set(False)
    editor.stage_tree.selection_set("1")
    root.update()
    editor.stage_vars["duration_jitter"].set("0,000001")
    editor.add_outage()
    editor.outage_vars["start"].set("5,000001")
    editor.outage_vars["end"].set("6,000001")
    expected = editor.scenario()
    output = tmp_path / "Мой участок.metalline"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_: str(output))
    window.save_current()
    # Сохранение и повторная загрузка должны сохранять параметры формы.
    assert load_scenario(output) == expected
    assert not list(tmp_path.glob(".metalline-*.tmp"))
    monkeypatch.setattr(gui.filedialog, "askopenfilenames", lambda **_: (str(output),))
    window.choose()
    assert editor.scenario() == expected
    assert window._paths == ()


# Проверяет сохранность файла при отмене или ошибке формы.
def test_cancel_and_invalid_form_leave_saved_file_intact(
    studio, tmp_path, monkeypatch
) -> None:
    """Canceled dialogs and validation failures do not replace user files."""
    from metalline import gui

    window, _ = studio
    output = tmp_path / "existing.metalline"
    output.write_text("original", encoding="utf-8")
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_: "")
    window.save_current()
    # Отмена и ошибочная форма не должны менять сохранённый файл.
    assert output.read_text(encoding="utf-8") == "original"
    calls = []
    monkeypatch.setattr(
        gui.filedialog, "asksaveasfilename", lambda **_: calls.append(True)
    )
    window._editor.global_vars["interarrival"].set("0")
    window.save_current()
    window.run_selected()
    assert not calls
    assert not window._busy
    assert window._editor.global_vars["interarrival"].get() == "0"
    assert window._editor.error_var.get()


# Проверяет переход от сравнения файлов к изменённой форме.
def test_edit_switches_comparison_to_current_form(studio, monkeypatch) -> None:
    """Editing the first loaded scenario exits the multi-file comparison mode."""
    from metalline import gui

    window, root = studio
    base = ROOT / "scenarios" / "base.json"
    faster = ROOT / "scenarios" / "faster_rolling.json"
    monkeypatch.setattr(
        gui.filedialog, "askopenfilenames", lambda **_: (str(base), str(faster))
    )
    window.choose()
    # После редактирования расчёт должен использовать текущую форму.
    assert window._paths == (base, faster)
    window._editor.global_vars["horizon"].set("24")
    assert window._paths == ()
    window.run_selected()
    finish_run(window, root)
    assert len(window._records) == 1
    assert window._records[0].scenario.horizon == 24


# Проверяет защиту от устаревших запусков и изменённых параметров.
def test_busy_generation_and_revision_protect_result_ownership(
    studio, monkeypatch
) -> None:
    """Ignore obsolete runs, freeze jobs, and label an edited in-flight result."""
    from metalline import gui, simulate
    from metalline.playback import Recording
    from metalline.reporting import RunRecord

    launched = []

    class HeldWorker:
        # Создаёт объект и подготавливает его начальные данные.
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        # Запоминает запуск вместо создания настоящего потока, чтобы тест управлял моментом
        # завершения.
        def start(self):
            launched.append(self.kwargs)

    monkeypatch.setattr(gui, "Thread", HeldWorker)
    window, root = studio
    window._editor.global_vars["horizon"].set("30")
    window.run_selected()
    generation = window._run_id
    window.run_selected()
    window.demo()
    window.choose()
    # Номер запуска и версия защищают от устаревших результатов.
    assert len(launched) == 1
    assert window._busy
    assert window._editor._entries["horizon"].instate(["disabled"])
    _, revision, paths, jobs = launched[0]["args"]
    assert not paths
    label, captured = jobs[0]
    window._editor.global_vars["horizon"].set("31")
    # Запущенный сценарий сохраняет исходные параметры после изменения формы.
    assert captured.horizon == 30
    recording = Recording()
    result = simulate(captured, observer=recording.append)
    record = RunRecord(label, captured, result)
    # Сообщение старого запуска специально подставлено для проверки защиты.
    window._pending.put(gui._RunFailure(generation - 1, "obsolete"))
    window._pending.put(gui._VisualRuns(generation, revision, (record,), (recording,)))
    finish_run(window, root)
    # Окно должно показать результат актуального запуска.
    assert window._records == (record,)
    assert window._records[0].result.horizon == 30
    assert "момент запуска" in window._status.get()
    assert window._editor._entries["horizon"].instate(["!disabled"])


# Проверяет отображение длинных названий и большого маршрута.
def test_long_names_many_stages_resize_and_scroll_reset(studio) -> None:
    """Long titles fit their cards and a replacement resets canvas scrolling."""
    from metalline import Scenario, StageConfig, simulate
    from metalline.models import TICKS_PER_MINUTE
    from metalline.playback import Recording
    from metalline.reporting import RunRecord

    window, root = studio
    stages = tuple(StageConfig("W" * 50 + str(i), 1, 0) for i in range(16))
    scenario = Scenario(2, 1, stages)
    recording = Recording()
    result = simulate(scenario, observer=recording.append)
    view = window._visual
    view.load((RunRecord("many.json", scenario, result),), (recording,))
    root.update()
    titles = [
        item for item in view.canvas.find_all()
        if view.canvas.type(item) == "text"
        and view.canvas.itemcget(item, "text").startswith("WWW")
    ]
    # Проверяем длинные названия, прокрутку и изменение размера окна.
    assert len(titles) == 16
    assert all(view.canvas.bbox(item)[2] - view.canvas.bbox(item)[0] <= 260
               for item in titles)
    view.canvas.xview_moveto(0.8)
    view.chart.yview_moveto(0.8)
    view.slider.set(2)
    root.update()
    assert view.time == 2 * TICKS_PER_MINUTE
    view.selector.event_generate("<<ComboboxSelected>>")
    root.update()
    assert view.time == 0
    assert view.canvas.xview()[0] == 0
    assert view.chart.yview()[0] == 0
    view.toggle()
    assert view._timer is not None
    view.clear()
    assert view._timer is None
    assert not view._playing
    assert not view.records


# Проверяет закрытие окна во время фоновой работы.
def test_closing_window_during_worker_has_no_tk_callback() -> None:
    """A calculation may finish after closure without touching destroyed Tk."""
    code = """
import tkinter as tk
from time import sleep
from metalline import gui
root = tk.Tk()
root.withdraw()
original = gui.simulate
def delayed(*args, **kwargs):
    sleep(0.1)
    return original(*args, **kwargs)
gui.simulate = delayed
window = gui.SimulationWindow(root)
window.run_selected()
assert window._busy
window.close()
assert window._closed and window._poll is None
sleep(0.3)
assert not window._pending.empty()
print('closed-without-callback')
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=False,
    )
    if "Can't find a usable init.tcl" in result.stderr:
        pytest.skip("Tcl/Tk недоступен в этой поставке Python")
    # Закрытие окна во время расчёта не должно вызывать ошибку Tk.
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert "closed-without-callback" in result.stdout
