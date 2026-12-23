"""Сохранение пользовательских настроек участка без частичной записи."""
# Сохранение сценария. Сначала JSON записывается во временный файл рядом с целевым, затем
# временный файл заменяет целевой.

from dataclasses import asdict
from json import dumps
from os import replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Scenario


# Замена файла после записи защищает прежние настройки от частичной записи при ошибке.
# Записывает сценарий во временный файл и заменяет целевой после успешной записи.
def save_scenario(path: str | Path, scenario: Scenario) -> None:
    """Атомарно записать настройки в совместимый с загрузчиком UTF-8 файл.

    Расширение .metalline используется в оконном интерфейсе. Содержимое
    остаётся открытым форматом JSON для CLI и обмена между версиями.
    """
    destination = Path(path)
    # Преобразуем поля сценария в JSON. ensure_ascii=False сохраняет русские названия читаемыми.
    content = dumps(
        asdict(scenario), ensure_ascii=False, allow_nan=False,
        default=float, indent=2,
    ) + "\n"
    temporary: Path | None = None
    try:
        # Сначала пишем во временный файл рядом с целевым, чтобы не оставить частично записанный
        # сценарий.
        with NamedTemporaryFile(
            "w", encoding="utf-8", dir=destination.parent, delete=False,
            prefix=".metalline-", suffix=".tmp",
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        # После успешной записи заменяем целевой файл временным.
        replace(temporary, destination)
    finally:
        if temporary is not None:
            # Удаляем оставшийся временный файл, в том числе после ошибки.
            temporary.unlink(missing_ok=True)
