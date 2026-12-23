"""Run the package through the same Windows entry point used in the README."""
# Проверки командной строки: запуск, порядок сравнения, кодировки, сообщения об ошибках и
# файлы экспериментов.

from __future__ import annotations

import csv
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from metalline import __version__

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "scenarios" / "base.json"
FASTER = ROOT / "scenarios" / "faster_rolling.json"


# Запускаем отдельный процесс Python, чтобы проверить настоящую командную строку.
# Запускает отдельный процесс Python, чтобы проверить командную строку.
def run_python(
    *args: str, encoding: str = "utf-8"
) -> subprocess.CompletedProcess[str]:
    """Run a fresh interpreter with deterministic text decoding and a timeout."""
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": encoding},
        capture_output=True,
        encoding=encoding,
        check=False,
        timeout=20,
    )


# Проверяет JSON при пути с символами Unicode.
def test_cli_json_with_unicode_path(tmp_path: Path) -> None:
    """A Windows-style path containing spaces and Cyrillic is accepted as one arg."""
    path = tmp_path / "Сценарий нагрева.json"
    path.write_bytes(BASE.read_bytes())
    process = run_python("-m", "metalline", "run", str(path), "--format", "json")
    # Путь с кириллицей должен корректно открываться и давать JSON.
    assert process.returncode == 0, process.stderr
    assert not process.stderr
    payload = json.loads(process.stdout)
    assert payload["filename"] == path.name
    assert payload["version"] == __version__
    assert payload["python"] == platform.python_version()
    assert payload["scenario"]["batch_mass"] == 12
    assert payload["result"]["completed"] == 46
    assert payload["result"]["stages"][1]["name"] == "Прокатка"


# Проверяет порядок сценариев в результате сравнения.
def test_compare_json_uses_requested_order() -> None:
    """Comparing scenarios preserves file order and the corresponding outcomes."""
    process = run_python(
        "-m", "metalline", "compare", str(FASTER), str(BASE), "--format", "json"
    )
    # Порядок результатов должен совпадать с порядком переданных файлов.
    assert process.returncode == 0, process.stderr
    comparison = json.loads(process.stdout)
    assert [item["filename"] for item in comparison] == [FASTER.name, BASE.name]
    assert [item["result"]["output_mass"] for item in comparison] == [696, 552]


# Проверяет показатели и единицы измерения в текстовом отчёте.
def test_cli_text_has_measured_quantities_and_units() -> None:
    """Text mode labels the main metrics and avoids a mandatory JSON consumer."""
    process = run_python("-m", "metalline", "run", str(BASE))
    # Проверяем единицы измерения и показатели текстового отчёта.
    assert process.returncode == 0, process.stderr
    assert "552.0000 т" in process.stdout
    assert "69.0000 т/ч" in process.stdout
    assert "Прокатка" in process.stdout


# Проверяет вывод при перенаправлении в кодировку Windows-1251.
def test_cli_text_redirected_to_windows_1251(tmp_path: Path) -> None:
    """Legacy output retains ordinary Cyrillic and escapes unsupported glyphs."""
    path = tmp_path / "case.json"
    data = json.loads(BASE.read_text(encoding="utf-8-sig"))
    data["stages"][0]["name"] = "Нагрев 🚀"
    path.write_text(json.dumps(data), encoding="utf-8")
    process = run_python("-m", "metalline", "run", str(path), encoding="cp1251")
    # Вывод должен работать и при перенаправлении в кодировке Windows-1251.
    assert process.returncode == 0, process.stderr
    assert r"Нагрев \U0001f680" in process.stdout


# Проверяет понятное сообщение при ошибочном сценарии.
@pytest.mark.parametrize(
    "contents",
    [
        None,
        "{",
        '{"horizon":1e99999999999999999999999999999999,"interarrival":1,'
        '"stages":[{"name":"A","duration":1,"buffer_capacity":0}]}',
        r'{"horizon":5,"interarrival":1,'
        r'"stages":[{"name":"\ud800","duration":1,"buffer_capacity":0}]}',
    ],
)
def test_run_bad_input_reports_error_without_traceback(
    tmp_path: Path, contents: str | None
) -> None:
    """Missing, corrupt, and unrepresentable inputs give readable errors."""
    path = tmp_path / "некорректный сценарий.json"
    if contents is not None:
        path.write_text(contents, encoding="utf-8")
    process = run_python("-m", "metalline", "run", str(path))
    # Ошибочный сценарий должен дать понятное сообщение без трассировки.
    assert process.returncode == 2
    assert not process.stdout
    assert path.name in process.stderr
    assert "Ошибка сценария" in process.stderr
    assert "Traceback" not in process.stderr


# Проверяет минимальное число файлов для сравнения.
def test_compare_requires_at_least_two_files() -> None:
    """A single file is insufficient for the compare command."""
    process = run_python("-m", "metalline", "compare", str(BASE))
    # Для сравнения нужны хотя бы два файла.
    assert process.returncode == 2
    assert "два файла" in process.stderr


# Проверяет создание файлов результатов экспериментов.
def test_experiment_runner_produces_audit_files(tmp_path: Path) -> None:
    """Recreate research outputs through the distributed experiment script."""
    process = run_python("experiments.py", "--output", str(tmp_path))
    # Проверяем наличие файлов с результатами экспериментов.
    assert process.returncode == 0, process.stderr
    report = json.loads((tmp_path / "experiment.json").read_text(encoding="utf-8"))
    assert report["project_version"] == __version__
    assert report["python_version"] == platform.python_version()
    assert report["cases"]["base"]["result"]["completed"] == 46
    assert report["cases"]["outage"]["result"]["stages"][1]["down_time"] == 55
    with (tmp_path / "replications.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == report["stochastic_summary"]["replications"] == 30
    assert [int(row["seed"]) for row in rows] == list(range(1729, 1759))
    assert [int(row["completed"]) for row in rows] == [
        item["completed"] for item in report["replications"]
    ]
