# Trip Sorter

A local web app for sorting trip photos and videos. It imports from a phone, camera, card, folder, Dropbox,
Google Drive, Google Photos or Google Takeout, lets two people swipe from a Mac or phone, and writes folders for Google Photos and Instagram.
It runs on one Mac. There is no cloud server. The basics also run on Linux in containers, to try out only: `PLAN.md` says what's missing.

Read this whole. Then read the top of each file you're going to change: what it does, and what cost someone time there, is written in it.
Put new facts there too, and here only what someone has to know wherever they work. Each fact has one place.

## Where things are

| To change | Look in |
| --- | --- |
| Any page | `frontend/`, Next.js on port 3000. First `frontend/AGENTS.md`, because this Next.js differs from older ones, and `frontend/DESIGN.md` |
| An address of the API | `backend/`, Django on `127.0.0.1:8000` only. `media/views.py`, and the other `views.py` and `*_views.py` next to what they're about. `auth.py` says who may |
| Copying, comparing and naming files | `media/files.py`, where all file writes start. `inuse.py` knows which files belong to which photo in every trip, `pairs.py` which belong together |
| Opening photos and videos | `formats.py` (what a file really is, with `FORMATS.md`), `still.py`, `raw.py`, `color.py`, `video.py`, `ffmpeg.py` |
| Importing | `importer.py`, `stop.py`, and `sources/` with `SOURCES.md` |
| Previews, rotation, blur, similar shots | `analysis.py` |
| A camera whose clock was wrong | `clock.py`, and `redate.py` for the time inside a copy. `frontend/lib/clock.ts` does the same sums for the page |
| Votes and what was decided | `choices.py`, and `deal.py` for who is on which photos |
| `Album`, `Share` and `Rejects` | `finish.py` puts it all together, `making.py` makes each file (with `ahead.py` and `titles.py`), `folders.py` knows what's in them and in which order, `undo.py` takes it back |
| What of Share goes in the feed and the stories, and how it looks | `platforms.py` (every size and limit of Instagram: nothing else may name one), `instagram.py`, `arrange.py`, `export.py`, `clips.py` |
| Looks from `.cube` files and Lightroom presets | `looks.py` for both, `cube.py`, and `adobe.py` with `preset.py`, which let Photoshop put a preset on a copy |
| The feed or the stories like one picture: light, color, glow and grain | `match.py` has the sums, `reference.py` keeps the picture and puts it on. `frontend/lib/match.ts` only asks for what they made |
| Brightness, contrast, curves, cropping and straightening | `tone.py` and `trim.py`. `frontend/lib/tone.ts` and `trim.ts` do the same sums for the screen, and `tests/tones.json` and `trims.json` hold both to it |
| Opening a photo in Lightroom, Photoshop or Finder | `editors.py`: always a copy, and Finder only shows the original |
| Google Photos | `google.py` uploads and confirms, `sources/picker.py` imports |
| Google Drive | `sources/drive.py` imports, and notes which file there each photo came from. `tidy.py` moves rejected ones to Drive's trash and back, `finished.py` adds the finished ones, and only `sources/drive_changes.py` can change anything there |
| The Trash and freeing a camera | `trash.py` with `linked.py`, and `camera.py`. `space.py` only counts |
| External drives | `drives.py`, `archive.py`, and `away.py` to free the Mac |
| People, search, collections, parts, maps | `faces.py`, `search.py`, `collect.py`, `parts.py`, `maps.py` |
| The moving map | `journey/`, where `places.py` finds a place by its name |
| AI assistants | `assistant/`, and `mcp-server/`, a project of its own that only passes questions on |
| What the computer does | `system/` (`mac.py` and `linux.py` hold the same functions, and nothing else names a Mac program), `helper.py` and `helper/helper.swift` |
| Tasks in the background | `management/commands/worker.py` runs them one at a time |
| What the owner hears later, sorting without Wi-Fi, copies of the database | `tell.py`, `offline.py`, `copies.py` |

`data/` has the database, previews and secret key, and git ignores it. `compose.yaml`, the two `Dockerfile`s and `deploy/check.py` are the try-out on Linux.
Trips are written to `../Photos/02 Trips/<trip>/` and `../Videos/02 Trips/<trip>/`.

## Safety rules

These protect photos that can't be taken again. Don't weaken them to make a feature or test easier.

### 1. Originals

Never edit or overwrite an original. Copy to a temporary file, re-read it from disk, compare hashes, then rename.
How much was read has to be what the source listed too, and the source must not have changed meanwhile.

### 2. Linked sources

Linked sources (`managed=False`) are read in place. Never move, rename, edit or delete their files, with two exceptions that the owner asked for:

- A rejected one can go to the Trash from where it is (rule 3).
- A kept one that was archived can too, if the owner includes those (rule 12).

Finishing and undoing never touch them. That goes for every trip: a file that any other trip uses stays where it is, also when it gets there through a link.

### 3. The Trash

Only `trash.py`, `camera.py`, `away.py` and `tidy.py` remove a user's files. `camera.py` does only what rule 4 says, `away.py` only what rule 12 says, and `tidy.py` only
what rule 13 says. On the Mac
`trash.py` can only move rejected imports to the Trash, and only those the owner still says no to.

- A choice can change after finishing, while the file is still in `Rejects`. So it's one photo at a time, with the choice asked again inside the transaction
  that votes wait for, and only if each file is still the one the app put there.
- It's written down first, and `trash.recover` settles what an interruption left.
- What arrived in the Trash is compared as well. If it's another file, or one of a photo's files can't go, all of them come back.
- The helper refuses any file it wasn't given a look of before it moves one.
- A file that isn't at its path is only in the Trash if a note says it was sent there (`trash.missing`), never because it's missing.

A linked photo is often the only original, so for `trash.trash_linked` all of this has to be true as well. Never widen it:

- It was there when the trip was finished and wasn't kept, it's rejected now, and the owner said yes to a signed list of exactly these files with these
  contents, with every folder that loses one. If anything about a photo is different when it goes, all of it stays.
- It's a real file on the Mac's own startup disk (`system.on_own_disk`). Not another disk, a card, a disk image, a network, anything behind a link, a folder
  of the app, or inside a package like a Photos library. What can't be told counts as no, and on Linux it's always no. `linked.refusal` asks all of it.
- No other photo uses it, and no other trip uses it or is linked to a folder it's in.
- Its JPEG, sidecar and Live Photo clip go along, and each has to have the contents the app read. If one doesn't, all of them stay.

### 4. Freeing a camera or card

A camera or card file can be deleted only after all of these: Google confirms every file in the album, the Mac's copy matches byte for byte, and the owner has
confirmed three separate times. Check all of it again just before deleting.

What keeps it locked:

- Nothing can be deleted while a photo that's chosen for the album has no confirmed copy in Google, unless it counts as already there.
- A file whose photo was added after the last finish stays until the next finish and upload are confirmed.
- A video only counts as in Google once Google says it's ready.

What's compared:

- The Mac's copy has to be there now, as a real file of its own (`files.own`) and not a link. So what went to the Trash stays on the camera.
- Both are read from their disks and never from memory (`files.hash_on_disk`), and the Mac's is looked at once more right before the card's file goes.
- Camera files are matched by path and size, because cameras reuse names.

A photo goes whole or not at all:

- What belongs to a RAW there, its JPEG and sidecar, goes with it under the same checks, each against its own copy on the Mac.
- That's over all its cards (`survey`): if one of its files isn't the same, isn't on the card that's in, or is on a card that isn't connected, all stay.
- They go before the RAW, and it's only noted as freed once nothing of it is left.
- Where a file next to a RAW came from is in `Media.beside`. For older photos only the one file with its name, ending and exact contents counts.

Compare and delete each file in one go:

- On a card while the file is held open, after giving it a hidden name, because a name can get another file at any moment. What an interruption leaves hidden
  gets its name back in `recover_card`.
- On a USB camera in the session that handed it over.

### 5. Google is no backup

Google Photos gets JPEGs, so it is never a backup of a RAW file.

### 6. Choices are people's

Never reject a photo automatically. Blur and similarity are hints: some of the best photos have deliberate movement.

### 7. Undo

- Undo must keep any file that was edited after the app made it, and a copy whose original isn't there or isn't what was imported anymore: it may be the last
  good one.
- An original only counts as good once it was read from its disk right before (`undo.Originals`).
- A copy that stays although its photo isn't chosen goes to `Kept copies`, which is never uploaded, archived or imported. It goes once the original is good
  again, or was just read on the drive that has it.

### 8. Two ways of reviewing

Each trip is reviewed in one of two ways. Only `choices.py` and `decision()` in `frontend/lib/media.ts` know which.

- Everyone reviews everything (the default): the owner's vote decides. Other people's votes are advice.
- Split deck: the first No, Album or Share for a photo stands, whoever made it. A later one never replaces it unless it names the decision it saw, which only
  a change made on purpose does. The server enforces this in one transaction.

In both:

- A vote stays hidden from anyone but the owner until they've voted on that photo.
- Changing the way of reviewing never changes or deletes a vote.
- A photo goes to the Trash only if what was decided is No and the owner's own vote is No too. One the owner rejected and someone else rescued never does,
  until one of those two says no again.
- An undo only takes back the exact choice it names, never a newer one, also not by the same person.

### 9. The log

Log a file move before making it, so an interruption at any point can be undone. Save the log after each file made too: one that's missing from it looks
edited, so it would never be updated or removed. After a power cut the database can know of moves that the disk doesn't: call `files.settled()` before the save
that ends the need for a log. Closing the window counts. What settling an interruption finds goes to `tell.say`, because nobody may be
looking right then.

### 10. One at a time

Anything that moves or removes trip files runs in the worker or inside `files.exclusive()`, never alongside a task.
Nothing is moved or removed in a folder that two trips share.

### 11. Secrets

Google and device tokens stay in private files in `data/`. Never log them or send them to the browser.

### 12. Freeing the Mac

What's archived on an external drive with its originals can go from this Mac to its Trash, never further, and only when the owner asks. It takes a check that
moves nothing and three separate confirmations, the last one with the trip's name. The drive has to be one that an archive can be on (`drives.why_not`), and is
held open until the end.

Right before each photo, all of this has to be true again. If anything's off, the file stays and the owner hears why:

- That very drive is still there.
- Both copies were just read, the drive's past what the Mac remembers of it, and they're the same, and an original is still what was imported.
- The two are on different disks, also behind links.
- The drive has every note on edits next to the photo.
- Nobody wrote to either since.
- It's an import in a file of its own that no other photo of any trip uses, it can be opened, and the owner still keeps it.

What always stays:

- What the drive doesn't have: rejects, not sure, unsorted, and files in Album that changed or that somebody added.
- A file in a folder that any trip reads, also this trip's own.
- Originals in linked folders, unless the owner includes them. Then the page names every folder one of their files is in, and all of rule 3's
  `linked.refusal` has to be true as well, twice: before reading and right before moving. Each file has to have the contents the app read. Bringing back makes
  those among the app's files first.
- Files the app doesn't know: they're never archived or moved, but always listed (`archive.others`).

How they go:

- The owner says yes to exact files with exact contents, all in what was signed: anything added or changed since needs a new check.
- Each file is in `Away` before it moves. A photo goes with its clip and the files next to it, or not at all.
- What arrives in the Trash has to be the very file that was read, or all of it comes back: the helper looks and `away.py` looks again, with the same
  functions as `trash.py`. One that an app saves right after that comes back too. `away.recover` settles what an interruption left.
- A drive's copy never counts as the Mac's for freeing a camera.
- Bringing back copies like an import, and never replaces a file.
- Nothing on the drive is changed or removed by any of this.

### 13. Tidying a folder in Google Drive

What a trip imported from a folder in Drive and the owner rejected can go to Drive's own trash, where Google keeps it for 30 days. Never further: no code may delete
for good, empty a trash or write over a file there. It takes a finished trip, the owner's yes to a signed list of exact files, and a sign-in of its own.

Right before each photo, all of this has to be true again. If anything's off, all of it stays and the owner hears why:

- It's decided No, and No in the owner's own vote too (rule 8). That's asked once more before each file and after the last one, and one that was chosen meanwhile comes back.
- Drive still has the very file that was imported: the same ID, contents and size, in the same folder, inside the one that was added, and not in the trash.
- It's the owner's, and Drive says that this account may move it to the trash. What other people lose by it is said before the yes.
- This Mac's copy was just read from its disk and is the same. One that isn't on this Mac anymore stays, unless the owner includes those after reading that it can be the last.
- No other photo or trip uses it.
- What belongs to it, its clip, JPEG and sidecar, goes along or all of it stays, also when something with its name is there that wasn't imported.

How it goes:

- Each photo and each file is written down before Drive is asked. `tidy.recover` settles what an interruption or a lost answer left, by asking Drive.
- What's in the trash is compared as well. If it's another file, or one of a photo's files can't go, all of them come back.
- Putting back only brings back what the app moved there itself.
- Finished photos only go in a folder the app made there. It adds, renames and moves to the trash only its own files there, and only while nobody changed them.
- Originals of kept photos are never offered. Drive never counts as a copy for freeing a camera (rule 4) or this Mac (rule 12).

## Design

The app looks like the trip. Backgrounds take their color from the photo or the place they're about, controls are solid, and the strip is the one signature
detail: a tick for each photo in its own color, as high as what was chosen. No gradients, glows, blur, badges or decorative icons.

- Text is short, plain and in sentence case.
- No is red, Not sure gray, Share yellow and Album green, each with its own icon. White is for the one thing to do next.
- Design for a phone in portrait first, then the Mac. Everything that's pressed is at least 44 px, and 48 px or more for what's used while sorting.
- Use the parts in `components/ui.tsx` and the colors in `globals.css`. Never write a gray, a tint or a hover of your own.

`frontend/DESIGN.md` has the rest. Read it before changing how anything looks.

## Develop

Needs macOS, Xcode command line tools, `uv` and Node 20.9 or later.

    ./start.command                                      # run everything
    cd backend && uv run python manage.py test --parallel 2   # backend tests
    cd mcp-server && uv run --frozen python -m unittest          # a real MCP client, backend and worker with made-up photos
    cd frontend && npm run lint && npm run typecheck && npm test && npm run test:e2e && npm run build

On Linux, with Docker. The top of `compose.yaml` says how to add generated photos and sign in:

    docker compose up --build --wait
    docker compose run --rm -e TMPDIR=/trips worker python manage.py test     # the backend tests there. /tmp is too small for them

Use throwaway data while developing, never the real library:

    export SORTER_DATA=/tmp/ts-data SORTER_WORKSPACE=/tmp/ts-ws

- Tests must use generated images and temporary folders. Never commit a real photo, name, location or path.
- Any change to importing, finishing, undo or deleting needs a test for the failure case as well as the normal one.
- After changing anything that moves, makes or removes files, run `SORTER_RANDOM=300 uv run python manage.py test media.tests.test_whole_life`. It lives a trip's
  whole life at random, with real processes that are killed, power cuts, full disks and two people at once, and compares every file with its own list.
  `SORTER_SEED` repeats its choices, and `SORTER_STORY=1` prints each step.
- `tests/test_access.py` lists every address with who may use it, and asks each one as everybody. Add a new address there, or the test fails.
- The browser tests talk to a stand-in, `frontend/e2e/mac.ts`. `tests/answers.json` holds what the real backend says to the same questions. After changing an
  answer, run `STAND_IN=1 uv run python manage.py test media.tests.test_stand_in` and make the stand-in follow until `tests/mac.test.ts` passes.
- After changing `models.py`, run `uv run python manage.py makemigrations media`.
- Add packages with `uv add --exclude-newer <date>` or `npm_config_before=<date> npm install`, using a date a week ago.
- Stop your own `next dev` before the e2e tests. Only one can run in this folder at a time. And don't run `next build` while the app is open: it replaces the
  build that's being served.

## Traps

- Two photos must never share a file, because one of them can go to the Trash. Ask `InUse` in `inuse.py` before giving a photo a file that's already there,
  and before moving or removing one. Compare paths and names with `files.same`, never with `==`: the disk ignores capitals and how accents are written.
- A Live Photo is a HEIC or JPEG and a clip with the same Apple ID in both (`live_id`). The clip keeps its own row, so its file is still checked and tracked,
  but `still` ties it to its photo: it's never listed or voted on, and moves with it. Matching names aren't enough, because a camera can reuse one for an
  ordinary video, and hiding that could lose it.
- A photo can be only on a drive (`Media.AWAY`). Leave out `TRASHED` to get what the owner sees, ask for `ACTIVE` only to open files, and call `away.needed`
  before anything that needs an original.
- What a photo's crop changes is baked into its previews, but `faces` and `focus` stay about the whole photo. Use `analysis.subjects` to know where they are in what's left.
- Save only the fields you changed (`update_fields`). A task can move a file while someone turns or votes on it.
- Call `choices.touch` after changing anything the photo list shows, or phones don't hear of it. Change `Media.version` whenever a preview changes, because
  browsers keep pictures forever.
- An assistant is a `Person` too, but its votes are only advice. To count or list people use `choices.reviewers()`, not `Person.objects`.
- Never read `details` of a finish with `values`: the newest part of it is in rows of its own (`Action.add`).
- `Face.vector` and what `Gist` holds are never logged or sent to the browser. Where photos were taken isn't sent there either, except for the blurred places
  of a journey.
- Times are local and have no time zone, because cameras don't record one. `taken_at` is the right time, to sort and show. To know a file again go by `said_at`,
  the time in it, and save a time that was read only through `clock.put_right`.
