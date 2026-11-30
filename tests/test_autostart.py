#!/usr/bin/env python3
"""tests/test_autostart.py - 자동 실행 등록과 USB 대기 단위 테스트.

winreg 를 메모리 가짜로 바꿔서 어느 OS 에서든 돈다.
"""

import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

import autostart
import logifollow


def make_winreg(store):
    class Key:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def open_key(_root, path, *_a):
        if path not in store:
            raise FileNotFoundError(path)
        return Key(path)

    def create_key(_root, path, *_a):
        store.setdefault(path, {})
        return Key(path)

    def query(k, name):
        if name not in store[k.path]:
            raise FileNotFoundError(name)
        return store[k.path][name], 1

    def set_value(k, name, _r, _t, value):
        store[k.path][name] = value

    def delete(k, name):
        if name not in store[k.path]:
            raise FileNotFoundError(name)
        del store[k.path][name]

    return types.SimpleNamespace(
        HKEY_CURRENT_USER=1, KEY_SET_VALUE=2, REG_SZ=1, OpenKey=open_key,
        CreateKeyEx=create_key, QueryValueEx=query, SetValueEx=set_value,
        DeleteValue=delete)


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.reg = {}
        for p in (mock.patch.dict(sys.modules, {"winreg": make_winreg(self.reg)}),
                  mock.patch.object(sys, "executable", "/apps/My Dir/LogiFollow.exe")):
            p.start()
            self.addCleanup(p.stop)

    def run_value(self):
        return self.reg.get(autostart.RUN_KEY, {}).get(autostart.VALUE_NAME)

    def test_default_off_and_disable_when_absent(self):
        self.assertFalse(autostart.is_enabled())
        autostart.disable()

    def test_enable_quotes_path_then_disable(self):
        autostart.enable()
        self.assertTrue(autostart.is_enabled())
        self.assertRegex(self.run_value(), r'^".*My Dir.*LogiFollow\.exe"$')
        autostart.disable()
        self.assertFalse(autostart.is_enabled())

    def test_disabled_in_task_manager(self):
        autostart.enable()
        approved = self.reg.setdefault(autostart.APPROVED_KEY, {})
        approved[autostart.VALUE_NAME] = b"\x03" + b"\0" * 11
        self.assertFalse(autostart.is_enabled())
        approved[autostart.VALUE_NAME] = b"\x02" + b"\0" * 11
        self.assertTrue(autostart.is_enabled())
        approved[autostart.VALUE_NAME] = b"\x03" + b"\0" * 11
        autostart.enable()                       # 메뉴에서 다시 켜면 풀린다
        self.assertTrue(autostart.is_enabled())

    def test_refresh_path(self):
        self.assertFalse(autostart.refresh_path())
        self.assertIsNone(self.run_value())      # 꺼져 있으면 등록하지 않는다
        autostart.enable()
        self.assertFalse(autostart.refresh_path())
        self.reg[autostart.RUN_KEY][autostart.VALUE_NAME] = '"/old/LogiFollow.exe"'
        approved = self.reg.setdefault(autostart.APPROVED_KEY, {})
        approved[autostart.VALUE_NAME] = b"\x03"
        self.assertTrue(autostart.refresh_path())
        self.assertEqual(self.run_value(), autostart.command())
        self.assertFalse(autostart.is_enabled())  # 사용자가 끈 상태는 유지


class TestLegacy(unittest.TestCase):
    def test_find_and_remove(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("logifollow.cmd", "LogiFollow-win-x64.lnk", "other.lnk"):
                open(os.path.join(d, n), "w").close()
            with mock.patch.object(autostart, "_startup_dir", return_value=d), \
                    mock.patch.object(autostart, "_schtasks", return_value=True) as st:
                items = autostart.find_legacy()
                self.assertEqual(len(items), 3)
                self.assertEqual(autostart.remove_legacy(items), [])
                st.assert_any_call("/Delete", "/TN", "logifollow", "/F")
            self.assertEqual(os.listdir(d), ["other.lnk"])

    def test_reports_failure(self):
        with mock.patch.object(autostart, "_schtasks", return_value=False):
            items = [("task", "logifollow")]
            self.assertEqual(autostart.remove_legacy(items), items)


class TestUsbSupervisor(unittest.TestCase):
    def test_waits_for_receiver_and_survives_errors(self):
        stop = threading.Event()
        calls = []

        def follow(*_a):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("아직 준비 안 됨")
            stop.set()

        with mock.patch.object(logifollow, "_has_usb_receiver",
                               side_effect=[False, False, True, True]), \
                mock.patch.object(logifollow, "cmd_follow", side_effect=follow), \
                mock.patch.object(logifollow, "out"), \
                mock.patch.object(stop, "wait"):
            logifollow._usb_supervisor(None, stop, None)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
