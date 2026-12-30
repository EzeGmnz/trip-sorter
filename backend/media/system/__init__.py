"""What the app asks of the computer it runs on. Nothing outside this folder and `helper.py` names a Mac program.

`mac` and `linux` hold the same functions:

    clone(src, dst)       copy a file without using extra space if the disk can. False means it has to be copied the usual way
    rename_new(src, dst)  rename a file, unless something already has that name, in one step that nothing can get in between
    choose(what)          let someone pick a "folder", a "zip", a "look", a folder of "looks" or the file from "google". Returns its path, or nothing
    may_import(path)      whether files can be brought in from there
    drives()              where cards show up
    on_own_disk(path)     whether a file is on the computer's own internal disk. If that can't be told, it isn't
    address()             where phones find the app
    local_name()          what the computer is called on its own network, or nothing
    certify(name, days)   make a certificate for that name, and one that a phone can trust for only that
    open_page(url)        open a page for the person at the computer
    owner_name()          what to call the owner at first
    externals(quick)      disks that are connected now, for `drives.py`. `quick` may answer what was found before, if the same ones are there
    reveal(path)          show something in the Finder to the person at the computer
    edit(app, path)       open a photo in "lightroom" or "photoshop" for the person at the computer. `UserError` when it isn't there
    past_cache(f)         read and write an open file on its disk itself, not in memory. False means that what's read next may come from memory after all
    settle(f)             wait until what was written to an open file is on its disk, and every rename there before it
    in_order(f)           the same, but only that it gets there before anything that's saved after this. Much faster
    photoshop(script)     run a script in Photoshop, starting it if needed, and return what it says. `UserError` when that can't be done, with what to do
    photoshop_runs()      the number of the process if it's open, or None
    close_photoshop()     close it, unless someone is using it

Pictures, video, places, cameras and the Trash go through `helper.py`, which asks `helper.swift` on a Mac and
`linux.stream` anywhere else. Both take the same commands and give the same answers.
"""
import os
import sys

MAC = os.environ.get("SORTER_SYSTEM", sys.platform) == "darwin"

if MAC:
    from .mac import *  # noqa: F403
else:
    from .linux import *  # noqa: F403
