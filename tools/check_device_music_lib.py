"""Cross-check the on-device MUSIC.LIB against the reverse-engineered index format."""
from pathlib import Path
import struct

path = Path("J:/MUSIC.LIB")
size = path.stat().st_size
with open(path, "rb") as f:
    b = f.read(0x500)

print("file size:", size)
print("header 0x00-0x0f:", b[:16].hex())
for off, name in ((0x10, "ALLSONG"), (0x2C, "ALBUM"), (0x48, "ARTIST"), (0x64, "GENRE")):
    seg = b[off:off + 18]
    txt = seg.split(b"\x00")[0].decode("latin1", "replace")
    print(f"  +0x{off:02x}: hex={seg.hex()} ascii={txt!r}")
print("u16@0x08 (track count?) =", struct.unpack_from("<H", b, 8)[0])
print("u16@0x06 =", struct.unpack_from("<H", b, 6)[0],
      " u16@0x0a =", struct.unpack_from("<H", b, 0x0A)[0])
print("0x1fe-0x1ff =", b[0x1FE:0x200].hex())

print("\nfirst records at 0x200 (0x100 bytes each):")
for i in range(3):
    o = 0x200 + i * 0x100
    rec = b[o:o + 0x100]
    name = rec[0:0x38].split(b"\x00")[0]
    artist = rec[0x38:0x54].split(b"\x00")[0]
    album = rec[0x54:0x70].split(b"\x00")[0]
    genre = rec[0x70:0x94].split(b"\x00")[0]
    parent = struct.unpack_from("<I", rec, 0x9C)[0]
    dirent = struct.unpack_from("<H", rec, 0xA0)[0]
    idx = struct.unpack_from("<H", rec, 0xA6)[0]
    print(f" [{i}] name={name!r} artist={artist!r} album={album!r} genre={genre!r} "
          f"fmt={rec[0x94:0x9C].hex()} parent_cluster={parent} dirent=0x{dirent:x} idx={idx}")
