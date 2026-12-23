"""Регрессия новых стратегий и обмена между потоком и окном."""
# Проверки стратегий длительности и экспорта, а также передачи снимков наблюдателям.
import csv
import json
import time
from dataclasses import replace
from pathlib import Path
from random import Random
import pytest

from metalline import load_scenario, simulate
from metalline.durations import DurationStrategyFactory, FixedDuration, UniformDuration
from metalline.exporters import export_report
from metalline.models import to_ticks
from metalline.observers import EventLogObserver, Observers, ProgressObserver, RecordingObserver
from metalline.playback import Recording
from metalline.reporting import RunRecord, records_text

DATA = Path(__file__).resolve().parents[1] / "scenarios"
BASE = load_scenario(DATA / "base.json")


# Проверяет постоянную длительность стратегии.
def test_fixed():
    strategy = DurationStrategyFactory.create(BASE.stages[1], 7, 1)
    # Постоянная стратегия должна каждый раз возвращать заданную длительность.
    assert isinstance(strategy, FixedDuration)
    assert strategy.sample() == strategy.sample() == 10_000_000


# При одинаковом начальном числе последовательность случайных длительностей должна повторяться.
# Сверяет случайные длительности с ожидаемой последовательностью генератора.
def test_uniform_matches_previous_rng():
    stage = load_scenario(DATA / "stochastic.json").stages[1]
    strategy = DurationStrategyFactory.create(stage, 1729, 1)
    # Сверяем случайные длительности с ожидаемой последовательностью генератора.
    assert isinstance(strategy, UniformDuration)
    rng = Random("1729:1")
    for _ in range(80):
        assert strategy.sample() == 10_000_000 + rng.randint(-2_000_000, 2_000_000)


# Проверяет передачу снимков подписчикам без изменения результата расчёта.
@pytest.mark.parametrize("path", sorted(DATA.glob("*.json")), ids=lambda p: p.stem)
def test_subscribers(path):
    case = load_scenario(path)
    rec, log, values = Recording(), EventLogObserver(3), []
    progress = ProgressObserver(to_ticks(case.horizon, "horizon"), values.append)
    result = simulate(case, observer=Observers(RecordingObserver(rec), log, progress))
    # Проверяем передачу снимков подписчикам.
    assert result == simulate(case)
    assert values == sorted(set(values)) and values[0] == 0 and values[-1] == 100
    assert len(log.lines) == 3
    assert [float(row.split()[0]) for row in log.lines] == pytest.approx(
        [t / 1_000_000 for t in rec.times[-3:]])
    assert int(log.lines[-1].split()[-1]) == result.completed


# Проверяет прогресс и журнал для нескольких запусков с нулевым горизонтом.
def test_zero_horizon_and_multiple_jobs():
    log, values = EventLogObserver(), []
    for index in range(2):
        simulate(replace(BASE, horizon=0),
                 observer=Observers(log, ProgressObserver(0, values.append, index, 2)))
    # Проверяем расчёт прогресса при нулевом горизонте и нескольких сценариях.
    assert values == [50, 100] and len(log.lines) == 1
    assert log.lines[0].split()[1:] == ["1", "0", "1", "0"]


# Проверяет содержимое CSV и защиту текстовых полей от формул.
def test_csv(tmp_path):
    path = tmp_path / "отчёт.CSV"
    records = tuple(RunRecord(label, case, simulate(case)) for label, case in
                    [("=1+1", BASE), ("Нагрев; 1", replace(BASE, horizon=0))])
    export_report(records, path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=";"))
    # Проверяем содержимое CSV, включая значения показателей и безопасное имя файла.
    assert len(rows) == 3 and rows[1][0] == "'=1+1"
    assert rows[2][0] == "Нагрев; 1" and rows[2][7] == ""
    assert rows[1][4:6] == ["46", "552.0"]


# Проверяет отказ от экспорта в неизвестный формат без изменения файла.
def test_unsupported_extension(tmp_path):
    path = tmp_path / "sample.dat"
    path.write_text("original")
    with pytest.raises(ValueError):
        export_report((), path)
    # Неизвестный формат экспорта должен вызвать ошибку.
    assert path.read_text() == "original"


# Проверяет журнал и экспорт результатов из окна.
def test_window_export_and_log(monkeypatch, tmp_path):
    from metalline import gui
    root = gui.tk.Tk()
    root.withdraw()
    try:
        window = gui.SimulationWindow(root)
        window._paths = (DATA / "base.json", DATA / "outage.json")
        window.run_selected()
        deadline = time.monotonic() + 10
        while window._busy and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        assert not window._busy and window._progress["value"] == 100
        log = window._log.get("1.0", "end")
        assert "base.json" in log and "outage.json" in log
        # Проверяем экспорт каждого поддерживаемого формата.
        for suffix in ("txt", "json", "csv"):
            path = tmp_path / ("Итоги." + suffix)
            monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kw: str(path))
            window.save()
            output = path.read_text(encoding="utf-8-sig")
            if suffix == "txt":
                assert output.strip() == records_text(window._records).strip()
            elif suffix == "json":
                assert [r["result"]["completed"] for r in json.loads(output)] == [46, 41]
            else:
                assert len(output.splitlines()) == 3
        window._load_configuration(BASE, "Базовый")
        assert not window._log.get("1.0", "end").strip() and window._progress["value"] == 0
    finally:
        root.destroy()

