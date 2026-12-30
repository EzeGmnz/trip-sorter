# Where photos can come from

What each service really allows, what is built, and what you need to decide. Checked against each company's documentation on
29 December 2026, and Google Photos again on 30 December. Where that says nothing and I used something else, it says so.

## What works now

| Source | How you use it | Taps |
| --- | --- | --- |
| Phone, over Wi-Fi | Scan a code on the Mac, choose photos | On the Mac 1, on the phone 2 plus choosing |
| Phone, by AirDrop | AirDrop to the Mac, press Add | 1 on the Mac, once the folder is known |
| Phone, by cable | Plug in, press Import | 3 |
| Camera or card | As before | 2 |
| Dropbox, first time | Connect, Allow at Dropbox, folder, Import | 4 for a folder at the top, after a setup of about 5 minutes that's done once |
| Dropbox, later | Folder, Import. "Import again" for the same folder is 1 | 3 |
| Google Drive, first time | Sign in, Allow at Google, My Drive, folder, Import. Or paste the folder's link | 5, after a setup of about 5 minutes that's done once for everything of Google's |
| Google Drive, later | My Drive, folder, Import. "Import again" for the same folder is 1 | 4 |
| Google Photos | Open Google Photos, choose, Done | 4 plus choosing, and 2 more the first time to sign in. After a setup of about 5 minutes that's done once |
| Google Photos' website | Dates or a search, select there, Shift and D, Add | 5, for up to 500 at a time |
| Folder, Google Takeout | As before | Folder the same, Takeout 1 more |

Nothing has been tried with a real Dropbox or Google account or a real phone.

## The interface

`backend/media/sources/`. A source finds files and hands them over. Copying, comparing hashes and leaving out duplicates stay in
`importer.py`, the same for all of them.

| Step | In code | Notes |
| --- | --- | --- |
| Connect | `Cloud.start`, `finish` | OAuth with PKCE, one-time state |
| Browse or pick | `browse`, `attached`, or a window of the Mac | `choose` says which |
| List | `items` | Everything there, with sizes |
| Fetch with resume | `Item.fetch` | Goes on from the last byte, then compares with the service's own sum |
| Already imported | `Item.origin`, `Item.same` | Clouds are compared by content, before downloading |
| Disconnect | `disconnect` | Also tells the service to forget the sign-in |

Each source says what it can do: `account` (sign in first), `link` (use files where they are), `nearby` (only next to the Mac) and
`frees` (may ever be deleted from). Only cards and cameras have `frees`, and a test checks that against `camera.py`.

## Phones that are nearby

| | Wi-Fi, from the browser | AirDrop | Cable |
| --- | --- | --- | --- |
| Built | Yes | Yes, from the folder where the Mac saves it | Was there, 5 gaps fixed |
| iPhone original (HEIC) | Only if you choose Format, Current in the photo picker | With All Photos Data on | Yes, now. Before, it asked for nothing and Apple's default is a converted copy |
| Location | iPhone: yes, if Include Location is on. Android: no | With All Photos Data on | Yes |
| Live Photo video | No, a browser gets one file for each photo | With All Photos Data on | Yes, as a second file |
| Originals only in iCloud | Yes, the iPhone downloads them first (not in the documentation, please try) | Yes | No |
| Android | Yes | Only some new phones | If the phone offers PTP |
| App hosted online | **Yes**, from anywhere | **No** | **No** |

AirDrop and a cable need a Mac next to the phone. Online, the app hides them, and cameras and cards too.

**Wi-Fi.** The code lets a phone add to one trip for 12 hours. It can't see photos, vote or do anything else, and nobody needs to pair.
If the owner stops the import, the phone waits until they press Import again or a phone scans a new code. Files go in 4 MB pieces, each with its sum. If the screen locks or Wi-Fi drops, it waits and goes on. If the browser closes the page, the
person chooses the same photos again and only what's missing is sent. A page on plain HTTP can't keep the screen on or send in the
background ([wake lock](https://developer.mozilla.org/en-US/docs/Web/API/Screen_Wake_Lock_API) needs HTTPS). Online, it keeps the screen on.

- Safari asks iOS for a "compatible" copy unless the person changes it ([WebKit source](https://github.com/WebKit/WebKit/blob/main/Source/WebKit/UIProcess/ios/forms/WKFileUploadPanel.mm)).
  A page can't change that. [One test on iOS 27](https://scannertechs.com/blog/iphone-upload-heic-as-jpg/) found the picker remembers Current. The page explains this before choosing.
- Android removes the location from photos for apps without a permission ([Android](https://developer.android.com/training/data-storage/shared/media)), and
  people report that browsers don't ask for it ([bug report](https://github.com/josephfrazier/reported-web/issues/751)).
- After sending, the phone and the add page say how many photos have no location, came as JPEG, or are Live Photos without their video.
  "Came as JPEG" is a maybe: an iPhone set to Most Compatible takes JPEGs itself.

**AirDrop.** An app can send with it ([Apple](https://developer.apple.com/documentation/appkit/nssharingservice/name/sendviaairdrop)), but I found no way to receive. A Mac
[may save what arrives in Downloads](https://support.apple.com/guide/mac-help/mh35868/mac). So you say once which folder it is, and the app offers what AirDrop
put there. It tells by the note macOS leaves on each file, which Apple doesn't document. It never moves, renames or deletes anything there.
[All Photos Data](https://support.apple.com/guide/iphone/share-photos-and-videos-iphf28f17237/ios) sends the original file.

**Cable.** Fixed: it asks for originals, says when the phone is locked, waits longer for phones with many photos, says that originals only in iCloud
[can't be imported](https://support.apple.com/en-us/102302), and explains PTP when an Android phone shows nothing. Google's help
[describes USB for Windows and Chromebooks](https://support.google.com/android/answer/9064445), not for a Mac.

Asking for originals also closes a risk. The app used to get a converted copy and compare the phone's converted copy with it, so freeing the phone could
have deleted a HEIC the Mac never had. A phone imported before this won't match now, so nothing on it can be freed until it's imported again.

### Please try with your phones

1. iPhone over Wi-Fi with the usual settings, then with Format on Current. Does the second arrive as HEIC, with its place?
2. Send 50 photos and a long video. Lock the screen halfway, wait a minute, unlock.
3. Turn Wi-Fi off and on during a video. Then close Safari, open the link again and choose the same ones.
4. Choose the same HEIC photo twice with the usual settings. If iOS converts it differently each time, it's added twice.
5. AirDrop 3 Live Photos with All Photos Data on. Does the add page offer them, and do they show as Live Photos?
6. iPhone by cable: locked, then unlocked and trusted. Do photos arrive as HEIC, and Live Photos whole?
7. Android over Wi-Fi, and by cable with PTP.
8. The first time the app looks in Downloads, macOS should ask for permission. Does it?

## Clouds

| | Dropbox | Google Drive | OneDrive | Google Photos | iCloud Photos |
| --- | --- | --- | --- | --- | --- |
| Possible | **Built** | **Built**, for you alone | Yes | **Built**: only what you pick, and not originals | **Not online** |
| Sign-in | OAuth and PKCE | The app's own Google sign-in, one more that only reads | OAuth | The app's own Google sign-in, then Google's picker | None for the web |
| Folders | Yes | Yes, with a restricted permission | Yes | No, up to 2,000 items at a time | No |
| Original files | Yes | Yes | Yes | Photos: not promised. Videos: no | Should be, on a Mac |
| Location and dates | Kept | Kept | Kept | Location removed, dates kept | Should be, on a Mac |
| Resume | Yes | Yes | Yes | Not documented, so a file starts over | Not needed |
| Check of the content | Yes | Yes | Yes | No | No |
| Review, only you | None | None in Personal mode | None found | None in Personal mode | None |
| Review, for others | At 50 people | Verification and a security assessment | Verified publisher for work accounts | Verification | Not possible |
| Cost | Free | Free | Free, but needs an Azure account | Free | Free |

**Dropbox.** [OAuth](https://docs.dropboxapi.com/dropbox-api/docs/oauth), [ranges](https://docs.dropboxapi.com/dropbox-api/docs/technical-reference/request-response-formats),
[content hash](https://docs.dropboxapi.com/dropbox-api/docs/technical-reference/content-hash), [app review](https://docs.dropboxapi.com/dropbox-api/docs/developer-resources/developer-guide).
A new app works with your own account, and for up to 500 people once you allow more. At 50 people you have two weeks to get approved. Some Business plans have a
[monthly limit](https://docs.dropboxapi.com/dropbox-api/docs/technical-reference/data-transport-limit). Team folders aren't shown yet. You get exactly what's stored,
so check whether the Dropbox app on your phone converts photos when it uploads them.

**Google Drive.** Reading folders needs [`drive.readonly`](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), which is restricted. Storing that data on a server needs a security assessment, and Google
lists which kinds of apps may ask. The simple permission, `drive.file`, only covers files picked one by one: people report that
[picking a folder doesn't include what's in it](https://www.eghuro.cz/posts/google-drive-file-picker-folder-empty-list/). For you alone, [Personal mode](https://support.google.com/cloud/answer/15549945) needs no review.
[Downloads can resume](https://developers.google.com/workspace/drive/api/guides/manage-downloads) and files have [a SHA-256](https://developers.google.com/workspace/drive/api/reference/rest/v3/files).
[Limits](https://developers.google.com/workspace/drive/api/guides/limits) are far above what a trip needs. More in "Google Drive in detail" below.

**OneDrive.** [`Files.Read`](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0) is enough, and downloads can resume. [Files have hashes](https://learn.microsoft.com/en-us/graph/api/resources/onedrive?view=graph-rest-1.0).
Registering an app [needs an Azure account with a subscription](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app). Many work accounts can't agree to an app without a
[verified publisher](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview).

**Google Photos.** Apps [lost access to whole libraries in March 2025](https://developers.google.com/photos/support/updates). The [Picker](https://developers.google.com/photos/picker/guides/get-started-picker) opens Google Photos, where you search and
tap photos. It has no albums to choose, only a search for them, and [2,000 items at most](https://developers.google.com/photos/picker/reference/rest/v1/sessions). What comes back has
[no location, and videos are converted](https://developers.google.com/photos/picker/guides/media-items). Takeout stays the only way to get everything. More in "Google Photos in detail" below.

**iCloud Photos.** I found no way for a website to read it in Apple's documentation. Projects that do it copy how icloud.com signs in, which means handling an Apple password and breaks without
warning. I advise against it. On the Mac, an app can ask to read the Photos library with [PhotoKit](https://developer.apple.com/documentation/photokit/delivering-an-enhanced-privacy-experience-in-your-photos-app), and
[iCloud keeps originals](https://support.apple.com/en-us/108782). I haven't tried how the app's small helper would ask for that permission.

## What to build next

By how useful it is for the work it takes:

1. **Phone over Wi-Fi** and **Dropbox**. Done.
2. **Photos library on the Mac.** Everything from an iPhone with iCloud Photos, whole and without a cable. Only on a Mac. Medium work, and the most useful one left.
3. **Google Drive, for you alone.** Done. Not for other people because of the assessment.
4. **OneDrive.** Also small, but only worth it if one of you uses it.
5. **Google Photos Picker.** Done. It loses location and video quality, so only for photos nobody has another way.
6. iCloud online: no.

Showing Dropbox team folders would help more than another service.

## Google Drive in detail

What Google says, on 30 December 2026:

- **Permission.** To import only [`drive.readonly`](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), which sees everything in Drive and can change nothing. There's no permission for one folder. Tidying needs `drive`, which may change everything, so it's a sign-in of its own that's only asked for on Finish. Rule 13 in `AGENTS.md` says what the app does with it.
- **How long a sign-in lasts.** In [Personal mode](https://support.google.com/cloud/answer/15549945) it doesn't end after 7 days and there's no warning, but only the account that made the project can sign in. An older project in Testing signs out after 7 days and
  only lets in its test users. One in production shows a warning, because Google hasn't checked it. A sign-in also ends when it's [not used for 6 months](https://developers.google.com/identity/protocols/oauth2).
- **Four sign-ins, one project.** Uploading, choosing in Google Photos, reading Drive and tidying it each have their own. Google takes back all of them at once, so Disconnect only forgets one here while another is connected.
- **What's left out, and said so:** shortcuts, because what they lead to is in another folder, Google's own documents, files that may not be downloaded, and folders that Trip Sorter made there. Of two photos with one name both come in, but notes on edits next to them don't.
- **A RAW and its JPEG** count as one photo once Google knows when and with which camera both were taken. It works that out some time after they're uploaded, and until then both show.
- **Drive's trash.** Google deletes [what's in there after 30 days](https://developers.google.com/workspace/drive/api/guides/delete), and it counts toward the storage until then. In My Drive only a file's owner can move it there.
- **Checks.** Google gives [a SHA-256](https://developers.google.com/workspace/drive/api/reference/rest/v3/files) "if available", and otherwise the MD5 is used. A file without either is left out.

Only a real account can show: whether RAW files get a time and camera, whether every file has a SHA-256, whether downloads get redirected (the app doesn't follow one), and whether a folder that somebody shared with a link has to be opened in Drive once before an app sees what's in it.

## Google Photos in detail

What Google says, on 30 December 2026:

- **Permission.** Only [`photospicker.mediaitems.readonly`](https://developers.google.com/photos/overview/authorization). Google doesn't say there whether it's sensitive or restricted. [Somebody's app that asks only for it](https://discuss.google.dev/t/how-can-developers-follow-up-on-a-google-photos-picker-oauth-review-before-the-first-email/423994)
  is being reviewed, so count on a review for an app that other people use. In [Personal mode](https://support.google.com/cloud/answer/15549945) it makes no difference: no review, no warning and no end after 7 days, but only for the account that made the project.
  A project of the older kind signs out after 7 days while it's in Testing, and can't be changed to Personal. In production it shows a warning if Google calls the permission sensitive.
- **One project for both.** Uploading and choosing use the same project and the same file. For desktop apps, Google [doesn't add permissions to an earlier sign-in](https://developers.google.com/identity/protocols/oauth2/native-app),
  so choosing has a second one that can do nothing else. Taking one back at Google takes back both. So Disconnect here only forgets it while uploading is connected, and disconnecting uploading ends this one too.
- **Choosing.** [2,000 items at a time](https://developers.google.com/photos/picker/reference/rest/v1/sessions). Google says how often to ask whether you're done, and when to give up. It says when a choice ends but not how long that is, so the app uses the time it gets.
- **Downloads.** [Addresses last 60 minutes](https://developers.google.com/photos/picker/guides/media-items). The app asks for new ones after 40, or when one is refused. Google gives no size, sum or way to go on halfway. So the app takes the length of each answer,
  starts a file over when less arrives, and compares the copy on the disk with what arrived. A file that Google itself sends wrong can't be told.
- **Photos** keep everything but the place. **Videos** are "high quality" conversions. If a converted video says another day than Google does, Google's date counts. A photo without a date gets Google's, in the time of the Mac, like from Takeout.
- **Live Photos** come as a photo. Google describes how to get the video of one, but not how to tell which photos have one.

What happens next to photos that are here already: exactly the same bytes are left out. Google's copy usually has other bytes, because the place is gone, so it comes in next to yours. The app counts those with the same name, camera and second and says so, and never picks one.
It doesn't count videos. A photo you chose before is known by its ID and isn't fetched again, also if you edited it at Google since. Nothing from Google counts for freeing a camera.

Going back the other way: [an app can only put what it uploaded itself in an album](https://developers.google.com/photos/library/reference/rest/v1/albums/batchAddMediaItems). So photos from here aren't in the trip's album, and the Finish page shows which ones to add
[in Google Photos yourself](https://support.google.com/photos/answer/6128849). The app can't see what you add there, so it never takes it out either. Uploading them again would usually make second copies, because what Google hands out has no location.

**From its website.** The add page opens Google Photos at the days of the trip, other days, or a search, and finds the zip that's downloaded there (`sources/downloads.py`). It needs no setup. `after:` and `before:` in the search,
Shift and D, and 500 at a time are what [others](https://www.androidpolice.com/google-photos-search-date-lost-images/) [report](https://www.androidauthority.com/p-3547199): Google's help doesn't say. Not tried with a real account: whether the days themselves count
(the app asks for one more on each side), and whether places, original videos and Live Photos survive. The owner does the clicking. Google's [robots.txt](https://photos.google.com/robots.txt) closes search to programs, so nothing here should open that by itself.

**From a phone** choosing works too, if the phone is signed in to the same Google account. Signing in the first time has to be on the Mac.

Only a real account can show: whether HEIC and RAW come as they are, whether two downloads of one photo are the same bytes, whether converted videos keep their date and how large they are, how long a choice lasts, whether downloads get redirected (the app follows one only within
`googleusercontent.com`), whether an expired address answers 403, what `/autoclose` does in Safari, and whether the Google Photos app on a phone opens the page.

## Setting up Google Photos

The add page shows these steps. If uploading works already, only step 3 is left.

1. Open [Google's setup for personal use](https://console.cloud.google.com/auth/overview/personal), signed in to the account that has your photos.
2. Choose Desktop app, continue, and choose Download JSON.
3. For the same project, turn on the [Google Photos Picker API](https://console.cloud.google.com/apis/library/photospicker.googleapis.com). It isn't the "Google Picker API", which is for Drive.
4. Choose the file in Trip Sorter and sign in.

Online this doesn't work: Google sends people back to a desktop app only on their own computer. A website needs another kind of client and a review.

## Setting up Google Drive

The same project and file as for Google Photos. If either works already, only turn on the [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com) for that project and sign in. There's no address to add: a desktop app doesn't need one.

## Setting up Dropbox

The add page shows these steps too. I haven't created an app or signed in anywhere.

1. Open [dropbox.com/developers/apps/create](https://www.dropbox.com/developers/apps/create).
2. Choose Scoped access, then Full Dropbox, and give it a name.
3. Under Permissions, turn on `files.metadata.read` and `files.content.read`, and save. Leave everything that says write off.
4. Under Settings, add the redirect address `http://localhost:3000/api/sources/dropbox/callback`. Leave Allow public clients on.
5. Copy the App key, not the secret, and paste it in Trip Sorter.

Online, add `https://<address>/api/sources/dropbox/callback` too, and set `SORTER_ADDRESS` and `SORTER_DROPBOX_KEY`.

## Your decisions

1. **Dropbox access.** I suggest Full Dropbox with read permissions. App folder is narrower, but then photos have to be moved into one folder first.
2. **AirDrop copies.** The trip gets its own copies, because Downloads gets emptied. Using them in place would save space, but deleting them there would lose them from the trip. Keep copying?
3. **Who can send from a phone.** Anyone who scans the code, for 12 hours, without a name. Is that right, or only people you've paired?
4. **The Dropbox key.** It isn't secret, so it could be part of the app and nobody would set it up again. Only worth it if other people install the app.
5. **Safety rule 11** names Google and device tokens. I suggest adding "and cloud sign-ins". The code already treats them that way. I didn't change any rule.

## Online

Dropbox and sending from a phone work the same on a server. Before that:

- Sign-ins are one file for the whole app. With several owners each needs their own, encrypted. `load` and `store` are the only two functions to change.
- What a phone sends waits in the data folder, so that has to be on a disk that stays.
- Whatever sits in front of the app has to let requests of 4 MB through.
