# Trip Sorter on the web: plan

29 December 2026. A plan and a small proof, not the move itself. Prices were read that day and don't include VAT.

## Recommendation

Rent one small Linux server, keep the photos in object storage next to it, and keep an encrypted backup with a different company.

- **Where:** Hetzner in the EU, with the backup at Backblaze. About **€25 a month for 100 GB and €31 for 1 TB**.
- **How:** the containers in this branch, plus a web server in front for HTTPS. Moving to another host means changing settings, not code.
- **First only for you**, on a private network. Open it to the internet once accounts, access checks and backups exist.
- **Keep the Mac app.** It stays the only one that can empty a camera, and it's still better at rotation and naming places.

It works on Linux today for the basics. In containers, the web app, the API and the worker imported 15 generated files (JPEG, RAW,
HEIC and video) and a broken one, sorted them, made the folders and undid it. All backend tests that apply to Linux pass there too.

It is **not** ready for the internet. Today anyone who signs in can open every photo of every trip.

## What only you can decide

1. **Who is it for?** Only you and people you invite, or anyone who signs up? This plan assumes the first. The second makes you
   responsible for strangers' photos and faces: a privacy policy, support, a legal check, and Google's review of the app.
2. **Can the server see the photos?** It has to, to make previews and find faces. So whoever runs it can too. Encryption protects a stolen
   disk or backup, not that. If that isn't acceptable, host it at home (option C below).
3. **May the server delete rejected photos for good?** Rule 3 only allows the Mac's Trash. I suggest a Trash in the app that keeps them for
   30 days, and then deletes them only if you said yes to that when you put them there. Until you decide, nothing is ever deleted.
4. **When is it safe to clear a card?** A server can't check the card itself. I suggest saying "safe" only when the original is stored,
   was read back and matches, and is in the backup too. You would clear the card yourself.
5. **Finding people on a server: yes or no?** Face data is the most sensitive thing here. I suggest leaving it off online at first.
6. **Who owns a photo someone else adds to your trip?** I suggest whoever added it. If they delete their account, you're told first and
   can ask them to leave it.
7. **Money and a name:** a monthly limit, a domain name, and whose accounts and card are used. I haven't opened or bought anything.

## Stages

Each one leaves something you can use. Stop after any of them.

| Stage | What you get | What it takes |
|---|---|---|
| 0. Proof | Done, in this branch | |
| 1. Your own server | Sort your trips from Windows, Linux, Mac or a phone, without the Mac on | Merge the sources and formats work. A server only your devices can reach (Tailscale). Sending from a phone or a computer's folder. A nightly backup, and a test that restores it. Words in the app that don't say "your Mac" |
| 2. As good as the Mac | Fewer rotations to fix, names for places, downloads as one file, a Trash, Google Photos | A scene model, place names from a list on the server, decision 3, a Google sign-in for websites |
| 3. Invite people | A public address. Each person has an account and sees only their trips | Accounts, a check on every photo, PostgreSQL, and everything marked "3" under Security |
| 4. Other people's own trips | They keep their originals there too | Object storage, limits per person, deleting an account, and everything marked "4" under Security |
| 5. Move the library | Your finished trips online | A tool that copies a trip from the Mac and compares every file. The Mac's copy stays |

Stage 1 can keep files on the server's own disk. Object storage is only needed when 1 TB on a disk gets expensive (€57 against €6.49).

---

## 1. What ties the app to one Mac

### The computer

| Today | On Linux | What gets worse |
|---|---|---|
| Faces' position (Apple Vision) | OpenCV's YuNet. **In the proof** | Different, not clearly worse. See below |
| Rotation when the camera didn't record it | Faces only for now, then a scene model | Worse until the model is added |
| Similar shots (Vision) | Colors and light at a small size. **In the proof** | Finds fewer that were reframed. A small model would do better |
| Where the subject is, for crops | Nothing yet | Crops without a face are centered |
| Video (AVFoundation) | FFmpeg. **In the proof** | Slower, as there's no video chip. Colors of HDR differ slightly |
| RAW without a JPEG inside (`sips`) | An error now. The formats work solves it | |
| Place names (Apple) | A list of places on the server, such as GeoNames | Town names only. In return, no location is sent to anyone |
| Maps (Apple, activities work) | Another map provider | An outside company, or a much plainer map |
| Cameras by USB, cards in the Mac | Sent from the browser | The person picks the files, and the app can't empty the camera |
| AirDrop | None | A phone sends from its browser |
| The Trash | Refuses now. A Trash in the app later | Decision 3 |
| Choosing a folder in a Mac window | One inbox folder in the proof, then uploads | Folders can't be "used where they are" |

### How it's built

| Today | Online | What gets worse |
|---|---|---|
| Files and folders on disk, `path` in the database | A storage interface with two versions, local and S3 | `Album` and `Share` become downloads. Nothing appears in Finder |
| SQLite | PostgreSQL from stage 3 | One more thing to back up |
| Choices count on SQLite saving one at a time (`choices.save`) | Lock the trip's row while saving | Must be tested with two people deciding at once |
| `files.lock`, one lock for everything | One lock per trip, in the database | |
| Worker asks the database for jobs | The same table, taken with `SKIP LOCKED`. No Redis | |
| In memory: who is on which photo (`deal`), the turning lock | Fine with one API process, which is all this needs. Database before a second one | |
| Clock and time zone of the Mac | The trip's own time zone | Without it, videos that only record UTC show the wrong hour. `TZ` in the proof |
| Code on the Mac's screen to sign in, for 180 days | Accounts and invitations | |
| Google returns to `127.0.0.1` | A sign-in for websites, with tokens per person | See Google below |
| Next passes `/api` and `/files` on, at an address fixed when built | A web server sends those straight to the API | |
| One owner. Names of people and trips are unique in the whole app | An owner for each trip | Every query changes. This is the largest part of the work |

### How good is it, honestly

Measured on 80 openly licensed photos from Wikimedia Commons, 32 with people. These are single photos: the app also uses the shots around
each one, which helps on a real trip. A small test, on a very busy Mac. **Check on your own RAWs with known rotations before relying on it.**

| Rotation, right without help from neighbors | People | Scenes |
|---|---|---|
| Mac today | 28 of 32 | 28 of 48 |
| Linux in the proof, faces only | 27 of 32 | 9 of 48 |
| Linux with a 14 MB scene model (MobileNet, tried but not in the proof) | 26 of 32 | 29 of 48 |

- **Rotation:** with that model Linux gets close, but 3 of its mistakes weren't marked to check, against none on the Mac.
- **Faces:** Linux found 70, the Mac 26, and 24 were the same. In the photos where they disagreed, nearly all the extra ones were real people,
  mostly far away. At least one was wrong (a carved figure) and a few were too small to tell. The two only the Mac found were a real face
  from the side and a painted one.
- **Who is who:** the same models as on the Mac, so no change is expected. Not measured.
- **Similar shots:** a slightly reframed copy counted as the same scene in 72% of cases, against 98% on the Mac. Different photos were
  almost never mixed up on either (0.25% and 0.13%, at the looser limit).
- **Video:** on a made-up HD clip, Linux's preview was closer to the original (0.993 against 0.970, where 1 is identical) at a quarter
  of the size. HDR came out with nearly the same brightness. No real iPhone clip was tried, and 4K will be slow on a small server.
- **Speed:** looking at 80 photos took 6 s against 3 s, on the same computer. A small server is slower than this Mac.

A trip analyzed on the Mac has to be analyzed again after moving, because the two kinds of similar-shot data can't be compared.

## 2. The web version

```
browser ── HTTPS ── web server ─┬─ /            frontend (Next)
                                └─ /api /files  backend (Django) ─┬─ database ── worker
                                                                  └─ storage: disk or S3 ── backup elsewhere
```

**API.** The frontend already uses nothing but the API, so the two can be deployed apart. To keep it that way:
- Describe it in one OpenAPI file in the repository, with a test that fails when an answer doesn't match it. The frontend's types come from it.
- Add `GET /api/about`: its version, and what this server can do (cameras, Trash, Google). The app hides what isn't there, and no longer has to
  know whether it runs on a Mac.
- Only add to a version. Removing something means a new one, so an open phone keeps working during an update.
- Keep one address for both. The sign-in cookie then stays private to it and no other site can call the API.

**Storage.** Five actions: save and check, read (also a part of it), move, list and delete. Only `space.py` may call delete. On S3 an original is
saved under its own hash, so it can't be overwritten. A rejected photo then doesn't move, it's only marked.
Hetzner doesn't support conditional writes on buckets that keep versions, so the app checks before saving.

**Uploads.** Use what the sources agent built, `sources/phone.py`. It already does what this needs: pieces of 4 MB with a sum each, going on after a
lost connection or a closed browser, and a comparison of the whole file at the end. Online it needs a signed-in person or an
invitation, a limit per person, and a server disk with room for what's on its way. A computer can send a whole folder or a card the same way.

Three limits of an iPhone's browser, which no website can change:
- It hands over a JPEG instead of the HEIC, unless the person picks "Current" under Options once
  ([tested in October](https://scannertechs.com/blog/iphone-upload-heic-as-jpg/)).
- A Live Photo arrives without its clip.
- The page has to stay open while sending.

So the app must say when it got a copy, and never call the phone's original safe to delete. Dropbox, also from the sources agent, avoids all three.

**Downloads.** One photo as now. An album as one ZIP that's sent while it's made. With HTTPS an iPhone can probably save straight to Photos, which
it can't today. That needs trying on a real one.

**Accounts.** Sign in with a passkey, or a code by email. No passwords to leak. Trips have members: one owner, and people who can vote or
also add photos. An invitation is for one trip, works once and expires.

**Google Photos.** Your own Google account can use a "Personal" project: no review, no warning, and the sign-in doesn't run out every 7 days
([Google](https://support.google.com/cloud/answer/15549945?hl=en)). For others, the app needs Google's review, with a home page, a privacy
policy and a video. Without it there's a warning and a limit of 100 people ever.

### The safety rules

Nothing was changed in AGENTS.md. These texts would have to be, and that's for you to approve.

| Rule | Online |
|---|---|
| 1. Never overwrite an original | Same. "Rename" becomes "record it only after reading it back" |
| 2. Linked sources | Doesn't exist on a server. Say it's for the Mac |
| 3. Only `space.py` removes, and only to the Mac's Trash | **Must change.** A server has no Trash, and deleting an account removes files too |
| 4. Emptying a camera | **Must change.** Online the app never deletes from a camera. Decision 4 replaces it. The Mac keeps the rule as it is |
| 5. Google is no backup of a RAW | Same, and add: the server isn't one either, without a copy somewhere else |
| 6. Never reject automatically | Same |
| 7. Undo keeps edited files | Same, though nobody can edit files on a server |
| 8. Two ways of reviewing | "The owner" becomes "the trip's owner". Nothing else changes |
| 9. Log a move first | Same. With S3 there are hardly any moves |
| 10. The worker or `files.exclusive()` | Same idea, with a lock per trip in the database |
| 11. Tokens in private files in `data/` | **Must change.** Encrypted in the database, one per person, with the key kept outside it |

**Emptying a camera.** To be exact, Chrome and Edge can delete from a card someone opens as a folder. Safari and Firefox can't, and none can reach a camera
by USB as the Mac does. I advise against it: it would work for some people only, and it's the one mistake that can't be undone.
Instead, the app lists what's safe to clear and what isn't, and the person clears the card in the camera.

## 3. Security and privacy

What I found in the code that is fine at home but not online:

- `get_media()` finds any photo by number, without asking whose it is. So do trips, votes, turning and files. The numbers go up by one.
- Inviting someone with a name that exists gives a code for that person, even the owner.
- Codes can be guessed without a limit on tries.
- A sign-in lasts 180 days and there's no list of devices to check.
- The owner sees server folders in errors.

**Before anyone else can sign in (stage 3)**

- [ ] Every trip, photo, face and file is looked up through the person asking. One test goes through every address in the API as a stranger and expects "not found".
- [ ] HTTPS only, with secure cookies. The database and the API can't be reached from outside.
- [ ] Limits on sign-in tries, invitations and uploads. A list of devices, each of which can be signed out.
- [ ] Photos are opened in a separate process with limits on memory and time, because a made-up file can attack what reads it.
- [ ] Backups every night, encrypted before they leave, at another company, with a key on the server that can add but not delete. A restore was tried and timed.
- [ ] Updates every week, and a message when a backup fails or the disk fills up.
- [ ] Nothing private in the logs: no names, places, tokens or addresses of photos.

**Before anyone else's originals go on it (stage 4)**

- [ ] Deleting an account works and is tested: originals, previews, votes, faces, places, sign-ins and the Google connection go at once, and backups within 30 days.
- [ ] A person can download everything they have there first.
- [ ] A privacy page in plain words: what's kept, where, for how long, who can see it.
- [ ] Location stays on the server, as now. Downloads and `Share` leave it out. Uploading to Google includes it, so the app says so.
- [ ] Finding people is off, and turned on by each person for their own trips after reading what it does. One button deletes all of it.
- [ ] Someone checked the law. In the EU, face data that identifies people needs explicit consent ([GDPR, article 9](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32016R0679)).
  The exception for private use may not cover you once you keep other families' photos. I'm not a lawyer.

**Encryption.** On the way: HTTPS. In storage: Hetzner only offers encryption where the app sends the key with each request, which works and means that
losing the key loses the photos. Keep a copy of both keys somewhere that isn't the server.

## 4. Hosting

Per month. "Backup" is Backblaze B2 at $6.95 per TB with the first 10 GB free. €1 is about $1.07.

| | A. One server at Hetzner | B. Managed at Fly.io | C. A computer at home |
|---|---|---|---|
| What runs it | 2 CPUs, 4 GB: €16.99, address €0.50 | App $17.08, worker about $5.50, database $38.28 | Any Linux or Windows computer that stays on |
| Photos | Object storage: €6.49 up to 1 TB | Cloudflare R2: $1.67 or $18.32 | Its own disk |
| Backup | $0.63 or $6.88 | $0.63 or $6.88 | $0.63 or $6.88 |
| **100 GB** | **about €25** | **about $63** | **about $1**, and electricity |
| **1 TB** | **about €31** | **about $86** | **about $7**, and electricity |
| Who updates and repairs it | You | They do, except the app | You |
| If it breaks | A few hours to restore | Little to do | Depends on your home |
| Others can use it | Yes | Yes | Up to 6 people with Tailscale's free plan |

**A**, because photos need much storage and little computing, and there it's cheapest by far. It costs you an update now and then.
**C** is the best choice if privacy matters more than reaching it from anywhere, and uses the same containers. **B** only makes sense if you never want to look
after a server. DigitalOcean works like A for about $30 and $50.

Good to know:
- Hetzner's page said its servers were "currently unavailable" when I read it, for every size. Check that before deciding. It also raised prices twice this year.
- If videos are slow or run out of memory, 4 CPUs and 8 GB cost €30.49 instead of €16.99.
- B assumes a worker that runs 60 hours a month. A $4 database exists, with 5 GB at most and shorter backups, which would make B about $29 and $52.
- R2's price goes up on 1 January 2027. The new one is used here.
- Previews add to the size. I counted only the originals.

Sources, all read on 29 December 2026:
[Hetzner servers](https://www.hetzner.com/cloud/regular-performance/),
[Hetzner addresses](https://docs.hetzner.com/cloud/servers/overview/),
[Hetzner object storage](https://www.hetzner.com/storage/object-storage/),
[Hetzner disks, €0.0572 per GB, from a third party](https://cloudtier.io/storage/hetzner/hetzner-cloud-volume/),
[Backblaze B2](https://www.backblaze.com/cloud-storage/pricing),
[Fly.io](https://fly.io/docs/about/pricing/),
[Fly.io database](https://docs.fly.io/postgres),
[Cloudflare R2](https://developers.cloudflare.com/r2/pricing/),
[Tailscale](https://tailscale.com/pricing),
[DigitalOcean servers](https://www.digitalocean.com/pricing/droplets) and
[storage](https://www.digitalocean.com/pricing/spaces-object-storage).

## 5. The proof

- `backend/media/system/` is the one place that knows which computer the app runs on: `mac.py` has the calls that were spread over five files, and
  `linux.py` answers the same questions. `helper.py` asks the Swift helper on a Mac and `linux.py` elsewhere. `helper.swift` wasn't touched.
- `backend/Dockerfile`, `frontend/Dockerfile` and `compose.yaml` start the three parts. Only the frontend can be reached, and only from the same computer.
- `manage.py made_up` writes generated photos, and `deploy/check.py` uses the app the way a browser does.

To try it, in this folder:

    mkdir -p inbox
    docker compose run --rm --build -v ./inbox:/made worker python manage.py made_up /made
    docker compose up --build --wait
    python3 deploy/check.py http://localhost:3305 $(docker compose exec -T backend python manage.py owner_code)
    docker compose down -v          # removes it, with everything in it

Docker was installed here but not running, so I started it, ran all of this, removed what I made and stopped it again.

**What it can't do yet:** receive uploads, sign in to Google, name places, empty a Trash, or keep people apart. The app's texts still say "your Mac".
It ran on this Mac's kind of processor (ARM), not on the more common Intel and AMD kind, and not on a real server.

It also found a bug, now fixed: the first import into a completely empty library failed on any computer.
