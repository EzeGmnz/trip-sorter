"""A trip as a moving map: one page that opens without the app, and a video of the same journey.

`story` says what goes in, `land` fetches the map, `paint` draws it and `make` writes the files. `stage.js` draws every picture of both, so they never differ.

Good to know:
- What the app made in `Journey` is in an `Action` of its own (`kind="journey"`), so finishing and undoing never touch it. An edited file stays, and the
  new one goes next to it.
- `stage.js` draws a moment from its time alone, so the video can ask for any frame and a page can jump. Keep it that way: no state that builds up.
  `story.py` has the same camera, to know which squares it needs (`views_of`). A missing square only looks less sharp, because a larger one stands in for
  it.
- The helper makes the video in WebKit and opens a new page every 15 seconds, because macOS slows one that nobody sees down to almost nothing after half a
  minute.
- The page is shown in the app with `srcDoc`, because no answer of the backend may be put in a frame.
"""
