"""Подписчики на неизменяемые снимки. Модуль не зависит от Tk."""
# Наблюдатели получают снимки расчёта. Один сохраняет их для просмотра, другой сообщает
# прогресс, третий ведёт журнал. Observers передаёт снимок каждому подписчику.
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from .models import to_minutes
from .playback import LineFrame, Recording


class SimulationObserver(ABC):
    # Определяет общий метод получения снимка состояния.
    @abstractmethod
    def update(self, frame: LineFrame) -> None:
        """Принять очередную отметку расчёта."""


@dataclass
class RecordingObserver(SimulationObserver):
    # Запись, в которую подписчик передаёт снимки движка.
    recording: Recording

    # Передаёт снимок в запись для последующего воспроизведения.
    def update(self, frame: LineFrame) -> None:
        self.recording.append(frame)


class ProgressObserver(SimulationObserver):
    """Доля пройденного модельного времени с учётом номера сценария."""
    # Запоминает горизонт и номер сценария, чтобы рассчитывать общий процент выполнения.
    def __init__(self, horizon: int, send: Callable[[int], None],
                 index: int = 0, count: int = 1) -> None:
        if horizon < 0 or not 0 <= index < count:
            raise ValueError("Проверьте горизонт и номер сценария")
        # Длительность одного прогона в тактах для расчёта процента.
        self.horizon = horizon
        # Номер текущего сценария с нуля.
        self.index = index
        # Общее число сценариев в серии.
        self.count = count
        # Функция передачи процента получателю, например интерфейсу.
        self.send = send
        # Последний отправленный процент. Не отправляем повторно то же значение.
        self.last = -1

    # Отправляет новый процент только при его изменении, чтобы не перегружать окно сообщениями.
    def update(self, frame: LineFrame) -> None:
        # Для нулевого горизонта используем единицу, чтобы избежать деления на ноль.
        h = self.horizon or 1
        # На нулевом горизонте прогон сразу считается завершённым.
        time = frame.time if self.horizon else 1
        # Считаем общий процент с учётом завершённых сценариев и доли текущего.
        percent = 100 * (self.index * h + time) // (self.count * h)
        # Отправляем только изменение процента, чтобы не перегружать интерфейс.
        if percent > self.last:
            self.last = percent
            self.send(percent)


class EventLogObserver(SimulationObserver):
    """Одна строка на отметку. Сохраняются только последние записи."""
    # Создаёт журнал ограниченной длины.
    def __init__(self, limit: int = 250) -> None:
        # Последние строки журнала. deque автоматически удаляет старые при достижении лимита.
        self.lines: deque[str] = deque(maxlen=limit)
        # Время последней строки, чтобы заменить запись при совпадении отметок.
        self.last_time = -1

    # Записывает счётчики участка. Снимок той же отметки заменяет предыдущую строку.
    def update(self, frame: LineFrame) -> None:
        # Для одной отметки сохраняем одну итоговую строку журнала.
        if frame.time == self.last_time and self.lines:
            self.lines.pop()
        self.last_time = frame.time
        # Из поступивших вычитаем выпущенные и ожидающие перед линией. Остальные находятся
        # внутри.
        inside = frame.arrived - frame.completed - frame.source_waiting
        self.lines.append(
            f"{to_minutes(frame.time):14.6f} {frame.arrived:10} "
            f"{frame.source_waiting:12} {inside:10} {frame.completed:10}"
        )


class Observers:
    """Набор подписчиков одного прогона, совместимый с параметром observer."""
    # Сохраняет список подписчиков, которым нужно передавать снимки.
    def __init__(self, *subscribers: SimulationObserver) -> None:
        # Подписчики, которым передаётся каждый снимок.
        self.subscribers = subscribers

    # Один снимок последовательно получают все подписчики.
    # Передаёт один снимок каждому подписчику через update().
    def __call__(self, frame: LineFrame) -> None:
        for subscriber in self.subscribers:
            subscriber.update(frame)

