"""Cross-check the event calendar against a one-minute-step reference model."""
# Независимая проверка движка. Простой пошаговый расчёт по времени сравнивается с результатами
# календаря событий.

from __future__ import annotations

from random import Random

import pytest

from metalline import Outage, Scenario, StageConfig, simulate


# Независимая модель проверяет состояние по шагам времени. Она нужна для сверки с календарём событий.
# Считает состояние по минутам независимо от календаря событий.
def minute_step(
    horizon: int,
    arrival_interval: int,
    first_arrival: int,
    batch_limit: int,
    durations: list[int],
    capacities: list[int],
    outages: list[list[tuple[int, int]]],
) -> tuple[list[int], list[list[int]], list[int], int]:
    """Make each stage do one minute of work per loop, with no event calendar."""
    size = len(durations)
    remaining: list[int | None] = [None] * size
    waiting = [0] * size
    areas = [0] * size
    exits: list[int] = []
    # State indices correspond to idle, processing, blocked, unavailable.
    occupancy = [[0] * 4 for _ in range(size)]
    arrived = 0
    # Контрольная модель идёт по целым минутам, включая границу горизонта.
    for minute in range(horizon + 1):
        if (
            minute >= first_arrival
            and (minute - first_arrival) % arrival_interval == 0
            and arrived < batch_limit
        ):
            waiting[0] += 1
            arrived += 1

        # Проверяем, какие машины доступны на текущей минуте.
        available = [
            not any(start <= minute < end for start, end in windows)
            for windows in outages
        ]
        # Повторяем мгновенные передачи, пока на этой минуте можно что-то переместить.
        while True:
            # Permit one elementary move at a time, giving downstream
            # positions the first chance to free space before an admission.
            # Сначала освобождаем место ближе к выходу линии.
            for stage in reversed(range(size)):
                if not available[stage]:
                    continue
                if remaining[stage] is None and waiting[stage]:
                    waiting[stage] -= 1
                    remaining[stage] = durations[stage]
                    break
                if remaining[stage] != 0:
                    continue
                next_stage = stage + 1
                if next_stage == size:
                    exits.append(minute)
                elif waiting[next_stage] < capacities[next_stage]:
                    waiting[next_stage] += 1
                elif (
                    capacities[next_stage] == 0
                    and remaining[next_stage] is None
                    and available[next_stage]
                ):
                    remaining[next_stage] = durations[next_stage]
                else:
                    continue
                remaining[stage] = None
                break
            else:
                break

        # На границе учитываем события, но следующий интервал времени уже не считаем.
        if minute == horizon:
            break
        # За следующую минуту накапливаем время каждого состояния.
        for stage, work in enumerate(remaining):
            areas[stage] += waiting[stage]
            if not available[stage]:
                occupancy[stage][3] += 1
            elif work is None:
                occupancy[stage][0] += 1
            elif work == 0:
                occupancy[stage][2] += 1
            else:
                occupancy[stage][1] += 1
                remaining[stage] = work - 1
    return exits, occupancy, areas, waiting[0]


# Сопоставляет результаты движка и пошагового расчёта на разных параметрах.
@pytest.mark.parametrize("fixture_seed", range(32))
def test_event_engine_against_minute_step(fixture_seed: int) -> None:
    """Compare outages, flow, and time integrals for reproducible small cases."""
    # Начальное число делает наборы параметров воспроизводимыми.
    rng = Random(fixture_seed)
    horizon = rng.randint(8, 24)
    arrival_interval = rng.randint(1, 3)
    first_arrival = rng.randint(0, 4)
    batch_limit = rng.randint(0, 16)
    size = rng.randint(1, 5)
    durations = [rng.randint(1, 4) for _ in range(size)]
    capacities = [0] + [rng.randint(0, 2) for _ in range(size - 1)]
    outages = []
    for _ in range(size):
        boundaries = sorted(rng.sample(range(horizon + 4), 4))
        outages.append(list(zip(boundaries[::2], boundaries[1::2])))
    expected_exits, expected_occupancy, queue_areas, source_waiting = minute_step(
        horizon,
        arrival_interval,
        first_arrival,
        batch_limit,
        durations,
        capacities,
        outages,
    )
    stages = tuple(
        StageConfig(
            f"Операция {index}",
            durations[index],
            capacities[index],
            outages=tuple(Outage(start, end) for start, end in outages[index]),
        )
        for index in range(size)
    )
    scenario = Scenario(
        horizon,
        arrival_interval,
        stages,
        batch_limit=batch_limit,
        first_arrival=first_arrival,
    )

    result = simulate(scenario)
    # Сверяем событийный расчёт с независимой поминутной моделью.
    assert result.completed_at == tuple(expected_exits)
    assert result.source_waiting == source_waiting
    assert result.source_average == pytest.approx(queue_areas[0] / horizon)
    assert result.arrived == result.completed + result.source_waiting + result.in_line
    for index, stage in enumerate(result.stages):
        actual = [stage.idle_time, stage.busy_time, stage.blocked_time, stage.down_time]
        assert actual == expected_occupancy[index]
        if index:
            assert stage.mean_queue == pytest.approx(queue_areas[index] / horizon)
