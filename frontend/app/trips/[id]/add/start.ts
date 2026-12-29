import type { SourceKind } from "@/lib/api";

/** What to import. `only` is one delivery from AirDrop, and `again` a source that was added before. */
export type Import = { kind: SourceKind; location: string; label?: string; managed?: boolean; only?: [number, number] } | { again: number };
/** Starts it and closes whatever dialog it was chosen in. */
export type Start = (source: Import) => void;
