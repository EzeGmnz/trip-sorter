"use client";

import { api, type Item } from "@/lib/api";
import { useAction } from "@/lib/hooks";
import { useSession } from "./App";
import { Dialog } from "./Dialog";
import { Button } from "./ui";

const APPS = { lightroom: "Lightroom", photoshop: "Photoshop" };

/** Opens a copy of a photo in an app on the Mac, or shows the original in the Finder there. */
export function OpenIn({ item, onClose }: { item: Item; onClose: () => void }) {
  const { notify } = useSession();
  const { busy, run } = useAction();
  const open = (app: keyof typeof APPS | "files") =>
    void run(async () => {
      const { copy, folder } = await api<{ copy: string | null; folder: string | null }>(`media/${item.id}/open`, { app }, { timeout: 60000 });
      notify(app === "files" ? `Finder shows ${item.file} on your Mac.` : `${copy} is opening in ${APPS[app]} on your Mac. The copy is in ${folder}.`);
      onClose();
    });
  const photo = item.kind === "photo";
  return (
    <Dialog title={photo ? `Open ${item.file}` : `Show ${item.file}`} onClose={onClose}>
      {photo && (
        <>
          <p>Lightroom and Photoshop get a copy as it was taken, without the look, crop and light you chose here. It stays in the trip&apos;s “Edited RAW” folder, and the original never changes.</p>
          <p className="muted">To use your version, finish the trip, then save it as a JPEG over this photo in Album. The app keeps it from then on.</p>
        </>
      )}
      <div className="actions">
        {photo && (
          <>
            <Button disabled={busy} onClick={() => open("lightroom")}>
              Lightroom
            </Button>
            <Button disabled={busy} onClick={() => open("photoshop")}>
              Photoshop
            </Button>
          </>
        )}
        <Button disabled={busy} onClick={() => open("files")}>
          Show in Finder
        </Button>
      </div>
      <Button kind="text" onClick={onClose}>
        Close
      </Button>
    </Dialog>
  );
}
