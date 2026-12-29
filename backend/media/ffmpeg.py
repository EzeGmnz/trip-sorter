"""Opens the videos AVFoundation can't, like WebM and MKV. On Linux it could open them all.

`video.py` runs it as a program of its own, so a damaged file can stop it without stopping the app. It answers like helper.swift does.

    python -m media.ffmpeg video <path> <folder> <how many frames>
    python -m media.ffmpeg convert <path> <out> <options as JSON: what to say "about" it, and a "look" with its path, what it takes and its strength>
    python -m media.ffmpeg smaller <path> <out> <how many bytes it may have>
    python -m media.ffmpeg frame <path> <out> <where, as a share of its length>
"""
import json
import os
import re
import sys
import tempfile
import time
from fractions import Fraction
from itertools import count as numbers
from pathlib import Path

import av
import numpy as np
from av.filter import Graph

from . import color, cube, formats

# Larger than 8K, and than what 360 degree cameras make.
MOST_PIXELS = 100_000_000
# The longest side of the frame that looks are tried on.
FRAME = 1440
# Previews play at most this many frames a second, so slow motion doesn't take four times as long to get ready.
SMOOTH = 60
CLOCK = Fraction(1, 90000)
RATE = 48000


LAST = 0


def alive():
    """Tell the app this is still getting somewhere. Without a word for a while, it stops waiting."""
    global LAST
    if __name__ == "__main__" and time.monotonic() - LAST > 1:
        LAST = time.monotonic()
        print(flush=True)


class Video:
    def __init__(self, path):
        self.path, self.file = path, av.open(str(path))
        if not self.file.streams.video:
            raise formats.Unreadable("This file has no picture, only sound")
        self.stream, self.log = self.file.streams.video[0], formats.video_look(path).log
        self.stream.thread_type = "AUTO"
        context = self.stream.codec_context
        if not context.width or context.width * context.height > MOST_PIXELS:
            raise formats.Unreadable("Its picture is far larger than any phone or camera makes, so it wasn't opened")
        first = next(self.file.decode(self.stream), None)
        if first is None:
            raise formats.Unreadable("No frames could be read")
        self.turn = round(first.rotation / 90) * 90 % 360
        self.transfer, self.primaries, self.matrix = int(first.color_trc), int(first.color_primaries), int(first.colorspace)
        self.size = (first.height, first.width) if self.turn % 180 else (first.width, first.height)
        self.seconds = float(self.file.duration / av.time_base if self.file.duration else (self.stream.duration or 0) * self.stream.time_base) or self.count()
        self.file.seek(0)

    def count(self):
        """How long it is, when it doesn't say, like a recording that was interrupted."""
        self.file.seek(0)
        last = 0
        for p in self.file.demux(self.stream):
            alive()
            last = max(last, p.pts or 0)
        return float(last * self.stream.time_base)

    def fit(self, most):
        """Its size with a longest side of at most this, in even numbers, which every player needs."""
        scale = min(1, most / max(self.size)) if most else 1
        return [max(2, round(n * scale / 2) * 2) for n in self.size]

    def shown(self, size, temp, pixels, look=None):
        """A chain of filters that turns, shrinks and gives normal colors to each frame, or as they're stored in 16 bits. A look goes on in the same step."""
        graph = Graph()
        steps = [graph.add_buffer(template=self.stream)]
        # FFmpeg counts turns the other way around.
        steps += [graph.add("transpose", how) for how in {90: ["cclock"], 270: ["clock"], 180: ["clock", "clock"]}.get(self.turn, [])]
        hdr = self.log or (self.transfer if self.transfer in (formats.PQ, formats.HLG) else None)
        # Without a word on its colors, players take HD for BT.709 and older sizes for BT.601.
        guess = "" if self.matrix not in (0, 2) else ":in_color_matrix=" + ("bt2020" if hdr else "bt709" if min(self.size) >= 720 else "bt601")
        steps.append(graph.add("scale", f"{size[0]}:{size[1]}:flags=bicubic{guess}"))
        if look:
            # In 16 bits, because there's more than one step and each would round.
            steps += [graph.add("format", "gbrp16le"), *(graph.add(*step) for step in look.steps(temp, self.shot()))]
        elif hdr and pixels != "gbrp16le":
            normal = Path(temp) / "normal.cube"
            if not normal.exists():
                primaries = color.LOGS.get(hdr, self.primaries if self.primaries in color.PRIMARIES else 9)
                color.write_cube(normal, primaries, hdr)
            steps += [graph.add("format", "gbrp10le"), graph.add("lut3d", f"file={normal}:interp=tetrahedral")]
        if look or (hdr and pixels != "gbrp16le") or pixels == "yuv420p":
            steps.append(graph.add("setparams", "color_primaries=bt709:color_trc=bt709") if hdr or look else graph.add("null"))
            steps.append(graph.add("scale", "out_color_matrix=bt709:out_range=" + ("full" if pixels == "rgb24" else "limited")))
        steps += [graph.add("format", pixels), graph.add("buffersink")]
        for a, b in zip(steps, steps[1:]):
            a.link_to(b)
        graph.configure()
        return graph

    def shot(self):
        return cube.Shot(self.transfer, self.primaries, self.log)

    def at(self, seconds):
        """The frame that shows at this time."""
        self.file.seek(int(seconds * av.time_base))
        start = self.stream.start_time or 0
        frame = None
        for frame in self.file.decode(self.stream):
            if frame.pts is None or float((frame.pts - start) * self.stream.time_base) >= seconds - .02:
                break
        return frame

    def frames(self, folder, count, temp):
        """Pictures at even distances, for the strip and the cover."""
        graph, out = self.shown(self.fit(2048), temp, "rgb24"), []
        for i in range(count):
            alive()
            try:
                frame = self.at(self.seconds * (i + .5) / count)
                if frame is None:
                    continue
                graph.push(frame)
                name = f"{folder}/frame{i}.jpg"
                graph.pull().to_image().save(name, quality=88)
                out.append(name)
            except av.FFmpegError:
                # A damaged spot. The other pictures may be fine.
                continue
        self.file.seek(0)
        return out

    def write(self, out, most, quality, temp, smooth=None, about=None, look=None, bits=None):
        """An H.264 copy with normal colors that plays everywhere."""
        size = self.fit(most)
        graph = self.shown(size, temp, "yuv420p", look)
        sound = next(iter(self.file.streams.audio), None)
        streams = [self.stream, *([sound] if sound and sound.codec_context else [])]
        with av.open(str(out), "w", options={"movflags": "+faststart"}) as made:
            made.metadata.update(about or {})
            rate = min(self.stream.average_rate or 30, smooth or 1000)
            picture = made.add_stream("libx264", rate=Fraction(rate).limit_denominator(1001))
            c = picture.codec_context
            c.width, c.height, c.pix_fmt, c.time_base, c.options = *size, "yuv420p", CLOCK, {"crf": str(quality), "preset": "veryfast" if most else "fast", **({"maxrate": str(bits), "bufsize": str(2 * bits)} if bits else {})}
            c.color_primaries = c.color_trc = c.colorspace = c.color_range = 1
            voice = made.add_stream("aac", rate=RATE) if len(streams) > 1 else None
            if voice:
                voice.codec_context.layout, voice.codec_context.format = "stereo", "fltp"
            same = av.AudioResampler(format="fltp", layout="stereo", rate=RATE, frame_size=1024)
            start, last, shown = None, -1, 0
            clock = numbers(0, 1024)

            def say(frames):
                for f in frames:
                    f.pts, f.time_base = next(clock), Fraction(1, RATE)
                    made.mux(voice.encode(f))

            for packet in self.file.demux(streams):
                alive()
                try:
                    got = packet.decode()
                except av.FFmpegError:
                    # Skip what's damaged and carry on, like players do.
                    continue
                for frame in got:
                    if packet.stream is not self.stream:
                        frame.pts = None
                        say(same.resample(frame))
                        continue
                    time = frame.time if frame.time is not None else shown / float(rate)
                    start = time if start is None else start
                    pts = round((time - start) / CLOCK)
                    if pts <= last or (smooth and pts - last < 90000 / smooth * .9 and last >= 0):
                        continue
                    graph.push(frame)
                    ready = graph.pull()
                    ready.pts, ready.time_base, ready.pict_type = pts, CLOCK, 0
                    last, shown = pts, shown + 1
                    made.mux(picture.encode(ready))
            if voice:
                say(same.resample(None))
                made.mux(voice.encode())
            made.mux(picture.encode())
        if not shown:
            raise formats.Unreadable("No frames could be read")


def video(path, folder, count):
    v = Video(path)
    # Phones and Macs each write these under their own names.
    found = {k.lower(): x for k, x in v.file.metadata.items()}

    def first(*names):
        return next((found[n] for n in names if found.get(n)), "")
    out = {"duration": v.seconds, "width": v.size[0], "height": v.size[1], "created": re.sub(r"\.\d+", "", first("com.apple.quicktime.creationdate", "creation_time", "date")),
           "location": first("com.apple.quicktime.location.iso6709", "location", "location-eng"), "camera": first("com.apple.quicktime.model", "com.android.model", "model"),
           "live_id": first("com.apple.quicktime.content.identifier")}
    with tempfile.TemporaryDirectory() as temp:
        out["frames"] = v.frames(folder, count, temp)
        play = Path(folder) / "play.mp4"
        try:
            v.write(play, 1280, 23, temp, SMOOTH)
            out["proxy"] = True
        except av.FFmpegError:
            play.unlink(missing_ok=True)
            out["proxy"] = False
    return out


def convert(path, out, options):
    v, look = Video(path), options.get("look")
    if look:
        look = cube.Look(cube.read(Path(look["path"]).read_bytes()), look["takes"], look["strength"])
    with tempfile.TemporaryDirectory() as temp:
        v.write(out, None, 17, temp, about=options.get("about"), look=look)
    return {"ok": True}


def smaller(path, out, most_bytes):
    """A copy for a page that somebody sends, which stays under this size however long it is. A long one gets fewer pixels, so they don't fall apart."""
    v = Video(path)
    bits = int(most_bytes * 8 * .9 / max(1, v.seconds))
    with tempfile.TemporaryDirectory() as temp:
        v.write(out, 1280 if bits > 900_000 else 854, 24, temp, bits=bits)
    return {"ok": True}


def frame(path, out, share):
    """One frame with its values as they're stored, in 16 bits, and how it holds its colors. Looks are tried on it."""
    v = Video(path)
    found = v.at(v.seconds * share)
    if found is None:
        raise formats.Unreadable("No frames could be read")
    graph = v.shown(v.fit(FRAME), None, "gbrp16le")
    graph.push(found)
    with open(out, "wb") as f:
        np.save(f, graph.pull().to_ndarray())
    return {"transfer": v.transfer, "primaries": v.primaries, "log": v.log}


if __name__ == "__main__":
    command, path, target, last = sys.argv[1:]
    try:
        # Its decoders report damage from threads of their own. Through Python, they and the main thread can wait for each other forever.
        av.logging.restore_default_callback()
        av.logging.set_libav_level(av.logging.PANIC)
        answer = {"video": lambda: video(path, target, int(last)), "convert": lambda: convert(path, target, json.loads(last)), "smaller": lambda: smaller(path, target, int(last)),
                  "frame": lambda: frame(path, target, float(last))}[command]()
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        answer = {"error": str(e) if isinstance(e, formats.Unreadable) else "It's damaged, or it's a kind of video this app can't open"}
    print(json.dumps(answer), flush=True)
    # Everything's written. Closing damaged videos tidily is one more chance to get stuck.
    os._exit(0)
