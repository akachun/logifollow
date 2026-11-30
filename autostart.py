#!/usr/bin/env python3
"""autostart.py - Windows exe 로그온 시 자동 실행 등록과 중복 실행 방지.

HKCU 의 Run 키를 쓰므로 관리자 권한이 필요 없다. 단독 실행파일(PyInstaller)
전용이다. 파이썬으로 직접 돌리는 설치는 install/windows-setup.ps1 이 작업
스케줄러에 등록한다.
"""

import os
import subprocess
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# 작업 관리자 '시작 앱' 에서 끄면 Run 값은 남고 여기에 꺼짐 표시가 생긴다
APPROVED_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                r"\StartupApproved\Run")
VALUE_NAME = "LogiFollow"
LEGACY_TASK = "logifollow"
MUTEX_NAME = "Local\\LogiFollowTray"
ERROR_ALREADY_EXISTS = 183
CREATE_NO_WINDOW = 0x08000000

_mutex = None                      # 프로세스가 끝날 때까지 쥐고 있어야 한다


def is_supported():
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def command():
    """인자 없이 실행하면 트레이 모드로 뜬다 (logifollow_app.py)."""
    return '"%s"' % os.path.abspath(sys.executable)


def _read(key_path, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def _write_run(value):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_SZ, value)


def _delete(key_path, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def is_enabled():
    if not _read(RUN_KEY, VALUE_NAME):
        return False
    flag = _read(APPROVED_KEY, VALUE_NAME)
    # 첫 바이트가 홀수(03, 07)면 사용자가 작업 관리자에서 끈 것이다
    return not (isinstance(flag, bytes) and flag and flag[0] & 1)


def enable():
    _write_run(command())
    _delete(APPROVED_KEY, VALUE_NAME)


def disable():
    _delete(RUN_KEY, VALUE_NAME)
    _delete(APPROVED_KEY, VALUE_NAME)


def refresh_path():
    """등록돼 있는데 exe 위치가 바뀌었으면 현재 위치로 고친다.

    작업 관리자의 꺼짐 표시는 건드리지 않는다.
    """
    cur = _read(RUN_KEY, VALUE_NAME)
    if not cur or cur == command():
        return False
    _write_run(command())
    return True


# ---- 예전 등록 방식 (windows-setup.ps1, 시작프로그램 폴더) ----------------

def _schtasks(*args):
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "schtasks.exe")
    try:
        return subprocess.run(
            [exe] + list(args), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW, timeout=15,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _startup_dir():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup")


def find_legacy():
    """[(종류, 대상)]. 종류는 'task' 또는 'file'."""
    found = []
    if _schtasks("/Query", "/TN", LEGACY_TASK):
        found.append(("task", LEGACY_TASK))
    d = _startup_dir()
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    for n in names:
        low = n.lower()
        if low.startswith("logifollow") and low.endswith((".cmd", ".lnk")):
            found.append(("file", os.path.join(d, n)))
    return found


def remove_legacy(items):
    """지우지 못한 항목을 돌려준다."""
    failed = []
    for kind, target in items:
        if kind == "task":
            _schtasks("/End", "/TN", target)     # 떠 있는 pythonw 도 멈춘다
            if not _schtasks("/Delete", "/TN", target, "/F"):
                failed.append((kind, target))
        else:
            try:
                os.remove(target)
            except OSError:
                failed.append((kind, target))
    return failed


# ---- 중복 실행 방지 -----------------------------------------------------

def acquire_single_instance():
    """트레이가 이미 떠 있으면 False. Windows 외에서는 항상 True."""
    global _mutex
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.CreateMutexW(None, False, MUTEX_NAME)
    err = ctypes.get_last_error()
    if not h:
        return True                # 뮤텍스 문제로 본 기능까지 막지는 않는다
    if err == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(h)
        return False
    _mutex = h
    return True
