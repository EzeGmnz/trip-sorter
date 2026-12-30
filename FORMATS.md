# Photo and video formats

What phones, cameras and Macs make, and what the app does with each. Checked in December 2026 on macOS 26.

A file is recognised by what's inside it, not by its name. The lists are in `backend/media/formats.py`.

- **Album** goes to Google Photos. "Copy" is the exact file. "JPEG", "MP4" and so on mean it's converted.
- **Share** is for Instagram: cropped JPEGs, and cropped videos without a location. Videos stay HDR if they are and have no look, unless the owner wants normal colors. See "For Instagram".
- **Tested** says how: **real** files from that device, **made** here to be like them, or **no**.

Originals are only ever read. Everything below that is converted is a new file.

## Photos

| Kind | Who makes it | Preview | Album | Google takes it | Tested |
| --- | --- | --- | --- | --- | --- |
| HEIC, HEIF | [iPhone](https://support.apple.com/en-us/116944), [Samsung](https://www.samsungphotographyacademy.com/blog/samsung-camera-settings-explained) as an option | Yes | Copy | [Yes](https://developers.google.com/photos/library/guides/upload-media) | Real: iPhone 7, Galaxy S22 |
| JPEG | Everything | Yes | Copy | Yes | Real |
| JPEG or HEIC with a gain map: Apple's HDR, [Ultra HDR](https://developer.android.com/media/platform/hdr-image-format) | iPhone, Pixel, Samsung | The normal picture in it | Copy, so HDR stays | Yes | Real: iPhone 16 Pro JPEG. Made: HEIC |
| HEIC or HIF that's only HDR (PQ or HLG, 10 bit) | Canon, Nikon and Sony cameras, maybe [HDR screenshots](https://support.apple.com/en-us/116944) | Converted | JPEG in normal colors | Not said for HDR | Real: Nikon ZR. Made: PQ |
| [Motion photo](https://developer.android.com/media/platform/motion-photo-format): a clip inside a JPEG or HEIC | Pixel, Samsung | The photo | Copy, so the clip stays | [Yes](https://support.google.com/photos/answer/6193313) | Real: Pixel 6 Pro and 8a, Samsung One UI 5 and 6 |
| Portrait, with depth inside | iPhone, Android | Blurred as saved | Copy | Yes | No, but it's a normal HEIC or JPEG |
| [Spatial photo](https://developer.apple.com/documentation/imageio/writing-spatial-photos) | [Recent iPhones](https://support.apple.com/en-us/125090), Vision Pro | The main view | Copy | As a normal HEIC | Made with Apple's encoder |
| PNG, also 16 bit, see-through or HDR | [Screenshots](https://support.apple.com/en-us/102646) | Yes. See-through parts turn white | Copy, JPEG if it's only HDR | Yes | Real and made |
| WebP | Saved from the web, Android apps | Yes | Copy | Yes | Real |
| GIF, moving WebP and PNG | Apps | First frame, not moving | Copy, still moving | GIF yes | Made |
| AVIF | [Android 14 and later](https://developer.android.com/media/platform/supported-formats) can | Yes | Copy, JPEG if it's only HDR | Yes | Real |
| JPEG XL | Exports. Inside some DNGs | Yes, macOS opens it | JPEG | No | Real, from [libjxl](https://github.com/libjxl/conformance) and Immich |
| TIFF, also 16 bit and with decimals | [Exports from Photos](https://support.apple.com/en-in/guide/photos/pht6e157c5f/mac), scans | Yes | JPEG, because they're huge | Yes | Made |
| BMP, JPEG 2000 | Old scans | Yes | JPEG | BMP yes | Made |

## RAW

| Kind | Preview and Album | Tested |
| --- | --- | --- |
| [ProRAW](https://support.apple.com/en-us/119916) DNG, also with JPEG XL inside | Its own JPEG if that has most of the pixels, otherwise macOS develops it | Real: iPhone 15 Pro, 48 MP, JPEG XL |
| Android DNG, often with a tiny picture or none | The same | Real: Galaxy S24 with JPEG XL. Made: without a picture |
| NEF, NRW | Its own full-size JPEG | Real: Nikon D80, D700 |
| CR2 | The same. Older ones hold a small picture, so macOS develops them | Real: Canon 30D, 70D, G12 |
| CR3 | Its own full-size JPEG | **Made only** |
| ARW | Often holds only a 1616 px picture, so macOS develops it | Real: Sony A7 II, A6300, also compressed |
| RAF | Its own JPEG | Real: Fuji X100V, compressed |
| RW2 | Holds 1920 px, so macOS develops it | Real: Panasonic GH4 |
| ORF | Its own JPEG | Made only |
| PEF, SRW, 3FR, IIQ, X3F and others | Its own JPEG, or macOS if it knows the camera | No |

Album gets a JPEG for all of them. Google takes "some RAW files", so a JPEG is the one that always works.

## Videos

| Kind | Who makes it | Preview | Album | Share | Tested |
| --- | --- | --- | --- | --- | --- |
| H.264 and HEVC in MOV or MP4 | Everything | Yes | Copy | Same quality, without the location | Real: iPhone 12 Pro, Pixel 6 Pro |
| HDR10 and HLG | [iPhone](https://support.apple.com/en-us/125090), Samsung, Pixel | Converted | Copy. Google says it takes 10-bit HDR | Converted | Made |
| Dolby Vision | iPhone | As HLG, which is what's underneath | Copy | Converted | **No** |
| [ProRes](https://support.apple.com/en-us/109041) | iPhone Pro | Yes | HEVC that keeps HDR | Converted | Made |
| [ProRes RAW](https://support.apple.com/guide/final-cut-camera/record-video-in-final-cut-camera-dev6b8c9521d/ios) | iPhone 17 Pro and later | macOS should | HEVC | Converted | **No**, nothing here can make one |
| [Apple Log and Log 2](https://support.apple.com/guide/final-cut-camera/about-standard-log-and-raw-video-dev8637f6692/ios) in ProRes or HEVC | iPhone 15 Pro and later | Converted | Converted, or it would look gray | Converted | Made, with Apple's own marks |
| [Samsung Log](https://developer.samsung.com/mobile/samsung-log-video.html) | Galaxy S24 and later | **Looks gray and flat** | Copy | Not converted | No. Nothing found says how to tell it apart |
| [APV](https://developer.samsung.com/mobile/apv.html) | Galaxy S26 Ultra | FFmpeg should | Converted | Converted | **No** |
| Slow motion | All phones | At normal speed, 60 frames a second at most when FFmpeg opens it | Copy | Same as its codec | Made |
| Spatial video | [Recent iPhones](https://support.apple.com/en-us/125090) | One eye | Copy | Same as HEVC, both eyes | Made with Apple's encoder |
| [AV1](https://developer.android.com/media/platform/supported-formats), VP9 in MP4 | Android 14 and later can | Yes | Copy | Converted | Made |
| MKV, AVI, MTS, MPG, WMV | Cameras, apps | Yes | Copy | Converted | Made, except MPG and WMV |
| WebM | Apps, the web | Yes | MP4, because Google doesn't list it | Converted | Made |
| 3GP | Old phones | Yes | Copy | Converted | Made |

Google's list of formats doesn't mention ProRes, APV or WebM. It takes photos up to 200 MB and says videos can have 10 GB in its help and
20 GB in its API guide. Larger photos and videos over 10 GB are converted.

## Pairs

Nothing is hidden because of its name alone.

| Pair | How it's recognised | What happens |
| --- | --- | --- |
| Live Photo | The same Apple ID in both files | One item, as described in `AGENTS.md` |
| RAW with a JPEG or HEIC | The same name, camera and second | One item. If any of them differs or is missing, both show. From Dropbox both always show, because they can't be compared before they're here. Google Drive says it itself, once it has looked at both |
| Motion photo | It's one file | One item. The clip can't be watched or picked from yet |
| `.MP` clips in Google Takeout | They're MP4s | Each is a video of its own, because nothing in them says which photo they're from |
| AAE and XMP | The same name. They aren't photos, so nothing is hidden | They move with their photo. Edits made in Apple's Photos aren't applied, so the original shows |
| `IMG_E1234`, the edited copy | It isn't | An item of its own, usually in the same group of similar shots |
| Bursts | Taken close in time and alike | A group of similar shots |

## Date, rotation and place

- **Date**: from inside the file, then Google Takeout, then a name like `Screenshot_20260501-101112`, then the file's own date. Android videos only
  record the time in London. If the name has the local time and they differ by whole quarters of an hour, the local time is used.
- **Rotation**: from the file. HEIC, TIFF and JPEG XL come already turned. A RAW marked as horizontal is checked by looking at the photo, because some
  cameras mark them all that way, but a phone's is trusted.
- **Place**: from inside the file, for photos and for Apple's and Android's videos.

## Files that don't come in

Every one is listed with the reason under "Already added". After 100 with the same reason, the rest are counted. Only what macOS and Windows
make for themselves, like `.DS_Store`, isn't listed.

- Documents, sound, archives, editing projects, and a camera's own small copies (`THM`, `LRV`) and bookkeeping.
- 360 degree and cinema files (`INSV`, `360`, `BRAW`, `R3D`, `CRM`), which need their maker's app.
- Empty files, photo libraries of other apps, hidden files, and folders with the names of the ones this app makes.

A damaged photo or video does come in, so it isn't lost, and shows as one that couldn't be opened, with the reason. A photo over 250 megapixels
isn't opened: the largest from phones have 200. FFmpeg runs as a program of its own, so a damaged video can't stop the app.

## What gets lost

- Turning a photo by hand, or picking another frame, makes a new JPEG for Album. A gain map or a motion photo's clip isn't in it.
- A photo with a look is a new JPEG too, so its HDR, a motion photo's clip or a Live Photo's video isn't in it. A video with a look is encoded again in
  normal colors as H.264. The originals never change.
- A GIF is shared as a still picture.
- ProRes, log and WebM in Album are smaller, newly encoded copies. The original stays in `Video/Media`.

## For Instagram

`media/platforms.py` has every limit, where it was read and when. They're Meta's limits for posting through its API, because it publishes none for the app.

- **Photos:** `Share/Feed` is up to 1440 x 1800 and `Share/Stories` up to 1440 x 2560, never enlarged, as the best JPEG under 8 MB. Shown at 1440 across after another save,
  they keep more than the old 1080 files (SSIM .91 to .96 instead of .82 to .94 for the feed, five pictures). Shown at 1080, the two are about the same.
- **Videos:** `Share/Reels` and `Share/Stories`, 1080 x 1920 HEVC in a MOV at up to 25 Mbps, cropped to 9:16 around the subject or as the owner put it. A clip over a minute becomes several stories.
- **Speed:** as shot, but steady. 120 and 240 a second become 60, or 30 in slow motion if the phone meant that or the owner says so. Slow motion has no sound.
- **Sound:** AAC stereo at -14 LUFS, the whole clip changed by the same amount, with peaks at -1 dB or lower and never more than 12 dB louder.

**Why 1080 and not 4K.** Four test clips from media.xiph.org (4K, 50 a second) were made at three sizes by the Mac's encoder, all with the same bits. Then each was encoded again
at 1080 x 1920 in H.264, and compared with the original at that size (VMAF, higher is better, at CRF 23, 3 to 16 Mbps):

| | 1080 x 1920 | 1440 x 2560 | 2160 x 3840 |
| --- | --- | --- | --- |
| park_joy | 82.0 | 79.8 | 79.5 |
| ducks_take_off | 75.7 | 73.6 | 70.9 |
| old_town_cross | 86.5 | 86.1 | 85.1 |
| crowd_run | 79.5 | 77.6 | 76.2 |

At exactly 3 and 5 Mbps two of these clips fell apart at every size (VMAF 12 to 21), and the order changed from one to the next. The clips are 1.2 seconds long and harder than most,
the comparison is at 1080, which favors 1080, and nobody outside knows Instagram's own settings. So this is a likely default, not a fact.
x265 instead of the Mac's encoder kept .1 to 3 more after the second encoding at 3 and 5 Mbps (once .4 less), but took 9 to 24 times as long.

## Colors

HDR and log pictures hold values that look gray or dark when shown as they are. `color.py` turns them into normal ones with the published curves:
PQ and HLG from [ITU-R BT.2100](https://www.itu.int/rec/R-REC-BT.2100), and Apple Log and Apple Wide Gamut as in the
[Academy's version](https://github.com/aces-aswf/aces-input-and-colorspaces/blob/main/apple/CSC.Apple.AppleLog2_to_ACES.ctl). Highlights are squeezed
in, not cut off. On gray bars, HLG came out within 2 of 255 levels of what macOS shows, and PQ within 3.

macOS does this itself for the HDR videos it opens. It shows log videos as gray as they are, so FFmpeg opens those.

## On Linux

| Now | What it does | On Linux |
| --- | --- | --- |
| Pillow (MIT-CMU), pillow-heif (BSD-3, with libheif LGPL and x265 GPL), OpenCV (Apache 2) | Most photos | The same |
| PyAV (BSD-3) | WebM, MKV, AV1, VP9 and log videos | The same, and every other video except ProRes RAW |
| `helper.swift still` | JPEG XL, TIFFs with decimals, RAW without a full-size picture | [imagecodecs](https://pypi.org/project/imagecodecs/) (BSD-3) and [rawpy](https://pypi.org/project/rawpy/) (MIT, with LibRaw LGPL or CDDL). Until then it says it needs a Mac |
| `helper.swift video`, `video-convert` | Videos and conversions, faster than FFmpeg | `ffmpeg.py`, which `video.py` already uses there |
| `helper.swift video-share`, `moment`, `moments` | Shares without encoding again, frames of Live Photos | FFmpeg can, but it still has to be written |

[PyAV](https://github.com/PyAV-Org/PyAV/issues/2270) is the only new package. Its own code is BSD, but its download contains x264 and x265, which are
GPL. That's fine for an app that runs on your own computer. Giving the app to others with PyAV inside would mean following the GPL, or building
PyAV without them.
