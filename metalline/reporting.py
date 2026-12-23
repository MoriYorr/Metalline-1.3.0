"""Единое представление показателей для командной строки и окна приложения."""
# Подготовка результатов для окна и командной строки. RunRecord связывает исходные настройки с
# результатом одного прогона.

from dataclasses import asdict, dataclass
from decimal import Decimal
from json import dumps
from pathlib import Path
from platform import python_version

from . import __version__
from .engine import simulate
from .models import Scenario
from .scenarios import load_scenario
from .statistics import SimulationResult


@dataclass(frozen=True, slots=True)
class RunRecord:
    """Исполненный сценарий с привязкой к исходному файлу."""

    # Имя исходного файла для отображения в сравнении и отчёте.
    filename: str
    # Настройки, с которыми действительно выполнялся этот прогон.
    scenario: Scenario
    # Результаты именно этого сценария.
    result: SimulationResult

    # Загружаем настройки, запускаем движок и сохраняем результат рядом с исходным сценарием.
    # Загружает сценарий, выполняет расчёт и связывает результат с исходным файлом.
    @classmethod
    def from_file(cls, path: Path) -> "RunRecord":
        """Загрузить файл и выполнить один прогон."""
        try:
            # Загружаем настройки до запуска расчёта.
            scenario = load_scenario(path)
            result = simulate(scenario)
        except (ValueError, OSError, RecursionError) as error:
            raise ValueError(f"{path}: {error}") from error
        # Связываем имя файла, исходные настройки и результат в одной записи.
        return cls(path.name, scenario, result)

    # Собирает данные запуска вместе с параметрами и версиями для экспорта.
    def payload(self) -> dict[str, object]:
        """Получить данные с версией приложения и параметрами прогона."""
        return {
            "filename": self.filename,
            "version": __version__,
            "python": python_version(),
            "scenario": asdict(self.scenario),
            "result": asdict(self.result),
        }


# Преобразует один или несколько запусков в JSON.
def records_json(records: tuple[RunRecord, ...]) -> str:
    """Сериализовать один или несколько прогонов в JSON без NaN и Infinity."""
    # Для каждого прогона готовим данные, пригодные для записи в JSON.
    payloads = [record.payload() for record in records]
    # Один прогон выдаём объектом, несколько прогонов — списком объектов.
    data = payloads[0] if len(payloads) == 1 else payloads
    return dumps(data, indent=2, allow_nan=False, default=_json_number)


# Переводит Decimal в число, поддерживаемое JSON.
def _json_number(value: object) -> float:
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"Неподдерживаемый тип: {type(value).__name__}")


# Форматирует числовой показатель или выводит н/д, если значения нет.
def _measure(value: float | None) -> str:
    return "н/д" if value is None else f"{value:.4f}"


# Здесь числа превращаются в текст отчёта. Сам расчёт уже выполнен.
# Собирает текстовую сводку выпуска, очередей и времени работы машин.
def records_text(records: tuple[RunRecord, ...]) -> str:
    """Сформировать читаемую сводку с диагностикой по агрегатам."""
    lines = [f"Metalline {__version__} / Python {python_version()}"]
    for record in records:
        result = record.result
        stages = result.stages
        # Находим наибольшую фактическую долю времени обработки среди операций.
        max_load = max(stage.utilization for stage in stages)
        # При одинаковой загрузке перечисляем все операции с максимальным значением.
        observed = ", ".join(
            stage.name for stage in stages if stage.utilization == max_load
        )
        # Подготавливаем значение времени для текста, включая случай без выпуска.
        lead_time = _measure(result.mean_lead_time)
        lines.extend(
            (
                "",
                f"{record.filename}, горизонт {result.horizon:g} мин, "
                f"seed {record.scenario.seed}",
                f"Поступило {result.arrived}; выпущено {result.completed}; "
                f"остаток {result.wip} (перед линией {result.source_waiting}, "
                f"в линии {result.in_line})",
                f"Выпуск {result.output_mass:.4f} т; "
                f"темп {result.throughput_mass_per_hour:.4f} т/ч; "
                f"среднее время выпущенных партий {lead_time} мин",
                f"Внешняя очередь: пик {result.source_peak}; "
                f"средняя {result.source_average:.4f} партии",
            ),
        )
        for stage in stages:
            lines.extend(
                (
                    f"  {stage.name}. Загрузка {stage.utilization:.2%}, "
                    f"пик очереди {stage.peak_queue}, "
                    f"средняя {stage.mean_queue:.4f}",
                    f"    Работа {stage.busy_time:g}, "
                    f"ожидание {stage.idle_time:g}, "
                    f"блокировка {stage.blocked_time:g}, "
                    f"простой {stage.down_time:g} мин",
                    f"    Начато {stage.started}, закончено {stage.finished}, "
                    f"передано {stage.transferred}",
                ),
            )
        if max_load:
            lines.append(f"Наибольшая фактическая доля работы: {observed}.")
    return "\n".join(lines)
