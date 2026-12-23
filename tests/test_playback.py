"""Проверки точной записи, прогресса, отказов и границ воспроизведения."""
# Проверки записи снимков: расчёт должен давать те же результаты с записью и без неё. Отдельно
# проверяются остановки и предел записи.

from pathlib import Path

import pytest

from metalline import Outage, Scenario, StageConfig, load_scenario, simulate
from metalline.models import TICKS_PER_MINUTE
from metalline.playback import Recording
from metalline.statistics import MachineState


# Проверяет, что запись снимков не меняет результат и баланс партий.
@pytest.mark.parametrize("name", (
    "base", "faster_rolling", "outage", "small_buffers",
    "large_buffers", "stochastic",
))
def test_recording_preserves_results_and_material_balance(name: str) -> None:
    """Наблюдение не меняет итогов, баланса и ограничений очередей."""
    path = Path(__file__).resolve().parents[1] / "scenarios" / f"{name}.json"
    scenario = load_scenario(path)
    recording = Recording()
    actual = simulate(scenario, observer=recording.append)
    # Запись снимков не должна менять численный результат или баланс партий.
    assert actual == simulate(scenario)
    assert len(set(recording.times)) == len(recording.times)
    assert recording.times == sorted(recording.times)
    assert recording.times[0] == 0
    assert recording.times[-1] == 480 * TICKS_PER_MINUTE
    for frame in recording.frames:
        occupied = sum(m.queued + (m.batch is not None) for m in frame.machines)
        assert frame.arrived == frame.completed + frame.source_waiting + occupied
        for machine, config in zip(frame.machines, scenario.stages):
            assert machine.queued <= config.buffer_capacity
    last = recording.frames[-1]
    assert last.completed == actual.completed
    assert last.source_waiting == actual.source_waiting


# Проверяет остановку и продолжение индикатора готовности.
def test_progress_stops_during_outage_and_resumes_after_repair() -> None:
    """Визуальный прогресс сохраняет выполненную долю во время ремонта."""
    scenario = Scenario(
        14, 20, (StageConfig("Стан", 10, 0, outages=(Outage(3, 7),)),),
        batch_limit=1,
    )
    recording = Recording()
    simulate(scenario, observer=recording.append)
    ticks = TICKS_PER_MINUTE
    working = recording.frames[recording.index_at(2 * ticks)]
    # Прогресс обработки замораживается при ремонте и продолжается после него.
    assert working.machines[0].progress(2 * ticks) == pytest.approx(0.2)
    failed = recording.frames[recording.index_at(5 * ticks)]
    assert failed.machines[0].state == MachineState.DOWN
    assert failed.machines[0].batch == 1
    assert failed.machines[0].progress(2 * ticks) == pytest.approx(0.3)
    repaired = recording.frames[recording.index_at(8 * ticks)]
    assert repaired.machines[0].progress(ticks) == pytest.approx(0.4)
    assert recording.frames[-1].completed == 1
    assert recording.frames[-1].machines[0].batch is None


# Проверяет снимки начала и нулевого горизонта.
def test_empty_start_and_zero_horizon_are_observable() -> None:
    """Снимок в нуле учитывает события в нуле, поздний старт остаётся пустым."""
    stage = (StageConfig("Нагрев", 1, 0),)
    recording = Recording()
    simulate(Scenario(0, 1, stage), observer=recording.append)
    # Даже пустой или нулевой прогон должен иметь доступный снимок.
    assert len(recording.frames) == 1
    assert recording.frames[0].arrived == 1
    assert recording.frames[0].machines[0].state == MachineState.BUSY
    later = Recording()
    simulate(Scenario(5, 1, stage, first_arrival=4), observer=later.append)
    assert later.frames[0].arrived == 0
    assert later.frames[-1].completed == 1


# Проверяет сообщение при превышении лимита снимков.
def test_recording_limit_has_explicit_error() -> None:
    """Слишком большая запись прерывается с объяснением ограничения."""
    scenario = Scenario(20, 1, (StageConfig("Стан", 2, 0),))
    recording = Recording(max_frames=2)
    with pytest.raises(ValueError, match="более 2 снимков"):
        simulate(scenario, observer=recording.append)
