"use client";

import { Page } from "@/components/Page";
import { Empty } from "@/components/States";
import { Button, NextLink } from "@/components/ui";
import { useAway, useTaken } from "@/lib/taken";

/** What shows in place of a page that isn't on this phone while the Mac can't be reached. */
export default function OfflinePage() {
  const here = Object.entries(useTaken()?.trips ?? {}).filter(([, t]) => t.ready);
  const away = useAway();
  return (
    <Page title={away ? "Without your Mac" : "Your Mac is back"} back={{ href: "/", label: "trips" }}>
      <Empty title={away ? "This page needs your Mac" : "Everything works again"}>
        <p className="muted">{away ? "Finishing, searching, maps, turning and comparing photos all happen there. You can sort what's on this phone, and your choices go to your Mac by themselves." : "Go on where you were."}</p>
        {here.map(([id, { name }]) => (
          <NextLink key={id} href={`/trips/${id}/sort`}>
            Sort {name}
          </NextLink>
        ))}
        <Button onClick={() => window.location.reload()}>Try again</Button>
      </Empty>
    </Page>
  );
}
