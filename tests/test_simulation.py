"""Independent verification against hand calculations and a recurrence oracle."""
# Проверки движка на небольших примерах. Здесь проверяются очереди, блокировки, простои,
# граница времени и ошибки входных данных.

from __future__ import annotations

from itertools import product
from pathlib import Path

import pytest

from metalline import Outage, Scenario, StageConfig, load_scenario, simulate


# Помощник создаёт короткий сценарий для проверок движка.
# Создаёт короткий сценарий с заданными длительностями, накопителями и остановками.
def line(
    *,
    horizon: float = 14,
    interarrival: float = 1,
    capacities: tuple[int, int] = (0, 0),
    durations: tuple[float, float, float] = (1, 4, 1),
    batch_limit: int | None = 3,
    first_arrival: float = 0,
) -> Scenario:
    """Build a deterministic three-stage line with explicit fixture parameters."""
    names = ("Нагрев", "Прокатка", "Охлаждение")
    stages = tuple(
        StageConfig(name, duration, capacity)
        for name, duration, capacity in zip(names, durations, (0, *capacities))
    )
    return Scenario(
        horizon,
        interarrival,
        stages,
        batch_mass=2.5,
        batch_limit=batch_limit,
        first_arrival=first_arrival,
    )


# Проверяет баланс партий и включение выпуска на границе горизонта.
def test_balanced_line_and_inclusive_horizon() -> None:
    """An arrival and a completion at the horizon both enter the counts."""
    result = simulate(
        line(horizon=10, interarrival=2, durations=(2, 2, 2), batch_limit=None)
    )
    # На границе 10 минут учитываются и поступление, и выпуск. Далее проверяем баланс и единицы
    # измерения.
    assert (result.arrived, result.completed, result.wip) == (6, 3, 3)
    assert result.completed_at == (6, 8, 10)
    assert result.output_mass == 7.5
    assert result.throughput_mass_per_hour == 45
    assert result.mean_lead_time == 6
    assert [stage.busy_time for stage in result.stages] == [10, 8, 6]


# Готовая партия остаётся на машине, если дальше нет места.
# Проверяет блокировку при прямой передаче без накопителя.
def test_blocking_after_service_without_waiting_space() -> None:
    """A completed batch occupies its upstream server until direct transfer."""
    result = simulate(line())
    heat, roll, cool = result.stages
    # Без мест ожидания готовая партия удерживает станок до передачи. Проверяем выпуск и время
    # блокировки.
    assert result.completed_at == (6, 10, 14)
    assert result.mean_lead_time == 9
    assert (heat.busy_time, heat.blocked_time, heat.idle_time) == (3, 6, 5)
    assert roll.utilization == pytest.approx(12 / 14)
    assert all(stage.mean_queue == stage.peak_queue == 0 for stage in result.stages)
    assert result.source_peak == 1
    assert result.source_average == pytest.approx(3 / 14)
    assert (cool.started, cool.finished, cool.transferred) == (3, 3, 3)


# Проверяет вместимость и среднюю длину очереди по времени.
def test_finite_buffer_limits_blocking_and_has_time_weighted_mean() -> None:
    """Queue occupancy of one over [2, 9) gives an area of 7 batch-minutes."""
    result = simulate(line(capacities=(1, 0)))
    heat, roll, _ = result.stages
    # Одно место перед прокаткой сокращает блокировку. Средняя очередь считается по времени: 7
    # партий-минут за 14 минут.
    assert result.completed_at == (6, 10, 14)
    assert heat.blocked_time == 2
    assert roll.peak_queue == 1
    assert roll.mean_queue == pytest.approx(7 / 14)
    assert result.source_average == 0


# Проверяет учёт блокировки до конца наблюдения.
def test_horizon_cuts_through_blocking_after_completion() -> None:
    """Technical operation completion is distinct from material transfer."""
    result = simulate(line(horizon=3))
    heat, roll, cool = result.stages
    # К концу наблюдения обработка закончилась, но передача ещё не произошла. Проверяем эти
    # счётчики отдельно.
    assert (heat.started, heat.finished, heat.transferred) == (2, 2, 1)
    assert (heat.busy_time, heat.blocked_time) == (2, 1)
    assert (roll.started, roll.finished, roll.transferred) == (1, 0, 0)
    assert cool.started == 0
    assert result.wip == 3
    assert result.source_average == pytest.approx(1 / 3)
    assert result.mean_lead_time is None


# После ремонта обработка продолжается с остатка времени.
# Проверяет продолжение обработки и пропуск старого завершения после остановки.
# Проверка важна для старого завершения после ремонта: оно не должно выпускать партию раньше
# срока.
def test_preempt_resume_ignores_stale_completion_event() -> None:
    """A four-minute operation works two minutes before a two-minute outage."""
    stage = StageConfig("Прокатка", 4, 0, outages=(Outage(2, 4),))
    result = simulate(Scenario(9, 1, (stage,), batch_limit=1))
    record, = result.stages
    # Из четырёх минут обработки две проходят до отказа. После двух минут ремонта остаётся ещё
    # две.
    assert result.completed_at == (6,)
    assert (record.started, record.finished, record.transferred) == (1, 1, 1)
    assert (record.idle_time, record.busy_time, record.down_time) == (3, 4, 2)


# При совпадении времени проверяем порядок завершения и отказа.
# Проверяет совпадение завершения и начала отказа.
# При совпадении времени проверяем раздельно завершение обработки и передачу партии.
def test_first_completion_at_failure_counts_before_material_release() -> None:
    """A completion at failure is recorded, and repair permits its transfer."""
    stage = StageConfig("Прокатка", 4, 0, outages=(Outage(4, 6),))
    early = simulate(Scenario(4, 1, (stage,), batch_limit=1))
    final = simulate(Scenario(6, 1, (stage,), batch_limit=1))
    # Завершение совпало с началом отказа. До ремонта партия считается обработанной, но остаётся
    # на станке.
    assert early.completed_at == ()
    assert early.stages[0].finished == 1
    assert early.stages[0].transferred == 0
    assert final.completed_at == (6,)
    assert final.stages[0].busy_time == 4
    assert final.stages[0].down_time == 2


# Проверяет соседние простои без возможности передачи между ними.
def test_adjacent_outages_leave_no_instant_for_dispatch() -> None:
    """Both changes at t=2 are processed before the dispatch step."""
    stage = StageConfig("Нагрев", 1, 0, outages=(Outage(0, 2), Outage(2, 5)))
    result = simulate(Scenario(6, 1, (stage,), batch_limit=1))
    # Два соседних простоя не оставляют времени для запуска между ними.
    assert result.completed_at == (6,)
    assert result.source_average == pytest.approx(5 / 6)
    assert result.stages[0].down_time == 5


# Проверяет приём партии в свободный накопитель при остановленной машине.
def test_input_buffer_admits_batch_while_server_is_down() -> None:
    """The waiting area can receive material while its server is down."""
    heat = StageConfig("Нагрев", 1, 0)
    roll = StageConfig("Прокатка", 1, 1, outages=(Outage(0, 4),))
    result = simulate(Scenario(5, 1, (heat, roll), batch_limit=1))
    # Во время ремонта следующего станка партия может занять свободное место перед ним.
    assert result.completed_at == (5,)
    assert result.stages[0].blocked_time == 0
    assert result.stages[1].peak_queue == 1
    assert result.stages[1].mean_queue == pytest.approx(3 / 5)


# Проверяет поступление на нулевой отметке при нулевом горизонте.
def test_zero_horizon_with_first_arrival() -> None:
    """At t=0 a batch may start, but no duration has yet accumulated."""
    result = simulate(line(horizon=0))
    # При нулевом горизонте поступление уже учитывается, но время состояний ещё не накоплено.
    assert (result.arrived, result.completed, result.wip) == (1, 0, 1)
    assert result.stages[0].started == 1
    assert result.mean_lead_time is None
    assert result.throughput_mass_per_hour == result.source_average == 0
    for stage in result.stages:
        assert stage.utilization == 0
        assert stage.idle_time == stage.busy_time == stage.blocked_time == 0
        assert stage.down_time == 0


# Проверяет сценарии без поступлений в пределах наблюдения.
@pytest.mark.parametrize(
    "batch_limit, first_arrival",
    [(0, 0), (1, 11)],
)
def test_no_arrivals(batch_limit: int, first_arrival: float) -> None:
    """No batches arrive when capped at zero or starting after the horizon."""
    result = simulate(
        line(horizon=10, batch_limit=batch_limit, first_arrival=first_arrival)
    )
    # Проверяем два способа получить ноль поступлений: лимит ноль или первая поставка позже
    # горизонта.
    assert result.arrived == result.completed == result.wip == 0
    assert result.output_mass == 0
    assert all(stage.idle_time == 10 for stage in result.stages)


# Проверяет совпадение дробных отметок на границе горизонта.
def test_fractional_timestamps_bundle_at_exact_horizon() -> None:
    """Service 0.1 + 0.2 minute completes exactly at t=0.3."""
    stages = (StageConfig("A", 0.1, 0), StageConfig("B", 0.2, 0))
    result = simulate(Scenario(0.3, 0.1, stages))
    # Сумма 0,1 и 0,2 минуты должна попасть точно на границу 0,3.
    assert result.arrived == 4
    assert result.completed_at == (0.3,)
    assert result.wip == 3


# Проверяет повторяемость случайных длительностей и их границы.
def test_seeded_runs_are_replayed_and_respect_jitter_bounds() -> None:
    """Isolated one-stage batches reveal sampled operation durations directly."""
    stages = (StageConfig("Нагрев", 2, 0, duration_jitter=0.5),)
    base = Scenario(120, 10, stages, batch_limit=12, seed=99)
    same = Scenario(120, 10, stages, batch_limit=12, seed=99)
    different = Scenario(120, 10, stages, batch_limit=12, seed=101)
    reference = simulate(base)
    # Одинаковое начальное значение генератора должно воспроизводить весь результат.
    assert reference == simulate(base) == simulate(same)
    assert reference.completed_at != simulate(different).completed_at
    assert reference.completed == 12
    for index, completion in enumerate(reference.completed_at):
        assert 1.5 <= completion - 10 * index <= 2.5


# Независимо рассчитывает моменты выпуска для проверки событийного движка.
def departures(
    capacities: tuple[int, int], durations: tuple[int, int, int], count: int
) -> tuple[int, ...]:
    """Compute releases without an event heap or mutable equipment states."""
    start_rows: list[list[int]] = []
    release_rows: list[list[int]] = []
    for job in range(count):
        starts: list[int] = []
        releases: list[int] = []
        for stage, duration in enumerate(durations):
            arrival = job if stage == 0 else releases[stage - 1]
            predecessor = 0 if job == 0 else release_rows[job - 1][stage]
            starts.append(max(arrival, predecessor))
            completion = starts[-1] + duration
            if stage < len(capacities):
                capacity = capacities[stage]
                # Direct transfer requires the previous batch's release. At a
                # positive capacity a free slot comes from a downstream start.
                if capacity == 0 and job > 0:
                    completion = max(completion, release_rows[job - 1][stage + 1])
                if capacity > 0 and job >= capacity:
                    completion = max(completion, start_rows[job - capacity][stage + 1])
            releases.append(completion)
        start_rows.append(starts)
        release_rows.append(releases)
    return tuple(row[-1] for row in release_rows)


# Сверяем результат движка с расчётом по формулам.
# Сравнивает моменты выпуска с расчётной формулой.
@pytest.mark.parametrize("capacities", list(product(range(3), repeat=2)))
@pytest.mark.parametrize("durations", [(1, 4, 2), (2, 1, 4), (3, 3, 3)])
def test_deterministic_recurrence(
    capacities: tuple[int, int], durations: tuple[int, int, int]
) -> None:
    """Compare every exit timestamp for 12 batches in 27 line configurations."""
    count = 12
    for horizon in (15, 100):
        expected = tuple(
            time
            for time in departures(capacities, durations, count)
            if time <= horizon
        )
        scenario = line(
            horizon=horizon,
            capacities=capacities,
            durations=durations,
            batch_limit=count,
        )
        result = simulate(scenario)
        # Сверяем результат движка с независимо вычисленной последовательностью сроков.
        assert result.completed_at == expected
        assert result.wip == result.arrived - result.completed
        assert result.output_mass == result.completed * 2.5
        for stage, capacity in zip(result.stages, (0, *capacities)):
            assert stage.transferred <= stage.finished <= stage.started
            assert stage.started <= result.arrived
            assert 0 <= stage.mean_queue <= stage.peak_queue <= capacity
            total_time = (
                stage.idle_time + stage.busy_time + stage.blocked_time + stage.down_time
            )
            assert total_time == horizon


# Проверяет отклонение некорректного JSON.
@pytest.mark.parametrize(
    "contents",
    [
        "{",
        "[]",
        '{"horizon": 1, "horizon": 2, "interarrival": 1, "stages": []}',
        '{"horzion": 10, "interarrival": 1, "stages": []}',
        '{"horizon": NaN, "interarrival": 1, "stages": []}',
        '{"horizon": 10, "interarrival": 1, "stages": [{"name": "A", "duration": 1, '
        '"buffer_capacity": 0, "capacity": 9}]}',
    ],
)
def test_bad_json_rejected(tmp_path: Path, contents: str) -> None:
    """A scenario reader rejects malformed structures and unknown properties."""
    path = tmp_path / "bad.json"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError):
        load_scenario(path)


# Проверяет недопустимые значения горизонта.
@pytest.mark.parametrize(
    "value",
    [-1, True, float("nan"), float("inf"), 0.0000001, 1_000_000_001],
)
def test_invalid_clock_horizon(value: float) -> None:
    """The fixed-resolution clock rejects nonnumeric and unsupported times."""
    with pytest.raises(ValueError):
        line(horizon=value)


# Проверяет ограничения длительности, разброса и вместимости.
@pytest.mark.parametrize(
    "duration, capacity, jitter",
    [(0, 0, 0), (1, -1, 0), (1, 0, 1), (1, True, 0), (1, 0, 2)],
)
def test_invalid_stage_parameters(duration: int, capacity: int, jitter: int) -> None:
    """Stage capacities are counts and operations must remain strictly positive."""
    with pytest.raises(ValueError):
        StageConfig("Операция", duration, capacity, jitter)


# Проверяет запрет пересекающихся и неупорядоченных простоев.
def test_overlapping_and_unordered_outages_rejected() -> None:
    """The calendar receives unambiguous, sorted half-open outage intervals."""
    for windows in (
        (Outage(1, 3), Outage(2, 4)),
        (Outage(3, 4), Outage(1, 2)),
    ):
        with pytest.raises(ValueError):
            StageConfig("Операция", 1, 0, outages=windows)


# Проверяет ограничения массы партии.
@pytest.mark.parametrize(
    "mass",
    [0.0, -1, True, float("inf"), float("nan")],
)
def test_invalid_batch_mass(mass: float) -> None:
    """Only strictly positive finite numeric masses belong in the scenario."""
    with pytest.raises(ValueError):
        Scenario(10, 1, (StageConfig("Нагрев", 1, 0),), batch_mass=mass)


# Проверяет уникальность названий и нулевой первый накопитель.
def test_invalid_stage_names_and_source_buffer() -> None:
    """The source has its own queue and stage names remain unambiguous."""
    with pytest.raises(ValueError):
        Scenario(10, 1, (StageConfig("Нагрев", 1, 1),))
    with pytest.raises(ValueError):
        Scenario(10, 1, (StageConfig("Нагрев", 1, 0), StageConfig(" нагрев ", 1, 2)))


# Слишком большой расчёт должен завершаться понятной ошибкой.
# Проверяет понятную ошибку при превышении лимита событий.
def test_event_limit_has_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """An exceeded event budget is reported without a partial result."""
    from metalline import engine

    monkeypatch.setattr(engine, "MAX_EVENTS", 2)
    with pytest.raises(ValueError, match="2"):
        simulate(line(horizon=10))
