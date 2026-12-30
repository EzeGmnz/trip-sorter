# Trip Sorter

Sort trip photos and videos with someone else, from your Mac or phone.

**The first time, follow [GUIDE.md](GUIDE.md)**, with a few photos you can lose. It says what to press, how to check that it worked, and what can't be undone.
It also says what to do if something goes wrong.

1. Import from a phone, camera, card, folder, Dropbox, Google Drive, Google Photos or Google Takeout. You can start sorting while the rest comes in.
2. Swipe right for the album, up for the best, down if unsure, left for no.
3. Choose between similar shots.
   If a camera's clock was wrong, choose one photo of it and one from your phone of the same moment, under **Camera clock** in the trip. Its photos then sort where they belong, and the originals stay as they are.
4. If you like, give the copies a look from a `.cube` file, such as one for DaVinci Resolve, or from a Lightroom preset. It's under **Look** in the trip.
   For one photo, open it in the grid or in Stories and feed, and press **Edit** to make it brighter, crop it or straighten it, or **Open in** for Lightroom, Photoshop or Finder. Originals never change.
   Presets go on RAW photos from a Nikon, and need Photoshop on the Mac. The app opens it, and gives it copies only.
5. If you like, search in the grid for people, places, days or what photos show, like "tiles", and put what you find together. It gets an album of its own.
6. See what you share as Instagram will show it, in Stories and feed. Choose which of the photos marked Share go in each. Move a photo or video in its frame, put several photos in one story or post, and change the order.
   **Match a picture** makes the photos and videos in the feed or the stories look more like one you pick: its light, colors, glow and grain. Videos only get the light and colors. Only the copies in `Share` get it.
7. Finish to create `Album`, and `Share` with `Feed`, `Reels` and `Stories`, as you saw them and in the sizes Instagram takes.
8. Archive the album and the originals on an external drive, upload the album to Google Photos, and then free up the card and the Mac.
   A folder in Google Drive that a trip came from can be tidied: what you rejected goes to Drive's trash, and the finished photos go in.

A trip with places can also become a **Journey**: a map that moves from place to place with the photos of each, as one page that opens without the app and as a
video. It says where you were, so you choose which places and photos go in it and how exact they are.

The app only removes something after you confirm it, and GUIDE.md goes through it step by step. One thing isn't in there: if you use a folder where it is instead of copying
it, your rejected **originals** in it can go to the Trash too, and so can archived ones if you turn that on. The app always lists them apart from the copies.

Your photos stay on your Mac, except the album you choose to upload to Google Photos or Google Drive and what an AI assistant looks at if you turn that on. If you ask to find the parts of a trip,
your Mac sends Apple the middle of each place, to within about 100 m, to learn its name, and asks Apple for maps of where your photos were taken. No photos go with that. For the map of a
Journey it asks Protomaps and Amazon for areas of about 15 km or more, once you say so.

The app downloads three kinds of things, each once and only when you first ask for what needs it: the model for searching from Hugging Face (659 MB), the files for finding people
from GitHub, and lists of places for the Journey from GeoNames: one of the world's towns, and one of each country your trip was in. GeoNames can tell which country that is.
No photo, spot or word you search for goes with that.

The app copies its list of photos and choices to `data/copies` once a day and before an update.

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
