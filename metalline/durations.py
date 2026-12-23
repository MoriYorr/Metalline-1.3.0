"""Политики длительности в целых тактах. Один экземпляр на машину."""
# Выбор длительности операции. При нулевом разбросе время постоянно, иначе берётся случайное
# значение из заданного диапазона.
from abc import ABC, abstractmethod
from dataclasses import dataclass
from random import Random

from .models import StageConfig, to_ticks


class DurationStrategy(ABC):
    # Движок вызывает этот метод при начале обработки новой партии.
    # Задаёт общий способ получить длительность; конкретный вариант реализуют наследники.
    @abstractmethod
    def sample(self) -> int:
        """Выбрать длительность новой операции в тактах."""


@dataclass(frozen=True, slots=True)
class FixedDuration(DurationStrategy):
    # Постоянная длительность операции в тактах.
    duration: int

    # Движок вызывает этот метод при начале обработки новой партии.
    # Всегда возвращает одну заданную длительность.
    def sample(self) -> int:
        return self.duration


@dataclass(frozen=True, slots=True)
class UniformDuration(DurationStrategy):
    # Номинальная длительность операции в тактах.
    duration: int
    # Наибольшее случайное отклонение от номинала в тактах.
    jitter: int
    # Собственный генератор операции. Его состояние определяет следующую случайную длительность.
    rng: Random

    # Движок вызывает этот метод при начале обработки новой партии.
    # Добавляет к базовой длительности случайное отклонение в заданных границах.
    def sample(self) -> int:
        # Выбираем целое отклонение от минус jitter до плюс jitter и прибавляем к номиналу.
        return self.duration + self.rng.randint(-self.jitter, self.jitter)


class DurationStrategyFactory:
    # Выбирает постоянную или случайную стратегию и создаёт отдельный генератор для операции.
    @staticmethod
    def create(config: StageConfig, seed: int, index: int) -> DurationStrategy:
        duration = to_ticks(config.duration, "duration")
        jitter = to_ticks(config.duration_jitter, "duration_jitter")
        # При нулевом разбросе случайный генератор не нужен.
        if jitter == 0:
            return FixedDuration(duration)
        # Отдельный генератор получает seed и индекс операции. Повтор с теми же настройками
        # воспроизводим.
        return UniformDuration(duration, jitter, Random(f"{seed}:{index}"))

