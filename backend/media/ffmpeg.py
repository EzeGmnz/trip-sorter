"""Opens the videos AVFoundation can't, like WebM and MKV. On Linux it could open them all.

`video.py` runs it as a program of its own, so a damaged file can stop it without stopping the app. It answers like helper.swift does.

    python -m media.ffmpeg video <path> <folder> <how many frames>
    python -m media.ffmpeg convert <path> <out> <options as JSON: what to say "about" it, and a "look" with its path, what it takes and its strength>
    python -m media.ffmpeg about <path> - -
    python -m media.ffmpeg share <path> <out> <what clips.job says, as JSON>
    python -m media.ffmpeg smaller <path> <out> <how many bytes it may have>
    python -m media.ffmpeg frame <path> <out> <where, as a share of its length, or several with commas>

Good to know:
- PyAV and OpenCV both contain FFmpeg, so only this file and tests import `av`.
- It has to write something every second or so, or `video.py` stops it. Damaged videos have made it wait forever.
- In `share` nearly all of the time goes to the filters: 11 ms for a frame in 1080p and 20 to 40 for one in 4K HDR, against 1 to 2 for reading it. They already use about five cores, and
  several chains of them side by side weren't any quicker. The Mac's encoder makes another file each time from the same frames, so compare frames and never files.
- Videos for Instagram have no edit list, so nothing hides the 1024 samples of silence AAC starts with. `share` drops as many from the start of the sound
  to keep it in time. `test_instagram_videos.broken_limits` checks a finished file against every limit. Use it for any change there.
"""
import contextlib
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

from . import clips, color, cube, formats, platforms

# Larger than 8K, and than what 360 degree cameras make.
MOST_PIXELS = 100_000_000
# The longest side of the frame that looks are tried on.
FRAME = 1440
# And when several are only measured.
MEASURED = 512
# Previews play at most this many frames a second, so slow motion doesn't take four times as long to get ready.
SMOOTH = 60
CLOCK = Fraction(1, 90000)
RATE = platforms.HERTZ
# What FFmpeg may take a file for, by its own names. It also knows lists that name other files, and would open and show those.
ALONE = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,mpegvideo,m4v,h264,hevc,asf,asf_o,flv,ogg,mjpeg,dv"


LAST = 0


def alive():
    """Tell the app this is still getting somewhere. Without a word for a while, it stops waiting."""
    global LAST
    if __name__ == "__main__" and time.monotonic() - LAST > 1:
        LAST = time.monotonic()
        print(flush=True)


class Video:
    def __init__(self, path):
        self.path, self.file = path, av.open(str(path), options={"format_whitelist": ALONE})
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

    def about(self):
        """What `clips.py` has to know to decide how to share it."""
        said = {k.lower(): str(v) for source in (self.file.metadata, self.stream.metadata) for k, v in source.items()}
        # iPhones write 0 when they mean a fast video as slow motion. Android writes how fast it was recorded, which only matters if it isn't slowed down in the file.
        meant = said.get("com.apple.quicktime.full-frame-rate-playback-intent") == "0" or float(said.get("com.android.capture.fps") or 0) >= clips.FAST
        layout = self.stream.codec_context.format
        return {"size": list(self.size), "seconds": self.seconds, "rate": float(self.stream.average_rate or 0), "hdr": self.transfer in (formats.PQ, formats.HLG) and not self.log, "log": self.log,
                "bits": max(c.bits for c in layout.components) if layout else 8, "sound": self.sound() is not None, "slow": meant}

    def sound(self):
        """The track to use: stereo if there is one. iPhones add a second one that only some players know, for sound from all around."""
        known = [s for s in self.file.streams.audio if s.codec_context]
        return min(known, key=lambda s: (abs(s.codec_context.channels - 2), s.index), default=None)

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

    def shown(self, size, temp, pixels, look=None, crop=None, hdr=False, inside=None, around=None, match=None):
        """A chain of filters that turns, shrinks and gives normal colors to each frame, or as they're stored in 16 bits. A look goes on in the same step.

        `match` is the path of a table that comes after all of that, for a video that's made to look like a picture. It takes and gives normal colors.

        `crop` is a part of the picture as it's shown, and with `hdr` its colors stay as they are. `inside` is where that goes in a larger frame, as
        [left, top, width, height], with the color `around` it.
        """
        keep, graph, whole = hdr, Graph(), size
        size = inside[2:] if inside else size
        steps = [graph.add_buffer(template=self.stream)]
        # FFmpeg counts turns the other way around.
        steps += [graph.add("transpose", how) for how in {90: ["cclock"], 270: ["clock"], 180: ["clock", "clock"]}.get(self.turn, [])]
        hdr = self.log or (self.transfer if self.transfer in (formats.PQ, formats.HLG) else None)
        if crop:
            # On even pixels, because color has half of them.
            left, top = (round(v / 2) * 2 for v in crop[:2])
            steps.append(graph.add("crop", f"{round((crop[2] - crop[0]) / 2) * 2}:{round((crop[3] - crop[1]) / 2) * 2}:{left}:{top}"))
        # Without a word on its colors, players take HD for BT.709 and older sizes for BT.601.
        guess = "" if self.matrix not in (0, 2) else ":in_color_matrix=" + ("bt2020" if hdr else "bt709" if min(self.size) >= 720 else "bt601")
        steps.append(graph.add("scale", f"{size[0]}:{size[1]}:flags={'lanczos+accurate_rnd+full_chroma_int' if crop else 'bicubic'}{guess}"))
        if keep:
            hdr = None
        if look:
            # In 16 bits, because there's more than one step and each would round.
            steps += [graph.add("format", "gbrp16le"), *(graph.add(*step) for step in look.steps(temp, self.shot()))]
        elif hdr and pixels != "gbrp16le":
            normal = Path(temp) / "normal.cube"
            if not normal.exists():
                primaries = color.LOGS.get(hdr, self.primaries if self.primaries in color.PRIMARIES else 9)
                color.write_cube(normal, primaries, hdr)
            steps += [graph.add("format", "gbrp16le" if match else "gbrp10le"), graph.add("lut3d", f"file={normal}:interp=tetrahedral")]
        if match:
            steps += [graph.add("format", "gbrp16le"), graph.add("lut3d", f"file={match}:interp=tetrahedral")]
        if look or match or (hdr and pixels != "gbrp16le") or (pixels.startswith("yuv420p") and not keep):
            steps.append(graph.add("setparams", "color_primaries=bt709:color_trc=bt709") if hdr or look or match else graph.add("null"))
            steps.append(graph.add("scale", "out_color_matrix=bt709:out_range=" + ("full" if pixels == "rgb24" else "limited")))
        steps.append(graph.add("format", pixels))
        if inside:
            rgb = [int(around[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            if keep:
                rgb = color.as_hdr(rgb, self.primaries if self.primaries in color.PRIMARIES else 9, self.transfer)
            steps.append(graph.add("pad", f"{whole[0]}:{whole[1]}:{inside[0]}:{inside[1]}:0x" + "".join(f"{round(255 * min(1, float(v))):02x}" for v in rgb)))
        steps.append(graph.add("buffersink"))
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


def encoder(made, job, transfer):
    """HEVC, by the Mac's own hardware if there is any. x265 keeps a little more (FORMATS.md) but takes 9 to 24 times as long."""
    fast = "hevc_videotoolbox" in av.codec.codecs_available
    codec, rate = "hevc_videotoolbox" if fast else "libx265", Fraction(job["rate"])
    picture = made.add_stream(codec, rate=rate)
    c = picture.codec_context
    c.width, c.height, c.time_base, c.gop_size = *job["size"], 1 / rate, round(rate * 2)
    c.pix_fmt = ("p010le" if fast else "yuv420p10le") if job["deep"] or job["hdr"] else "yuv420p"
    c.codec_tag, c.bit_rate = "hvc1", job["bits"]
    c.flags |= av.codec.context.Flags.closed_gop
    if fast:
        c.options = {"profile": "main10" if c.pix_fmt == "p010le" else "main", "maxrate": str(platforms.VIDEO_RATE), "bufsize": str(platforms.VIDEO_RATE)}
    else:
        c.options = {"preset": "medium", "maxrate": str(job["bits"]), "bufsize": str(job["bits"]), "crf": "15", "x265-params": "log-level=none:open-gop=0"}
        c.bit_rate = 0
    c.color_primaries, c.color_trc, c.colorspace, c.color_range = (9, transfer, 9, 1) if job["hdr"] else (1, 1, 1, 1)
    return picture


def heard(track, *steps):
    """A chain of filters for sound."""
    graph = Graph()
    chain = [graph.add_abuffer(template=track), *(graph.add(*s) for s in steps), graph.add("abuffersink")]
    for a, b in zip(chain, chain[1:]):
        a.link_to(b)
    graph.configure()
    return graph


def level(power):
    return -.691 + 10 * np.log10(max(float(power), 1e-12))


def loudness(path):
    """How loud a video is over all of it (LUFS, as in ITU-R BS.1770-4) and its highest peak between samples (dB). None without any sound."""
    v = Video(path)
    track = v.sound()
    if track is None:
        return None
    stereo = ("aformat", "sample_fmts=fltp:channel_layouts=stereo:sample_rates=48000")
    weighted = heard(track, stereo, ("biquad", "b0=1.53512485958697:b1=-2.69169618940638:b2=1.19839281085285:a0=1:a1=-1.69065929318241:a2=0.73248077421585"),
                     ("biquad", "b0=1:b1=-2:b2=1:a0=1:a1=-1.99004745483398:a2=0.99007225036621"))
    peaks = heard(track, stereo, ("aformat", "sample_rates=192000"))
    parts, top = [], 0

    def take(frame):
        nonlocal top
        for g in (weighted, peaks):
            g.push(frame)
            while True:
                try:
                    a = g.pull().to_ndarray()
                except (av.error.BlockingIOError, av.error.EOFError):
                    break
                if g is weighted:
                    parts.append((a.astype(np.float64) ** 2).sum(0))
                else:
                    top = max(top, float(np.abs(a).max()))
    for packet in v.file.demux(track):
        alive()
        with contextlib.suppress(av.FFmpegError):
            for f in packet.decode():
                f.pts = None
                take(f)
    take(None)
    power = np.concatenate(parts) if parts else np.zeros(0)
    # Blocks of .4 seconds, each starting .1 after the one before. Silence and what's far quieter than the rest don't count.
    steps = power[:len(power) // 4800 * 4800].reshape(-1, 4800).mean(1)
    blocks = np.convolve(steps, np.full(4, .25), "valid") if len(steps) >= 4 else steps
    loud = blocks[blocks > 10 ** ((-70 + .691) / 10)]
    if not len(loud):
        return None
    loud = loud[loud > loud.mean() / 10]
    return level(loud.mean()), 20 * np.log10(max(top, 1e-9))


# As loud as phones and most apps play things, and the highest a peak may get so that it doesn't clip after Instagram's own encoding.
LOUD, PEAK, MOST_GAIN = -14, -1, 12


def gain(path):
    """How much louder or quieter to make a video, all of it by the same amount, so wind and voices keep their distance."""
    found = loudness(path)
    if not found:
        return 0
    loud, peak = found
    # What's nearly silent was meant to be, or is only noise.
    return min(LOUD - loud, PEAK - peak, MOST_GAIN) if loud > -50 else 0


def share(path, out, job):
    """One file for Instagram, as `clips.job` says. It keeps every limit in `platforms.py`."""
    v, rate, times = Video(path), Fraction(job["rate"]), job["times"]
    look = job["look"] and cube.Look(cube.read(Path(job["look"]["path"]).read_bytes()), job["look"]["takes"], job["look"]["strength"])
    track, louder = v.sound() if job["sound"] else None, gain(path) if job["sound"] else 0
    start = float((v.stream.start_time or 0) * v.stream.time_base)
    first, last = round(job["start"] * rate), max(round(job["start"] * rate) + 1, round(job["end"] * rate))
    # Without the list of edits, players would show the encoder's first samples of silence. The sound starts that much later instead, so it stays in time.
    lead = 1024 / RATE
    with tempfile.TemporaryDirectory() as temp, av.open(str(out), "w", format="mov", options={"movflags": "+faststart+negative_cts_offsets", "use_editlist": "0"}) as made:
        picture = encoder(made, job, v.transfer)
        graph = v.shown(job["size"], temp, "yuv420p10le" if job["deep"] or job["hdr"] else "yuv420p", look, job["crop"], job["hdr"], job["inside"], job["around"], job["match"])
        voice = sound = None
        if track:
            voice = made.add_stream("aac", rate=RATE)
            voice.codec_context.layout, voice.codec_context.format, voice.codec_context.bit_rate = "stereo", "fltp", platforms.SOUND_RATE
            sound = heard(track, ("aresample", f"{RATE}:async=1:first_pts=0"), ("atrim", f"start={job['start'] + lead}:end={job['end']}"), ("asetpts", "PTS-STARTPTS"),
                          ("volume", f"{louder}dB"), ("aformat", f"sample_fmts=fltp:channel_layouts=stereo:sample_rates={RATE}"), ("asetnsamples", "n=1024:p=0"))
        said, shown, held = numbers(0, 1024), first, None

        def show(frame, until):
            """Repeat a frame until the next one's turn. One whose turn is over before it comes is left out."""
            nonlocal shown
            while frame is not None and shown < min(until, last):
                frame.pts, frame.time_base, frame.pict_type = shown - first, 1 / rate, 0
                made.mux(picture.encode(frame))
                shown += 1

        def say():
            while True:
                try:
                    a = sound.pull()
                except (av.error.BlockingIOError, av.error.EOFError):
                    return
                a.pts, a.time_base = next(said), Fraction(1, RATE)
                made.mux(voice.encode(a))
        if job["start"] > 3:
            v.file.seek(int((start + job["start"] / times - 2) * av.time_base))
        done = False
        for packet in v.file.demux([v.stream, *([track] if track else [])]):
            alive()
            try:
                got = packet.decode()
            except av.FFmpegError:
                # Skip what's damaged and carry on, like players do.
                continue
            for frame in got:
                if packet.stream is not v.stream:
                    frame.pts = round(frame.pts - start / track.time_base) if frame.pts is not None else None
                    # Past the end it takes no more.
                    with contextlib.suppress(av.error.EOFError):
                        sound.push(frame)
                        say()
                    continue
                at = round((float(frame.time) - start) * times * rate) if frame.time is not None else shown
                show(held, at)
                if at >= last:
                    done = True
                    break
                # Only what will be shown is worked on.
                held = None
                if at + rate * times > first:
                    graph.push(frame)
                    held = graph.pull()
            if done and (not track or packet.stream is track and packet.pts is not None and float(packet.pts * packet.time_base) - start > job["end"]):
                break
        show(held, last)
        if track:
            with contextlib.suppress(av.error.EOFError):
                sound.push(None)
            say()
            made.mux(voice.encode())
        made.mux(picture.encode())
    if shown == first:
        raise formats.Unreadable("No frames could be read")
    return {"ok": True, "frames": shown - first, "gain": round(float(louder), 1)}


def smaller(path, out, most_bytes):
    """A copy for a page that somebody sends, which stays under this size however long it is. A long one gets fewer pixels, so they don't fall apart."""
    v = Video(path)
    bits = int(most_bytes * 8 * .9 / max(1, v.seconds))
    with tempfile.TemporaryDirectory() as temp:
        v.write(out, 1280 if bits > 900_000 else 854, 24, temp, bits=bits)
    return {"ok": True}


def frame(path, out, shares):
    """Some frames with their values as they're stored, in 16 bits, and how the video holds its colors. Looks are tried on one, and several are only measured, so those are small."""
    v, found = Video(path), []
    graph = v.shown(v.fit(FRAME if len(shares) == 1 else MEASURED), None, "gbrp16le")
    for share in shares:
        alive()
        # A damaged spot. The other pictures may be fine.
        with contextlib.suppress(av.FFmpegError):
            if one := v.at(v.seconds * share):
                graph.push(one)
                found.append(graph.pull().to_ndarray())
    if not found:
        raise formats.Unreadable("No frames could be read")
    with open(out, "wb") as f:
        np.save(f, np.stack(found))
    return {"transfer": v.transfer, "primaries": v.primaries, "log": v.log}


if __name__ == "__main__":
    command, path, target, last = sys.argv[1:]
    try:
        # Its decoders report damage from threads of their own. Through Python, they and the main thread can wait for each other forever.
        av.logging.restore_default_callback()
        av.logging.set_libav_level(av.logging.PANIC)
        if command == "share" and json.loads(last).get("gives_way"):
            os.nice(10)
        answer = {"video": lambda: video(path, target, int(last)), "about": lambda: Video(path).about(), "share": lambda: share(path, target, json.loads(last)),
                  "smaller": lambda: smaller(path, target, int(last)),
                  "convert": lambda: convert(path, target, json.loads(last)), "frame": lambda: frame(path, target, [float(share) for share in last.split(",")])}[command]()
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        answer = {"error": str(e) if isinstance(e, formats.Unreadable) else "It's damaged, or it's a kind of video this app can't open"}
    print(json.dumps(answer), flush=True)
    # Everything's written. Closing damaged videos tidily is one more chance to get stuck.
    os._exit(0)
