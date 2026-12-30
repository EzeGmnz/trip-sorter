"""AI assistants, which come in through the MCP server in `mcp-server/`. Off until the owner turns them on.

- `access.py` turns them on and off, and keeps the log of what they changed.
- `look.py` says what they may know. Nothing leaves here that isn't listed there by name.
- `views.py` has their addresses. They're the only ones their token opens, so what isn't there can't be done.

The token is treated as something a careless or tricked program holds. There's no address for the Trash, freeing a camera, uploading,
signing in, pairing, people, the way of reviewing or faces, and it never hears a full path or where exactly a photo was taken.

Good to know:
- A token opens only `/assistant/`. `DeviceMiddleware` refuses it everywhere else, also at addresses added later, and `api()` refuses an assistant that got
  in any other way. To let assistants do something, add an address in `views.py` and a tool in `mcp-server/server.py`. Never check only in the tool.
- Next passes on only `/api` and `/files`, so nobody on the Wi-Fi reaches `/assistant/`. Don't add it there.
- An assistant may stop an import, but never carries on with a phone's that was stopped.
- Assistants hear nothing about looks or how Share is arranged and can't choose them, but a finish they start still follows them.
"""
