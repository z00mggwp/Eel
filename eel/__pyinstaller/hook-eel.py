# Used by PyInstaller, so that `pyinstaller my_app.py` includes eel.js without extra options
from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files('eel', includes=['eel.js'])
