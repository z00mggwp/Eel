import platform
import subprocess as sps
from typing import List

from eel.types import OptionsDictT

name: str = 'MSIE'


def run(_path: str, options: OptionsDictT, start_urls: List[str]) -> None:
    cmd = 'start microsoft-edge:{}'.format(start_urls[0])
    sps.Popen(cmd, stdout=sps.DEVNULL, stderr=sps.DEVNULL, stdin=sps.DEVNULL, shell=True)


def find_path() -> bool:
    if platform.system() == 'Windows':
        return True

    return False
