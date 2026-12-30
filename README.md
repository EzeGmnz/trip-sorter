# Trip Sorter

Sort trip photos and videos with someone else, from your Mac or phone.

1. Import from a phone, camera, card, folder, Dropbox, Google Photos or Google Takeout. You can start sorting while the rest comes in.
2. Swipe right for the album, up for the best, down if unsure, left for no.
3. Choose between similar shots.
4. If you like, give the copies a look from a `.cube` file, such as one for DaVinci Resolve. It's under **Look** in the trip.
5. If you like, search in the grid for people, places, days or what photos show, like "tiles", and put what you find together. It gets an album of its own.
6. See what you share as Instagram will show it, in Stories and feed. Move a photo or video in its frame, put several photos in one story or post, and change the order.
7. Finish to create `Album`, and `Share` with `Feed`, `Reels` and `Stories`, as you saw them and in the sizes Instagram takes.
8. Upload the album to Google Photos, then free up the camera.
9. Archive the album and the originals on an external drive, and check them there whenever you like.
10. To free up the Mac, move what's on the drive to the Trash. You can still look through the trip, and bring the photos back later, or import them from the card again.

A trip with places can also become a **Journey**: a map that moves from place to place with the photos of each, as one page that opens without the app and as a
video. It says where you were, so you choose which places and photos go in it and how exact they are.

What gets removed, and only after you confirm it:

- **Copies of rejects** go to the Trash on your Mac.
- **Rejected originals in a folder you linked** can go to the Trash too, if they're on your Mac's own disk. The app lists them apart from the copies. This never touches the ones you kept or haven't decided on.
- **Photos you archived with their originals** can go to the Trash once the app has read them again on the drive, after three confirmations. Originals in a folder you linked only go if you
  turn that on. The drive then has the only original, so make a second backup first.
- **The camera or card** is emptied of everything your Mac has an identical copy of, picks and rejects alike, with the JPEG and sidecar of each RAW. That needs a confirmed album in
  Google Photos and three confirmations. Do it before you move rejects to the Trash, because what's only in the Trash stays on the camera.

Your photos stay on your Mac, except the album you choose to upload and what an AI assistant looks at if you turn that on. If you ask to find the parts of a trip,
your Mac sends Apple the middle of each place, to within about 100 m, to learn its name, and asks Apple for maps of where your photos were taken. No photos go with that. For the map of a
Journey it asks Protomaps and Amazon for areas of about 15 km or more, once you say so.

The app downloads three things, each once and only when you first ask for what needs it: the model for searching from Hugging Face (659 MB), the files for finding people
from GitHub, and a list of towns for the Journey from GeoNames. No photo, place or word you search for goes with that.

The app copies its list of photos and choices to `data/copies` once a day and before an update, and says how to put a copy back if the list ever breaks.

Double-click `start.command` to run it. Phones must be on the same Wi-Fi.
What goes to a phone isn't encrypted, so on Wi-Fi you share with strangers, like in a hotel, run `./start.command here` in Terminal. Then only this Mac can open it.

To sort on a plane, open a trip on the Mac and choose "Take it with you". It shows how to set up a phone, once, with a certificate that can only vouch for this Mac.
After that the phone keeps the trips you take along, and sends your choices when it's back on the Mac's Wi-Fi.

## AI assistants

Claude, Devin and other programs that use MCP can look at your trips and suggest what to keep. Your own choices still decide. It's off until you
turn it on in the app, under **People**, **Assistants**. There you also decide whether they may change things, see what they changed, and turn it off at once.

The photos an assistant looks at go to the AI service it uses, as small copies. So do the names of files, trips and parts, and when photos were taken.
Never exact places, the names of people found in photos, or full paths. An assistant can't empty the Trash, clear a camera, upload, sign in or change people.
This only limits what it does through Trip Sorter: one that can run commands on your Mac, like Claude Code, may be able to open your files without it.

The app has these ready to copy, with the right folders filled in. Here, `/path/to` is where Trip Sorter is, and `/opt/homebrew/bin/uv` is what `which uv` says.

**Claude Code**, in Terminal:

    claude mcp add --scope user trip-sorter -- /opt/homebrew/bin/uv --directory "/path/to/mcp-server" run --frozen --no-dev server.py

**Devin**, in Terminal:

    devin mcp add -s user trip-sorter -- /opt/homebrew/bin/uv --directory "/path/to/mcp-server" run --frozen --no-dev server.py

**Claude Desktop**: open Settings, Developer, Edit Config, and add this. Then quit Claude and open it again.

    {
      "mcpServers": {
        "trip-sorter": {
          "command": "/opt/homebrew/bin/uv",
          "args": ["--directory", "/path/to/mcp-server", "run", "--frozen", "--no-dev", "server.py"]
        }
      }
    }

Trip Sorter has to be running. Then ask something like "Look at my last trip and suggest which of the similar shots to keep".

For development, see [AGENTS.md](AGENTS.md).
