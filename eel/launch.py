from __future__ import annotations
import os
import subprocess as sps
import sys
from shutil import which
from typing import Iterable, List, Optional


def run(command: List[str], show_output: bool = False) -> None:
    '''Start a browser without waiting for it.

    Its output is thrown away. If it went into a pipe that nobody reads, the browser would freeze when the pipe is full.
    Apps without a console (PyInstaller with --noconsole) have no place to show output at all.
    '''
    output = None if show_output and sys.stdout is not None else sps.DEVNULL
    sps.Popen(command, stdin=sps.DEVNULL, stdout=output, stderr=output)


def run_chromium(path: str, cmdline_args: object, app_mode: object, start_urls: List[str]) -> None:
    '''Start Chrome, or a browser with the same options such as Edge.'''
    if not isinstance(cmdline_args, list):
        raise TypeError("'cmdline_args' option must be of type List[str]")
    if app_mode:
        for url in start_urls:
            run([path, '--app=%s' % url] + cmdline_args)
    else:
        run([path, '--new-window'] + cmdline_args + start_urls)


def find_windows(exe: str, folders: Iterable[str]) -> Optional[str]:
    if sys.platform == 'win32':
        import winreg as reg
        for install_type in reg.HKEY_CURRENT_USER, reg.HKEY_LOCAL_MACHINE:
            try:
                path = reg.QueryValue(install_type, 'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\' + exe)
            except OSError:
                continue
            path = os.path.expandvars(path.strip('"'))
            if os.path.isfile(path):
                return path
        for variable in 'ProgramFiles', 'ProgramFiles(x86)', 'LocalAppData':
            for folder in folders:
                path = os.path.join(os.environ.get(variable, ''), folder, exe)
                if os.path.isfile(path):
                    return path
    return None


def find_mac(app: str) -> Optional[str]:
    inside = '/Contents/MacOS/' + app
    for folder in '/Applications', os.path.expanduser('~/Applications'):
        path = f'{folder}/{app}.app{inside}'
        if os.path.exists(path):
            return path
    # use mdfind to locate the app in other places and return the first one
    try:
        found = sps.check_output(['mdfind', app + '.app'], stderr=sps.DEVNULL).decode().split('\n')
    except (OSError, sps.CalledProcessError):
        return None
    return next((x + inside for x in found if x.endswith(f'/{app}.app')), None)


def find_linux(names: Iterable[str], flatpaks: Iterable[str]) -> Optional[str]:
    for name in names:
        path = which(name)
        if path:
            return path
    for folder in '/var/lib/flatpak/exports/bin', os.path.expanduser('~/.local/share/flatpak/exports/bin'):
        for name in flatpaks:
            path = os.path.join(folder, name)
            if os.access(path, os.X_OK):
                return path
    return None
