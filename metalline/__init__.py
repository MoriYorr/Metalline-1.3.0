"""Объектно-ориентированная модель линии нагрева, прокатки и охлаждения."""
# Здесь пакет открывает основные функции и типы для импорта.
# Публичные функции и типы пакета. Отсюда удобно начать чтение: load_scenario загружает
# настройки, simulate запускает расчёт.

from .engine import simulate
from .models import Outage, Scenario, StageConfig
from .scenarios import load_scenario
from .statistics import SimulationResult, StageResult

__version__ = "1.3.0"
__all__ = (
    "Outage",
    "Scenario",
    "SimulationResult",
    "StageConfig",
    "StageResult",
    "load_scenario",
    "simulate",
)
