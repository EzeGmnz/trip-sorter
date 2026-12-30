"""Lightroom presets, which are .xmp files: reading one, and writing the notes that make Camera Raw put it on a photo.

Camera Raw reads a photo's settings from an .xmp next to it, and its masks from an .acr. So a preset goes on a copy of a RAW by writing both.
Doesn't use Django, like `cube.py`. `adobe.py` asks Photoshop to open what's written here.

Good to know:
- Camera Raw doesn't look for the person itself when a photo is opened this way: a mask that says "Subject" and has no picture of it does nothing, without
  a word. That's why the app finds the person and writes the mask. On a photo that Lightroom had masked too, 99% of both was the same.
- A mask is 8 bit, white where the preset acts, the way the sensor lies and not the way the photo is held. `WholeImageArea` is top, left, bottom and right
  of the photo that it covers. The name of a mask in the .acr is the MD5 of its block, and a wrong one is ignored without a word too.
- Gradients are in shares of the photo as the sensor lies. A preset means them for an upright photo, so `turned` turns them for one that was held sideways.
  With `tiff:Orientation` 1, what comes out of Photoshop lies like the sensor as well.
- What a preset doesn't say is as Lightroom has it for a new photo: `USUAL`. Without a profile there, Camera Raw would choose one by itself.
- Only what was tried with Photoshop is let in. Anything else is refused with the reason, because Camera Raw leaves out what it can't do and says nothing.
"""
import copy
import hashlib
import struct
import uuid
from xml.etree import ElementTree

import numpy as np

from . import formats

MOST_BYTES = 2_000_000
CRS, RDF, TIFF, META = "http://ns.adobe.com/camera-raw-settings/1.0/", "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "http://ns.adobe.com/tiff/1.0/", "adobe:ns:meta/"
for short, space in (("crs", CRS), ("rdf", RDF), ("tiff", TIFF), ("x", META)):
    ElementTree.register_namespace(short, space)
# What a new photo has in Lightroom. Sharpening and color noise aren't 0 there.
USUAL = {"Version": "19.0", "ProcessVersion": "15.4", "WhiteBalance": "As Shot", "CameraProfile": "Adobe Standard", "Sharpness": "40", "SharpenRadius": "+1.0", "SharpenDetail": "25",
         "SharpenEdgeMasking": "0", "LuminanceSmoothing": "0", "ColorNoiseReduction": "25", "ColorNoiseReductionDetail": "50", "ColorNoiseReductionSmoothness": "50"}
# What a preset says about itself, and not about a photo.
ABOUT = {"PresetType", "Cluster", "UUID", "CameraModelRestriction", "Copyright", "ContactInfo", "Version", "ProcessVersion", "HasSettings", "RequiresRGBTables", "ShowInPresets", "ShowInQuickActions",
         "Name", "ShortName", "SortName", "Group", "Description", "AlreadyApplied"}
# The longest side of a mask, as Lightroom makes them.
MASK = 2880
SUBJECT, OTHERS = "1", {"2": "the sky", "0": "something in the photo"}


class Broken(formats.Unreadable):
    """Why a preset can't be used."""


def crs(name):
    return f"{{{CRS}}}{name}"


class Preset:
    """`settings` are for the whole photo, and `parts` the elements with everything else, like curves and masks."""

    def __init__(self, name, settings, parts):
        self.name, self.settings, self.parts = name, settings, parts

    def masks(self):
        return [m for part in self.parts for m in part.iter() if m.get(crs("What"), "").startswith("Mask/")]

    @property
    def finds(self):
        """Whether it needs to know where a person is."""
        return any(m.get(crs("What")) == "Mask/Image" for m in self.masks())

    @property
    def rest(self):
        """Whether it does anything to a photo without a person."""
        settings = {k for k in self.settings if not k.startswith("Glow") or float(self.settings.get("Glow", 0))}
        return bool(settings) or any(p.tag != crs("MaskGroupBasedCorrections") or len(p[0]) for p in without_person(self.parts))


def read(data):
    if len(data) > MOST_BYTES:
        raise Broken("It's far too large for a preset")
    try:
        text = data.decode("utf-8-sig")
        # Nothing Adobe writes has one, and it could make a small file fill the memory.
        if "<!" in text.replace("<!--", ""):
            raise Broken("It isn't a Lightroom preset")
        top = ElementTree.fromstring(text)
    except (UnicodeDecodeError, ElementTree.ParseError, ValueError):
        raise Broken("It isn't a Lightroom preset, or it's damaged") from None
    found = next((d for d in top.iter(f"{{{RDF}}}Description") if any(k.startswith(f"{{{CRS}}}") for k in d.keys()) or d.find(crs("PresetType")) is not None), None)
    if found is None:
        raise Broken("It isn't a Lightroom preset")
    # A setting can be written as an attribute or as an element with only text.
    said = {k[len(CRS) + 2:]: v for k, v in found.items() if k.startswith(f"{{{CRS}}}")}
    said |= {e.tag[len(CRS) + 2:]: (e.text or "").strip() for e in found if e.tag.startswith(f"{{{CRS}}}") and not len(e) and not e.keys()}
    kind = said.get("PresetType")
    if not kind:
        raise Broken("It holds the edits of one photo. Only presets work")
    if kind != "Normal":
        raise Broken("It's a profile. Only presets work")
    names = found.find(f"{crs('Name')}/{{{RDF}}}Alt/{{{RDF}}}li")
    settings = {k: v for k, v in said.items() if k not in ABOUT and not k.startswith("Supports")}
    parts = [e for e in found if e.tag.startswith(f"{{{CRS}}}") and (len(e) or e.keys()) and e.tag[len(CRS) + 2:] not in ABOUT]
    preset = Preset(" ".join((names.text or "").split()) if names is not None else "", settings, parts)
    if why := why_not(preset, said):
        raise Broken(why)
    return preset


def why_not(preset, said):
    if not preset.settings and not preset.parts:
        return "It doesn't change anything"
    if any(k.startswith("Crop") or k == "HasCrop" and v == "True" for k, v in preset.settings.items()):
        return "It crops photos, and the app does that itself"
    if preset.settings.get("PerspectiveUpright", "0") != "0":
        return "It straightens each photo by what's in it, and only Lightroom can do that"
    if said.get("RequiresRGBTables") == "True":
        return "It needs a color profile that isn't in the file"
    try:
        float(preset.settings.get("Glow", 0))
    except ValueError:
        return "It's damaged"
    for m in preset.masks():
        what = m.get(crs("What"))
        if what == "Mask/Image" and m.get(crs("MaskSubType")) != SUBJECT:
            return f"It needs to find {OTHERS.get(m.get(crs('MaskSubType')), OTHERS['0'])}, and the app can only find people"
        if what not in ("Mask/Image", "Mask/Gradient"):
            return "It has a kind of mask that the app can't use yet. Subject and Linear Gradient work"
        if what == "Mask/Gradient" and not all(is_number(m.get(crs(k))) for k in ("ZeroX", "ZeroY", "FullX", "FullY")):
            return "It's damaged"
    return ""


def is_number(v):
    try:
        return abs(float(v)) < 1e6
    except (TypeError, ValueError):
        return False


def without_person(parts):
    """The same without each adjustment that needs to know where a person is. Lightroom leaves those out too when it finds nobody."""
    parts = copy.deepcopy(parts)
    for group in parts:
        if group.tag == crs("MaskGroupBasedCorrections"):
            for one in list(group[0]):
                if any(m.get(crs("What")) == "Mask/Image" for m in one.iter()):
                    group[0].remove(one)
    return parts


def turned(x, y, orientation):
    """Where a point of an upright photo is on the sensor, both in shares of the picture. `files.rotated` turns the other way."""
    return {2: (1 - x, y), 3: (1 - x, 1 - y), 4: (x, 1 - y), 5: (y, x), 6: (y, 1 - x), 7: (1 - y, 1 - x), 8: (1 - y, x)}.get(orientation, (x, y))


def notes(preset, orientation, person=None):
    """(the .xmp, the .acr or nothing) that put a preset on a photo. `person` is the mask as the sensor lies, or nothing when nobody is in it."""
    parts, block = copy.deepcopy(preset.parts) if person is not None else without_person(preset.parts), None
    if preset.finds and person is not None:
        block = struct.pack("<IIII", 2, 1, 0, 0) + tiff(person)
    top = ElementTree.Element(f"{{{META}}}xmpmeta")
    about = ElementTree.SubElement(ElementTree.SubElement(top, f"{{{RDF}}}RDF"), f"{{{RDF}}}Description", {f"{{{RDF}}}about": "", f"{{{TIFF}}}Orientation": "1"})
    for k, v in {**USUAL, **preset.settings, "HasSettings": "True"}.items():
        about.set(crs(k), v)
    for m in (m for p in parts for m in p.iter()):
        if m.get(crs("What")) == "Mask/Gradient":
            for a, b in (("ZeroX", "ZeroY"), ("FullX", "FullY")):
                x, y = turned(float(m.get(crs(a))), float(m.get(crs(b))), orientation)
                m.set(crs(a), f"{x:.6f}")
                m.set(crs(b), f"{y:.6f}")
        elif m.get(crs("What")) == "Mask/Image":
            h, w = person.shape
            m.attrib.pop(crs("ErrorReason"), None)
            for k, v in {"InputDigest": uuid.uuid4().hex.upper(), "InputDigestVersion": "2", "MaskDigest": hashlib.md5(block).hexdigest().upper(), "Origin": "0,0", "FullMaskSize": f"{w},{h}",
                         "WholeImageArea": f"0/1,0/1,{h << 15}/32768,{w << 15}/32768", "ModelVersion": "318769633"}.items():
                m.set(crs(k), v)
    about.extend(parts)
    return ElementTree.tostring(top, encoding="utf-8"), block and container(block)


def container(block):
    """An .acr with one mask in it: how many there are, then the sum, length and place of each, and then the masks."""
    head = b"ACR\0" + struct.pack("<I", 1) + b"NEF\0" + struct.pack("<II", 1, 0) + hashlib.md5(block).digest()
    return head + struct.pack("<QQ", len(block), len(head) + 16) + block


def tiff(mask):
    """A plain gray TIFF in one piece, with the tags in the order that Lightroom writes them."""
    h, w = mask.shape
    data = np.ascontiguousarray(mask, np.uint8).tobytes()
    tags = [(254, 4, 0), (256, 4, w), (257, 4, h), (258, 3, 8), (259, 3, 1), (262, 3, 1), (273, 4, None), (277, 3, 1), (278, 4, h), (279, 4, len(data)), (284, 3, 1)]
    start = 8 + 2 + 12 * len(tags) + 4
    head = b"II*\0" + struct.pack("<IH", 8, len(tags)) + b"".join(struct.pack("<HHII", tag, kind, 1, start if v is None else v) for tag, kind, v in tags) + bytes(4)
    return head + data
