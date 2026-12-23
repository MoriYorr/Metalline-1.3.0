"""Загрузка строгой конфигурации из JSON в предметные объекты."""
# Загрузка JSON. Сначала проверяется структура файла, затем создаются объекты из models.py,
# где проверяются значения параметров.

from dataclasses import fields
from decimal import Decimal, InvalidOperation
from json import load
from pathlib import Path
from typing import cast

from .models import Number, Outage, Scenario, StageConfig


# Проверяет повторяющиеся ключи JSON, чтобы одно значение не затёрло другое.
def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        # Повтор ключа в JSON обычно скрывает прежнее значение. Здесь считаем такой файл
        # ошибочным.
        if key in result:
            raise ValueError(f"Повтор ключа JSON: {key}")
        result[key] = value
    return result


# Отклоняет нестандартные числа вроде NaN и Infinity.
def _invalid_constant(value: str) -> object:
    raise ValueError(f"Недопустимое число JSON: {value}")


# Читает дробное число через Decimal с проверкой ошибок преобразования.
def _parse_decimal(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Число выходит за диапазон представления") from error


# Неизвестные поля считаются ошибкой: так опечатка в JSON не останется незамеченной.
# Проверяет, что данные являются объектом и содержат только известные поля.
def _object(
    value: object, model: type[Outage] | type[StageConfig] | type[Scenario]
) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{model.__name__}: ожидается объект JSON")
    data = cast(dict[str, object], value)
    # Разность множеств показывает поля, которых нет в описании модели.
    unexpected = data.keys() - {field.name for field in fields(model)}
    if unexpected:
        keys = ", ".join(sorted(unexpected))
        raise ValueError(f"{model.__name__}: неизвестные поля {keys}")
    return data


# Проверяет тип массива перед обходом его элементов.
def _array(value: object, key: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{key}: ожидается массив JSON")
    return cast(list[object], value)


# Преобразует запись JSON в проверяемый объект простоя.
def _outage(value: object) -> Outage:
    data = _object(value, Outage)
    # Приведение сообщает статическому анализатору о типах интерфейса.
    # Проверка значений фактически выполняется при построении модели.
    return Outage(cast(Number, data["start"]), cast(Number, data["end"]))


# Создаёт настройку операции вместе с интервалами недоступности.
def _stage(value: object) -> StageConfig:
    data = _object(value, StageConfig)
    # Если список простоев не указан, используем пустой список.
    intervals = _array(data.get("outages", []), "outages")
    # Преобразуем каждый интервал в Outage с проверкой границ.
    outages = tuple(_outage(item) for item in intervals)
    return StageConfig(
        name=cast(str, data["name"]),
        duration=cast(Number, data["duration"]),
        buffer_capacity=cast(int, data["buffer_capacity"]),
        duration_jitter=cast(Number, data.get("duration_jitter", 0)),
        outages=outages,
    )


# Decimal сохраняет десятичную запись времени до перевода в целые такты.
# Читает JSON и собирает проверенный сценарий. Ошибку отсутствующего поля объясняет
# пользователю.
def load_scenario(path: str | Path) -> Scenario:
    """Прочитать, проверить и преобразовать сценарий из UTF-8 JSON."""
    with Path(path).open(encoding="utf-8-sig") as stream:
        # Читаем дроби как Decimal и проверяем повторные ключи и недопустимые числовые значения.
        content: object = load(
            stream,
            object_pairs_hook=_unique_object,
            # Сохраняем точную десятичную запись до проверки времени.
            parse_float=_parse_decimal,
            parse_constant=_invalid_constant,
        )
    data = _object(content, Scenario)
    try:
        # Ожидаем массив операций, затем преобразуем его элементы по порядку.
        stage_items = _array(data["stages"], "stages")
        # Каждый объект JSON превращаем в проверенную операцию и сохраняем порядок маршрута.
        stages = tuple(_stage(item) for item in stage_items)
        return Scenario(
            horizon=cast(Number, data["horizon"]),
            interarrival=cast(Number, data["interarrival"]),
            stages=stages,
            batch_mass=cast(Number, data.get("batch_mass", 1)),
            batch_limit=cast(int | None, data.get("batch_limit")),
            seed=cast(int, data.get("seed", 0)),
            first_arrival=cast(Number, data.get("first_arrival", 0)),
        )
    except KeyError as error:
        raise ValueError(
            f"Отсутствует обязательное поле: {error.args[0]}"
        ) from error
