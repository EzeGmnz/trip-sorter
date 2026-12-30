# Your first real trip

Do this once with about 10 photos you can lose, before a trip that matters. Take them on an empty card the way you always shoot, with a short video too.
Importing takes everything that's on the card, so don't use one that still has other photos.

**Bold** is a button or page in the app, called exactly that. _Slanted_ is what the app says.

You need the Mac, the card, an external drive and your phone, all at home. If the Mac asks whether Terminal may use a removable volume, Downloads or
the network, allow it.

## Bring in and sort

1. Double-click `start.command`. The app opens in the browser. Leave the window with the text open: closing it stops the app.
2. Press **Add a trip** and name it, like "Test 1". Its folder gets that name.
3. Press **On a camera or card**, then **Import** next to the card. *Check:* it says _Added_ and as many items as you took photos and videos. A RAW and its JPEG
   are one item.
4. On the same page press **On a phone**. Scan the code with the phone and choose 3 photos there. *Check:* the phone says _added to the trip_.
5. Press **Start sorting**. Right is Album, up is Share, down is Not sure, left is No. Give at least one of each. **Undo** takes the last one back.
6. Choose between shots that look alike in **Similar**, and decide in **Compare** what you weren't sure of. What stays Not sure goes in no album and not on the drive.

## 1. Finish

1. Open **Finish** and press **Finish trip**. Nothing is deleted. **Undo finish**, under **Change or undo**, takes it back.
2. *Check:* press **Show in Finder**. `Album` has what you kept, `Share` what's for Instagram, `Rejects` what you said no to, and `Originals` the rest as it came from
   the camera. Open two photos in `Originals`. The originals of videos are in `Videos/02 Trips`, next to `Photos`.

> Stop if it lists a problem with a file. Everything after this counts on these folders.

## 2. Archive

1. Connect the drive. It shows up by itself under _Archive on a drive_. Leave **Album and originals** on, and press **Archive on** with the drive's name.
2. *Check:* press **Check the archive**. It has to say _Every file was as it should be_. Then open two photos on the drive.

> Stop if it says something is missing, different or not copied yet. Press **Archive on** again. If that doesn't help, use another drive.

## 3. Free the card

> **This can't be undone.** What's deleted from the card isn't in any Trash. After this, the photos you said no to or weren't sure of are only on the Mac, because the
> drive has just the ones you kept.

1. Under _Google Photos_ press **Upload album**. The first time, it shows how to set up Google, in about 5 minutes. *Check:* it says _Album confirmed in Google Photos_,
   with all of the files. Press **Open the album** and look.
2. Connect the card and press **Check the camera or card**. This deletes nothing. *Check:* the number of files is how many photos and videos Finder counts in the card's
   `DCIM` folder. Here a RAW and its JPEG are two. If it's lower, the others stay on the card.
3. Press **Delete from camera or card**. It asks three times, and the last time you type the trip's name.
4. *Check:* the photos are gone from `DCIM`, and the ones in `Originals` still open.

> Stop if it says that photos _didn't match or couldn't be found_. They stay on the card. Find out why before you delete the rest.

## 4. Remove from the Mac

> **This can't be undone once you empty the Trash.** Until then everything is still in there. After that, the photos you said no to are gone everywhere, and
> the drive has the only originals of the others: Google only gets JPEGs of your RAW files. For a trip that matters, first copy its folder to a second drive.

1. Look through `Rejects` once more. Then, under _Space_, press **Move rejects to Trash**. The app won't add them to this trip again. Never do this before the card is free:
   what's only in the Trash stays on the card.
2. Under _Archive on a drive_ open **Free up this Mac** and press **Check what can go**. This moves nothing. It also lists what stays here, and why.
3. Press **Move to the Trash**. It asks three times. *Check:* it says how many files are _only on_ the drive now, and the trip still shows every photo you kept.
4. Press **Bring back to this Mac**. *Check:* two photos in `Originals` open.

> Stop here the first time. Empty the Trash another day, once you've looked at everything again.

## What nobody has tried yet

The app was only tested with made-up photos, disk images, and stand-ins for the Trash, phones, cameras and Google. Use photos you can lose, in this order.

| Try | It works if | Worked or didn't |
| --- | --- | --- |
| Your card | Every photo and video comes in, and **Check the camera or card** finds all of them | |
| iPhone over Wi-Fi | Photos are upright and have their date and place | |
| iPhone with AirDrop | The same, and a Live Photo still moves and is one item | |
| iPhone with a cable | The same. Unlock it and tap Trust first | |
| Your drive. Its format is in Finder, Get Info | **Check the archive** finds every file. APFS and exFAT are fine, FAT32 takes no file over 4 GB, NTFS doesn't work | |
| The Mac's Trash | Put Back in Finder brings a photo you said no to back to `Rejects` | |
| Google Photos | The album has every photo, and the video plays | |
| A folder in Google Drive, with 10 copies of photos | They come in with their dates. After finishing, **See what can go** lists just the ones you said no to, they go to Drive's trash, and they come back from there | |
| Instagram | AirDrop a file from `Share/Feed` and one from `Share/Stories` to the phone. In Instagram's preview nothing is cut off. You don't have to post them | |
| Camera with a USB cable, last | It comes in like the card, and can be freed the same way | |
| Later: **Take it with you** | In airplane mode the app opens from the Home Screen, and your choices arrive when you're home | |
| Later: **In Google Photos** | Signing in comes back to the app, and **Upload album** still works after it | |

## If something goes wrong

None of these loses a photo. You can also close the app in the middle of anything: it puts things in order the next time.

| What you see | What to do |
| --- | --- |
| The phone doesn't open the page, or says _Can't reach the Mac_ | Wake the Mac, and put both on the same Wi-Fi, not a guest one. If the Mac's firewall asks about `node`, allow it. Sending goes on by itself |
| _Nothing found. Check the cable_ | Is the card in Finder? Then let Terminal use removable volumes, in System Settings, Privacy & Security, Files and Folders. Press **Look again** |
| The card or drive _was disconnected_ | Connect it and press the same button again. It goes on with what's missing |
| _The album isn't confirmed until_, or _Your Google sign-in has expired_ | Google can take a while with videos: press **Check again** later. Or press **Sign in to Google**, then **Upload again**. Until it's confirmed the card stays locked |
| `start.command` says a port _is already in use_ | The app is already open, at http://localhost:3000 |

### The app doesn't start

Your photos are ordinary files. Next to the `trip-sorter` folder, look in `Photos/02 Trips` and `Videos/02 Trips`, in the trip's `Originals` or `Video/Media`. On the
drive they're in `Trip archive`.

If it says its _list of photos and choices is damaged_, the photos are fine. It names a good copy from `trip-sorter/data/copies` and has five steps to put that
back in Finder. Keep the damaged one too. What you chose after that copy, a day at most if you use the app daily, has to be chosen again.

### This Mac has no backup

Get a drive just for that, at least as large as the Mac's disk, and add it in System Settings, General, Time Machine. The Mac may erase it, and the app doesn't archive
on it, so don't use the one with your trips.

## Once this works

- **Take it with you**: sort without Wi-Fi, like on a plane.
- **In Google Photos**: add older photos from there. They aren't uploaded again. After uploading the album, the Finish page shows which ones to add to it yourself.
- **People**: let someone else sort too.
- **Look**: give the copies the colors of a `.cube` file, or a Lightroom preset if you have Photoshop.
- **Edit**, on an open photo in the grid or in Stories and feed: brightness, contrast, a curve, cropping and straightening. The copies get it, and you can take it back at any time.
- **Match a picture**, in Stories and feed: pick a photo of the trip or any picture, and the feed or the stories get its light and colors. See it on your photos, set **Strength**, **Glow** and **Grain**, then press **Use it for the feed** or **Use it for the stories**. To leave one as it is, press it there, or open it and press **Match**. Videos get the light and colors, but no glow or grain, and their copies aren't HDR then. Album and Google Photos stay as they are.
- **Open in**, next to it: a copy opens in Lightroom or Photoshop. What you do there doesn't come back by itself. Finish the trip, then save it as a JPEG over the photo in `Album`.
- **Find the places and activities**: an album for each part of the trip, and search by them in **Grid**.
- **People in photos**: find photos by who's in them.
- **Journey**: a moving map of the trip.
