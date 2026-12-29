"""Console cables that Windows sees but cannot use, usually because a driver is missing. Reads only; no GUI dependencies."""
from dataclasses import dataclass
import re
import sys

# Makers of the chips inside USB console cables, and where each publishes its driver.
MAKERS = {0x0403: ("FTDI", "ftdichip.com/drivers/vcp-drivers"), 0x067B: ("Prolific", "prolific.com.tw"), 0x10C4: ("Silicon Labs", "silabs.com"),
          0x1A86: ("WCH", "wch-ic.com"), 0x05A6: ("Cisco", "cisco.com")}
MISSING, TURNED_OFF = 28, 22


@dataclass(frozen=True)
class BadCable:
    maker: str
    site: str
    code: int  # the number Device Manager shows

    @property
    def title(self): return "Your cable needs a driver" if self.code == MISSING else "Windows cannot use your cable"

    @property
    def advice(self):
        if self.code == MISSING:
            return (f"Windows found a console cable ({self.maker}) but has no driver for it, so there is no COM port to use. In Device Manager, right-click the item with the yellow mark and choose "
                    f"Update driver. If Windows finds none, get the driver from {self.site}, install it, then plug the cable in again.")
        if self.code == TURNED_OFF: return f"The console cable ({self.maker}) is turned off in Windows. In Device Manager, right-click it and choose Enable device."
        return f"Windows found a console cable ({self.maker}) but could not start it (code {self.code}). Unplug it and try another USB socket. If that does not help, reinstall its driver from {self.site}."


def bad_cable(ident, code):
    """The cable behind a Windows device ID such as USB\\VID_0403&PID_6001\\A9 or FTDIBUS\\VID_0403+PID_6001+A9A\\0000."""
    vendor = re.search(r"VID_([0-9A-F]{4})[&+]PID_[0-9A-F]{4}", ident, re.I)
    maker = MAKERS.get(int(vendor[1], 16)) if vendor and code else None
    return BadCable(*maker, code) if maker else None


def windows_devices():
    """(device ID, problem code) for each USB device plugged in now. The code is 0 when it works."""
    import ctypes
    from ctypes import byref, wintypes
    api, found = ctypes.WinDLL("cfgmgr32"), []
    for enumerator in ("USB", "FTDIBUS"):
        size, flags = wintypes.ULONG(), 0x101  # one enumerator, present devices only
        if api.CM_Get_Device_ID_List_SizeW(byref(size), enumerator, flags) or size.value < 2: continue
        names = ctypes.create_unicode_buffer(size.value)
        if api.CM_Get_Device_ID_ListW(enumerator, names, size, flags): continue
        for ident in filter(None, names[:].split("\0")):
            node, status, problem = wintypes.DWORD(), wintypes.ULONG(), wintypes.ULONG()
            if api.CM_Locate_DevNodeW(byref(node), ident, 0) or api.CM_Get_DevNode_Status(byref(status), byref(problem), node, 0): continue
            found.append((ident, problem.value if status.value & 0x400 else 0))
    return found


def bad_cables():
    if sys.platform != "win32": return []
    try: return list(dict.fromkeys(filter(None, (bad_cable(*device) for device in windows_devices()))))
    except (OSError, AttributeError): return []  # this is only advice; never let it stop a scan
