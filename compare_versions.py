"""Сверка расчётов двух версий Metalline."""
# Проверка результатов двух версий. Сравнивает данные experiment.json без номера версии и
# побайтово проверяет таблицу повторов.
import json
import sys
from pathlib import Path


# Номер версии ожидаемо различается. Остальные данные должны совпасть для успешной сверки.
# Сравнивает результаты двух версий, исключая номер версии, и отдельно сверяет таблицу повторов.
def compare(old: Path, new: Path) -> None:
    # Читаем результаты двух версий из их папок.
    left, right = [json.loads((p / "experiment.json").read_text(encoding="utf-8"))
                   for p in (old, new)]
    # Версии сохраняем для сообщения, а затем исключаем из сравнения содержимого.
    versions = left.pop("project_version"), right.pop("project_version")
    # Различия в параметрах, среде или результатах означают, что прогоны не совпали.
    if left != right:
        raise SystemExit("Различаются параметры, среда или результаты экспериментов")
    # Отдельно проверяем точное совпадение таблиц повторов.
    if (old / "replications.csv").read_bytes() != (new / "replications.csv").read_bytes():
        raise SystemExit("Различаются таблицы повторных запусков")
    print(*versions, "Совпадают сценарии и повторы:", len(left["cases"]), len(left["replications"]))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("python compare_versions.py old_results new_results")
    compare(Path(sys.argv[1]), Path(sys.argv[2]))
