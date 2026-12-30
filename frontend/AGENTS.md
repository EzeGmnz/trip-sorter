<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

# The pages of Trip Sorter

`DESIGN.md` says how they look. The frontend uses nothing but the API: `next.config.ts` passes `/api` and `/files` on to Django, and only those.
Pages are in `app/`, what they share in `components/` (`ui.tsx` has the controls), and everything without a screen in `lib/`, where `tests/` tries it.

## Good to know

- `GUIDE.md` names buttons and messages, and the owner follows it with real photos. `tests/guide.test.ts` fails when one isn't called that anymore.
- One filter model (`lib/filter.ts`) drives both Sort and Grid, and lives in the page address. A photo that was just turned is held in "Rotation to check" until
  the filter changes, so it can be turned again.
- `lib/search.ts` takes names of people, parts, collections and days out of what someone types and makes them filters. Only what's left is `find`.
- Sorting pins the photo on screen (`Deck.from`). Photos can arrive or change at any moment, and one that slipped in front would get the swipe meant for another.
- For the owner, a set of similar shots is settled once they chose in Similar, or once each shot has a choice and at most one is kept (`groupsOf`). With two kept
  it stays on the list, because the album would get the same thing twice.
- Next already compresses the photo list. Grid only draws rows near the screen: `piecesOf` in `lib/grid.ts` works out where rows break as the style sheet does,
  so change both together. All 10,000 tiles of a trip at once made a slowed phone show 6 pictures a second.
- Phones load `phone` (1440 px) and larger screens `view` (2048 px), chosen with `srcset` in `lib/picture.ts`. `phone` is made when first asked for. In Chrome with
  a slowed CPU, at 12 Mbps, going from 763 KB to 186 KB a swipe took quick swiping (350 ms each) from 15 blank cards in 25 to none, and the first photo from 3.4 s
  to 0.7 s. It hasn't been measured on a real phone.
- Downloads take the `full` JPEG and add the date without encoding it again. An iPhone can't save a download to Photos over HTTP, so it shows the photo to press
  and hold. Don't use HEAD requests: waitress answers them with a body, which breaks Next's proxy.
- On the same Wi-Fi pages come over HTTP, where browsers have no SHA-256, wake lock or background sending. `lib/sum.ts` has its own SHA-256.
- Sorting without Wi-Fi: `https.mjs` serves the app on port 3443, only while there's a certificate (`backend/media/offline.py`). `lib/take.ts` fills the phone,
  `lib/taken.ts` knows what's there and whether the Mac answers, and `public/sw.js` shows it.
- `e2e/offline.spec.ts` needs a build, because the dev server's pages do nothing without it. So it's a run of its own, `OFFLINE=1 npx playwright test`, with its
  output in `.next/e2e`.
