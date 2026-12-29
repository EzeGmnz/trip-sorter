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
export const DownloadIcon = () => <Icon d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14" />;
export const SmallerIcon = () => <Icon d="M6 12h12" />;
export const LargerIcon = () => <Icon d="M12 6v12M6 12h12" />;
export const SelectIcon = () => <Icon d="M4.5 4.5h15v15h-15zM8.5 12.2l2.4 2.4 4.6-4.8" />;
export const SearchIcon = () => <Icon d="M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l4.5 4.5" />;
export const ZoomIcon = () => <Icon d="M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l4.5 4.5M11 8v6M8 11h6" />;
/** A tall photo that fills the screen, and one that shows whole. */
export const FillIcon = () => <Icon d="M7 3.5h10v17H7zM12 7v3.5M12 17v-3.5M10.5 8.5L12 7l1.5 1.5M10.5 15.5L12 17l1.5-1.5" />;
export const FitIcon = () => <Icon d="M7 3.5h10v17H7zM7 8h10M7 16h10" />;
export const LoupeIcon = () => <Icon d="M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 9v6M9 12h6" />;
export const PlusIcon = LargerIcon;
export const PlaceIcon = () => <Icon d="M12 21c4-4.5 6.5-7.6 6.5-11a6.5 6.5 0 0 0-13 0c0 3.4 2.5 6.5 6.5 11zM12 12.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z" />;
export const TripIcon = () => <Icon d="M4 7.5h16v12H4zM9 7.5V5h6v2.5" />;
export const SimilarIcon = () => <Icon d="M4 8.5h11.5V20H4zM8.5 8.5V4H20v11.5h-4.5" />;
export const CardsIcon = () => <Icon d="M7 4h10v16H7zM3.5 7v10M20.5 7v10" />;
export const GridIcon = () => <Icon d="M4.5 4.5h6v6h-6zM13.5 4.5h6v6h-6zM4.5 13.5h6v6h-6zM13.5 13.5h6v6h-6z" />;
export const FinishIcon = () => <Icon d="M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM8.5 12.2l2.4 2.4 4.6-4.8" />;
export const FilterIcon = () => <Icon d="M4 7h16M7 12h10M10 17h4" />;
export const PlayIcon = () => <Icon d="M8 5l11 7-11 7z" fill />;
export const PauseIcon = () => <Icon d="M8.5 5.5v13M15.5 5.5v13" />;
export const SwapIcon = () => <Icon d="M4 9h15M15.5 5.5L19 9M20 15H5M8.5 18.5L5 15" />;
/** More than one picture in a post. */
export const SeveralIcon = () => <Icon d="M4.5 8.5h11v11h-11zM8.5 5h11v11" />;
export const SoundIcon = ({ on }: { on: boolean }) => <Icon d={`M4 9.5v5h3.5L12 18V6L7.5 9.5z${on ? "M15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" : "M16 10l4 4M20 10l-4 4"}`} />;
