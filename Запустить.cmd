@echo off
rem Переходим в папку запуска, чтобы Python нашёл пакет metalline.
pushd "%~dp0"
rem Запускаем графический интерфейс пакета через Python 3.
py -3 -m metalline gui
rem При ошибке запуска показываем подсказку и оставляем окно открытым.
if errorlevel 1 (
    echo Install Python 3.11 or newer with Tcl/Tk, then try again.
    pause
)
popd
