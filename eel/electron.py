from __future__ import annotations
import sys
import os
from shutil import which
from typing import List, Optional

from eel import launch
from eel.types import OptionsDictT

name: str = 'Electron'

def run(path: str, options: OptionsDictT, start_urls: List[str]) -> None:
    if not isinstance(options['cmdline_args'], list):
        raise TypeError("'cmdline_args' option must be of type List[str]")
    cmd = [path] + options['cmdline_args']
    cmd += ['.', ';'.join(start_urls)]
    launch.run(cmd, show_output=True)


def find_path() -> Optional[str]:
    if sys.platform == 'win32':
        # It doesn't work well passing the .bat file to Popen, so we get the actual .exe
        bat_path = which('electron')
        folders = [os.path.join(os.getcwd(), 'node_modules')]    # Installed in the project
        if bat_path:
            folder = os.path.dirname(bat_path)
            folders += [os.path.join(folder, 'node_modules'), os.path.dirname(folder)]    # Global, or in .bin
        for folder in folders:
            exe = os.path.join(folder, 'electron', 'dist', 'electron.exe')
            if os.path.isfile(exe):
                return exe
    elif sys.platform in ['darwin', 'linux']:
        return which('electron') or which('electron', path=os.path.join(os.getcwd(), 'node_modules', '.bin'))
    return None
