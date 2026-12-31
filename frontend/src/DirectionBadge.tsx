import type { DirectionLetter } from "./routeApi";

type DirectionBadgeProps = {
  letter: DirectionLetter;
};

// Solid for F and outlined for T, so they differ by more than the letter.
export function DirectionBadge({ letter }: DirectionBadgeProps) {
  return (
    <span
      className={`direction-badge direction-badge-${letter.toLowerCase()}`}
      role="img"
      aria-label={`Direction ${letter}`}
    >
      <strong>{letter}</strong>
    </span>
  );
}
