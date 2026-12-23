"""Стратегии выгрузки результатов одного или нескольких прогонов."""
# Экспорт результатов в JSON, текст и CSV. Функция export_report выбирает способ экспорта по
# расширению файла.
from abc import ABC, abstractmethod
import csv
from io import StringIO
from pathlib import Path

from .reporting import RunRecord, records_json, records_text

Records = tuple[RunRecord, ...]


class ReportExporter(ABC):
    # Метод формирует содержимое в выбранном формате.
    # Определяет общий метод формирования текста отчёта для наследников.
    @abstractmethod
    def render(self, records: Records) -> str:
        """Подготовить содержимое до открытия файла."""

    # Получает содержимое через render() и записывает его в файл в UTF-8.
    def export(self, records: Records, path: Path) -> None:
        # Сначала render формирует содержимое, затем общий метод записывает его в файл UTF-8.
        path.write_text(self.render(records), encoding="utf-8", newline="")


class JsonExporter(ReportExporter):
    # Метод формирует содержимое в выбранном формате.
    # Формирует JSON с параметрами и результатами запусков.
    def render(self, records: Records) -> str:
        # JSON содержит исходные параметры и результаты запуска.
        return records_json(records) + "\n"


class TextExporter(ReportExporter):
    # Метод формирует содержимое в выбранном формате.
    # Формирует читаемую текстовую сводку.
    def render(self, records: Records) -> str:
        return records_text(records) + "\n"


class CsvExporter(ReportExporter):
    """Одна строка на сценарий. Разделитель — точка с запятой."""
    # Метод формирует содержимое в выбранном формате.
    # Собирает таблицу CSV, включая заголовки и строку для каждого сценария.
    def render(self, records: Records) -> str:
        # CSV сначала собирается в памяти, затем общий метод экспортёра записывает готовый
        # текст.
        stream = StringIO(newline="")
        # Метка UTF-8 помогает табличным редакторам распознать кириллицу.
        stream.write("\ufeff")
        # Точка с запятой разделяет столбцы CSV; библиотека экранирует специальные символы.
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(("Сценарий", "Seed", "Горизонт, мин", "Поступило", "Выпущено",
                         "Масса, т", "Темп, т/ч", "Среднее время, мин",
                         "Перед линией", "В линии", "Остаток"))
        for item in records:
            # Берём показатели конкретного прогона для строки таблицы.
            r = item.result
            label = item.filename
            # Защищаем имя файла от интерпретации как формулы при открытии CSV в табличном
            # редакторе.
            if label.lstrip().startswith(("=", "+", "-", "@")) or label.startswith(("\t","\r","\n")):
                label = "'" + label
            writer.writerow((label, item.scenario.seed, r.horizon, r.arrived, r.completed,
                             r.output_mass, r.throughput_mass_per_hour, r.mean_lead_time,
                             r.source_waiting, r.in_line, r.wip))
        return stream.getvalue()


# Соответствие расширений файлов объектам, умеющим формировать нужный отчёт.
EXPORTERS: dict[str, ReportExporter] = {
    ".json": JsonExporter(), ".txt": TextExporter(), ".csv": CsvExporter(),
}


# Выбор экспортёра по расширению позволяет окну вызывать одну функцию для всех форматов.
# Выбирает зарегистрированный экспортёр по расширению и запускает запись.
def export_report(records: Records, path: Path) -> None:
    # Выбираем формат по расширению файла без учёта регистра.
    exporter = EXPORTERS.get(path.suffix.lower())
    if exporter is None:
        raise ValueError("Выберите расширение .json, .txt или .csv")
    exporter.export(records, path)

