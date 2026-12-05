import sys, time, struct
from pathlib import Path

import usb.core
import usb.util
try:
    import libusb_package
    backend = libusb_package.get_libusb1_backend()
except Exception:
    backend = None

VID, PID = 0x10D6, 0x10D6

def find_dev():
    dev = usb.core.find(idVendor=VID, idProduct=PID, backend=backend)
    if dev is None:
        dev = usb.core.find(idVendor=VID, idProduct=PID)
    return dev

def cbw(cmd, sector, length, sector2=0, dlen=None):
    dlen = length if dlen is None else dlen
    b = bytearray(31)
    b[0:4] = b"USBC"
    struct.pack_into("<I", b, 8, dlen)
    b[12] = 0
    b[13] = 0
    b[14] = 0x10
    b[15] = cmd
    struct.pack_into("<I", b, 16, sector & 0xFFFFFFFF)
    struct.pack_into("<I", b, 20, length & 0xFFFFFFFF)
    struct.pack_into("<I", b, 24, sector2 & 0xFFFFFFFF)
    return bytes(b)

def main():
    if len(sys.argv) < 4:
        print("usage: adfu_flash_write.py <cmd_hex> <sector_hex> <file> [sector2_hex]")
        return 2
    cmd = int(sys.argv[1], 16)
    sector = int(sys.argv[2], 16)
    path = Path(sys.argv[3])
    sector2 = int(sys.argv[4], 16) if len(sys.argv) > 4 else 0
    data = path.read_bytes()

    dev = find_dev()
    if dev is None:
        print("device 10d6:10d6 not found")
        return 1
    print("device:", dev.idVendor, dev.idProduct, "bus", dev.bus, "addr", dev.address)
    try:
        dev.set_configuration()
    except Exception as e:
        print("set_configuration:", e)
    cfg = dev.get_active_configuration()
    intf = cfg[(0, 0)]
    print("interface", intf.bInterfaceNumber, "eps:", [(e.bEndpointAddress, e.bmAttributes, e.wMaxPacketSize) for e in intf])
    ep_out = usb.util.find_descriptor(intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
    ep_in = usb.util.find_descriptor(intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN)
    print("ep_out", ep_out.bEndpointAddress if ep_out else None, "ep_in", ep_in.bEndpointAddress if ep_in else None)

    hdr = cbw(cmd, sector, len(data), sector2=sector2)
    print("CBW:", hdr.hex())
    ep_out.write(hdr, timeout=5000)
    time.sleep(0.05)
    ep_out.write(data, timeout=30000)
    time.sleep(0.2)
    try:
        csw = ep_in.read(13, timeout=10000)
        print("CSW:", bytes(csw).hex())
    except Exception as e:
        print("CSW read failed:", e)
    print("done, bytes:", len(data), "cmd", hex(cmd), "sector", hex(sector))
    return 0

if __name__ == "__main__":
    sys.exit(main())
