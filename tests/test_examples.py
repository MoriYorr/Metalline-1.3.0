"""Acceptance checks for the published, reproducible scenario files."""
# Проверки готовых сценариев из папки scenarios. Сверяют ожидаемые результаты и повторяемость
# случайного сценария.

from __future__ import annotations

from pathlib import Path

import pytest

from metalline import load_scenario, simulate

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"


# Сверяет результаты готовых сценариев с ожидаемыми значениями.
@pytest.mark.parametrize(
    "name, completed, source, in_line, mass, lead",
    [
        ("base", 46, 9, 6, 552, 68),
        ("faster_rolling", 58, 0, 3, 696, 21),
        ("outage", 41, 15, 5, 492, 96.41463414634147),
        ("small_buffers", 46, 12, 3, 552, 68),
    ],
)
def test_packaged_deterministic_experiments(
    name: str,
    completed: int,
    source: int,
    in_line: int,
    mass: float,
    lead: float,
) -> None:
    """The scenarios used for the report reproduce its principal measurements."""
    result = simulate(load_scenario(SCENARIOS / f"{name}.json"))
    # Проверяем ожидаемые результаты поставляемых примеров.
    assert result.horizon == 480
    assert result.arrived == 61 == completed + source + in_line
    assert (result.completed, result.source_waiting, result.in_line) == (
        completed, source, in_line
    )
    assert result.output_mass == mass
    assert result.mean_lead_time == pytest.approx(lead)


# Проверяет повторяемость готового случайного сценария.
def test_packaged_stochastic_example_replays() -> None:
    """Two independent reads reproduce all reported statistics for seed 1729."""
    path = SCENARIOS / "stochastic.json"
    first = load_scenario(path)
    second = load_scenario(path)
    # Случайный пример должен воспроизводиться с тем же seed.
    assert first.seed == second.seed == 1729
    assert simulate(first) == simulate(second)
