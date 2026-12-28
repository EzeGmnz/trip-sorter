# Trip Sorter

A local web app for sorting trip photos and videos. It imports from a camera, card, folder or Google
Takeout, lets two people swipe from a Mac or phone, and writes folders for Google Photos and Instagram.
It runs on one Mac. There is no cloud server.

## Layout

- `backend/` - Django API. Listens on `127.0.0.1:8000` only.
  - `media/files.py` - copying, hashing, moving and RAW previews. All file writes start here.
  - `media/importer.py` - folders, cards, USB cameras and Takeout.
  - `media/analysis.py` - previews, orientation, sharpness and similar-shot groups.
  - `media/finish.py` - turns votes into `Album`, `Share/Feed`, `Share/Stories` and `Rejects`, and undoes it.
  - `media/google.py` - signs in to Google, uploads `Album` and confirms every file arrived.
  - `media/space.py` - the only code that removes a user's files.
  - `media/management/commands/worker.py` - runs queued jobs one at a time.
  - `helper/helper.swift` - Apple Vision, AVFoundation and camera access. Compiled to `data/helper` when it changes.
- `frontend/` - Next.js. Serves phones on port 3000 and passes `/api` and `/files` to Django.
  Read `frontend/AGENTS.md` first: this Next.js version differs from older ones.
- `data/` - database, previews and secret key. Ignored by git.

Trips are written to `../Photos/02 Trips/<trip>/` and `../Videos/02 Trips/<trip>/`.

## Safety rules

These protect photos that can't be taken again. Don't weaken them to make a feature or test easier.

1. Never edit or overwrite an original. Copy to a temporary file, re-read it from disk, compare hashes, then rename.
2. Linked sources (`managed=False`) are read in place. Never move, rename or delete their files.
3. Only `space.py` removes a user's files. On the Mac it can only move rejected imports to the Trash, and only
   those the owner still says no to. A choice can change after finishing, while the file is still in `Rejects`.
4. A camera or card file can be deleted only after all of these: Google confirms every file in the album, the Mac's
   copy matches byte for byte, and the owner has confirmed three separate times. Check all of it again just before
   deleting. Camera files are matched by path and size, because cameras reuse names.
5. Google Photos gets JPEGs, so it is never a backup of a RAW file.
6. Never reject a photo automatically. Blur and similarity are hints: some of the best photos have deliberate movement.
7. Undo must keep any file that was edited after the app made it.
8. The owner's vote decides. Other people's votes are advice, hidden from each other until they've voted.

9. Log a file move before making it, so an interruption at any point can be undone. Save the log after each file made
   too: one that's missing from it looks edited, so it would never be updated or removed. Closing the window counts.
10. Anything that moves or removes trip files runs in the worker or inside `files.exclusive()`, never alongside a task.
11. Google and device tokens stay in private files in `data/`. Never log them or send them to the browser.

## Design

The photos carry the color, so the interface stays neutral gray. One accent marks selection and focus. Spacing is on
a 4 px grid. The contact strip is the one signature detail. No gradients, glows, badges or decorative icons.
Text is short, plain and in sentence case. Based on the "unslop" skill by Damir Sokolovsky (@heydamir, CC BY 4.0).

## Develop

Needs macOS, Xcode command line tools, `uv` and Node 20.9 or later.

    ./start.command                                      # run everything
    cd backend && uv run python manage.py test           # backend tests
    cd frontend && npm run lint && npm run typecheck && npm test && npm run test:e2e && npm run build

Stop your own `next dev` before the e2e tests. Only one can run in this folder at a time.

Use throwaway data while developing, never the real library:

    export SORTER_DATA=/tmp/ts-data SORTER_WORKSPACE=/tmp/ts-ws

- Tests must use generated images and temporary folders. Never commit a real photo, name, location or path.
- Any change to importing, finishing, undo or deleting needs a test for the failure case as well as the normal one.
- After changing `models.py`, run `uv run python manage.py makemigrations media`.
- Add packages with `uv add --exclude-newer <date>` or `npm_config_before=<date> npm install`, using a date a week ago.

## Good to know

- Times are local and have no time zone, because cameras don't record one.
- A Nikon D5600 with auto rotation off marks every NEF as horizontal. `settle_orientation` works out the
  rotation from faces, scenes and shots close in time. It is sometimes wrong, so rotating by hand must stay easy.
  Rotations it isn't sure of are `guessed` and show under "Rotation to check". Surer ones are `likely`. On 96 RAWs
  from two trips with known rotations it got 8 wrong, and 7 of those were among the 21 it flagged. Check changes
  against real photos with sidecars the same way.
- Cameras tag photos with rotations 1 to 8, and 2, 4, 5 and 7 are mirrored. `files.ROTATE`, `turn_box` and `turned`
  handle all of them. When the camera recorded one, faces are only looked for that way up.
- `Action.details["used"]` holds the choice and rotation each photo had when the folders were made. The app compares it
  with the choices now to say when the folders are out of date.
- A Live Photo is a HEIC or JPEG and a clip with the same Apple ID in both (`live_id`). The clip keeps its own row, so its
  file is still checked and tracked, but `still` ties it to its photo: it's never listed or voted on, and moves with it.
  Matching names aren't enough, because a camera can reuse one for an ordinary video, and hiding that could lose it.
- `Media.frame` is the frame picked to stand for a Live Photo, in seconds. Previews, `Album` and `Share` then come from the
  clip through `analysis.open_full`. Nothing is written to `Originals`. Only the owner picks, because it decides what's made.
- Groups of similar shots keep their number until their photos change, because someone may be choosing between them.
- Files that couldn't be opened are tried again after every import, because a drive may have been unplugged.
- Sorting pins the photo on screen (`Deck.from`). Photos can arrive or change at any moment, and one that slipped in
  front would get the swipe meant for another.
- Save only the fields you changed (`update_fields`). A task can move a file while someone turns or votes on it.
- NEFs contain a full-size JPEG. Previews and unedited album photos use it, so nothing decodes RAW data.
- Previews are made in batches, in time order, and each batch shows as soon as it's done. Speed matters here: someone is
  waiting. Read RAW files whole and open JPEGs at a reduced size (`draft`). On 1,107 real files the first photos took
  3 s and all of them 62 s. Measure on files that aren't cached, because reading them is easily the slowest part.
- Don't run `next build` while the app is open. It replaces the build that's being served.
- Google only shows an app what that app uploaded. Its Library API can take photos out of an album but not delete them.
- One filter model (`frontend/lib/filter.ts`) drives both Sort and Grid, and lives in the page address. A photo that
  was just turned is held in "Rotation to check" until the filter changes, so it can be turned again.
- Image URLs are cached forever. Change `Media.version` whenever a preview changes.
- Similarity and blur limits at the top of `analysis.py` were tuned on real trips. Check them on real photos after
  changing them, not only against tests.
