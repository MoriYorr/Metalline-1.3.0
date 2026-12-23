"""Smoke-test the Tk widgets and real worker on installations with Tcl/Tk."""
# Проверки окна: расчёт, сравнение, сохранение, восстановление после ошибок и управление
# просмотром.

from __future__ import annotations

import json
from pathlib import Path
from time import monotonic, sleep
from typing import Callable

import pytest


# Обрабатываем события окна до выполнения условия или истечения времени.
# Обрабатывает события Tk до выполнения условия или истечения времени ожидания.
def wait_until(update: Callable[[], None], ready: Callable[[], bool]) -> None:
    """Drive the Tk event queue until the worker reports or the deadline expires."""
    deadline = monotonic() + 5
    while not ready() and monotonic() < deadline:
        update()
        sleep(0.01)
    assert ready(), "Ответ рабочего потока не получен за 5 секунд"


# Проверяет расчёт, сравнение, сохранение и восстановление окна после ошибки.
def test_gui_calculates_compares_saves_and_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use real Tk buttons and simulate decisions in native file dialogs."""
    tk = pytest.importorskip("tkinter")
    from metalline import gui

    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tcl/Tk недоступен: {error}")
    root.withdraw()
    try:
        window = gui.SimulationWindow(root)
        inputs = Path(__file__).resolve().parents[1] / "scenarios"
        base, faster = inputs / "base.json", inputs / "faster_rolling.json"
        output = tmp_path / "результат.json"
        monkeypatch.setattr(
            gui.filedialog, "askopenfilenames", lambda **_: (str(base), str(faster))
        )
        monkeypatch.setattr(
            gui.filedialog, "asksaveasfilename", lambda **_: str(output)
        )
        window._open_button.invoke()
        # Проверяем расчёт, сравнение, сохранение и восстановление окна после ошибки.
        assert window._run_button.instate(["!disabled"])
        window._run_button.invoke()
        assert window._open_button.instate(["disabled"])
        wait_until(root.update, lambda: window._save_button.instate(["!disabled"]))
        assert "Выполнено сценариев: 2" in window._status.get()
        assert "552.0000 т" in window._display.get("1.0", "end")
        assert "696.0000 т" in window._display.get("1.0", "end")
        window._save_button.invoke()
        data = json.loads(output.read_text(encoding="utf-8"))
        assert [record["result"]["completed"] for record in data] == [46, 58]

        invalid = tmp_path / "invalid.json"
        invalid.write_text("{", encoding="utf-8")
        monkeypatch.setattr(
            gui.filedialog, "askopenfilenames", lambda **_: (str(invalid),)
        )
        window._open_button.invoke()
        window._run_button.invoke()
        wait_until(root.update, lambda: window._open_button.instate(["!disabled"]))
        assert "Ошибка сценария" in window._status.get()
        assert invalid.name in window._display.get("1.0", "end")
        assert window._run_button.instate(["!disabled"])
        assert window._save_button.instate(["disabled"])
    finally:
        root.destroy()


# Проверяет управление просмотром, диаграммы и закрытие окна.
def test_visual_playback_controls_charts_and_shutdown() -> None:
    """Просмотр отражает отказ, работает с нулевым горизонтом и закрытием."""
    tk = pytest.importorskip("tkinter")
    from metalline import Scenario, StageConfig, simulate
    from metalline import gui
    from metalline.models import TICKS_PER_MINUTE
    from metalline.playback import Recording
    from metalline.reporting import RunRecord

    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"Tcl/Tk недоступен: {error}")
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    try:
        window = gui.SimulationWindow(root)
        window._demo_button.invoke()
        wait_until(root.update, lambda: bool(window._records))
        view = window._visual
        view.pause()
        view.slider.set(130)
        root.update()
        # Проверяем управление просмотром, графики и закрытие окна.
        assert view.time == 130 * TICKS_PER_MINUTE
        texts = [view.canvas.itemcget(item, "text")
                 for item in view.canvas.find_all()
                 if view.canvas.type(item) == "text"]
        assert "Отказ / ремонт" in texts
        assert any("Партия" in text for text in texts)
        assert "130.00" in view.clock.get()
        view.step_button.invoke()
        root.update()
        assert view.time > 130 * TICKS_PER_MINUTE
        view.slider.set(480)
        root.update()
        assert "Выпущено  41" in view.counters.get()
        view.toggle()
        root.update()
        assert view.time < 480 * TICKS_PER_MINUTE
        assert view._playing
        view.pause()
        assert not view._playing
        assert view._timer is None
        assert view.chart.find_all()

        zero = Scenario(0, 1, (StageConfig("Нагрев", 1, 0),))
        recording = Recording()
        result = simulate(zero, observer=recording.append)
        view.load((RunRecord("zero.json", zero, result),), (recording,))
        view.toggle()
        view.step()
        root.update()
        assert view.time == 0
        assert not view._playing
    finally:
        root.destroy()
    assert errors == []
