"""Движок дискретно-событийной модели последовательного участка."""
# Основной расчёт. _Simulation управляет календарём и передачей партий, _Machine хранит
# состояние одной операции. Начните с simulate, затем прочитайте run и _dispatch.

from .durations import DurationStrategyFactory
from collections.abc import Callable

from .events import Calendar, Event, EventKind
from .models import Batch, Scenario, StageConfig, to_minutes, to_ticks
from .playback import LineFrame, MachineFrame
from .statistics import (
    BatchQueue,
    MachineState,
    SimulationResult,
    StageResult,
    StateTimes,
)

# Защитный предел числа событий за один прогон.
MAX_EVENTS = 1_000_000


# У каждой операции одна машина и входная очередь. Если готовую партию нельзя передать дальше, она остаётся на машине.
class _Machine:
    """Станок и его входной накопитель, принадлежащие одному прогону."""

    # Создаёт одну машину с входной очередью, учётом времени и выбранным способом расчёта
    # длительности.
    def __init__(
        self, config: StageConfig, index: int, seed: int, calendar: Calendar
    ) -> None:
        """Подготовить станок в состоянии ожидания с пустой очередью."""
        # Неизменяемые настройки операции: длительность, вместимость и простои.
        self.config = config
        # Очередь перед станком. Хранит партии и считает время ожидания.
        self.queue = BatchQueue()
        # Накапливает длительность каждого состояния станка.
        self.times = StateTimes()
        # Партия на станке или None, если станок свободен.
        self.batch: Batch | None = None
        # Сколько партий начали обрабатывать на этом станке.
        self.started = 0
        # Сколько партий закончили обработку, даже если ещё ждут передачи.
        self.finished = 0
        # Сколько готовых партий удалось передать дальше.
        self.transferred = 0
        # Рабочая фаза без учёта отказа: ожидание, обработка или ожидание передачи.
        self._phase = MachineState.IDLE
        # Признак недоступности. Пока он включён, видимое состояние — ремонт независимо от
        # рабочей фазы.
        self._down = False
        # Общий календарь, куда станок записывает будущее завершение.
        self._calendar = calendar
        # Номер операции в маршруте. По нему движок находит станок для события.
        self._index = index
        # Правило выбора длительности: постоянное или случайное.
        self._strategy = DurationStrategyFactory.create(config, seed, index)
        # Запланированный момент завершения текущей обработки в тактах.
        self._deadline = 0
        # Сколько тактов обработки осталось на момент остановки станка.
        self._remaining = 0
        # Полная выбранная длительность текущей обработки. Нужна для отображения прогресса.
        self._sampled_duration = 0
        # Версия завершения. При остановке увеличивается, чтобы старое событие стало
        # недействительным.
        self._generation = 0

    # Машина принимает новую работу, только когда она исправна и свободна.
    # Проверяет, можно ли прямо сейчас начать новую обработку.
    @property
    def available(self) -> bool:
        """Определить, может ли станок начать обработку прямо сейчас."""
        return not self._down and self._phase == MachineState.IDLE

    # Обработка уже закончена. Передача возможна, если машина сейчас доступна.
    # Проверяет, готова ли партия к передаче и доступна ли машина.
    @property
    def ready(self) -> bool:
        """Определить, разрешена ли выдача обработанной партии."""
        return not self._down and self._phase == MachineState.BLOCKED

    # При нулевой вместимости передача возможна только прямо на свободную машину.
    # Принимает партию на свободную машину или в её накопитель. Возвращает False, если места
    # нет.
    def accept(self, batch: Batch, now: int) -> bool:
        """Попытаться начать обработку или поместить партию в накопитель."""
        # Свободный станок сразу принимает партию, если перед ним нет более ранних партий.
        if self.available and not self.queue:
            self._start(batch, now)
        # Если сразу начать нельзя, проверяем свободное место в накопителе.
        elif len(self.queue) < self.config.buffer_capacity:
            self.queue.append(batch, now)
        else:
            # Передача не удалась. Партия остаётся на предыдущем станке.
            return False
        return True

    # Запускает старейшую ожидающую партию, когда машина освобождается.
    def drain(self, now: int) -> None:
        """Взять старейшую партию на освободившийся станок."""
        if self.available and self.queue:
            # Забираем первую ожидающую партию. pop одновременно обновляет статистику очереди.
            self._start(self.queue.pop(now), now)

    # После отказа в календаре может остаться старое завершение. Номер поколения позволяет его пропустить.
    # Завершает обработку только для актуального события. Готовая партия пока остаётся на
    # машине.
    def complete(self, event: Event) -> None:
        """Завершить обработку, если запись календаря действительна."""
        # Отказ инвалидирует запись, уже находящуюся в куче. Старое событие
        # игнорируется, в том числе если оно совпало с ремонтом.
        # После остановки старое событие остаётся в куче. Несовпавшая версия делает его
        # неактуальным.
        # После остановки старое завершение может остаться в календаре. Версия показывает, что
        # его нужно пропустить.
        if event.generation != self._generation:
            return
        self.finished += 1
        # Обработка закончилась, но партия ещё на станке. Состояние меняется на ожидание
        # передачи.
        self._phase = MachineState.BLOCKED
        self._record_state(event.time)

    # Освобождает машину после успешной передачи готовой партии.
    def release(self, now: int) -> None:
        """Освободить станок после успешной передачи обработанной партии."""
        self.transferred += 1
        # После успешной передачи станок больше не удерживает партию.
        self.batch = None
        self._phase = MachineState.IDLE
        self._record_state(now)

    # Запоминаем остаток обработки. Увеличение поколения отменяет старое завершение без удаления записи из календаря.
    # Отмечает остановку. Если шла обработка, сохраняет оставшееся время и отменяет актуальность
    # старого завершения.
    def fail(self, now: int) -> None:
        """Приостановить обработку или запретить передачу до ремонта."""
        if self._phase == MachineState.BUSY:
            # Из запланированного конца вычитаем момент отказа. После ремонта нужно доработать
            # только остаток.
            self._remaining = self._deadline - now
            # Увеличиваем версию, чтобы прежнее завершение больше не могло закончить обработку.
            self._generation += 1
        # Недоступность перекрывает текущее состояние при учёте времени.
        self._down = True
        self._record_state(now)

    # Если обработка была прервана, назначаем завершение через сохранённый остаток времени.
    # Снимает остановку. Прерванной обработке назначает новое время завершения.
    def repair(self, now: int) -> None:
        """Восстановить доступность и продолжить прерванную обработку."""
        self._down = False
        if self._phase == MachineState.BUSY:
            # После ремонта назначаем новое завершение через оставшееся время.
            self._schedule_completion(now, self._remaining)
        self._record_state(now)

    # Закрывает учёт времени на границе наблюдения и собирает показатели машины.
    def result(self, horizon: int) -> StageResult:
        """Закрыть временную шкалу и сформировать показатели станка."""
        # Закрываем последний интервал состояния на границе наблюдения.
        self._record_state(horizon)
        times = self.times.ticks
        # Берём только время обработки для расчёта загрузки.
        busy = times[MachineState.BUSY]
        return StageResult(
            name=self.config.name,
            started=self.started,
            finished=self.finished,
            transferred=self.transferred,
            peak_queue=self.queue.peak,
            mean_queue=self.queue.mean(horizon),
            idle_time=to_minutes(times[MachineState.IDLE]),
            busy_time=to_minutes(busy),
            blocked_time=to_minutes(times[MachineState.BLOCKED]),
            down_time=to_minutes(times[MachineState.DOWN]),
            # Делим время обработки на весь горизонт. При нулевом горизонте деление пропускаем.
            utilization=busy / horizon if horizon else 0.0,
        )

    # Создаёт снимок для просмотра, не меняя ход расчёта.
    def frame(self, now: int) -> MachineFrame:
        """Снять состояние без изменения календаря и накопленной статистики."""
        # Для отображения и статистики недоступность имеет приоритет над внутренней фазой.
        state = MachineState.DOWN if self._down else self._phase
        remaining = 0
        if self._phase == MachineState.BUSY:
            # При ремонте остаток заморожен, при работе уменьшается до назначенного срока.
            remaining = self._remaining if self._down else self._deadline - now
        return MachineFrame(
            state, self.batch.number if self.batch else None,
            len(self.queue), remaining, self._sampled_duration,
        )

    # Принимает партию, выбирает длительность и назначает завершение обработки.
    def _start(self, batch: Batch, now: int) -> None:
        self.batch = batch
        self.started += 1
        self._phase = MachineState.BUSY
        self._record_state(now)
        # Выбираем длительность один раз на начало партии. При ремонте новый случайный срок не
        # выбирается.
        duration = self._strategy.sample()
        self._sampled_duration = duration
        self._schedule_completion(now, duration)

    # Назначает событие завершения и записывает его версию, чтобы отличить устаревшее событие.
    def _schedule_completion(self, now: int, duration: int) -> None:
        # Новая версия отличает это завершение от более старых записей календаря.
        self._generation += 1
        # Прибавляем длительность к текущему модельному времени.
        self._deadline = now + duration
        self._calendar.add(
            self._deadline, EventKind.COMPLETE, self._index, self._generation
        )

    # Передаёт фактическое состояние в счётчик времени с учётом недоступности.
    def _record_state(self, now: int) -> None:
        # Простой перекрывает рабочую фазу при подсчёте времени состояний.
        state = MachineState.DOWN if self._down else self._phase
        self.times.change(state, now)


class _Simulation:
    """Локальное состояние одного моделируемого прогона."""

    # Создаёт независимые машины, календарь и очередь входа для одного запуска.
    def __init__(self, scenario: Scenario) -> None:
        """Подготовить ресурсы, календарь отказов и первое поступление."""
        # Исходные настройки прогона. Они не меняются во время расчёта.
        self._scenario = scenario
        # Конец расчёта в тактах, чтобы сравнивать его с событиями без погрешности float.
        self._horizon = to_ticks(scenario.horizon, "horizon")
        # Интервал между поставками в тактах.
        self._interarrival = to_ticks(scenario.interarrival, "interarrival")
        # Единая очередь будущих событий всех станков и поставок.
        self._calendar = Calendar()
        # Станки в порядке маршрута. Каждый имеет собственную очередь и статистику.
        # Создаём отдельный станок для каждой операции. Все они используют один календарь.
        self._machines = [
            _Machine(stage, i, scenario.seed, self._calendar)
            for i, stage in enumerate(scenario.stages)
        ]
        # Внешняя очередь поступивших партий, которые ещё не вошли на первый станок.
        self._source = BatchQueue()
        # Число поступивших партий, также используется для выдачи следующего номера.
        self._arrived = 0
        # Моменты выпуска готовых партий. Длина списка равна числу выпущенных.
        self._completed_at: list[int] = []
        # Сумма времени от поступления до выпуска всех готовых партий, в тактах.
        self._lead_sum = 0
        # Число обработанных записей календаря, включая устаревшие.
        self._event_count = 0

        # Первая поставка задаётся отдельно от интервала между поставками.
        first_arrival = to_ticks(scenario.first_arrival, "first_arrival")
        # В календарь достаточно добавить первую поставку. Следующие назначаются при
        # поступлении.
        self._schedule_arrival(first_arrival)
        for i, stage in enumerate(scenario.stages):
            # Заранее планируем начало и конец каждого интервала недоступности.
            for outage in stage.outages:
                # Границы простоя из минут переводим в такты календаря.
                start = to_ticks(outage.start, "start")
                # Простои отсортированы. Если начало уже за горизонтом, последующие интервалы
                # тоже не нужны.
                if start > self._horizon:
                    break
                self._calendar.add(start, EventKind.FAILURE, i)
                # В момент окончания простоя станок получает событие восстановления.
                end = to_ticks(outage.end, "end")
                self._calendar.add(end, EventKind.REPAIR, i)

    # Сначала обрабатываем все события одной отметки, затем передаём партии. Например, завершение и отказ могут совпасть по времени.
    # Переходит к ближайшим событиям. После всех событий одной отметки согласует передачу
    # партий.
    def run(
        self, observer: Callable[[LineFrame], None] | None = None
    ) -> SimulationResult:
        """Обработать календарь до включительной границы горизонта."""
        # Переходим к ближайшему событию, пропуская время, когда ничего не меняется.
        now = self._calendar.next_time()
        # Снимок пустого старта заменяется событиями t=0, если они есть.
        if observer is not None:
            observer(self._frame(0))
        # Обрабатываем события до конца горизонта включительно.
        while now is not None and now <= self._horizon:
            # Сначала обрабатываем все события этой отметки в порядке приоритета.
            while self._calendar.next_time() == now:
                self._event_count += 1
                # Ограничение защищает расчёт от слишком большого календаря.
                if self._event_count > MAX_EVENTS:
                    raise ValueError(
                        f"Превышен предел календаря ({MAX_EVENTS} событий)"
                    )
                self._handle(self._calendar.pop())
            # Никакая загрузка или передача не вклинивается в обработку
            # одновременных событий. Длительность новой обработки строго
            # положительна, поэтому диспетчеризация не добавляет событий now.
            # Передача выполняется после обработки всей группы одновременных событий.
            # Только после событий одной отметки передаём партии между станками.
            self._dispatch(now)
            self._source.sample_peak()
            for machine in self._machines:
                # Пик фиксируется после передач, чтобы не учитывать временные промежуточные
                # состояния.
                machine.queue.sample_peak()
            if observer is not None:
                # Передаём подписчику снимок. Без подписчика снимки на каждой отметке не
                # создаются.
                observer(self._frame(now))
            # Переходим к ближайшему событию, пропуская время, когда ничего не меняется.
            now = self._calendar.next_time()
        if observer is not None:
            observer(self._frame(self._horizon))
        return self._report()

    # Собирает общий снимок машин и счётчиков для подписчиков.
    def _frame(self, now: int) -> LineFrame:
        return LineFrame(
            now, self._arrived, len(self._completed_at), len(self._source),
            tuple(machine.frame(now) for machine in self._machines),
        )

    # Планирует следующую поставку, если она укладывается в горизонт и лимит партий.
    def _schedule_arrival(self, now: int) -> None:
        limit = self._scenario.batch_limit
        # Новая поставка нужна только в пределах горизонта и установленного числа партий.
        if now <= self._horizon and (limit is None or self._arrived < limit):
            self._calendar.add(now, EventKind.ARRIVAL)

    # Разбирает тип события и передаёт его нужной машине или добавляет новую партию на вход.
    def _handle(self, event: Event) -> None:
        # Поступление создаёт новую партию и планирует следующую поставку.
        if event.kind == EventKind.ARRIVAL:
            self._arrived += 1
            # Поступившая партия получает номер и сначала попадает во внешнюю очередь.
            self._source.append(Batch(self._arrived, event.time), event.time)
            # Следующую поставку назначаем через интервал от текущей.
            self._schedule_arrival(event.time + self._interarrival)
            return

        # По индексу из события находим нужный станок.
        machine = self._machines[event.stage_index]
        if event.kind == EventKind.COMPLETE:
            machine.complete(event)
        elif event.kind == EventKind.FAILURE:
            machine.fail(event.time)
        else:
            machine.repair(event.time)

    # Идём от конца линии к началу, чтобы освободить место для предыдущей операции.
    # Обходит линию с конца, чтобы сначала освободить места для предыдущих машин.
    def _dispatch(self, now: int) -> None:
        # Один обратный обход достаточен для линии без развилок. Приёмник
        # уже выдал выходную партию или занялся своей старейшей очередью
        # прежде, чем предшественник пытается ему передать новую партию.
        # Сначала следующего станка нет: обрабатываем последний станок линии.
        successor: _Machine | None = None
        # Идём от конца линии к началу. Освободившийся следующий станок успевает принять партию
        # в ту же минуту.
        for machine in reversed(self._machines):
            # Проверяем партию, которую текущий станок может передать.
            batch = machine.batch
            if machine.ready and batch is not None:
                if successor is None:
                    self._ship(batch, now)
                    machine.release(now)
                # Освобождаем текущий станок только если следующий смог принять партию.
                elif successor.accept(batch, now):
                    machine.release(now)
            # После передачи свободный станок может начать обработку своей очереди.
            machine.drain(now)
            # Для следующего шага текущий станок становится принимающим.
            successor = machine

        first = self._machines[0]
        # Первый станок получает партии из внешней очереди, у него нет входного накопителя.
        if first.available and self._source:
            first.accept(self._source.pop(now), now)

    # Регистрирует выпуск и время прохождения. Проверяет порядок номеров партий.
    def _ship(self, batch: Batch, now: int) -> None:
        # Проверяем, что партии вышли в порядке поступления.
        if batch.number != len(self._completed_at) + 1:
            raise RuntimeError("Нарушен FIFO-порядок выхода партий")
        self._completed_at.append(now)
        # Добавляем полное время партии, включая ожидание перед линией.
        self._lead_sum += now - batch.entered_at

    # Проверка баланса: каждая поступившая партия должна быть выпущена, ждать перед линией или находиться внутри неё.
    # Проверяет баланс партий и собирает итоговые показатели за весь горизонт.
    def _report(self) -> SimulationResult:
        # Каждый момент в списке соответствует одной выпущенной партии.
        completed = len(self._completed_at)
        # Считаем партии, которые ещё не вошли на линию.
        source_waiting = len(self._source)
        # Считаем партии в очередях и на станках. Каждая занятая машина содержит одну партию.
        in_line = sum(
            len(machine.queue) + (machine.batch is not None)
            for machine in self._machines
        )
        # Все поступившие партии должны находиться среди выпущенных, ожидающих перед линией или
        # находящихся в линии.
        if self._arrived != completed + source_waiting + in_line:
            raise RuntimeError("Нарушен баланс партий")

        # Возвращаем минуты в отчёт, так как внутри расчёта время хранится в тактах.
        horizon = to_minutes(self._horizon)
        # Количество выпущенных партий умножаем на массу одной партии.
        output = completed * float(self._scenario.batch_mass)
        # Среднее считаем только по выпущенным партиям. Если их нет, значение неизвестно.
        lead_time = (
            to_minutes(self._lead_sum) / completed if completed else None
        )
        # Собираем показатели каждого станка в порядке маршрута.
        stage_results = tuple(
            machine.result(self._horizon) for machine in self._machines
        )
        return SimulationResult(
            horizon=horizon,
            arrived=self._arrived,
            completed=completed,
            wip=source_waiting + in_line,
            output_mass=output,
            # Пересчитываем выпуск за горизонт в тонны в час. Горизонт задан в минутах.
            throughput_mass_per_hour=output * 60 / horizon if horizon else 0.0,
            mean_lead_time=lead_time,
            completed_at=tuple(map(to_minutes, self._completed_at)),
            source_peak=self._source.peak,
            source_average=self._source.mean(self._horizon),
            stages=stage_results,
            source_waiting=source_waiting,
            in_line=in_line,
            events_processed=self._event_count,
        )


# Публичная точка входа. Проверяет тип сценария и запускает независимый расчёт.
def simulate(
    scenario: Scenario,
    *,
    observer: Callable[[LineFrame], None] | None = None,
) -> SimulationResult:
    """Выполнить независимый прогон и вернуть его показатели.

    Необязательный observer получает неизменяемые снимки после событий
    и диспетчеризации, включая начало и правую границу горизонта. Снимки
    не потребляют случайные числа и не меняют численный результат.
    """
    if not isinstance(scenario, Scenario):
        raise TypeError("Для запуска требуется сценарий типа Scenario")
    return _Simulation(scenario).run(observer)
