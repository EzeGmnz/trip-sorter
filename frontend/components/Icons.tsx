import type { Choice } from "@/lib/api";

const Icon = ({ d, fill }: { d: string; fill?: boolean }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill={fill ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);

const CHOICE_PATHS: Record<Choice, string> = {
  reject: "M6 6l12 12M18 6L6 18",
  maybe: "M8.5 9a3.5 3.5 0 1 1 5.6 2.8c-1.3 1-2.1 1.6-2.1 3.2M12 19v.01",
  share: "M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.8l5.9-.8z",
  album: "M5 12.5l4.5 4.5L19 7.5",
};

export const ChoiceIcon = ({ choice }: { choice: Choice }) => <Icon d={CHOICE_PATHS[choice]} fill={choice === "share"} />;
export const CloseIcon = () => <Icon d={CHOICE_PATHS.reject} />;
export const CheckIcon = () => <Icon d={CHOICE_PATHS.album} />;
export const BackIcon = () => <Icon d="M15 5l-7 7 7 7" />;
export const NextIcon = () => <Icon d="M9 5l7 7-7 7" />;
export const UndoIcon = () => <Icon d="M8 5L4 9l4 4M4 9h10a5 5 0 0 1 0 10h-3" />;
export const RotateIcon = () => <Icon d="M19 12a7 7 0 1 1-2.5-5.4M17 3v4h-4" />;
export const RotateLeftIcon = () => <Icon d="M5 12a7 7 0 1 0 2.5-5.4M7 3v4h4" />;
export const SmallerIcon = () => <Icon d="M6 12h12" />;
export const LargerIcon = () => <Icon d="M12 6v12M6 12h12" />;
export const WholeIcon = () => <Icon d="M4 4h16v16H4zM4 8.5h16M4 15.5h16" />;
export const ZoomIcon = () => <Icon d="M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l4.5 4.5M11 8v6M8 11h6" />;
export const FilterIcon = () => <Icon d="M4 7h16M7 12h10M10 17h4" />;
export const PlayIcon = () => <Icon d="M8 5l11 7-11 7z" fill />;
export const SoundIcon = ({ on }: { on: boolean }) => <Icon d={`M4 9.5v5h3.5L12 18V6L7.5 9.5z${on ? "M15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" : "M16 10l4 4M20 10l-4 4"}`} />;
