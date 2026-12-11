import Link from "next/link";

// The official wordmark from sanox.app (public/brand/logo-wordmark.png, 1444×295).
// On the dark theme the indigo letters would vanish, so the mark is drawn in white there.
export function Wordmark({ href = "/", height = 22 }: { href?: string; height?: number }) {
  return (
    <Link href={href} aria-label="SanoX, accueil" className="inline-flex shrink-0 items-center">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/brand/logo-wordmark.png" alt="SanoX" width={Math.round(height * 4.895)} height={height}
        className="block dark:brightness-0 dark:invert" style={{ height, width: "auto" }} />
    </Link>
  );
}
