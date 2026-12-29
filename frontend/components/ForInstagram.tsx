"use client";

import { api, type InstagramPlan } from "@/lib/api";
import { duration } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { Store } from "@/lib/store";
import { Segmented } from "./ui";
import styles from "./ForInstagram.module.css";

const stores = new Map<number, Store<InstagramPlan>>();
export const instagramStore = (trip: number) => {
  if (!stores.has(trip)) stores.set(trip, new Store(() => api<InstagramPlan>(`trips/${trip}/instagram`)));
  return stores.get(trip)!;
};

const size = ([w, h]: [number, number]) => `${w} × ${h}`;

/** The few things the owner decides about videos for Instagram, when there are any. */
export function ForInstagram({ trip, plan, hdr, onHdr }: { trip: number; plan: InstagramPlan; hdr: boolean; onHdr: (hdr: boolean) => void }) {
  const { run } = useAction();
  const some = plan.clips.some((c) => c.can_hdr);
  const largest = plan.clips.reduce<[number, number]>((most, c) => (c.size[0] > most[0] ? c.size : most), [0, 0]);
  const made = [plan.photos > 0 && `Feed ${size(plan.feed)}, Stories ${size(plan.story)}`, plan.clips.length > 0 && `Reels and video stories ${size(largest)}${some && hdr ? ", HDR" : ""}`].filter(Boolean).join(". ");
  const speed = (id: number, slow: boolean) => run(async () => instagramStore(trip).set({ data: await api<InstagramPlan>(`trips/${trip}/instagram`, { id, slow }) }));
  // The sizes are always right by themselves, so without anything to decide there's nothing to say.
  if (!some && !plan.clips.some((c) => c.fast || c.says.length > 0)) return null;
  return (
    <section className={styles.instagram} aria-label="For Instagram">
      <h3>For Instagram</h3>
      <p>{made}.</p>
      {some && (
        <>
          <Segmented
            label="Colors of HDR videos"
            options={[
              { value: "hdr", label: "Keep HDR" },
              { value: "plain", label: "Normal colors" },
            ]}
            value={hdr ? "hdr" : "plain"}
            onChange={(value) => onHdr(value === "hdr")}
          />
          <p className="muted small">HDR is brighter on phones that show it, so next to other videos it can look uneven.</p>
        </>
      )}
      {plan.clips.some((c) => c.fast || c.says.length > 0) && (
        <ul className="list">
          {plan.clips
            .filter((c) => c.fast || c.says.length > 0)
            .map((c) => (
              <li key={c.id}>
                <p>
                  <strong>{c.file}</strong> <span className="muted">{duration(c.seconds)}</span>
                  {c.says.length > 0 && <span className="small"> It {c.says.join(", and it ")}.</span>}
                </p>
                {c.fast && (
                  <Segmented
                    label={`Speed of ${c.file}`}
                    options={[
                      { value: "normal", label: "Normal speed" },
                      { value: "slow", label: "Slow motion" },
                    ]}
                    value={c.slow ? "slow" : "normal"}
                    onChange={(value) => void speed(c.id, value === "slow")}
                  />
                )}
              </li>
            ))}
        </ul>
      )}
    </section>
  );
}
