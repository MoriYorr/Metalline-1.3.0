"""Проверенные неизменяемые параметры и единицы модельного времени."""
# Описание входных данных. Scenario содержит маршрут и поставки, StageConfig описывает
# операцию, Outage задаёт интервал простоя. Проверки выполняются при создании объектов.

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import cast

Number = int | float | Decimal
# Число внутренних тактов в минуте. Целые отметки позволяют точно сравнивать события.
TICKS_PER_MINUTE = 1_000_000
# Верхняя граница допустимого модельного времени.
MAX_MINUTES = 1_000_000_000


# Одна минута равна миллиону тактов. Целые числа помогают точно сравнивать совпадающие отметки.
# Проверяет минуты и переводит их в целые такты, чтобы точно сравнивать время событий.
def to_ticks(value: Number, field: str) -> int:
    """Преобразовать минуты в точное число тактов или отклонить значение."""
    if type(value) not in (int, float, Decimal):
        raise ValueError(f"{field}: требуется число в минутах")
    # Decimal получает десятичную запись числа. Так 0,1 минуты не превращается в приблизительную
    # двоичную дробь.
    number = Decimal(str(value))
    # Бесконечность и отрицательное время нельзя использовать как отметки.
    if not number.is_finite() or not 0 <= number <= MAX_MINUTES:
        raise ValueError(f"{field}: допустимо от 0 до {MAX_MINUTES} минут")

    # Разбираем число на цифры и степень десяти, чтобы проверить точность перед переводом в
    # такты.
    parts = number.as_tuple()
    # Степень показывает положение десятичной точки.
    exponent = int(parts.exponent)
    # Число цифр нужно, чтобы убрать конечные нули перед проверкой точности.
    digits = len(parts.digits)
    if number.is_zero():
        return 0
    # Убираем нули в конце записи: 1,2300 требует столько же точности, сколько 1,23.
    while parts.digits[digits - 1] == 0:
        digits -= 1
        exponent += 1
    # Один такт равен миллионной доле минуты. Более точный ввод отклоняется.
    if exponent < -6:
        raise ValueError(f"{field}: допускается до 6 знаков после запятой")
    # Собираем оставшиеся цифры в целое число без десятичной точки.
    coefficient = int("".join(str(digit) for digit in parts.digits[:digits]))
    # Один миллион тактов равен минуте. Степень учитывает положение десятичной точки.
    scale = cast(int, 10 ** (exponent + 6))
    # Целые такты позволяют точно сравнивать совпадающие времена.
    return coefficient * scale


# Переводит внутренние целые такты обратно в минуты для вывода.
def to_minutes(ticks: int) -> float:
    """Преобразовать целые такты в минуты для представления результата."""
    return ticks / TICKS_PER_MINUTE


# Проверяет, что значение является целым неотрицательным числом.
def _check_int(value: int, field: str) -> None:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field}: требуется целое неотрицательное число")


@dataclass(frozen=True, slots=True)
class Outage:
    """Плановый для эксперимента интервал недоступности [start, end)."""

    # Минута начала недоступности оборудования. Левая граница входит в простой.
    start: Number
    # Минута окончания простоя. В этот момент оборудование уже восстанавливается.
    end: Number

    # После создания объекта проверяем допустимость его параметров.
    # Проверяет, что начало простоя раньше окончания.
    def __post_init__(self) -> None:
        """Проверить порядок границ интервала."""
        if to_ticks(self.start, "start") >= to_ticks(self.end, "end"):
            raise ValueError("Интервал недоступности должен иметь start < end")


@dataclass(frozen=True, slots=True)
class StageConfig:
    """Параметры одной операции, её собственного станка и входной очереди."""

    # Название операции для редактора, схемы и отчёта.
    name: str
    # Номинальное время обработки одной партии в минутах.
    duration: Number
    # Число мест в очереди ПЕРЕД этой операцией. Партия на станке место в очереди не занимает.
    buffer_capacity: int
    # Максимальное отклонение от номинального времени в обе стороны, в минутах. Ноль отключает
    # случайность.
    duration_jitter: Number = 0.0
    # Упорядоченные интервалы недоступности именно этого станка.
    outages: tuple[Outage, ...] = ()

    # После создания объекта проверяем допустимость его параметров.
    # Проверяет название, длительность, вместимость и отсутствие пересечения простоев.
    def __post_init__(self) -> None:
        """Проверить имя, длительности, вместимость и расписание отказов."""
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name: требуется непустое название операции")
        try:
            self.name.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("name: недопустимый символ Unicode") from error
        # Для проверки длительности и разброса переводим оба значения в одинаковые единицы.
        duration = to_ticks(self.duration, "duration")
        # Разброс тоже переводим в такты для сравнения с длительностью.
        jitter = to_ticks(self.duration_jitter, "duration_jitter")
        # Даже нижняя граница случайной длительности должна быть больше нуля.
        if duration <= jitter:
            raise ValueError("Минимальная длительность должна быть > 0")
        _check_int(self.buffer_capacity, "buffer_capacity")
        if not isinstance(self.outages, tuple):
            raise ValueError("outages: требуется кортеж интервалов Outage")
        # Запоминаем конец предыдущего простоя для проверки пересечений.
        last_end = 0
        for outage in self.outages:
            if not isinstance(outage, Outage):
                raise ValueError("outages: требуется кортеж интервалов Outage")
            # Интервалы должны идти по порядку и не пересекаться.
            if to_ticks(outage.start, "start") < last_end:
                raise ValueError(
                    "Интервалы должны быть упорядочены и не пересекаться"
                )
            # Конец текущего простоя станет границей для проверки следующего.
            last_end = to_ticks(outage.end, "end")


@dataclass(frozen=True, slots=True)
class Scenario:
    """Конфигурация последовательной линии и конечного прогона."""

    # До какой минуты моделируем линию. События на самой границе тоже учитываются.
    horizon: Number
    # Сколько минут проходит между поступлениями двух партий.
    interarrival: Number
    # Операции в порядке движения материала. Партия проходит их слева направо.
    stages: tuple[StageConfig, ...]
    # Масса одной партии в тоннах. Нужна для перевода количества партий в массу и т/ч.
    batch_mass: Number = 1.0
    # Предельное число поставок. None означает поступление до конца горизонта.
    batch_limit: int | None = None
    # Начальное значение генератора случайных чисел. Одинаковый сценарий с тем же seed
    # воспроизводим.
    seed: int = 0
    # Минута поступления первой партии. Следующие приходят через interarrival.
    first_arrival: Number = 0.0

    # После создания объекта проверяем допустимость его параметров.
    # Проверяет общие параметры поставок и маршрута, включая уникальность названий и нулевой
    # первый накопитель.
    def __post_init__(self) -> None:
        """Проверить параметры поступления, оборудования и единицы."""
        to_ticks(self.horizon, "horizon")
        if not to_ticks(self.interarrival, "interarrival"):
            raise ValueError("interarrival: интервал должен быть > 0")
        to_ticks(self.first_arrival, "first_arrival")
        if type(self.batch_mass) not in (int, float, Decimal):
            raise ValueError("batch_mass: требуется число в тоннах")
        try:
            # Проверяем массу как конечное положительное число для расчёта выпуска.
            mass = float(self.batch_mass)
        except OverflowError as error:
            raise ValueError(
                "batch_mass: масса вне допустимого диапазона"
            ) from error
        if not isfinite(mass) or not 0 < mass <= 1e12:
            raise ValueError("batch_mass: допустимый диапазон (0; 1e12] т")
        if self.batch_limit is not None:
            _check_int(self.batch_limit, "batch_limit")
        if type(self.seed) is not int:
            raise ValueError("seed: требуется целое число")
        if not isinstance(self.stages, tuple) or not self.stages:
            raise ValueError("stages: требуется непустой кортеж операций")
        if any(not isinstance(stage, StageConfig) for stage in self.stages):
            raise ValueError("stages: требуется кортеж операций StageConfig")
        # Первая операция получает партии из внешнего резерва.
        if self.stages[0].buffer_capacity != 0:
            raise ValueError("У первой операции buffer_capacity должен быть 0")
        # Сравниваем названия без учёта регистра и крайних пробелов, чтобы не путать операции в
        # отчёте.
        names = {stage.name.strip().casefold() for stage in self.stages}
        if len(names) != len(self.stages):
            raise ValueError("Названия операций должны различаться")


@dataclass(frozen=True, slots=True)
class Batch:
    """Партия сырья, идентифицированная по порядку поступления."""

    # Порядковый номер партии при поступлении. Используется для проверки порядка выхода.
    number: int
    # Момент поступления в тактах. Из времени выпуска вычитается для расчёта полного времени
    # партии.
    entered_at: int
