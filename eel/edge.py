from __future__ import annotations
import sys
from typing import List, Optional

from eel import launch
from eel.types import OptionsDictT

# Every browser specific module must define run(), find_path() and name like this

name: str = 'Edge'


def run(path: str, options: OptionsDictT, start_urls: List[str]) -> None:
    launch.run_chromium(path, options['cmdline_args'], options['app_mode'], start_urls)


def find_path() -> Optional[str]:
    if sys.platform == 'win32':
        return launch.find_windows('msedge.exe', ['Microsoft/Edge/Application'])
    elif sys.platform == 'darwin':
        return launch.find_mac('Microsoft Edge')
    elif sys.platform.startswith('linux'):
        return launch.find_linux(
            ['microsoft-edge', 'microsoft-edge-stable', 'microsoft-edge-beta', 'microsoft-edge-dev'],
            ['com.microsoft.Edge'])
    return None
