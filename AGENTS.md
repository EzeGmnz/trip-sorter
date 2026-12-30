# Trip Sorter

A local web app for sorting trip photos and videos. It imports from a phone, camera, card, folder, Dropbox,
Google Photos or Google Takeout, lets two people swipe from a Mac or phone, and writes folders for Google Photos and Instagram.
It runs on one Mac. There is no cloud server. The basics also run on Linux in containers, to try out only: `PLAN.md` says what's missing.

## Layout

- `backend/` - Django API. Listens on `127.0.0.1:8000` only.
  - `media/files.py` - copying, hashing, moving and photo details. All file writes start here.
  - `media/formats.py` - what a file really is, why one is left out, and what Album can take as it is. `FORMATS.md` has the whole table.
  - `media/still.py`, `media/raw.py` and `media/color.py` - open any photo, find the picture in a RAW, and give HDR and log normal colors.
  - `media/video.py` - opens and converts videos with macOS, or with FFmpeg (`media/ffmpeg.py`, a program of its own) when that can't.
  - `media/pairs.py` - which files in a folder belong together.
  - `media/stop.py` - stops an import when its owner asks.
  - `media/linked.py` - whether a rejected original may go to the Trash from the folder it's in, and which service syncs that folder.
  - `media/inuse.py` - which files belong to which photo, in every trip. Asked before any file is given, moved or removed.
  - `media/importer.py` - copies what a source offers, checks it and leaves out duplicates. Also reads folders, cards, USB cameras and Takeout.
  - `media/sources/` - where photos come from, behind one interface. `base.py` says what a source is, `cloud.py` signs in and resumes downloads,
    `phone.py` receives from a phone's browser, `airdrop.py` looks where AirDrop saves, and `lost.py` finds what a phone left out.
  - `media/analysis.py` - previews, orientation, sharpness and similar-shot groups.
  - `media/choices.py` - saves votes and says what was decided for each photo, in both ways of reviewing.
  - `media/deal.py` - who is on which photos in a split deck. Only a courtesy, so it's kept in memory.
  - `media/finish.py` - turns decisions into `Album`, `Share/Feed`, `Share/Reels`, `Share/Stories` and `Rejects`, and undoes it.
  - `media/platforms.py` - every size and limit Instagram has, with its source. Nothing else may name one.
  - `media/export.py` and `media/clips.py` - the best photo, and how a video is made, within those limits. `ffmpeg.py` makes the video (`share`).
  - `media/instagram.py` - the layouts, and where each picture goes in its frame. No Django in it.
  - `media/arrange.py` - how the owner arranged Share: the posts, the stories with several photos, their order and the crops.
  - `media/cube.py` - reads looks (`.cube` files) and works out their colors, for photos and as filters for FFmpeg.
  - `media/looks.py` - the owner's looks, which one each photo gets, and trying one on. `look_views.py` has its addresses.
  - `media/ahead.py` - does slow work on a few threads just before it's asked for. Finishing draws its pictures this way.
  - `media/faces.py` - finds who is in the photos, once the owner asks. Suggestions and the owner's corrections.
  - `media/search.py` - finds photos by what they show, in any words, once the owner asks. It gets the model, looks at previews and answers with an order.
  - `media/collect.py` - collections: photos the owner put together under a name, like "Portugal tiles".
  - `media/parts.py` - splits a trip into places and activities, like "Sintra". Suggestions and the owner's corrections.
  - `media/maps.py` - maps of the parts and of where photos were, drawn by the helper, with the pins in pixels.
  - `media/journey/` - a trip as a moving map, as a page and as a video. `story.py` says what goes in, `land.py` fetches the map, `paint.py` draws it in squares,
    `make.py` writes the files and `stage.js` draws every picture of both.
  - `media/titles.py` - title pictures: the card with a name and dates that starts each section of a divided album.
  - `media/google.py` - signs in to Google, uploads `Album`, confirms every file arrived, and gives each part its own album.
  - `media/space.py` - frees the camera and moves rejects to the Trash. Only this and `away.py` remove a user's files.
  - `media/drives.py` - external drives: which ones can hold an archive and why not, and one held open so it can't be swapped.
  - `media/tell.py` - what the owner has to hear although nobody was looking, like what was found after the app closed. It stays until they've seen it.
  - `media/archive.py` - copies a finished trip to an external drive, and checks it there later. `archive_views.py` has its address.
  - `media/away.py` - moves archived photos from this Mac to its Trash, and brings them back from the drive.
  - `media/assistant/` - what AI assistants may see and do, and the owner's switches and log. `access.py`, `look.py` and `views.py` say more at the top.
  - `media/system/` - everything the app asks of the computer it runs on. `mac.py` and `linux.py` hold the same functions, and nothing else names a Mac program.
  - `media/copies.py` - copies the app's own database to `data/copies`: one a day, and one from before each update. `check_database` says how to put one back.
  - `media/offline.py` - taking a trip along on a phone: its size, and the certificate that Safari needs for it. `frontend/https.mjs` serves the app with that on port 3443, only while it's there.
    `lib/take.ts` fills the phone, `lib/taken.ts` knows what's there and whether the Mac answers, and `public/sw.js` shows it.
  - `media/helper.py` - asks `helper.swift` on a Mac and `system/linux.py` anywhere else, with the same commands and answers.
  - `media/management/commands/worker.py` - runs queued jobs one at a time.
  - `helper/helper.swift` - Apple Vision, AVFoundation, place names, maps and camera access. Compiled to `data/helper` when its contents change.
- `frontend/` - Next.js. Shared controls are in `components/ui.tsx`. Serves phones on port 3000 and passes `/api` and `/files` to Django.
  Read `frontend/AGENTS.md` first: this Next.js version differs from older ones.
- `mcp-server/` - the MCP server for AI assistants, a project of its own. It only passes questions on to the backend, on this Mac.
- `compose.yaml`, `backend/Dockerfile`, `frontend/Dockerfile` - the try-out on Linux. `deploy/check.py` uses it the way a browser does.
- `data/` - database, previews and secret key. Ignored by git.

Trips are written to `../Photos/02 Trips/<trip>/` and `../Videos/02 Trips/<trip>/`.

## Safety rules

These protect photos that can't be taken again. Don't weaken them to make a feature or test easier.

1. Never edit or overwrite an original. Copy to a temporary file, re-read it from disk, compare hashes, then rename.
   How much was read has to be what the source listed too, and the source must not have changed meanwhile.
2. Linked sources (`managed=False`) are read in place. Never move, rename, edit or delete their files, with two exceptions that the owner asked for. A
   rejected one can go to the Trash from where it is (rule 3). Finishing and undoing never touch them.
   Rule 12 has the other one: a kept one that was archived, if the owner includes those.
   That goes for every trip: a file that any other trip uses stays where it is, also when it gets there through a link.
3. Only `space.py` and `away.py` remove a user's files. `away.py` does only what rule 12 says. On the Mac `space.py` can only move rejected imports to
   the Trash, and only those the owner still says no to. A choice can change after finishing, while the file is still in `Rejects`.
   So it's one photo at a time, with the choice asked again inside the transaction that votes wait for, and only if each file is still the one the app put
   there. It's written down first, and `space.recover` settles what an interruption left. What arrived in the Trash is compared as well. If it's another file, or
   one of a photo's files can't go, all of them come back. The helper refuses any file it wasn't given a look of before it moves one. A file that isn't at its
   path is only in the Trash if a note says it was sent there (`space.missing`), never because it's missing.
   A linked photo is often the only original, so for `space.trash_linked` all of this has to be true as well. Never widen it:
   - It was there when the trip was finished and wasn't kept, it's rejected now, and the owner said yes to a signed list of exactly these files with these
     contents, with every folder that loses one. If anything about a photo is different when it goes, all of it stays.
   - It's a real file on the Mac's own startup disk (`system.on_own_disk`). Not another disk, a card, a disk image, a network, anything behind a link, a folder
     of the app, or inside a package like a Photos library. What can't be told counts as no, and on Linux it's always no. `linked.refusal` asks all of it.
   - No other photo uses it, and no other trip uses it or is linked to a folder it's in.
   - Its JPEG, sidecar and Live Photo clip go along, and each has to have the contents the app read. If one doesn't, all of them stay.
4. A camera or card file can be deleted only after all of these: Google confirms every file in the album, the Mac's
   copy matches byte for byte, and the owner has confirmed three separate times. Check all of it again just before
   deleting. Camera files are matched by path and size, because cameras reuse names.
   What belongs to a RAW there, its JPEG and sidecar, goes with it under the same checks, each against its own copy on the Mac. A photo goes whole or not at
   all, over all its cards (`survey`): if one of its files isn't the same, isn't on the card that's in, or is on a card that isn't connected, all stay. They go before the RAW, and it's only noted as freed once nothing of it is left. Where a file next to a RAW
   came from is in `Media.beside`. For older photos only the one file with its name, ending and exact contents counts.
   Nothing can be deleted while a photo that's chosen for the album has no confirmed copy in Google, unless it counts as already
   there. A file whose photo was added after the last finish stays until the next finish and upload are confirmed.
   The Mac's copy has to be there now, as a real file of its own (`files.own`) and not a link. So what went to the Trash stays on the camera.
   Both are read from their disks and never from memory (`files.hash_on_disk`), and the Mac's is looked at once more right before the card's file goes.
   Compare and delete each file in one go: on a card while the file is held open, after giving it a hidden name, because a name can get another file at any
   moment. On a USB camera in the session that handed it over. What an interruption leaves hidden gets its name back in `recover_card`.
   A video only counts as in Google once Google says it's ready.
5. Google Photos gets JPEGs, so it is never a backup of a RAW file.
6. Never reject a photo automatically. Blur and similarity are hints: some of the best photos have deliberate movement.
7. Undo must keep any file that was edited after the app made it, and a copy whose original isn't there or isn't what was imported anymore: it may be the last good one.
   An original only counts as good once it was read from its disk right before (`finish.Originals`). A copy that stays although its photo isn't chosen goes to
   `Kept copies`, which is never uploaded, archived or imported. It goes once the original is good again, or was just read on the drive that has it.
8. Each trip is reviewed in one of two ways. Only `choices.py` and `decision()` in `frontend/lib/media.ts` know which.
   - Everyone reviews everything (the default): the owner's vote decides. Other people's votes are advice.
   - Split deck: the first No, Album or Share for a photo stands, whoever made it. A later one never replaces it unless it
     names the decision it saw, which only a change made on purpose does. The server enforces this in one transaction.

   In both, a vote stays hidden from anyone but the owner until they've voted on that photo, and changing the way of
   reviewing never changes or deletes a vote. A photo goes to the Trash only if what was decided is No and the owner's own
   vote is No too. One the owner rejected and someone else rescued never does, until one of those two says no again.
   An undo only takes back the exact choice it names, never a newer one, also not by the same person.
9. Log a file move before making it, so an interruption at any point can be undone. Save the log after each file made
   too: one that's missing from it looks edited, so it would never be updated or removed. Closing the window counts.
   What settling an interruption finds goes to `tell.say`, because nobody may be looking right then.
10. Anything that moves or removes trip files runs in the worker or inside `files.exclusive()`, never alongside a task.
    Nothing is moved or removed in a folder that two trips share.
11. Google and device tokens stay in private files in `data/`. Never log them or send them to the browser.
12. What's archived on an external drive with its originals can go from this Mac to its Trash, never further, and only when the owner asks. It takes a check
    that moves nothing and three separate confirmations, the last one with the trip's name. The drive has to be one that an archive can be on (`drives.why_not`), and is held
    open until the end. Then, right before each photo, all of this has to be true again: that very drive is still there. Both copies were just read, the drive's past what the Mac
    remembers of it, and they're the same, and an original is still what was imported. The two are on different disks, also behind links. The drive has every note on edits next to the photo. Nobody wrote to either since. It's an import in a file of its own that no
    other photo of any trip uses, it can be opened, and the owner still keeps it. If anything's off, the file stays and the owner hears why.
    What the drive doesn't have always stays: rejects, not sure, unsorted, and files in Album that changed or that somebody added.
    The owner says yes to exact files with exact contents, all in what was signed: anything added or changed since needs a new check. Each file is in `Away` before it
    moves. A photo goes with its clip and the files next to it, or not at all. What arrives in the Trash has to be the very file that was read, or all of it
    comes back: the helper looks and `away.py` looks again, with the same functions as `space.py`. `away.recover` settles what an interruption left. A file in a folder that any trip reads stays, also this trip's own.
    Originals in linked folders stay unless the owner includes them. Then the page names every folder one of their files is in, and all of rule 3's `linked.refusal` has to be true
    as well, twice: before reading and right before moving. Each file has to have the contents the app read. Bringing back makes those among the app's files first.
    A drive's copy never counts as the Mac's for freeing a camera. Bringing back copies like an import, and never replaces a file.
    Nothing on the drive is changed or removed by any of this. Files the app doesn't know are never archived or moved, but always listed (`archive.others`).

## Design

The app looks like the trip. Backgrounds take their color from the photo or the place they're about, controls are solid, and names of places and
large numbers are set in Avenir Next Condensed, which every iPhone and Mac has. The strip is the one signature detail: a tick for each photo in
its own color, as high as what was chosen. No gradients, glows, blur, badges or decorative icons. Text is short, plain and in sentence case.
Based on the "unslop" skill by Damir Sokolovsky (@heydamir, CC BY 4.0).

- Put `data-tone` and `style={toneStyle(photo.color)}` on an area, and everything in it follows: `--background`, `--surface`, `--raised`, `--hover`
  and `--band`, darkest first, with `--muted` and `--soft` for text. Never write a gray or a tint by hand. White, `--muted` and `--soft` can be read on
  all of them at 4.5:1 or more whatever the photo is, because `lib/color.ts` darkens a surface until they can, and `tests/color.test.ts` tries every
  hue at its extremes. Gray, foggy and unknown photos get neutral grays. Someone who asked for more contrast gets black and white.
- A place has the color of the photo that stands for it (`coverOf`), in the trip, the grid and Parts. A page of a trip has the color of its cover.
- No is red, Not sure gray, Share yellow and Album green, each with its own icon. The choices are one quiet panel in the dark color of the photo, split
  by thin lines, with white words: only the icons have the colors (`ChoiceBar`). What's chosen is filled with its color and has dark text, and so is
  what's pressed or where a swipe is heading, one at a time. It fills at once and fades after, so a short press is seen too. No bright color sits
  next to the photo being judged. Other buttons that choose, like Reject both, get `data-choice` and the icon.
- Counts of the choices are a plain bar without boxes, all as wide as each other (`FilterBar`). Only what shows now stands on a raised surface. The
  longest number decides how large all of them are, so four digits fit a phone of 320 px.
- In Sort on a phone each choice is where its swipe goes, with Undo right above No. On a Mac they stand at the side, so a wide photo gets all of
  the rest. `useBeside` and the style sheets ask for that the same way. Turning is at least 40 px away from choosing.
- In Sort a tall photo fills a phone's screen, and one button shows it whole. That choice stays on the device (`lib/fit.ts`). A wide
  photo always shows whole. `lib/zoom.ts` knows the room the controls take, so zooming starts from what's on screen.
- White is for the one thing to do next, and `nextSteps` in `lib/next.ts` says what that is. The trip page and the ends of Sort, Similar and Compare ask it,
  with `stateOf`. After finishing, updating the folders and uploading come before sets and not sure ones that were left open. It's never for what's on.
- A page only has rows for what there's something to do about or to turn on. On Finish, a step that's done says what came of it and folds the rest away, and
  while the folders are out of date or a finish stopped halfway, that's the only step that asks for anything.
- Every other button is a solid dark surface with white words, and color only in a small icon. `globals.css` has all of it: `--control` at rest,
  `--control-over` under a pointer and `--control-down` when pressed, each one step lighter. On a surface add `data-ground="surface"`, and around a photo
  `data-ground="photo"`, and everything in it moves along. Never set a hover of your own, and nothing grows, lifts, glows or changes color.
  - Together: buttons that belong together go in `.panel` (`.actions` is one unless it has a white button), split by `--line` and rounded only outside.
  - Corners: `--round` for what stands on its own, `--inner` for what's in a bar or a small picture. Sizes: 48 px, and 52 px for the one next step.
  - Pressed: at once. Only going back takes `--quick`, and nothing with reduced motion. It's the same on a phone.
  - On: raised with `--control-down` and white words, while the others in its bar have `--muted` ones. A picture that's on has a white edge too.
  - Focus: the accent as an outline, inside when it's in a panel. Disabled: the surface stays and what it says gets `--off`.
  - A choice under a pointer shows 14% of its own color. A place or a trip, which has its own color already, underlines its name.
- Design for a phone in portrait first, then the Mac. Everything that's pressed is at least 44 px, and 48 px or more for
  what's used while sorting. What's used most is nearest to a thumb.
- Everything is a filled surface, not an outline. What's over a photo has `.over` or `.chip`, and is always solid. One accent marks focus and
  selected photos. Spacing is on a 4 px grid, with 3 px between photos.
- Every page has the same header from `Page`. Use the parts in `components/ui.tsx`, `Dialog`, `Stop` and `TurnButtons` instead of styling a button,
  switch, sheet, step or message again.
- Photos show whole, in rows of one height (`shapeOf`). Where one has to be cut, `keepInView` keeps the face or the subject.
  In Stories and feed they're cut exactly as their copies are, with `Frame` in `components/share`. While one is dragged only its transform changes.
- Movement explains where something went: a card leaves the way it was thrown and undo brings it back from there, and the shot
  that's kept stays while the next comes in. An open photo in the grid has the next one at its side (`components/Slides.tsx`). It never delays input. Whatever is next takes presses at once.
- On photos, animate only transform and opacity. Values that follow a finger live in Motion values or `LiveView`, never in
  React state of a page. Reduced motion is respected by `MotionConfig`, and by `reducedMotion()` for animations started in code.
- What others see happen is told with `say` (`lib/say.ts`), and `photoName` is what a photo is called. When what had the keyboard goes away or gets disabled, `land` or
  `landSoon` (`lib/focus.ts`) says where it goes on. Each page calls `useTitle`. `e2e/access.spec.ts` tests all of this.
- `e2e/layout.spec.ts` measures where everything stands on the main pages, with a notch too, and says which two things collide. A new page gets a line there.
  After a tap there's no focus ring (`data-pressed` in `globals.css`), because Safari would show it for focus that a script moved.

## Develop

Needs macOS, Xcode command line tools, `uv` and Node 20.9 or later.

    ./start.command                                      # run everything
    cd backend && uv run python manage.py test --parallel 2   # backend tests
    cd mcp-server && uv run python -m unittest          # a real MCP client, backend and worker with made-up photos
    cd frontend && npm run lint && npm run typecheck && npm test && npm run test:e2e && npm run build

On Linux, with Docker. The top of `compose.yaml` says how to add generated photos and sign in:

    docker compose up --build --wait
    docker compose run --rm -e TMPDIR=/trips worker python manage.py test     # the backend tests there. /tmp is too small for them

Stop your own `next dev` before the e2e tests. Only one can run in this folder at a time.

Use throwaway data while developing, never the real library:

    export SORTER_DATA=/tmp/ts-data SORTER_WORKSPACE=/tmp/ts-ws

- The browser tests talk to a stand-in, `frontend/e2e/mac.ts`. `tests/answers.json` holds what the real backend says to the same questions. After changing an
  answer, run `STAND_IN=1 uv run python manage.py test media.tests.test_stand_in` and make the stand-in follow until `tests/mac.test.ts` passes.
- Tests must use generated images and temporary folders. Never commit a real photo, name, location or path.
- Any change to importing, finishing, undo or deleting needs a test for the failure case as well as the normal one.
- After changing `models.py`, run `uv run python manage.py makemigrations media`.
- Add packages with `uv add --exclude-newer <date>` or `npm_config_before=<date> npm install`, using a date a week ago.

## Good to know

- A new command in `helper.swift` needs an answer in `system/linux.py`, even if it's that a server can't do it. Without one it fails with a clear message.
- `Media.fingerprint` from a Mac and from Linux can't be compared. A library that moves between them has to be analyzed again.
- Anywhere but on a Mac, `SORTER_INBOX` is the only folder that can be imported from. `SORTER_ADDRESS` is where people open the app, `SORTER_HOSTS` the names
  the backend answers to, and `SORTER_FACE_FINDER` the YuNet file. A Mac needs none of them.
- An assistant's token opens only `/assistant/`. `DeviceMiddleware` refuses it everywhere else, also at addresses added later, and `api()` refuses an
  assistant that got in any other way. To let assistants do something, add an address in `media/assistant/views.py` and a tool in `mcp-server/server.py`.
  Never check only in the tool: treat the token as something a careless or tricked program holds.
- `look.py` names everything assistants get. It leaves out what gives away one choice of the owner, like the file a task is on, `state` after finishing,
  and errors from tasks that work on chosen photos. `look.plain` drops any message with a path in it.
- Next passes on only `/api` and `/files`, so nobody on the Wi-Fi reaches `/assistant/`. Don't add it there.
- `tests/test_access.py` lists every address with who may use it, and asks each one as everybody. Add a new address there, or the test fails.
- A phone that sends can be anyone's, so what it hears about a problem goes through `look.plain` like for assistants: errors can name folders on the Mac.
- An assistant may stop an import, but never carries on with a phone's that was stopped.
- An assistant's votes are only advice. `choices.reviewers()` is everyone whose choice can count: use it, not `Person.objects`, to count or list people.
- The MCP Python SDK is version 2 (`MCPServer`, not `FastMCP`). Read its current documentation: most examples elsewhere are for version 1.
- Two photos must never share a file, because one of them can go to the Trash. `InUse` in `inuse.py` knows every file of every trip, by name and by the file itself: ask it before giving a photo a
  file that's already there. Compare paths and names with `files.same`, because the disk ignores capitals and how accents are written.
- A card or USB camera can use a name again after it's formatted, and many cameras make every RAW the same size. So `importer.py` only passes over a file
  when its time is the same too, and otherwise compares its contents. On a USB camera this hasn't been tried with a real one.
- Every name in `Album` has to be its own (`finish.output_names`), or the second photo passes for an edited version of the first and is left out without a word.
- Inside an import, `stop.after()` is for something short that comes after a file has its real name, like the JPEG of a RAW.
- To add a source, write a `Kind` in `media/sources/`, or a `Cloud` if someone signs in to it. It only finds files and hands them over.
  `SOURCES.md` says what each service allows and which to build next.
- Clouds are read-only: ask only for permission to read, and never write code that changes or deletes there. `tests/fake_dropbox.py` answers over real
  HTTP and refuses anything else, and so does `tests/fake_picker.py` for Google Photos. Files are compared by their contents before downloading, and with the service's own sum after.
- Google Photos (`picker.py`) shares the project of `google.py` but has a sign-in of its own. Google revokes both at once, so never revoke one while the other is connected. Its copies have no place and
  no sum, their videos are converted, and a photo from a camera can be here twice: `SOURCES.md` has what Google says and what only a real account can show.
- The owner can stop an import. `media/stop.py` ends it only at safe points: `check` between chunks, and `Cut` around waiting for a cloud or a camera. Put
  one of them in anything slow that an import does, and never where a file has its real name but isn't recorded yet. `Stopped` isn't an `Exception`, so
  handling errors never swallows it. The task goes from `stopping` to `stopped`, also when the app is closed in between: `recover` in `worker.py` finishes it.
- Stopping removes a half made copy and a half finished download, so importing again starts that one file over. After only an interruption, downloads go on.
- A phone whose import was stopped waits, and what it sent is kept. Only the owner's "Import again", or a phone that scans a code made later, carries on.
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
- `Action.details["used"]` holds the choice, rotation, frame and look each photo had when the folders were made. The app compares it
  with the choices now to say when the folders are out of date.
- A Live Photo is a HEIC or JPEG and a clip with the same Apple ID in both (`live_id`). The clip keeps its own row, so its
  file is still checked and tracked, but `still` ties it to its photo: it's never listed or voted on, and moves with it.
  Matching names aren't enough, because a camera can reuse one for an ordinary video, and hiding that could lose it.
- The owner can divide `Album` by part or by day on the finish page. It's off until they do, and stays with the finish (`Action.details["by"]`),
  so a later finish that doesn't say keeps it. Sections get folders like `01 Sintra` that start with `00 Sintra.jpg`. Photos in no named
  part go in `Other photos`, last. Only `finish.album_files` knows the order, and Finder, Google and the counts all follow it.
- Title pictures are the app's, not the owner's. They have no `Media` row, and are known by the log and by `titles.MARK` inside the file, so one
  that was edited, moved or comes back in a Takeout still isn't a photo. `google.verify` ignores them: they never unlock or block freeing a camera.
- Google can also add text to an album, but an app can't list, change or remove it afterwards. Dividing an album again, or a lost answer, would
  leave old headings for good. A picture has an id, so it can be found, moved and taken out, and it works in Finder too. The cost: old ones stay
  in the library.
- Google only takes a position for new items, and adds existing ones at the end. So a new title goes in between without moving photos, and
  `Filling.arrange` moves only what comes after the first one out of place: a photo that leaves a shared album loses its comments. It counts on
  Google listing an album in its order, which its documentation doesn't promise. Albums that were never divided are never put in order.
- In `finish`, a file is made in a hidden folder and logged with its hash before it gets its place and name, so one that can be seen is always known.
  Edited files, and photos moved to another section by hand, are brought along (`carried`) instead of made again next to it.
- The log is megabytes for thousands of files, so `Action.add` saves only the new end of a list, in a row of its own, and loading a finish puts it in place. Never read `details` of a finish with `values`.
- That hidden folder is new for each finish, `.making-` and a random name, and it's in the log (`making`) before it exists. Only folders named there are ever
  cleared. Never remove a file because of how its name starts: it could be the owner's.
- An editor can still have a file open that was set aside in that folder, and save it. So `finish.clear` compares each with the log just before removing it,
  also after an interruption. An edited one gets its name back, or the nearest free one (`put_back`), and is reported. One that can't be read stays.
- An editor can save into the folders at any moment, and takes no lock. So files get their name through `files.give_name`, which never replaces one that's
  there. The other file stays and is reported, and counts as the photo's edited version from the next finish on. Compare names with `files.same`, never with
  `==` or `casefold`: an accent can be written in two ways, and to the disk they're one name.
- `ahead.py` draws the next few photos on 4 threads while one thread does everything else, in order: the log, names, moves and problems. What threads run
  (`finish.draw`) must not ask the database or write outside that hidden folder. The result is the same byte for byte as drawing one by one.
  On an M1 Pro, 200 photos of 24 megapixels went from 48 s to 14 s, and memory from 0.6 to 1.1 GB. With a look on all it takes up to about 2 GB, and with 50 of 1,000 in Share up to 2.8.
- `ahead.MOST` limits how many pixels are drawn at once, and `formats.room` how many are being opened. Always take them in that order, or they could wait
  for each other forever.
- The sRGB profile in JPEGs has a fixed date (`files.srgb_profile`). With today's, the same photo was a new file every time the app had been restarted,
  and Google got it twice.
- A look is a `.cube` file: a table of colors, which only works on the kind of picture it was made for. `cube.says` reads that from the notes, title or
  name in the file, and leaves it empty when they aren't clear, so the owner has to say. Never fill it in by guessing: the wrong answer gives wrong colors
  that look like a choice. The app keeps a copy in `data/looks`, named by its sum. In the code it's `Lut`, because `Look` was already about faces.
- Colors go to what a look takes, through it, and back: photos from sRGB, HDR and log by the light they show. SDR video already is Rec.709 with gamma 2.4,
  so it goes straight in, as in Resolve. Against stills that Resolve rendered with both of the owner's looks, that was off by 0.9 and 1.5 of 255 levels on average. A look
  for Apple Log gets the log itself, and only goes on that. Strength mixes in the values the look gives, like key output gain in Resolve.
- Converted HDR and log go back on the sRGB curve that `color.py` gives them, so a look at 0% is the same as none and a photo and a video of one scene
  match. Resolve writes gamma 2.4 there, so the same clip from Resolve has somewhat higher numbers in its middle tones.
- `Look.table` works a look out for all 16.7 million colors a photo can have (1 to 2 s, once for each look and strength) and then only looks pixels up:
  about .3 s for 24 megapixels instead of 8, with exactly the same numbers. `test_cube.py` compares everything with FFmpeg's `lut3d` and prints the difference.
- FFmpeg ignores where a look's range starts, so `Look.filter` writes those again from 0 to 1. Don't hand it the owner's file.
- Raise `export.VERSION` or `clips.VERSION` when photos or videos for Instagram start coming out differently. They're in `recipe`, so finishing again makes those anew.
  `Action.details["shared"]` holds what each one was made from, and `finish.for_instagram` compares it to say when that would help.
- Videos for Instagram have no edit list, so nothing hides the 1024 samples of silence AAC starts with. `ffmpeg.share` drops as many from the start of the sound to keep
  it in time. `test_instagram_videos.broken_limits` checks a finished file against every limit. Use it for any change there.
- iPhones write `com.apple.quicktime.full-frame-rate-playback-intent` as 0 for slow motion. `Media.slow` is what the owner said, and wins.
- Photos are made smaller in light, with Hamming and not Lanczos, which puts dark rings around stars.
- Looks only go in the files for Album and Share. Sort, Grid and downloads show photos without them, so they cost nothing there. The page to try them lays
  the picture with the look over the one without, so its strength changes without asking the Mac.
- A photo from Google that gets a look is copied, because Google has it without. With a look, what Google gets isn't a backup of the
  original, like the JPEG of a RAW. `looks.key` names what a look does to a photo, and is in `used` like the
  rotation. Assistants hear nothing about looks and can't choose them, but a finish they start still follows them.
- The page gets sizes from the API, and `lib/share.ts` works out the same places as `instagram.py` from them.
  Both are tested with `tests/crops.json`: after changing where pictures go on purpose, write `test_arrange.examples()` to it and make the page follow.
- A crop is saved as its middle in shares of the upright photo, how close it is (1 is the largest part that fits) and the rotation it was made in. So it's the same
  spot at any size, in any frame and after a turn. `whole` shows all of the photo with its own color around it.
- `Arrangement` is compared with the choices each time it's used (`arrange.plan`). A photo that's no longer Share is only left out, so its place comes back
  with it, and one that joins goes next to the one taken before it. Without an arrangement everything is on its own in the order it was taken.
- Names in `Share` get a number in front only once the owner put posts or stories in order, and only if the names alone wouldn't give it. `share` in the log says which
  post or story a file is, so an edited one moves to its new number and is never made again next to it, unless `InUse` says another trip uses it: then it keeps its name. `details["share"]` is what the page compares to say it's out of date.
- A story with several photos is put together after all photos are drawn, from pieces that `draw` left in the hidden folder. One photo that can't be drawn only costs that story.
- A video is always a post of its own, because Instagram makes a reel of it, and a story too. Posts and reels have one row of numbers, so `03` in `Reels` comes after `02` in `Feed`.
  A long one is several files in `Stories` with the number of its story, and the log knows each piece on its own (`story:7:2/3`).
- The owner's crop of a video goes through `clip_job`. Showing all of it is done by `ffmpeg.py`, with a color that looks the same in HDR (`color.as_hdr`).
- The preview plays a small HDR copy of a clip (`files/<id>/hdr`, made when first asked for) if its files will be HDR, and `play.mp4` until that's there.
- Picking another frame of a Live Photo goes back to the automatic crops (`arrange.forget`). Only cut faces are marked: of a landscape something is nearly always cut.
- `details["shared"]` says what each file in Share was made from, and `details["share"]` how they were arranged. Finish says it once when either is out of date.
- Others may see Stories and feed only when it can't tell them a choice they may not know yet (`arrange.may_look`). Assistants hear nothing about it.
- Every file in the log has `of`, which names all it's made from (`finish.recipe`). Finishing again sets files aside in the hidden folder and puts
  back those with the same `of`, so only what changed is made. Raise `RECIPE` when the app starts making the same file differently.
- `Media.frame` is the frame picked to stand for a Live Photo, in seconds. Previews, `Album` and `Share` then come from the
  clip through `analysis.open_full`. Nothing is written to `Originals`. Only the owner picks, because it decides what's made.
- For the owner, a set of similar shots is settled once they chose in Similar, or once each shot has a choice and at most one is kept (`groupsOf`). With two kept it stays
  on the list, because the album would get the same thing twice.
- Groups of similar shots keep their number until their photos change, because someone may be choosing between them.
- Files that couldn't be opened are tried again after every import, because a drive may have been unplugged.
- `Trip.revision` goes up with every change someone could see, and `Media.changed` holds the revision of its last one.
  Phones ask `changes?since=` every 2 seconds. Call `choices.touch` after changing anything the photo list shows.
- A choice that waited on a phone without the Mac says what it was made over (`saw`), and `choices.overtaken` leaves anything newer as it is. Never compare clocks for that: a phone's can be wrong.
- `offline.spec.ts` needs a build, because the dev server's pages do nothing without it. So it's a run of its own, `OFFLINE=1 npx playwright test`, with its output in `.next/e2e`.
- `Vote` is each person's own record and `Decision` is what a split deck decided. `Decision.tag` names one exact decision, so
  a late vote, a repeated request or an undo can't hit a newer one. The rules are in `choices.resolve`, and
  `decidedAfter` in `frontend/lib/media.ts` follows them to show the result before the Mac answers.
- `space.rejects` counts on `choices.confirmed_rejects`. A `Rescue` says that someone other than the owner kept a photo in a split deck. It outlives the decision and the
  way of reviewing, and only a new No of one of those two ends it.
- Sorting pins the photo on screen (`Deck.from`). Photos can arrive or change at any moment, and one that slipped in
  front would get the swipe meant for another.
- Save only the fields you changed (`update_fields`). A task can move a file while someone turns or votes on it.
- Phones load `phone` (1440 px) and larger screens `view` (2048 px), chosen with `srcset` in `lib/picture.ts`. `phone` is made
  when first asked for. In Chrome with a slowed CPU, at 12 Mbps, going from 763 KB to 186 KB a swipe took quick swiping (350 ms
  each) from 15 blank cards in 25 to none, and the first photo from 3.4 s to 0.7 s. It hasn't been measured on a real phone.
- Next already compresses the photo list. Grid only draws rows near the screen: `piecesOf` in `lib/grid.ts` works out where rows break as the style sheet does, so
  change both together. All 10,000 tiles of a trip at once made a slowed phone show 6 pictures a second.
- Downloads take the `full` JPEG and add the date without encoding it again. An iPhone can't save a download to Photos over HTTP,
  so it shows the photo to press and hold. Don't use HEAD requests: waitress answers them with a body, which breaks Next's proxy.
- `Person` is someone who uses the app, and `Lookalike` is someone found in photos. `Media.faces` comes from Apple Vision and only
  says where faces are. `Face.vector` must never be logged or sent to the browser.
- A `Part` with a name is part of the trip. One without is only a suggestion, which only the owner sees. `Media.part_fixed` means the
  owner put it there, and nothing found later moves it. The steps are at the top of `parts.py`. Photos close in both time and
  place are one moment, where "close" follows the pace of that moment, and moments around one spot are one activity, also days later.
  Only a break of 3 to 6 hours in one spot on one day makes two of it. Those two can't share a name, so the owner names them.
- Cameras without GPS borrow the place of a phone photo taken close in time. If a camera's photos only line up with the phone's some
  half hours later or earlier, its clock is taken to be off by that much, and the page says so. `taken_at` never changes for that. The same goes for a wrong date, if it
  has photos from 3 days. On 1,800 made-up trips 75% of wrong dates were found, and none of 800 cameras that were right was moved.
- `tests/made_up.py` has made-up trips with known activities, and `test_activities.py` prints how well they're found. Look at those
  numbers after changing anything in `parts.py`. They're made up, so also check real trips. The only real trip so far has no GPS.
- "Look again" starts over with parts the owner never changed, unless they have an album in Google Photos. An import never does.
- Finding parts is off until the owner asks, because it sends Apple the middle of each place, rounded to 3 decimals, to get its
  name, and asks it for maps of those areas. Nothing else about the photos is sent, and coordinates never reach the browser: it gets
  the picture and where the pins are on it. Maps are kept in `data/cache/maps` for 30 days, named so the name says nothing.
- Apple's snapshots show at most about 178 degrees of longitude, and macOS counts their points from the bottom. The helper turns that
  around and answers nothing for a pin that doesn't fit.
- Apple's maps are never in what's exported: nobody could confirm that's allowed. A journey is drawn from OpenStreetMap (one file by Protomaps, of which `land.Planet`
  reads only some squares, like `pmtiles extract`) and Terrain Tiles on AWS. Both need their credit: "OpenStreetMap" in a corner all the time, its
  address in the page and at the end of the video, and the list of height sources in the page. Don't use Nominatim to look up names, its rules don't allow it here.
- Nothing for a journey is fetched before `Trip.journey["land"]`, and never less than a square of level 11 (`AREA`), so nobody learns a spot. The towns to look
  up a name in are a list from GeoNames that's searched here. Some of its places are far off, so the owner always confirms on the map.
- The journey is the only place where coordinates reach a browser, and `story.blurred` moved them to the middle of a 1 km square, unless the owner chose otherwise.
  Always the same square, or many photos would give away more than one. A place that's left out also takes away photos in no place within 2 km of it.
- A journey shows one stop for each named part, in the order they were first visited. `how` is only what the owner said, and an unknown way is a plain line.
- `stage.js` draws a moment from its time alone, so the video can ask for any frame and a page can jump. Keep it that way: no state that builds up. `story.py` has the same
  camera, to know which squares it needs (`views_of`). A missing square only looks less sharp, because a larger one stands in for it.
- The helper makes the video in WebKit and opens a new page every 15 seconds, because macOS slows one that nobody sees down to almost nothing after half a minute.
- What the app made in `Journey` is in an `Action` of its own (`kind="journey"`), so finishing and undoing never touch it. An edited file stays, and the new one goes next to
  it. The page is shown in the app with `srcDoc`, because no answer of the backend may be put in a frame.
- `Part.spot` is where the owner said a part was. It wins over the photos' own places, and counts as a change, so "Look again" keeps the part.
- Each named part gets its own Google album with the items already uploaded for the trip's album, so nothing uploads twice. Only the
  trip's album counts for `album_verified_at`: a problem with a part never unlocks or blocks freeing a camera. An app can't
  delete an album, so one from a removed part stays in Google Photos.
- The loupe cuts the same square (`SPOT`, in `analysis.py` and `lib/loupe.ts`) out of every similar shot at full size, so comparing
  five of them doesn't load five whole photos. The next set's squares are asked for early, because each takes a full-size photo to make.
- An archive is known by the drive's volume UUID and its folder on it, never by the drive's name or where it's mounted. `drives.Drive` holds the top folder open and
  asks `there()` around each file, because a drive that's pulled out leaves an ordinary folder on the Mac that would take the files.
- Nothing on a drive is replaced or removed, apart from the app's own hidden file, which is in `Archive.making` before it exists. A file that changed goes next to the
  older one with `-2`, and one that was edited there stays. So each new list of checksums is a file of its own too, and `shasum -a 256 -c` reads it.
- Every file is read back from the drive and not from memory (`system.past_cache`). exFAT and FAT have no exclusive rename, keep times in steps of up to 2 s, and give
  accents back in another form, so copies are compared by contents and names with `files.same`.
- A photo that only a drive has is `Media.AWAY`, with a row in `Away` for each of its files. It's shown, sorted and searched like any other, because previews stay.
  So leave out `TRASHED` to get what the owner sees, and ask for `ACTIVE` only to open files. Anything new that needs an original calls `away.needed`.
- Finishing, undoing and uploading refuse while files they need are away, before touching anything: to them those files would look deleted. A photo that
  became a No can stay away, so a drive that's lost for good doesn't block a trip forever.
- An import passes over a photo that's away, and doesn't bring it back: only the owner does, on the Finish page or with Put Back in the Trash, which `recover` notices.
- `SORTER_RANDOM=60 uv run python manage.py test media.tests.test_away.RandomTest` archives, changes, removes and brings back for a minute, while the app closes and the
  drive is pulled out at random. It prints its seed, and `SORTER_SEED` repeats one. Run it after changing `archive.py`, `away.py` or how files move.
- `SORTER_RANDOM=300 uv run python manage.py test media.tests.test_whole_life` does the same for all of a trip's life, with real processes that are killed, power cuts, full disks and
  two people at once, and compares every file with its own list. `SORTER_STORY=1` prints each step. Run it after changing anything that moves, makes or removes files.
- fsync on a Mac only hands data to the disk, so a power cut can still lose it. The server waits for the disk itself with every save (`wsgi.py`), and the worker once before it says a task is done (`files.settled`).
- macOS answers from memory even when a file is opened with F_NOCACHE. `system.past_cache` drops that first and says whether it could. If not, `files.hash_on_disk` fails and the
  file stays. It was tried on APFS, exFAT and FAT.
- Paths go to the helper as JSON, one on each line, because a name can have a line break in it. Never join paths with one, or with a tab.
- Notes in `data/to-trash` say which files the helper was asked to move, from before it's asked until all of them are settled.
- A file can be locked in Finder. `files.not_moved` says so, and the rest goes on.
- An import that offers photos only a drive has doesn't count them as copies: it says `on_drive`. Then the Finish page offers to take them from there, which is an import with
  `away`, and brings back only the very same contents. What a phone sends is always kept, so that photo is back.
- An edited photo of Album that can't be brought back stays in `Away` until the owner goes on without it. One the app made is forgotten, because finishing makes it again
  (`away.made_again`). A file that stood next to a photo that's here again holds nothing up either, but stays listed (`away.beside`). Once nothing else is needed from a drive, the trip isn't finished anymore (`let_go`), or an upload would take those photos out of Google's album.
- Notes on edits next to two photos with one name can be about either. The drive gets them, and they stay on the Mac too (`Wish.unsure`).
- A Live Photo and its clip go to `Rejects` and to the Trash as one, or not at all. Finishing brings home what an undo had to leave in `Rejects`.
- `mac.VOLUMES` and `mac.IMAGES` let tests use disk images. Only a test can set them: no setting, address or environment variable does.
- Finding people is off until the owner asks. It then runs after each import, without the file lock, and goes back in line when any
  other task is waiting. It only reads previews: cutting small faces from the originals instead barely helped (86% of pairs against 84%).
- Apple Vision looks for faces in the whole preview and in 9 overlapping parts of it, and YuNet looks as well. A face counts once YuNet sees it
  in a closer, upright look. SFace then describes it together with its mirror image. On Linux there's only YuNet, with stricter limits.
- The limits at the top of `faces.py` are strict on purpose. On 1,101 real photos from one trip, with no corrections to check against yet, it finds
  613 faces instead of 459 and puts about 350 in groups instead of 337: most of the new ones are strangers. A second recognizer (AuraFace, only
  used to measure) called 1 of 7,819 pairs within groups different. The 3 most alike pairs of different people sharing a photo, all above `SAME`,
  were unclear faces, which is what `CAUTION` is for. Without it 20 more were grouped, and the second recognizer doubted 6 instead of 2.
  With `JOIN` at .5 it called 26 pairs different. Averaging several cuts of a face made strangers more alike too.
  Small groups have to be more alike (`FEW`), because helmets, caps and sunglasses made strangers one person. In 193 photos of a triathlon that let go
  of 10 of 12 mixed groups and none of the 16 right ones.
  Bump `METHOD` when results change. It lets go of groups nobody named or corrected and keeps the rest.
- One person often ends up in a few groups, with sunglasses or from the side. `people_in` says who a group may be as well (`maybe`), and the owner
  joins them. It never does that on its own.
- Finding things works like finding people: off until the owner asks, after each import, without the file lock, and it steps aside (`Job.QUIET`). `Gist`
  has what a photo shows, as numbers. Like `Face.vector` they're never logged or sent to the browser, which gets ids in order and how many probably
  match. What's searched for goes in the body of a request, never in an address of the API, and `find` in a page's address isn't sent to the Mac.
- Only the owner searches by what photos show. For others `find` looks only at names of files, and assistants get neither that nor collections.
- `search.py` uses SigLIP 2, 659 MB, through OpenCV. Rounding the picture model to 8 bits makes it a quarter of the size and much worse. The words
  model may be rounded, but only with the three phrasings in `WAYS`: "azulejos" alone then found no tiles. MobileCLIP may only be used for research.
- Results are never certain, so nothing chooses, rejects or moves a photo because of them. `ALIKE` and `SHARE` only say how many show before "Show more".
  Over 35 things in English and Spanish in 674 openly licensed photos, 80% and 75% of the first 10 were right, often because there were no 10.
  Raise `METHOD` after changing the model or how pictures are shown to it. A search takes about .2 s and the words model 700 MB, for 5 minutes.
- `lib/search.ts` takes names of people, parts, collections and days out of what someone types and makes them filters. Only what's left is `find`.
- A photo has one part but can be in any number of collections. When the album is divided, those with `section` come after the parts or days, and a photo in
  one is only there, so the trip's album never has it twice. In two, it goes with the one made first. The part's own Google album still has it.
- NEFs contain a full-size JPEG. Previews and unedited album photos use it, so nothing decodes RAW data. Some other RAWs only hold a
  small one, like Sony's and Android's. macOS develops those, which takes about a second of work each.
- What's inside a file decides what it is, never its name. `files.kind_of` only knows the name, so use `formats.accept` or `formats.what`.
- A RAW and a JPEG count as one photo only when they have the same name, camera and second. Every file that's left out is listed with the reason.
- `files.open_photo` holds a share of the memory until its `with` ends, so never open one photo inside another. Pictures over 250 megapixels
  are refused by their stated size, before decoding.
- `formats.py`, `color.py` and `ffmpeg.py` don't use Django, because `ffmpeg.py` runs on its own. It has to write something every second or so, or
  `video.py` stops it. Damaged videos have made it wait forever.
- A movie can say that its picture is in another file, and macOS then opens that one, wherever it is. In `helper.swift`, open videos only with `opened`, which
  refuses those. The option for it that AVFoundation has doesn't stop exports. FFmpeg never follows them unless `enable_drefs` is on, and `ALONE` in `ffmpeg.py` keeps out lists that name other files.
- `play.mp4` goes to everyone who sorts, so it never says where a video was made. `analysis.forget_places` cleans ones from before that when the worker starts.
- Never show or share HDR or log pictures as they are. PyAV and OpenCV both contain FFmpeg, so only `ffmpeg.py` and tests import `av`.
- While an import brings files in, `analysis.alongside` already gets full batches of photos ready, so sorting starts after the first 25
  files and not after a whole card. The analysis after the import does the rest: videos, because a Live Photo's clip can't be told from
  an ordinary video until its photo is there, and files that couldn't be opened. A problem there is logged and never stops an import.
- `files.shrunk` makes every preview smaller with Apple's Accelerate, which is 4 times as fast as Pillow and looks the same.
  `analysis.tile_means` gives the same numbers as OpenCV's area resize, which the blur limits were tuned on.
- Vision gets each preview as a file. Decoding it once and passing the image saves half the CPU but no time, and moves fingerprints by
  up to 0.48, which the limits for similar shots weren't tuned for.
- Previews are made in batches, in time order, and each batch shows as soon as it's done. Speed matters here: someone is
  waiting. Read RAW files whole and open JPEGs at a reduced size (`draft`). On 1,107 real files the first photos took
  3 s and all of them 62 s. Measure on files that aren't cached, because reading them is easily the slowest part.
- Don't run `next build` while the app is open. It replaces the build that's being served.
- Google only shows an app what that app uploaded. Its Library API can take photos out of an album but not delete them.
- One filter model (`frontend/lib/filter.ts`) drives both Sort and Grid, and lives in the page address. A photo that
  was just turned is held in "Rotation to check" until the filter changes, so it can be turned again.
- Image URLs are cached forever. Change `Media.version` whenever a preview changes. No photo ever gets a number that another had, also not after an
  older copy of the database was put back (`copies.skip_used_numbers`).
- `Media.color` is what a photo is remembered by: [lightness, strength, hue] in OKLCH. `analysis.main_color` works it out from the thumbnail while that's
  in memory, in under 1 ms, and never touches an original. It takes the hue most of the color belongs to, because the average of a sea and a
  sunset is gray. It's nothing until it's known and `[]` if there's no preview to see it in. Photos from before there were colors get theirs from their
  thumbnails (`analysis.add_colors`) while the worker has nothing else to do.
- `choices.left` counts what's left for one person in the list of trips, the same way as `decision` and `countChoices` do in the browser.
- Similarity and blur limits at the top of `analysis.py` were tuned on real trips. Check them on real photos after
  changing them, not only against tests.
  A shaky hand only blurs one way, so `least_sharpness` looks in 8. On photos shaken on purpose by 1.6% of their width it marks 53% instead of 8%, and 1 of 405 as they were.
