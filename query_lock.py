import ctypes

from ctypes import wintypes

MUTEX_NAME = r"Global\WarrantyTrackerQueryLock"

WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF

kernel32 = ctypes.WinDLL(
    "kernel32",
    use_last_error=True
)

kernel32.CreateMutexW.argtypes = [
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.LPCWSTR
]

kernel32.CreateMutexW.restype = wintypes.HANDLE

kernel32.WaitForSingleObject.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD
]

kernel32.WaitForSingleObject.restype = wintypes.DWORD

kernel32.ReleaseMutex.argtypes = [
    wintypes.HANDLE
]

kernel32.ReleaseMutex.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [
    wintypes.HANDLE
]

kernel32.CloseHandle.restype = wintypes.BOOL


class QueryLock:

    def __init__(self, name=MUTEX_NAME):

        self.name = name
        self.handle = None
        self.acquired = False

    def acquire(self):

        if self.acquired:
            return True

        self.handle = kernel32.CreateMutexW(
            None,
            False,
            self.name
        )

        if not self.handle:

            raise ctypes.WinError(
                ctypes.get_last_error()
            )

        result = kernel32.WaitForSingleObject(
            self.handle,
            0
        )

        if result in (
            WAIT_OBJECT_0,
            WAIT_ABANDONED
        ):

            self.acquired = True
            return True

        error = ctypes.get_last_error()

        kernel32.CloseHandle(self.handle)

        self.handle = None

        if result == WAIT_TIMEOUT:
            return False

        raise ctypes.WinError(error)

    def release(self):

        if self.handle:

            if self.acquired:

                if not kernel32.ReleaseMutex(
                    self.handle
                ):

                    raise ctypes.WinError(
                        ctypes.get_last_error()
                    )

            kernel32.CloseHandle(self.handle)

        self.handle = None
        self.acquired = False

    def __enter__(self):

        if not self.acquire():

            raise RuntimeError(
                "Baska bir garanti sorgulamasi devam ediyor."
            )

        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback
    ):

        self.release()

        return False

