"use client";

import { useEffect, useState } from "react";
import { api, type Mode } from "@/lib/api";
import { count, number } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { useSession } from "./App";
import { Confirm } from "./Dialog";
import styles from "./ReviewMode.module.css";

const MODES: Record<Mode, { name: string; about: string }> = {
  everyone: { name: "Everyone reviews everything", about: "Each person goes through every photo. The owner's choices make the folders." },
  split: { name: "Split the deck", about: "Each photo needs one person, so it's faster. The first No, Album or Share stands." },
};

type Plan = { mine: number; theirs: number; unsure: number };

/** How the trip is reviewed. Only the owner can change it, and no vote is ever lost by it. */
export function ReviewMode({ trip, mode, reload }: { trip: number; mode: Mode; reload: () => Promise<unknown> }) {
  const { owner, queue, notify } = useSession();
  const [asking, setAsking] = useState<Mode>();
  const { busy, run } = useAction();

  const change = (next: Mode) =>
    run(async () => {
      if (!(await queue.flush())) return notify("Some choices aren't saved yet. Try again in a moment.");
      await api(`trips/${trip}/mode`, { mode: next });
      await reload();
      setAsking(undefined);
    });

  return (
    <section className={styles.mode} aria-labelledby="mode">
      <h2 id="mode" className="display">
        How you review
      </h2>
      {owner ? (
        <div className="list" role="radiogroup" aria-labelledby="mode">
          {(Object.keys(MODES) as Mode[]).map((m) => (
            <button key={m} role="radio" aria-checked={m === mode} onClick={() => m !== mode && setAsking(m)}>
              <span className={styles.dot} />
              <span>
                <strong>{MODES[m].name}</strong>
                <span className="muted small">{MODES[m].about}</span>
              </span>
            </button>
          ))}
        </div>
      ) : (
        <p className="muted small">
          {MODES[mode].name}. {MODES[mode].about}
        </p>
      )}
      {asking && (
        <Confirm
          title={asking === "split" ? "Split the deck?" : "Everyone reviews everything?"}
          confirm={asking === "split" ? "Split the deck" : "Change"}
          busy={busy}
          onConfirm={() => void change(asking)}
          onClose={() => setAsking(undefined)}
        >
          {asking === "split" ? <SplitPlan trip={trip} /> : <p>Your own choices decide again, and each person goes through every photo.</p>}
          <p className="muted">Nobody&apos;s votes are deleted, and you can change this at any time.</p>
        </Confirm>
      )}
    </section>
  );
}

function SplitPlan({ trip }: { trip: number }) {
  const [plan, setPlan] = useState<Plan>();
  useEffect(() => {
    let current = true;
    api<Plan>(`trips/${trip}/mode`).then(
      (p) => current && setPlan(p),
      () => {},
    );
    return () => {
      current = false;
    };
  }, [trip]);
  return (
    <>
      <p>
        {plan ? `It starts from your ${count(plan.mine, "choice")}. ` : "It starts from your choices. "}
        {plan?.theirs ? `${number(plan.theirs)} more ${plan.theirs === 1 ? "comes" : "come"} from someone else, where you haven't chosen.` : "Someone else's only count where you haven't chosen."}
      </p>
      {!!plan?.unsure && (
        <p>
          {count(plan.unsure, "photo")} you marked Not sure {plan.unsure === 1 ? "goes" : "go"} to the other person first.
        </p>
      )}
    </>
  );
}
