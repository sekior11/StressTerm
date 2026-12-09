"""Cross-platform (Windows-first) process tree inspection, suspend, resume, and termination helpers."""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import os
import signal
import subprocess
import sys
from typing import Optional


if sys.platform == "win32":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    PROCESS_TERMINATE = 0x0001
    PROCESS_SUSPEND_RESUME = 0x0800
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _kernel32.Process32FirstW.restype = wintypes.BOOL
    _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _kernel32.Process32NextW.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    _kernel32.GetProcessTimes.restype = wintypes.BOOL
    _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.TerminateProcess.restype = wintypes.BOOL

    _ntdll.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtSuspendProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = ctypes.c_long


def _win_snapshot_children_map() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return children
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            ppid = int(entry.th32ParentProcessID)
            pid = int(entry.th32ProcessID)
            if pid != 0 and pid != ppid:
                children.setdefault(ppid, []).append(pid)
            ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snap)
    return children


def get_process_tree_pids(root_pid: int) -> list[int]:
    """Return [root_pid, ...descendant_pids] in BFS order."""
    if root_pid <= 0:
        return []
    if sys.platform != "win32":
        return [root_pid]

    children = _win_snapshot_children_map()
    result: list[int] = []
    seen: set[int] = set()
    q = deque([root_pid])
    while q:
        pid = q.popleft()
        if pid in seen:
            continue
        seen.add(pid)
        result.append(pid)
        for child in children.get(pid, []):
            if child not in seen:
                q.append(child)
    return result


def get_process_creation_time(pid: int) -> Optional[int]:
    """Return process creation time (64-bit integer) on Windows, or None if inaccessible."""
    if pid <= 0:
        return None
    if sys.platform != "win32":
        return 0
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        ct = wintypes.FILETIME()
        et = wintypes.FILETIME()
        kt = wintypes.FILETIME()
        ut = wintypes.FILETIME()
        if not _kernel32.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        return (int(ct.dwHighDateTime) << 32) | int(ct.dwLowDateTime)
    finally:
        _kernel32.CloseHandle(handle)


def open_process_handle(pid: int) -> Optional[int]:
    """Open a queryable Windows process handle so exit code remains readable after exit."""
    if sys.platform != "win32" or pid <= 0:
        return None
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | 0x00100000, False, pid)
    return int(handle) if handle else None


def get_handle_exit_code(handle: int) -> Optional[int]:
    """Return None if process is still running, or integer exit code once exited."""
    if sys.platform != "win32" or not handle:
        return -1
    code = wintypes.DWORD()
    if not _kernel32.GetExitCodeProcess(wintypes.HANDLE(handle), ctypes.byref(code)):
        return -1
    val = int(code.value)
    return None if val == STILL_ACTIVE else val


def close_process_handle(handle: Optional[int]) -> None:
    if sys.platform == "win32" and handle:
        _kernel32.CloseHandle(wintypes.HANDLE(handle))


def get_process_exit_code(pid: int) -> Optional[int]:
    """Return None if process is still running, exit code if exited, or -1 if unknown/gone."""
    if pid <= 0:
        return -1
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return None
        except OSError:
            return -1

    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return -1
    try:
        code = wintypes.DWORD()
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return -1
        val = int(code.value)
        return None if val == STILL_ACTIVE else val
    finally:
        _kernel32.CloseHandle(handle)


def is_process_alive(pid: int, expected_ctime: Optional[int] = None) -> bool:
    """Return True if process exists, is still running, and matches expected_ctime (when given)."""
    if pid <= 0:
        return False
    if get_process_exit_code(pid) is not None:
        return False
    if expected_ctime is not None and sys.platform == "win32":
        actual = get_process_creation_time(pid)
        if actual is None or actual != expected_ctime:
            return False
    return True


def suspend_process_tree(root_pid: int) -> list[dict]:
    """
    Suspend root_pid and all its descendant processes.

    Returns:
        List of {"pid": int, "ctime": Optional[int]} descriptors for suspended processes.
    """
    pids = get_process_tree_pids(root_pid)
    suspended: list[dict] = []

    if sys.platform != "win32":
        for pid in reversed(pids):
            try:
                os.kill(pid, signal.SIGSTOP)
                suspended.append({"pid": pid, "ctime": 0})
            except OSError:
                pass
        return suspended

    # Suspend descendants first (bottom-up) so parents don't react to frozen children mid-loop
    for pid in reversed(pids):
        if not is_process_alive(pid):
            continue
        ctime = get_process_creation_time(pid)
        handle = _kernel32.OpenProcess(PROCESS_SUSPEND_RESUME | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue
        try:
            status = _ntdll.NtSuspendProcess(handle)
            if status == 0:
                suspended.append({"pid": pid, "ctime": ctime})
        finally:
            _kernel32.CloseHandle(handle)
    return suspended


def resume_process_list(procs: list[dict]) -> int:
    """Resume previously suspended processes (verifying ctime). Returns count resumed."""
    resumed = 0
    if sys.platform != "win32":
        for item in procs:
            pid = int(item.get("pid", 0))
            if pid > 0:
                try:
                    os.kill(pid, signal.SIGCONT)
                    resumed += 1
                except OSError:
                    pass
        return resumed

    # Resume parents before/with children
    for item in reversed(procs):
        pid = int(item.get("pid", 0))
        ctime = item.get("ctime")
        if not is_process_alive(pid, ctime):
            continue
        handle = _kernel32.OpenProcess(PROCESS_SUSPEND_RESUME | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue
        try:
            if _ntdll.NtResumeProcess(handle) == 0:
                resumed += 1
        finally:
            _kernel32.CloseHandle(handle)
    return resumed


def terminate_process_tree(root_pid: int, procs: Optional[list[dict]] = None) -> None:
    """Terminate a process tree (even if currently suspended)."""
    if sys.platform != "win32":
        try:
            os.killpg(os.getpgid(root_pid), signal.SIGTERM)
        except Exception:
            try:
                os.kill(root_pid, signal.SIGTERM)
            except Exception:
                pass
        return

    if procs:
        for item in procs:
            pid = int(item.get("pid", 0))
            ctime = item.get("ctime")
            if is_process_alive(pid, ctime):
                handle = _kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
                if handle:
                    try:
                        _kernel32.TerminateProcess(handle, 1)
                    finally:
                        _kernel32.CloseHandle(handle)

    if root_pid > 0 and is_process_alive(root_pid):
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(root_pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
