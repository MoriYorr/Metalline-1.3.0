"""Команды запуска модели, сравнения сценариев и открытия окна."""
# Командная строка. run считает один файл, compare считает несколько, gui открывает окно. Сам
# расчёт выполняется через RunRecord и движок.

import argparse
import sys
from pathlib import Path
from typing import Sequence, TextIO

from . import __version__
from .reporting import RunRecord, records_json, records_text


# Выводит строку с учётом кодировки терминала, заменяя неподдерживаемые символы экранированной
# записью.
def _write(stream: TextIO, message: str) -> None:
    # Старые кодировки перенаправленного вывода могут не знать конкретный
    # символ имени операции. Выводим его Unicode-экранирование без потери кода.
    line = message + "\n"
    try:
        stream.write(line)
    # Если кодировка консоли не поддерживает символ, выводим его экранированную запись.
    except UnicodeEncodeError:
        encoding = stream.encoding or "utf-8"
        safe = line.encode(encoding, "backslashreplace").decode(encoding)
        stream.write(safe)


# Сначала argparse разбирает команду. Для GUI модуль окна импортируется только при необходимости.
# Разбирает команды run, compare и gui, запускает нужное действие и возвращает код завершения.
def main(argv: Sequence[str] | None = None) -> int:
    """Обработать аргументы и вернуть код завершения команды."""
    parser = argparse.ArgumentParser(
        prog="python -m metalline",
        description="Дискретно-событийная модель производственной линии",
    )
    parser.add_argument("--version", action="version", version=__version__)
    actions = parser.add_subparsers(dest="action", required=True)
    run = actions.add_parser("run", help="Выполнить сценарий из файла JSON")
    run.add_argument("path", type=Path)
    compare = actions.add_parser(
        "compare", help="Показать показатели нескольких сценариев"
    )
    compare.add_argument("paths", type=Path, nargs="+")
    actions.add_parser("gui", help="Открыть графический интерфейс")
    for action in (run, compare):
        action.add_argument(
            "--format", choices=("text", "json"), default="text"
        )
    # Разбираем команду и её параметры. Дальше выбираем запуск, сравнение или окно.
    args = parser.parse_args(argv)
    if args.action == "gui":
        try:
            from .gui import launch

            launch()
        except (ImportError, RuntimeError) as error:
            _write(sys.stderr, f"Ошибка графического интерфейса: {error}")
            return 2
        return 0

    paths: list[Path] = [args.path] if args.action == "run" else args.paths
    if args.action == "compare" and len(paths) < 2:
        compare.error("укажите хотя бы два файла сценариев")
    try:
        # Каждый файл загружается и рассчитывается отдельно.
        records = tuple(RunRecord.from_file(path) for path in paths)
    except ValueError as error:
        _write(sys.stderr, f"Ошибка сценария: {error}")
        return 2
    format_records = records_json if args.format == "json" else records_text
    _write(sys.stdout, format_records(records))
    return 0
