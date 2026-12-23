"""Воспроизвести эксперименты курсовой и сохранить данные для проверки."""
# Запуск учебных экспериментов из папки scenarios. Скрипт сохраняет результаты сценариев и
# повторных запусков с разными начальными числами.

import argparse
import csv
import json
import platform
from dataclasses import asdict, replace
from pathlib import Path
from statistics import mean, stdev
from typing import TypedDict

from metalline import __version__, load_scenario, simulate

# Имена сценариев, которые скрипт загружает и сравнивает.
CASES = (
    "base",
    "faster_rolling",
    "small_buffers",
    "large_buffers",
    "outage",
    "stochastic",
)
# Начальные значения генератора для 30 независимых повторов.
REPLICATION_SEEDS = range(1729, 1759)


class Replication(TypedDict):
    """Измерения одного прогона для итоговой таблицы репликаций."""

    # Начальное значение генератора для повторного воспроизведения опыта.
    seed: int
    # Число выпущенных партий в этом повторе.
    completed: int
    # Среднее время выпущенной партии или None при отсутствии выпуска.
    mean_lead_time: float | None
    # Темп выпуска в тоннах в час для этого повтора.
    throughput_mass_per_hour: float


# Для случайного сценария выполняются 30 прогонов с разными seed. Затем считаются среднее и выборочное стандартное отклонение.
# Выполняет готовые сценарии и серию случайных запусков, затем сохраняет результаты и сводку.
def main() -> None:
    """Прочитать сценарии рядом со скриптом и записать JSON и CSV."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("results"))
    # Получаем путь, куда пользователь хочет сохранить результаты.
    args = parser.parse_args()
    # Ищем папку сценариев рядом со скриптом, независимо от текущей папки запуска.
    scenarios_dir = Path(__file__).resolve().parent / "scenarios"
    args.output.mkdir(parents=True, exist_ok=True)

    # Собираем результаты именованных сценариев для общего JSON.
    cases = {}
    # Каждый подготовленный сценарий считаем на одинаковом наборе правил.
    for name in CASES:
        # Для каждого имени открываем соответствующий файл сценария.
        path = scenarios_dir / f"{name}.json"
        # Сохраняем рядом исходные параметры и результаты расчёта.
        cases[name] = {
            "input": json.loads(path.read_text(encoding="utf-8-sig")),
            "result": asdict(simulate(load_scenario(path))),
        }

    # Загружаем основу для повторных случайных прогонов.
    stochastic = load_scenario(scenarios_dir / "stochastic.json")
    replications: list[Replication] = []
    # Меняем начальное число, чтобы оценить разброс случайного сценария.
    for seed in REPLICATION_SEEDS:
        # Меняем только seed, чтобы сравнивать повторы при одинаковых остальных настройках.
        result = simulate(replace(stochastic, seed=seed))
        replications.append({
            "seed": seed,
            "completed": result.completed,
            "mean_lead_time": result.mean_lead_time,
            "throughput_mass_per_hour": result.throughput_mass_per_hour,
        })

    # Собираем число выпущенных партий каждого повтора для сводной статистики.
    completed = [row["completed"] for row in replications]
    # Объединяем версии среды, сценарии, повторы и сводные показатели.
    summary = {
        "project_version": __version__,
        "python_version": platform.python_version(),
        "cases": cases,
        "stochastic_summary": {
            "replications": len(replications),
            "mean_completed": mean(completed),
            "sample_sd_completed": stdev(completed),
            "min_completed": min(completed),
            "max_completed": max(completed),
        },
        "replications": replications,
    }
    (args.output / "experiment.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (args.output / "replications.csv").open(
        "w", newline="", encoding="utf-8-sig"
    ) as stream:
        # Записываем показатели каждого повтора в отдельную строку CSV.
        writer = csv.DictWriter(stream, fieldnames=list(replications[0]))
        writer.writeheader()
        writer.writerows(replications)


if __name__ == "__main__":
    main()
