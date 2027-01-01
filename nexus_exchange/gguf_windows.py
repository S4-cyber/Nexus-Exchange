"""Windows x64 process lifetime for the pinned local reviewer.

An unnamed, non-inheritable job owns the child from CreateProcess onward.
No attach by PID, delayed assignment, shell, service or unguarded fallback.
This limits lifetime and process count. It does not restrict file or network I/O.
"""

import ctypes as c
import os
import sys
from contextlib import ExitStack, contextmanager

_DWORD = c.c_uint32
_PTR = c.c_void_p
_SIZE = c.c_size_t
_WSTR = c.c_wchar_p


class _Limits(c.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Unused limits stay zero.
    _fields_ = [
        ("time_limits", c.c_int64 * 2), ("flags", _DWORD),
        ("working_sets", _SIZE * 2), ("active_limit", _DWORD),
        ("affinity", _SIZE), ("priority", _DWORD), ("schedule", _DWORD),
        ("io_counters", c.c_uint64 * 6), ("memory_limits_and_peaks", _SIZE * 4),
    ]


class _Accounting(c.Structure):
    _fields_ = [
        ("times", c.c_int64 * 4), ("faults", _DWORD), ("total", _DWORD),
        ("active", _DWORD), ("terminated", _DWORD),
    ]


class _Startup(c.Structure):
    # STARTUPINFOEXW, including its base STARTUPINFOW.
    _fields_ = [
        ("cb", _DWORD), ("reserved", _PTR), ("desktop", _PTR), ("title", _PTR),
        ("geometry", _DWORD * 7), ("flags", _DWORD), ("show", c.c_uint16),
        ("reserved_size", c.c_uint16), ("reserved_data", _PTR),
        ("stdin", _PTR), ("stdout", _PTR), ("stderr", _PTR), ("attributes", _PTR),
    ]


class _Created(c.Structure):
    _fields_ = [("process", _PTR), ("thread", _PTR), ("pid", _DWORD), ("tid", _DWORD)]


def _kernel():
    if sys.platform != "win32" or c.sizeof(_PTR) != 8:
        raise OSError("Windows x64 required")
    api = c.WinDLL("kernel32.dll", use_last_error=True)

    def bind(name, result, *arguments):
        function = getattr(api, name)
        function.restype = result
        function.argtypes = arguments

    bind("CreateJobObjectW", _PTR, _PTR, _WSTR)
    bind("SetInformationJobObject", c.c_int, _PTR, _DWORD, _PTR, _DWORD)
    bind("QueryInformationJobObject", c.c_int, _PTR, _DWORD, _PTR, _DWORD, _PTR)
    bind("IsProcessInJob", c.c_int, _PTR, _PTR, _PTR)
    bind("InitializeProcThreadAttributeList", c.c_int, _PTR, _DWORD, _DWORD, _PTR)
    bind("UpdateProcThreadAttribute", c.c_int, _PTR, _DWORD, _SIZE, _PTR, _SIZE, _PTR, _PTR)
    bind("DeleteProcThreadAttributeList", None, _PTR)
    bind("CreateProcessW", c.c_int, _WSTR, _WSTR, _PTR, _PTR, c.c_int, _DWORD,
         _PTR, _WSTR, _PTR, _PTR)
    bind("ResumeThread", _DWORD, _PTR)
    bind("WaitForSingleObject", _DWORD, _PTR, _DWORD)
    bind("GetExitCodeProcess", c.c_int, _PTR, _PTR)
    bind("TerminateProcess", c.c_int, _PTR, c.c_uint)
    bind("CloseHandle", c.c_int, _PTR)
    return api


def _check(ok):
    if not ok:
        if sys.platform == "win32":
            raise c.WinError(c.get_last_error())
        raise OSError("worker operation failed")


def _close(api, handle):
    _check(api.CloseHandle(handle))


def _limit_job(api, job):
    limits = _Limits(flags=0x2000 | 0x8, active_limit=1)  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS
    _check(api.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))


def _member(api, job, process):
    member = c.c_int()
    _check(api.IsProcessInJob(process, job, c.byref(member)))
    return member.value != 0


def _active(api, job):
    data = _Accounting()
    _check(api.QueryInformationJobObject(job, 1, c.byref(data), c.sizeof(data), None))
    return data.active


def _resume(api, job, process, thread, ready):
    if not _member(api, job, process) or _active(api, job) != 1 or not _member(api, job, process):
        raise OSError("unconfirmed worker job")
    ready()
    if api.ResumeThread(thread) != 1:
        raise OSError("unexpected worker suspension")


@contextmanager
def _attributes(api, job, output, null):
    size = _SIZE()
    # Windows reports ERROR_INSUFFICIENT_BUFFER and the required allocation.
    if api.InitializeProcThreadAttributeList(None, 2, 0, c.byref(size)) or not 0 < size.value <= 65536:
        raise OSError("invalid worker startup size")
    block = c.create_string_buffer(size.value)
    _check(api.InitializeProcThreadAttributeList(block, 2, 0, c.byref(size)))
    try:
        # Values must outlive the list. Inherit the output and NUL only.
        handles = (_PTR * 2)(output, null)
        jobs = (_PTR * 1)(job)
        for key, items in ((0x20002, handles), (0x2000D, jobs)):  # HANDLE_LIST, JOB_LIST
            _check(api.UpdateProcThreadAttribute(block, 0, key, items, c.sizeof(items), None, None))
        yield c.cast(block, _PTR)
    finally:
        api.DeleteProcThreadAttributeList(block)


class _Process:
    def __init__(self, api, handle, stream):
        self.api = api
        self.handle = handle
        self.stdout = stream
        self.returncode: int | None = None

    def wait(self, *, timeout=None):
        # The no-argument wait is for cleanup after termination.
        milliseconds = 5000 if timeout is None else max(0, int(timeout * 1000))
        state = self.api.WaitForSingleObject(self.handle, milliseconds)
        if state == 258:
            raise TimeoutError("waiting for review worker")
        if state != 0:
            raise OSError("worker exit unconfirmed")
        code = _DWORD()
        _check(self.api.GetExitCodeProcess(self.handle, c.byref(code)))
        self.returncode = code.value
        return self.returncode

    def kill(self):
        # A normal exit can race cancellation. Only a signaled handle proves it.
        if not self.api.TerminateProcess(self.handle, 1):
            if self.api.WaitForSingleObject(self.handle, 0) != 0:
                raise OSError("worker termination unconfirmed")


def _environment(env):
    values = []
    for key, value in sorted(env.items(), key=lambda pair: pair[0].upper()):
        if not key or "=" in key or "\0" in key or "\0" in value:
            raise ValueError("invalid worker environment")
        values.append(f"{key}={value}")
    return c.create_unicode_buffer("\0".join(values) + "\0")


@contextmanager
def spawn(executable, command, env, engine, ready):
    """Launch suspended into a private job and verify before any worker code."""
    if sys.platform != "win32":
        raise OSError("Windows required")
    import msvcrt

    api = _kernel()

    with ExitStack() as owner:
        job = api.CreateJobObjectW(None, None)
        _check(job)
        owner.callback(_close, api, job)
        _limit_job(api, job)
        info = _Created()
        with ExitStack() as setup:
            read_fd, write_fd = os.pipe()
            setup.callback(os.close, write_fd)
            stream = owner.enter_context(os.fdopen(read_fd, "rb", buffering=0))
            null_file = setup.enter_context(open(os.devnull, "r+b", buffering=0))
            output = msvcrt.get_osfhandle(write_fd)
            null = msvcrt.get_osfhandle(null_file.fileno())
            attributes = setup.enter_context(_attributes(api, job, output, null))
            start = _Startup(cb=c.sizeof(_Startup), flags=0x100, stdin=null, stdout=output,
                             stderr=null, attributes=attributes)
            # CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT |
            # CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED
            flags = 0x08000000 | 0x00080000 | 0x400 | 0x4
            os.set_handle_inheritable(output, True)
            os.set_handle_inheritable(null, True)
            _check(api.CreateProcessW(executable, c.create_unicode_buffer(command), None, None,
                                      True, flags, _environment(env), str(engine),
                                      c.byref(start), c.byref(info)))
            owner.callback(_close, api, info.process)
            owner.callback(_close, api, info.thread)
        child = _Process(api, info.process, stream)
        try:
            _resume(api, job, info.process, info.thread, ready)
        except BaseException:
            child.kill()
            child.wait()
            raise
        yield child
