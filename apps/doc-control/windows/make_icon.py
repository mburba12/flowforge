"""Draw the Krov Document Control icon (teal page with a check mark) as a Windows .ico."""

import struct
import sys


def pixel(x: float, y: float) -> tuple[int, int, int, int]:
    """RGBA at a point in the unit square (0,0 top-left)."""
    if not (0.14 <= x <= 0.86 and 0.06 <= y <= 0.94):
        return (0, 0, 0, 0)
    fold = 0.66
    if x > fold and y < 0.06 + (x - fold):  # folded corner cut
        return (0, 0, 0, 0)
    if x > fold and y < 0.06 + (0.86 - fold) and y >= 0.06 + (x - fold) - 0.0:
        if y <= 0.06 + (0.86 - fold):
            return (153, 246, 228, 255)  # light fold
    # check mark: two thick segments
    def near(ax: float, ay: float, bx: float, by: float, w: float) -> bool:
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        px, py = ax + t * dx, ay + t * dy
        return (x - px) ** 2 + (y - py) ** 2 <= w * w

    if near(0.30, 0.58, 0.45, 0.72, 0.055) or near(0.45, 0.72, 0.72, 0.40, 0.055):
        return (255, 255, 255, 255)
    shade = 1 - 0.25 * y
    return (int(20 * shade), int(184 * shade), int(166 * shade), 255)


def image(size: int) -> bytes:
    rows = []
    for row in range(size - 1, -1, -1):  # BMP rows bottom-up
        line = bytearray()
        for col in range(size):
            r, g, b, a = pixel((col + 0.5) / size, (row + 0.5) / size)
            line += bytes((b, g, r, a))
        rows.append(bytes(line))
    pixels = b"".join(rows)
    mask = b"\x00" * (((size + 31) // 32) * 4 * size)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0)
    return header + pixels + mask


def main(path: str) -> None:
    sizes = (16, 24, 32, 48, 64, 128)
    images = [image(s) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    for s, data in zip(sizes, images, strict=True):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out += b"".join(images)
    with open(path, "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main(sys.argv[1])
