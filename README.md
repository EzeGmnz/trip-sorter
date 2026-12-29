# Trip Sorter

Sort trip photos and videos with someone else, from your Mac or phone.

1. Import from a phone, camera, card, folder, Dropbox or Google Takeout.
2. Swipe right for the album, up for the best, down if unsure, left for no.
3. Choose between similar shots.
4. If you like, give the copies a look from a `.cube` file, such as one for DaVinci Resolve. It's under **Look** in the trip.
5. See what you share as Instagram will show it, in Stories and feed. Move a photo or video in its frame, put several photos in one story or post, and change the order.
6. Finish to create `Album`, and `Share` with `Feed`, `Reels` and `Stories`, as you saw them and in the sizes Instagram takes.
7. Upload the album to Google Photos, then free up the camera.

Your photos stay on your Mac, except the album you choose to upload and what an AI assistant looks at if you turn that on. If you ask to find the parts of a trip,
your Mac sends Apple the middle of each place, to within about 100 m, to learn its name, and asks Apple for maps of where your photos were taken. No photos go with that.

Double-click `start.command` to run it. Phones must be on the same Wi-Fi.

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
