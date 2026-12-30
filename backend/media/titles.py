"""Title pictures: a plain card with a name and dates that goes before each section of a divided album.

The app makes them, so they're never the owner's photos. MARK says so inside the file, wherever it ends up. They hold no place.

Good to know:
- They have no `Media` row, and are known by the log and by MARK, so one that was edited, moved or comes back in a Takeout still isn't a photo.
  `google.verify` ignores them: they never unlock or block freeing a camera.
- Google can also add text to an album, but an app can't list, change or remove it afterwards. Dividing an album again, or a lost answer, would leave old
  headings for good. A picture has an id, so it can be found, moved and taken out, and it works in Finder too. The cost: old ones stay in the library.
"""
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

# Stored as the camera's name, which editing apps usually keep.
MARK = "Trip Sorter title picture"
HEAD = 16384
SIZE = (2400, 1600)
# Google's grid can crop a picture to a square, so the text stays inside one.
WIDTH = 1360
LINES = 3
BACKGROUND, NAME, DATES = "#0b0b0c", "#f5f5f6", "#a5a6ab"
FONTS = "/System/Library/Fonts/"
# The second one knows most scripts.
MEDIUM = ((FONTS + "HelveticaNeue.ttc", 10), (FONTS + "Supplemental/Arial Unicode.ttf", 0))
REGULAR = ((FONTS + "HelveticaNeue.ttc", 0), MEDIUM[1])


def marked(head):
    """Whether the start of a file says it's a title picture."""
    return MARK.encode() in head


def is_title(path):
    if Path(path).suffix.lower() not in (".jpg", ".jpeg"):
        return False
    try:
        with open(path, "rb") as f:
            return marked(f.read(HEAD))
    except OSError:
        return False


def details(first):
    """What goes in the file. It's dated just before its first photo, so it also comes first where photos are sorted by date."""
    return SimpleNamespace(camera=MARK, taken_at=first and first - timedelta(seconds=1), iso=None, latitude=None, longitude=None)


def day_name(day):
    return f"{day:%A} {day.day} {day:%B}"


def days_in_short(days):
    """Days as people say them, like daysInShort in the app but with the year: "1 to 3 May 2026", "1 and 4 May 2026"."""
    days = sorted(set(days))
    if not days:
        return ""
    first, last = days[0], days[-1]
    if first == last:
        return f"{day_name(last)} {last.year}"

    def short(d):
        return f"{d.day}" if (d.year, d.month) == (last.year, last.month) else f"{d.day} {d:%B}" if d.year == last.year else f"{d.day} {d:%B} {d.year}"
    end = f"{last.day} {last:%B} {last.year}"
    if len(days) > 2 and (last - first).days == len(days) - 1:
        return f"{short(first)} to {end}"
    if len(days) > 3:
        return f"{len(days)} days, {short(first)} to {end}"
    return f"{', '.join(short(d) for d in days[:-1])} and {end}"


def load(font, size):
    try:
        return ImageFont.truetype(font[0], size, index=font[1])
    except OSError:
        return ImageFont.load_default(size)


def missing(font, text):
    """The characters a font can't draw."""
    box = bytes(font.getmask("\U0010ffff"))
    return {c for c in set(text) if not c.isspace() and bytes(font.getmask(c)) == box}


def pick(fonts, text):
    """The font that can draw the most of it. What it can't, like emoji, is left out."""
    font, gone = min(((f, missing(load(f, 40), text)) for f in fonts), key=lambda x: len(x[1]))
    return font, " ".join("".join(c for c in text if c not in gone).split())


def wrap(text, font, anywhere=False):
    """Lines that fit. A single word can stay too wide, unless it may break anywhere."""
    lines = [""]
    for n, word in enumerate(text.split(" ")):
        pieces = word if anywhere and font.getlength(word) > WIDTH else [word]
        for k, piece in enumerate(pieces):
            longer = lines[-1] + (" " if n and not k and lines[-1] else "") + piece
            if lines[-1] and font.getlength(longer) > WIDTH:
                lines.append(piece)
            else:
                lines[-1] = longer
    return lines


def fit(text, font):
    """The largest size at which a name fits."""
    for size in range(208, 63, -8):
        f = load(font, size)
        lines = wrap(text, f)
        if len(lines) <= LINES and all(f.getlength(line) <= WIDTH for line in lines):
            return f, size, lines
    return f, size, wrap(text, f, anywhere=True)


def picture(name, dates):
    im = Image.new("RGB", SIZE, BACKGROUND)
    draw = ImageDraw.Draw(im)
    font, name = pick(MEDIUM, name)
    big, size, lines = fit(name, font)
    small = load(pick(REGULAR, dates)[0], 72)
    line, gap = round(size * 1.16), 56
    y = (SIZE[1] - line * len(lines) - (gap + 72 if dates else 0)) / 2
    for text in lines:
        draw.text((SIZE[0] / 2, y + line / 2), text, NAME, big, anchor="mm")
        y += line
    if dates:
        draw.text((SIZE[0] / 2, y + gap + 36), dates, DATES, small, anchor="mm")
    return im
