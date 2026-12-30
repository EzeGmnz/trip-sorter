# Design

What the app looks like and why. `AGENTS.md` in the folder above has the short version. Based on the "unslop" skill by Damir Sokolovsky (@heydamir, CC BY 4.0).

The app looks like the trip. Backgrounds take their color from the photo or the place they're about, controls are solid, and names of places and
large numbers are set in Avenir Next Condensed, which every iPhone and Mac has. The strip is the one signature detail: a tick for each photo in
its own color, as high as what was chosen. No gradients, glows, blur, badges or decorative icons. Text is short, plain and in sentence case.

## Color

- Put `data-tone` and `style={toneStyle(photo.color)}` on an area, and everything in it follows: `--background`, `--surface`, `--raised`, `--hover`
  and `--band`, darkest first, with `--muted` and `--soft` for text. Never write a gray or a tint by hand. White, `--muted` and `--soft` can be read on
  all of them at 4.5:1 or more whatever the photo is, because `lib/color.ts` darkens a surface until they can, and `tests/color.test.ts` tries every
  hue at its extremes. Gray, foggy and unknown photos get neutral grays. Someone who asked for more contrast gets black and white.
- A place has the color of the photo that stands for it (`coverOf`), in the trip, the grid and Parts. A page of a trip has the color of its cover.
- No is red, Not sure gray, Share yellow and Album green, each with its own icon. The choices are one quiet panel in the dark color of the photo, split
  by thin lines, with white words: only the icons have the colors (`ChoiceBar`). What's chosen is filled with its color and has dark text, and so is
  what's pressed or where a swipe is heading, one at a time. It fills at once and fades after, so a short press is seen too. No bright color sits
  next to the photo being judged. Other buttons that choose, like Reject both, get `data-choice` and the icon.
- White is for the one thing to do next, and `nextSteps` in `lib/next.ts` says what that is. The trip page and the ends of Sort, Similar and Compare ask it,
  with `stateOf`. After finishing, updating the folders and uploading come before sets and not sure ones that were left open. It's never for what's on.

## Buttons and surfaces

Everything is a filled surface, not an outline. Every button that isn't the next step is a solid dark surface with white words, and color only in a small icon.
`globals.css` has all of it: `--control` at rest, `--control-over` under a pointer and `--control-down` when pressed, each one step lighter. On a surface add
`data-ground="surface"`, and around a photo `data-ground="photo"`, and everything in it moves along. Never set a hover of your own, and nothing grows, lifts,
glows or changes color.

- Together: buttons that belong together go in `.panel` (`.actions` is one unless it has a white button), split by `--line` and rounded only outside.
- Corners: `--round` for what stands on its own, `--inner` for what's in a bar or a small picture. Sizes: 48 px, and 52 px for the one next step.
- Pressed: at once. Only going back takes `--quick`, and nothing with reduced motion. It's the same on a phone.
- On: raised with `--control-down` and white words, while the others in its bar have `--muted` ones. A picture that's on has a white edge too.
- Focus: the accent as an outline, inside when it's in a panel. Disabled: the surface stays and what it says gets `--off`.
- A choice under a pointer shows 14% of its own color. A place or a trip, which has its own color already, underlines its name.
- What's over a photo has `.over` or `.chip`, and is always solid. One accent marks focus and selected photos.
- Spacing is on a 4 px grid, with 3 px between photos.

Every page has the same header from `Page`. Use the parts in `components/ui.tsx`, `Dialog`, `Stop` and `TurnButtons` instead of styling a button,
switch, sheet, step or message again.

## Where things stand

- Design for a phone in portrait first, then the Mac. Everything that's pressed is at least 44 px, and 48 px or more for
  what's used while sorting. What's used most is nearest to a thumb.
- In Sort on a phone each choice is where its swipe goes, with Undo right above No. On a Mac they stand at the side, so a wide photo gets all of
  the rest. `useBeside` and the style sheets ask for that the same way. Turning is at least 40 px away from choosing.
- Counts of the choices are a plain bar without boxes, all as wide as each other (`FilterBar`). Only what shows now stands on a raised surface. The
  longest number decides how large all of them are, so four digits fit a phone of 320 px.
- A page only has rows for what there's something to do about or to turn on. On Finish, a step that's done says what came of it and folds the rest away, and
  while the folders are out of date or a finish stopped halfway, that's the only step that asks for anything.
- `e2e/layout.spec.ts` measures where everything stands on the main pages, with a notch too, and says which two things collide. A new page gets a line there.

## Photos

- Photos show whole, in rows of one height (`shapeOf`). Where one has to be cut, `keepInView` keeps the face or the subject.
  In Stories and feed they're cut exactly as their copies are, with `Frame` in `components/share`. While one is dragged only its transform changes.
- In Sort a tall photo fills a phone's screen, and one button shows it whole. That choice stays on the device (`lib/fit.ts`). A wide
  photo always shows whole. `lib/zoom.ts` knows the room the controls take, so zooming starts from what's on screen.

## Movement

- Movement explains where something went: a card leaves the way it was thrown and undo brings it back from there, and the shot
  that's kept stays while the next comes in. An open photo in the grid has the next one at its side (`components/Slides.tsx`). It never delays input.
  Whatever is next takes presses at once.
- On photos, animate only transform and opacity. Values that follow a finger live in Motion values or `LiveView`, never in
  React state of a page. Reduced motion is respected by `MotionConfig`, and by `reducedMotion()` for animations started in code.

## For everyone

- What others see happen is told with `say` (`lib/say.ts`), and `photoName` is what a photo is called. When what had the keyboard goes away or gets disabled,
  `land` or `landSoon` (`lib/focus.ts`) says where it goes on. Each page calls `useTitle`. `e2e/access.spec.ts` tests all of this.
- After a tap there's no focus ring (`data-pressed` in `globals.css`), because Safari would show it for focus that a script moved.
