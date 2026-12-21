from __future__ import annotations
import sys
from typing import List, Optional

from eel import launch
from eel.types import OptionsDictT

# Every browser specific module must define run(), find_path() and name like this

name: str = 'Google Chrome/Chromium'


def run(path: str, options: OptionsDictT, start_urls: List[str]) -> None:
    launch.run_chromium(path, options['cmdline_args'], options['app_mode'], start_urls)


def find_path() -> Optional[str]:
    if sys.platform == 'win32':
        return launch.find_windows('chrome.exe', ['Google/Chrome/Application', 'Chromium/Application'])
    elif sys.platform == 'darwin':
        return launch.find_mac('Google Chrome') or launch.find_mac('Chromium')
    elif sys.platform.startswith('linux'):
        return launch.find_linux(
            ['chromium-browser', 'chromium', 'google-chrome', 'google-chrome-stable'],
            ['com.google.Chrome', 'org.chromium.Chromium'])
    return None
