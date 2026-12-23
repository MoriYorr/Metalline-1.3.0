"""Точка входа для запуска пакета командой python -m metalline."""
# При запуске python -m metalline передаём управление обработчику команд.
# Точка входа команды python -m metalline. Передаёт управление разбору аргументов в cli.py.

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
