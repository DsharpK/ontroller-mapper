"""Read-only WinUSB access to the ONTROLLER (interface 0, interrupt IN 0x84).

Nothing is ever written to the device by this module.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

INTERFACE_GUID = "{1D4B2365-4749-48EA-B38A-7C6FDDDD7E26}"
PATH_TAG = "vid_0e8f&pid_1216&mi_00"
PIPE_IN = 0x84

ERROR_ACCESS_DENIED = 5
ERROR_GEN_FAILURE = 31
ERROR_SEM_TIMEOUT = 121
ERROR_OPERATION_ABORTED = 995
ERROR_DEVICE_NOT_CONNECTED = 1167
ERROR_BUSY = 170

PIPE_TRANSFER_TIMEOUT = 0x03


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, s: str) -> "GUID":
        s = s.strip("{}")
        a, b, c, d, e = s.split("-")
        g = cls()
        g.Data1, g.Data2, g.Data3 = int(a, 16), int(b, 16), int(c, 16)
        raw = bytes.fromhex(d + e)
        for i in range(8):
            g.Data4[i] = raw[i]
        return g


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID), ("Flags", wt.DWORD), ("Reserved", ctypes.c_size_t)]


setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
winusb = ctypes.WinDLL("winusb", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HDEVINFO = ctypes.c_void_p
INVALID_HANDLE = ctypes.c_void_p(-1).value

setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
setupapi.SetupDiGetClassDevsW.restype = HDEVINFO
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [HDEVINFO, ctypes.c_void_p, ctypes.POINTER(GUID), wt.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [HDEVINFO, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [HDEVINFO]

kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
kernel32.CreateFileW.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]

winusb.WinUsb_Initialize.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
winusb.WinUsb_Initialize.restype = wt.BOOL
winusb.WinUsb_Free.argtypes = [ctypes.c_void_p]
winusb.WinUsb_ReadPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_void_p, wt.ULONG, ctypes.POINTER(wt.ULONG), ctypes.c_void_p]
winusb.WinUsb_ReadPipe.restype = wt.BOOL
winusb.WinUsb_SetPipePolicy.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, wt.ULONG, wt.ULONG, ctypes.c_void_p]
winusb.WinUsb_SetPipePolicy.restype = wt.BOOL
winusb.WinUsb_AbortPipe.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
winusb.WinUsb_AbortPipe.restype = wt.BOOL

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10


class DeviceError(Exception):
    def __init__(self, kind: str, code: int = 0):
        super().__init__(f"{kind} (Win32 error {code})")
        self.kind = kind  # 'not_found' | 'busy' | 'error'
        self.code = code


def find_device_paths() -> list[str]:
    guid = GUID.parse(INTERFACE_GUID)
    h = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not h or h == INVALID_HANDLE:
        return []
    paths = []
    try:
        i = 0
        while True:
            did = SP_DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(did)
            if not setupapi.SetupDiEnumDeviceInterfaces(h, None, ctypes.byref(guid), i, ctypes.byref(did)):
                break
            need = wt.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(did), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value + 2)
            ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8  # cbSize of SP_DEVICE_INTERFACE_DETAIL_DATA_W on x64
            if setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(did), buf, need, None, None):
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                if PATH_TAG in path.lower():
                    paths.append(path)
            i += 1
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(h)
    return paths


class WinUsbDevice:
    """Blocking reader of the controller's input packets."""

    def __init__(self, read_timeout_ms: int = 500):
        self.read_timeout_ms = read_timeout_ms
        self._file = None
        self._usb = ctypes.c_void_p()
        self.path = ""
        self.buf = (ctypes.c_ubyte * 64)()
        self._n = wt.ULONG(0)
        self._pn = ctypes.byref(self._n)

    def open(self) -> None:
        paths = find_device_paths()
        if not paths:
            raise DeviceError("not_found")
        last = 0
        for path in paths:
            fh = kernel32.CreateFileW(path, 0xC0000000, 0x3, None, 3, 0x80 | 0x40000000, None)
            if not fh or fh == INVALID_HANDLE:
                last = ctypes.get_last_error()
                continue
            usb = ctypes.c_void_p()
            if not winusb.WinUsb_Initialize(fh, ctypes.byref(usb)):
                last = ctypes.get_last_error()
                kernel32.CloseHandle(fh)
                continue
            t = wt.ULONG(self.read_timeout_ms)
            winusb.WinUsb_SetPipePolicy(usb, PIPE_IN, PIPE_TRANSFER_TIMEOUT, 4, ctypes.byref(t))
            self._file, self._usb, self.path = fh, usb, path
            return
        raise DeviceError("busy" if last in (ERROR_ACCESS_DENIED, ERROR_BUSY) else "error", last)

    def read(self) -> int:
        """Bytes read into self.buf; 0 on timeout; raises DeviceError when the device is gone."""
        if winusb.WinUsb_ReadPipe(self._usb, PIPE_IN, self.buf, 64, self._pn, None):
            return self._n.value
        err = ctypes.get_last_error()
        if err == ERROR_SEM_TIMEOUT:
            return 0
        raise DeviceError("error", err)

    def abort(self) -> None:
        if self._usb:
            winusb.WinUsb_AbortPipe(self._usb, PIPE_IN)

    def close(self) -> None:
        if self._usb:
            winusb.WinUsb_Free(self._usb)
            self._usb = ctypes.c_void_p()
        if self._file:
            kernel32.CloseHandle(self._file)
            self._file = None

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *a):
        self.close()
