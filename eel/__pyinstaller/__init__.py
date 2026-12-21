from __future__ import annotations
import os
from typing import List


def get_hook_dirs() -> List[str]:
    '''Tells PyInstaller where to find hook-eel.py.'''
    return [os.path.dirname(__file__)]
