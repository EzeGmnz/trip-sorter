"""Turns HDR and log pictures into normal ones on purpose. Showing their values as they are makes them gray, dark or clipped.

The curves are published: PQ and HLG in ITU-R BT.2100, and Apple Log in Apple's white papers, as also implemented in OpenColorIO.
On test charts HLG comes out within a few levels of what macOS makes of it. Doesn't use Django, because `ffmpeg.py` runs on its own.
"""
import numpy as np

from .formats import HLG, PQ

# Where red, green, blue and white are, by their number in ITU-T H.273. The last is Apple's space for Apple Log 2.
D65 = (.3127, .329)
PRIMARIES = {1: ((.64, .33), (.3, .6), (.15, .06)), 9: ((.708, .292), (.17, .797), (.131, .046)), 11: ((.68, .32), (.265, .69), (.15, .06)),
             12: ((.68, .32), (.265, .69), (.15, .06)), "apple2": ((.725, .301), (.221, .814), (.068, -.076))}
LOGS = {"apple": 9, "apple2": "apple2"}
# How bright white is in an HDR picture, in nits, from ITU-R BT.2408.
WHITE = 203
# Brighter than this share of white, highlights are squeezed in instead of cut off.
KNEE = .5
STEPS = 65536


def to_xyz(primaries):
    m = np.array([(x / y, 1, (1 - x - y) / y) for x, y in PRIMARIES[primaries]]).T
    return m * np.linalg.solve(m, [D65[0] / D65[1], 1, (1 - sum(D65)) / D65[1]])


def matrix(primaries):
    """From these primaries to those of normal screens."""
    return np.linalg.inv(to_xyz(1)) @ to_xyz(primaries if primaries in PRIMARIES else 1)


def decode(v, transfer):
    """Stored values from 0 to 1 as light. White is 1, and only HDR goes over it."""
    if transfer == PQ:
        p = np.maximum(v, 0) ** (32 / 2523)
        return (np.maximum(p - 3424 / 4096, 0) / (2413 / 128 - 2392 / 128 * p)) ** (16384 / 2610) * 10000 / WHITE
    if transfer == HLG:
        return np.where(v <= .5, v * v / 3, (np.exp((v - .55991073) / .17883277) + .28466892) / 12)
    if transfer in LOGS:
        return np.where(v >= 47.28711236 * .06641088 ** 2, 2 ** ((v - .69336945) / .08550479) - .00964052, np.sqrt(np.maximum(v, 0) / 47.28711236) - .05641088)
    return np.where(v <= .04045, v / 12.92, ((v + .055) / 1.055) ** 2.4)


def encode(v):
    return np.where(v <= .0031308, v * 12.92, 1.055 * np.maximum(v, .0031308) ** (1 / 2.4) - .055)


def light(rgb, primaries, transfer):
    """Decoded light as a normal screen shows it, from 0 to 1."""
    if transfer == HLG:
        # The standard's own rule for a screen of 100 nits, which macOS follows too.
        y = np.maximum(rgb @ to_xyz(primaries if primaries in PRIMARIES else 9)[1].astype(np.float32), 1e-6)
        rgb = rgb * (y ** (1.2 * 1.111 ** np.log2(.1) - 1))[..., None]
    rgb = np.maximum(rgb @ matrix(primaries).T.astype(np.float32), 0)
    if transfer == PQ or transfer in LOGS:
        # All three colors shrink together, so a bright sky stays blue.
        top = np.maximum(rgb.max(axis=-1, keepdims=True), 1e-6)
        rgb = rgb * np.where(top > KNEE, (1 - (1 - KNEE) * np.exp(-(top - KNEE) / (1 - KNEE))) / top, 1)
    return np.clip(rgb, 0, 1)


def as_hdr(rgb, primaries, transfer):
    """The stored values, from 0 to 1, that show as this dark sRGB color in an HDR picture. It undoes `light`, for colors that aren't squeezed there."""
    v = np.linalg.inv(matrix(primaries)) @ decode(np.asarray(rgb, float), None)
    v = np.maximum(v, 0)
    if transfer == PQ:
        p = (v * WHITE / 10000) ** (2610 / 16384)
        return ((3424 / 4096 + 2413 / 128 * p) / (1 + 2392 / 128 * p)) ** (2523 / 32)
    power = 1.2 * 1.111 ** np.log2(.1) - 1
    v = v / max(to_xyz(primaries if primaries in PRIMARIES else 9)[1] @ v, 1e-6) ** (power / (1 + power))
    return np.where(v <= 1 / 12, np.sqrt(3 * v), .17883277 * np.log(np.maximum(12 * v - .28466892, 1e-6)) + .55991073)


def to_normal(pixels, primaries, transfer):
    """An array of 8 or 16 bit RGB as 8 bit sRGB."""
    most = np.iinfo(pixels.dtype).max
    decoded = decode(np.arange(most + 1) / most, transfer).astype(np.float32)
    encoded = (encode(np.arange(STEPS) / (STEPS - 1)) * 255 + .5).astype(np.uint8)
    out = np.empty(pixels.shape, np.uint8)
    # A strip at a time, because light takes four times the memory of the picture.
    for i in range(0, len(pixels), 256):
        out[i:i + 256] = encoded[(light(decoded[pixels[i:i + 256]], primaries, transfer) * (STEPS - 1) + .5).astype(np.uint16)]
    return out


def write_cube(path, primaries, transfer, size=65):
    """The same conversion as a table, which FFmpeg applies to a video far faster."""
    grid = np.linspace(0, 1, size, dtype=np.float32)
    b, g, r = np.meshgrid(grid, grid, grid, indexing="ij")
    rgb = encode(light(decode(np.stack([r, g, b], -1).reshape(-1, 3), transfer).astype(np.float32), primaries, transfer))
    path.write_text(f"LUT_3D_SIZE {size}\n" + "\n".join("%.5f %.5f %.5f" % tuple(c) for c in rgb) + "\n")
