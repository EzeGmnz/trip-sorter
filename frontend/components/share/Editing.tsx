"use client";

import { count } from "@/lib/format";
import { Button, Message } from "../ui";
import { useShown } from "./Frame";

/** Says when Photoshop is still putting presets on what's shown, or why it can't. */
export function Editing() {
  const { presets } = useShown();
  if (presets?.error)
    return (
      <Message role="status" actions={<Button onClick={presets.again}>Try again</Button>}>
        <p>Some photos show without their Lightroom preset. {presets.error}</p>
      </Message>
    );
  if (!presets?.asked) return null;
  // It stays when it's done, or everything below would jump.
  return (
    <p className="muted small" role="status">
      {presets.left ? `Photoshop is still editing ${count(presets.left, "photo")}.` : "Photoshop is done. These have their preset now."}
    </p>
  );
}
