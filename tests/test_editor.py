"""Проверки формы сценария через настоящие переменные и события Tcl/Tk."""
# Проверки редактора: сохранение введённого текста, переключение операций, проверка полей и
# изменение маршрута.

from decimal import Decimal

import pytest

from metalline import Outage, Scenario, StageConfig


# Создаёт корневое окно Tk для проверки редактора.
@pytest.fixture(scope="module")
def tk_root():
    """Использовать один интерпретатор Tcl/Tk в пределах проверок формы."""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    root.withdraw()
    yield root
    root.destroy()


# Создаёт редактор на тестовом окне.
@pytest.fixture
def editor(tk_root):
    """Создать независимый черновик на каждую проверку."""
    from metalline.editor import ScenarioEditor

    widget = ScenarioEditor(tk_root)
    yield widget, tk_root
    widget.destroy()
    tk_root.update()


# Выбираем операцию так же, как при переключении строки в окне.
# Выбирает операцию через список и обрабатывает события Tk.
def select_stage(editor, root, index):
    """Выбрать операцию тем же событием, которое получает мышь."""
    editor.stage_tree.selection_set(str(index))
    root.update()


# Проверяет сохранение дробных и нулевых значений при загрузке формы.
def test_editor_load_roundtrip_preserves_decimal_and_zero(editor):
    widget, root = editor
    source = Scenario(
        Decimal("0"), Decimal("0.000001"),
        (StageConfig("Медь", Decimal("1.000001"), 0,
                     Decimal("0.000001"),
                     (Outage(Decimal("0"), Decimal("0.000001")),)),),
        batch_mass=Decimal("0.000001"), batch_limit=0,
        seed=-18, first_arrival=Decimal("0.000001"),
    )
    widget.load(source)
    root.update()
    # После загрузки дробные значения и нули должны сохраниться.
    assert widget.scenario() == source
    assert widget.name_var.get() == "Мой участок"
    assert not widget.unlimited_var.get()
    assert widget.global_vars["batch_limit"].get() == "0"


# Проверяет ввод с запятой и сохранение введённого лимита.
def test_editor_comma_numbers_and_unlimited_retains_explicit_limit(editor):
    widget, _ = editor
    widget.global_vars["horizon"].set("0")
    widget.global_vars["interarrival"].set("0,000001")
    widget.global_vars["batch_mass"].set("1,250")
    widget.global_vars["batch_limit"].set("0")
    widget.unlimited_var.set(False)
    result = widget.scenario()
    # Проверяем ввод с запятой и переключение ограничения поставок.
    assert result.horizon == 0
    assert result.interarrival == Decimal("0.000001")
    assert result.batch_mass == Decimal("1.250")
    assert result.batch_limit == 0
    widget.unlimited_var.set(True)
    assert widget.scenario().batch_limit is None
    widget.unlimited_var.set(False)
    assert widget.scenario().batch_limit == 0


# Проверяет сохранение незавершённого ввода при переключении.
def test_incomplete_stage_and_outage_text_survives_selection(editor):
    widget, root = editor
    widget.stage_vars["duration"].set("1,")
    widget.add_outage()
    widget.outage_vars["start"].set("черновик")
    widget.add_outage()
    widget.outage_tree.selection_set("0")
    root.update()
    # Незаконченный ввод должен сохраниться при переключении строк.
    assert widget.outage_vars["start"].get() == "черновик"
    select_stage(widget, root, 1)
    select_stage(widget, root, 0)
    assert widget.stage_vars["duration"].get() == "1,"
    assert widget.outage_vars["start"].get() == "черновик"
    with pytest.raises(ValueError):
        widget.scenario()
    assert widget.error_var.get()
    assert widget.outage_vars["start"].get() == "черновик"


# Проверяет связь накопителя с операцией при перестановке.
def test_reordering_preserves_per_operation_buffer(editor):
    widget, root = editor
    select_stage(widget, root, 1)
    # При перестановке операций вместимость должна остаться у своей операции.
    assert widget.stage_vars["buffer_capacity"].get() == "3"
    widget.move_stage(-1)
    assert widget.stage_vars["buffer_capacity"].get() == "0"
    assert widget._entries["buffer_capacity"].instate(["disabled"])
    assert widget.scenario().stages[0].buffer_capacity == 0
    widget.move_stage(1)
    assert widget.stage_vars["buffer_capacity"].get() == "3"
    assert widget.scenario().stages[1].buffer_capacity == 3


# Проверяет изменение маршрута и интервалов простоя.
def test_add_duplicate_delete_and_outage_edits(editor):
    widget, root = editor
    widget.add_stage()
    widget.stage_vars["name"].set("Контроль")
    widget.stage_vars["duration"].set("3,000001")
    widget.add_outage()
    widget.outage_vars["start"].set("10,000001")
    widget.outage_vars["end"].set("15,000001")
    widget.duplicate_stage()
    # Проверяем добавление, копирование и удаление операций и простоев.
    assert widget.stage_vars["name"].get() == "Контроль копия"
    widget.outage_vars["end"].set("16")
    select_stage(widget, root, 3)
    assert widget.outage_vars["end"].get() == "15,000001"
    result = widget.scenario()
    assert len(result.stages) == 5
    assert result.stages[-2].outages[0].end == Decimal("15.000001")
    widget.delete_outage()
    assert not widget.scenario().stages[3].outages
    widget.delete_stage()
    assert len(widget.scenario().stages) == 4


# Проверяет сохранение ошибочного ввода для исправления.
@pytest.mark.parametrize("value", ["", "NaN", "Infinity", "0.0000001", "-1"])
def test_invalid_global_values_remain_visible(editor, value):
    widget, _ = editor
    widget.global_vars["horizon"].set(value)
    with pytest.raises(ValueError):
        widget.scenario()
    # Ошибочный ввод остаётся видимым для исправления.
    assert widget.global_vars["horizon"].get() == value
    assert widget.error_var.get()


# Проверяет отключение формы и отсутствие ложного изменения при загрузке.
def test_disable_preserves_all_fields_and_no_changes_on_load(editor):
    widget, root = editor
    calls = []
    widget._on_change = lambda: calls.append(True)
    source = widget.scenario()
    widget.load(source)
    root.update()
    # Блокировка и загрузка формы не должны менять введённые данные.
    assert not calls
    widget.global_vars["seed"].set("99")
    assert calls
    widget.set_enabled(False)
    assert widget._entries["seed"].instate(["disabled"])
    widget.add_stage()
    assert len(widget.scenario().stages) == 3
    widget.set_enabled(True)
    assert widget._entries["seed"].instate(["!disabled"])
    assert widget.scenario().seed == 99


# Проверяет добавление простоя при некорректном черновике.
def test_extreme_outage_draft_does_not_break_add_or_lose_text(editor):
    widget, root = editor
    widget.add_outage()
    widget.outage_vars["end"].set("1e999999999")
    widget.add_outage()
    root.update()
    # Некорректный черновик простоя не должен приводить к потере текста.
    assert len(widget._drafts[0].outages) == 2
    widget.outage_tree.selection_set("0")
    root.update()
    assert widget.outage_vars["end"].get() == "1e999999999"
    with pytest.raises(ValueError):
        widget.scenario()
    assert widget._entries["end"].instate(["invalid"])


# Проверяет сообщения об ошибках операции и соседние простои.
def test_named_stage_error_and_adjacent_outages(editor):
    widget, root = editor
    widget.stage_vars["name"].set("Очень длинное имя операции медного участка")
    widget.add_outage()
    widget.outage_vars["start"].set("0")
    widget.outage_vars["end"].set("10")
    widget.add_outage()
    # Проверяем сообщение об ошибке операции и соседние интервалы простоя.
    assert len(widget.scenario().stages[0].outages) == 2
    widget.outage_vars["start"].set("9,999999")
    with pytest.raises(ValueError, match="без пересечений"):
        widget.scenario()
    assert "интервал недоступности 2" in widget.error_var.get()
    root.update()
