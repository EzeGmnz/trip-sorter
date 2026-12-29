"""A photo's own color in the strip, as `tickOf` in `frontend/lib/color.ts` works it out for the app. Keep the two alike."""
import math

PLAIN = "#9a9ca3"


def rgb_of(light, strength, hue):
    """The nearest color a screen can show, losing strength rather than hue."""
    a = math.radians(hue)
    while True:
        x, y = strength * math.cos(a), strength * math.sin(a)
        p, q, r = (v ** 3 for v in (light + .3963377774 * x + .2158037573 * y, light - .1055613458 * x - .0638541728 * y, light - .0894841775 * x - 1.291485548 * y))
        out = (4.0767416621 * p - 3.3077115913 * q + .2309699292 * r, -1.2684380046 * p + 2.6097574011 * q - .3413193965 * r, -.0041960863 * p - .7034186147 * q + 1.707614701 * r)
        if not strength or all(-.0005 < v < 1.0005 for v in out):
            return tuple(math.floor(255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055) + .5) for v in (min(1, max(0, v)) for v in out))
        strength = 0 if strength < .002 else strength * .92


def hexed(rgb):
    return "#" + "".join(f"{v:02x}" for v in rgb)


def tick(color):
    """A photo's own color in the strip, light enough to see on every surface."""
    return hexed(rgb_of(min(.84, max(.62, color[0] + .18)), min(.16, color[1] * 1.6), color[2])) if color else PLAIN
