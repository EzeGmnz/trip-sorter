# Trip Sorter

A local web app for sorting trip photos and videos. It imports from a phone, camera, card, folder, Dropbox or
Google Takeout, lets two people swipe from a Mac or phone, and writes folders for Google Photos and Instagram.
It runs on one Mac. There is no cloud server.

## Layout

- `backend/` - Django API. Listens on `127.0.0.1:8000` only.
  - `media/files.py` - copying, hashing, moving and RAW previews. All file writes start here.
  - `media/importer.py` - copies what a source offers, checks it and leaves out duplicates. Also reads folders, cards, USB cameras and Takeout.
  - `media/sources/` - where photos come from, behind one interface. `base.py` says what a source is, `cloud.py` signs in and resumes downloads,
    `phone.py` receives from a phone's browser, `airdrop.py` looks where AirDrop saves, and `lost.py` finds what a phone left out.
  - `media/analysis.py` - previews, orientation, sharpness and similar-shot groups.
  - `media/choices.py` - saves votes and says what was decided for each photo, in both ways of reviewing.
  - `media/deal.py` - who is on which photos in a split deck. Only a courtesy, so it's kept in memory.
  - `media/finish.py` - turns decisions into `Album`, `Share/Feed`, `Share/Stories` and `Rejects`, and undoes it.
  - `media/faces.py` - finds who is in the photos, once the owner asks. Suggestions and the owner's corrections.
  - `media/parts.py` - splits a trip into places and activities, like "Sintra". Suggestions and the owner's corrections.
  - `media/google.py` - signs in to Google, uploads `Album`, confirms every file arrived, and gives each part its own album.
  - `media/space.py` - the only code that removes a user's files.
  - `media/management/commands/worker.py` - runs queued jobs one at a time.
  - `helper/helper.swift` - Apple Vision, AVFoundation, place names and camera access. Compiled to `data/helper` when it changes.
- `frontend/` - Next.js. Shared controls are in `components/ui.tsx`. Serves phones on port 3000 and passes `/api` and `/files` to Django.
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
8. Each trip is reviewed in one of two ways. Only `choices.py` and `decision()` in `frontend/lib/media.ts` know which.
   - Everyone reviews everything (the default): the owner's vote decides. Other people's votes are advice.
   - Split deck: the first No, Album or Share for a photo stands, whoever made it. A later one never replaces it unless it
     names the decision it saw, which only a change made on purpose does. The server enforces this in one transaction.

   In both, a vote stays hidden from anyone but the owner until they've voted on that photo, and changing the way of
   reviewing never changes or deletes a vote. A photo goes to the Trash only if what was decided is No and the owner's own
   vote is No too. One the owner rejected and someone else rescued never does, until one of those two says no again.
9. Log a file move before making it, so an interruption at any point can be undone. Save the log after each file made
   too: one that's missing from it looks edited, so it would never be updated or removed. Closing the window counts.
10. Anything that moves or removes trip files runs in the worker or inside `files.exclusive()`, never alongside a task.
11. Google and device tokens stay in private files in `data/`. Never log them or send them to the browser.

## Design

The photo has the whole screen and the controls float over it on glass. The photos carry the color, so the interface stays
neutral. One accent marks selection and focus. Spacing is on a 4 px grid. The contact strip is the one signature detail.
No gradients, glows, badges or decorative icons. Text is short, plain and in sentence case. Based on the "unslop" skill by
Damir Sokolovsky (@heydamir, CC BY 4.0).

- Glass (`.glass` in `globals.css`) is only for what floats over photos: round buttons, the choices, tabs and the way around.
  Text and icons on it are white, never `--muted` or a choice's color: white on a 60% tint is 4.75:1 over a pure white photo,
  and colors aren't enough. Blur doesn't help with that, so don't lower the tint. Lists, sheets and dialogs that are read stay
  solid. Reduced transparency and higher contrast make all of it solid. Never put glass on glass.
- In Sort a tall photo fills a phone's screen, and one button shows it whole. That choice stays on the device (`lib/fit.ts`). A wide
  photo always shows whole. `lib/zoom.ts` knows the room the controls take, so zooming starts from what's on screen.
- Design for a phone in portrait first, then the Mac. Everything that's pressed is at least 44 px, and 48 px or more for
  what's used while sorting.
- Away from photos, controls and groups of rows are filled surfaces (`--surface`, `--raised`), not outlines. White is for the one main action
  on a screen. A choice that was made is filled with its color.
- Use the parts in `components/ui.tsx`, `Dialog` and `TurnButtons` instead of styling a button, switch, sheet or message again.
- Movement explains where something went: a card leaves the way it was thrown and undo brings it back from there, and the shot
  that's kept stays while the next comes in. It never delays input. Whatever is next takes presses at once.
- On photos, animate only transform and opacity. Values that follow a finger live in Motion values or `LiveView`, never in
  React state of a page. Reduced motion is respected by `MotionConfig`, and by `reducedMotion()` for animations started in code.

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

- To add a source, write a `Kind` in `media/sources/`, or a `Cloud` if someone signs in to it. It only finds files and hands them over.
  `PLAN.md` says what each service allows and which to build next.
- Clouds are read-only: ask only for permission to read, and never write code that changes or deletes there. `tests/fake_dropbox.py` answers over real
  HTTP and refuses anything else. Files are compared by their contents before downloading, and with the service's own sum after.
- `importer.Lost` means the whole source stopped answering. The import fails, what arrived is prepared, and importing again goes on from there.
- A phone sends from `/send` without being paired. The code it scanned lets it add to one trip for 12 hours and nothing else. The `X-Invite` header holds
  it, and it's after the # in the address, so it's in no log. Pieces are `PUT` as `application/octet-stream`, the only requests besides JSON that are taken.
- Files from phones wait in `data/received` until they're whole. The worker imports them when nothing else is waiting, and goes back to the same
  import while a phone keeps sending. A file is named by its size and the sums of its first and last pieces: `fingerprint` in `phone.py` and `nameOf` in
  `lib/send.ts` have to agree.
- On the same Wi-Fi the page comes over HTTP, where browsers have no SHA-256, wake lock or background sending. `lib/sum.ts` has its own SHA-256.
- iPhones convert photos and leave things out without saying so: over USB unless `mediaPresentation` asks for originals, and in Safari unless the
  person changes the picker's options. `lost.py` can only judge by the file, so "came as JPEG" is a maybe.
- AirDrop can't be received by an app. macOS marks what it brought with `sharingd` in `com.apple.quarantine`. The folder is only ever read.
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
- `Trip.revision` goes up with every change someone could see, and `Media.changed` holds the revision of its last one.
  Phones ask `changes?since=` every 2 seconds. Call `choices.touch` after changing anything the photo list shows.
- `Vote` is each person's own record and `Decision` is what a split deck decided. `Decision.tag` names one exact decision, so
  a late vote, a repeated request or an undo can't hit a newer one. The rules are in `choices.resolve`, and
  `decidedAfter` in `frontend/lib/media.ts` follows them to show the result before the Mac answers.
- `space.rejects` counts on `choices.confirmed_rejects`. `Decision` rows outlive a split deck to keep protecting rescued photos.
- Sorting pins the photo on screen (`Deck.from`). Photos can arrive or change at any moment, and one that slipped in
  front would get the swipe meant for another.
- Save only the fields you changed (`update_fields`). A task can move a file while someone turns or votes on it.
- Phones load `phone` (1440 px) and larger screens `view` (2048 px), chosen with `srcset` in `lib/picture.ts`. `phone` is made
  when first asked for. In Chrome with a slowed CPU, at 12 Mbps, going from 763 KB to 186 KB a swipe took quick swiping (350 ms
  each) from 15 blank cards in 25 to none, and the first photo from 3.4 s to 0.7 s. It hasn't been measured on a real phone.
- Next already compresses the photo list, and Grid scrolls 1,100 tiles smoothly, so neither needs more work.
- Downloads take the `full` JPEG and add the date without encoding it again. An iPhone can't save a download to Photos over HTTP,
  so it shows the photo to press and hold. Don't use HEAD requests: waitress answers them with a body, which breaks Next's proxy.
- `Person` is someone who uses the app, and `Lookalike` is someone found in photos. `Media.faces` comes from Apple Vision and only
  says where faces are. `Face.vector` must never be logged or sent to the browser.
- A `Part` with a name is part of the trip. One without is only a suggestion, which only the owner sees. `Media.part_fixed` means the
  owner put it there, and nothing found later moves it. Parts go by place first and breaks in time second, and cameras without
  GPS borrow the place of a photo from a phone taken close in time. That goes wrong if their clocks differ.
- Finding parts is off until the owner asks, because it sends Apple the middle of each place, rounded to 3 decimals, to get its
  name. Nothing else about the photos is sent, and coordinates never reach the browser.
- Each named part gets its own Google album with the items already uploaded for the trip's album, so nothing uploads twice. Only the
  trip's album counts for `album_verified_at`: a problem with a part never unlocks or blocks freeing a camera. An app can't
  delete an album, so one from a removed part stays in Google Photos.
- The loupe cuts the same square (`SPOT`, in `analysis.py` and `lib/loupe.ts`) out of every similar shot at full size, so comparing
  five of them doesn't load five whole photos.
- Finding people is off until the owner asks. It then runs after each import, without the file lock, and goes back in line when any
  other task is waiting. The limits at the top of `faces.py` are strict on purpose. They still have to be checked on real photos.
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
