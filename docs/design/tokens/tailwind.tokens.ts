/**
 * fpl-intel v2 design tokens (D1) as a Tailwind theme extension.
 *
 * Same values as ./tokens.css; keep the two in sync (the spec, section 11, lists the check).
 * Design artefact only: nothing is installed. When the v2 app is built:
 *   - Tailwind v3:  import { themeExtension, motionPlugin } from "./tailwind.tokens";
 *                   export default { theme: { extend: themeExtension }, plugins: [motionPlugin] }
 *   - Tailwind v4:  keep tokens.css as the source, add `@config "./tailwind.config.ts"` or map the
 *                   CSS variables in an `@theme` block (spec section 11).
 *   - Motion (motion.dev): import { motion as motionTokens } and use motionTokens.transition.*.
 *
 * Rules carried by these tokens:
 *   - Neumorphism (raised / inset shadows) is for surfaces only. Text, numbers, charts and control
 *     edges are flat and high-contrast.
 *   - Every data-change animation ends in < 300 ms (motion.capMs). Reduced motion turns every
 *     movement to 0 ms and keeps only a 100 ms opacity fade.
 *   - good / bad / risk colours are never used alone: always with a sign, icon or pattern.
 */

// Type-only import: no runtime dependency on tailwindcss in this file.
import type { Config } from "tailwindcss";

type ThemeExtension = NonNullable<Config["theme"]>["extend"];

export const colors = {
  bg: "#1A1F27",
  surface: {
    raised: "#1A1F27",
    well: "#13171D",
    hi: "#20262F",
    overlay: "#242B36",
  },
  pitch: { DEFAULT: "#1C2A24", line: "rgba(236, 239, 244, 0.14)" },
  text: {
    DEFAULT: "#ECEFF4", // 14.35:1 on bg
    2: "#B7C0CC", //        9.00:1
    muted: "#949EAD", //    6.11:1
    disabled: "#6B7585", // 3.55:1 (disabled only)
  },
  edge: {
    subtle: "rgba(255, 255, 255, 0.06)",
    control: "#737E90", // 4.03:1 vs bg (WCAG 1.4.11 non-text contrast)
    strong: "#7A8496", //  4.39:1
  },
  hairline: "rgba(255, 255, 255, 0.08)",
  accent: { DEFAULT: "#B3A6FF", hover: "#C7BDFF", on: "#14171C" },
  focus: "#F5F7FA",
  good: { DEFAULT: "#5CB8F2", tint: "rgba(92, 184, 242, 0.16)" },
  bad: { DEFAULT: "#F08A5D", tint: "rgba(240, 138, 93, 0.16)" },
  risk: { DEFAULT: "#F2D94E", tint: "rgba(242, 217, 78, 0.14)" },
  neutral: { DEFAULT: "#949EAD", tint: "rgba(148, 158, 173, 0.16)" },
  band: { DEFAULT: "#8E99AA", fill: "rgba(142, 153, 170, 0.30)" },
  mean: "#ECEFF4",
  series: { 1: "#B3A6FF", 2: "#B7C0CC", 3: "#5CB8F2" },
  grid: "rgba(255, 255, 255, 0.08)",
  fdr: { 1: "#1E4F78", 2: "#24405E", 3: "#3A404A", 4: "#5E3B27", 5: "#7D3A1E" },
} as const;

export const boxShadow = {
  raised: "-6px -6px 14px rgba(255, 255, 255, 0.045), 6px 6px 16px rgba(0, 0, 0, 0.55)",
  "raised-sm": "-3px -3px 8px rgba(255, 255, 255, 0.04), 3px 3px 8px rgba(0, 0, 0, 0.5)",
  inset: "inset 3px 3px 8px rgba(0, 0, 0, 0.6), inset -3px -3px 8px rgba(255, 255, 255, 0.035)",
  "inset-sm": "inset 2px 2px 4px rgba(0, 0, 0, 0.55), inset -2px -2px 4px rgba(255, 255, 255, 0.03)",
  pressed: "inset 2px 2px 5px rgba(0, 0, 0, 0.6), inset -2px -2px 5px rgba(255, 255, 255, 0.035)",
  overlay: "0 12px 32px rgba(0, 0, 0, 0.6), 0 0 0 1px rgba(255, 255, 255, 0.08)",
  focus: "0 0 0 2px #1A1F27, 0 0 0 4px #F5F7FA",
  none: "none",
} as const;

export const borderRadius = {
  xs: "4px",
  sm: "8px",
  md: "12px",
  lg: "16px",
  xl: "22px",
  pill: "999px",
} as const;

export const spacing = {
  "0.5": "2px",
  card: "20px",
  gutter: "24px",
  "gutter-narrow": "16px",
  section: "40px",
  target: "40px",
  "nav-rail": "88px",
  "bottom-nav": "64px",
} as const;

export const fontFamily = {
  sans: ["system-ui", "-apple-system", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif"],
  mono: ["ui-monospace", "Cascadia Mono", "Segoe UI Mono", "Consolas", "Liberation Mono", "monospace"],
};

// [size, { lineHeight }]. 12 px is for badges and axis labels only; body copy is >= 14 px.
export const fontSize = {
  xs: ["12px", { lineHeight: "16px" }],
  sm: ["14px", { lineHeight: "20px" }],
  base: ["16px", { lineHeight: "24px" }],
  lg: ["18px", { lineHeight: "26px" }],
  xl: ["22px", { lineHeight: "28px" }],
  "2xl": ["28px", { lineHeight: "34px" }],
  "3xl": ["36px", { lineHeight: "40px" }],
  "num-hero": ["44px", { lineHeight: "48px", fontWeight: "700" }],
} as const;

export const letterSpacing = { caps: "0.06em" } as const;

export const zIndex = {
  base: "0",
  raised: "1",
  sticky: "20",
  nav: "30",
  overlay: "40",
  popover: "50",
  toast: "60",
  tooltip: "70",
} as const;

/** Motion tokens. Durations in ms; Motion (motion.dev) takes seconds, see `transition`. */
export const motion = {
  capMs: 300, // hard ceiling for data-change animation
  duration: {
    instant: 0,
    fast: 120, // hover, press, focus, exit of swapped item
    fade: 120, // opacity-only crossfade
    base: 180, // toggles, tabs, accordion, enter of swapped item
    data: 240, // number tweens, bars, range, meters
    layout: 280, // FLIP re-rank, pitch swap total, list insert/remove
    bar: 160, // one histogram bin
  },
  stagger: { step: 6, max: 120 }, // bar (160) + max stagger (120) = 280 < 300
  easing: {
    standard: [0.2, 0, 0, 1],
    enter: [0, 0, 0.2, 1],
    exit: [0.4, 0, 1, 1],
    linear: [0, 0, 1, 1],
  },
  /** Reduced motion: movement off, a 100 ms opacity fade only. */
  reduced: {
    duration: { instant: 0, fast: 0, fade: 100, base: 0, data: 0, layout: 0, bar: 0 },
    stagger: { step: 0, max: 0 },
  },
  /** Ready-made Motion transitions (seconds). No spring bounce: this is a decision tool. */
  transition: {
    data: { duration: 0.24, ease: [0.2, 0, 0, 1] },
    layout: { type: "spring", visualDuration: 0.28, bounce: 0 },
    enter: { duration: 0.18, ease: [0, 0, 0.2, 1] },
    exit: { duration: 0.12, ease: [0.4, 0, 1, 1] },
    fade: { duration: 0.12, ease: "linear" },
    reducedFade: { duration: 0.1, ease: "linear" },
  },
} as const;

const ms = (n: number) => `${n}ms`;
const bezier = (b: readonly number[]) => `cubic-bezier(${b.join(", ")})`;

export const transitionDuration = {
  instant: ms(motion.duration.instant),
  fast: ms(motion.duration.fast),
  fade: ms(motion.duration.fade),
  base: ms(motion.duration.base),
  data: ms(motion.duration.data),
  layout: ms(motion.duration.layout),
  bar: ms(motion.duration.bar),
} as const;

export const transitionTimingFunction = {
  standard: bezier(motion.easing.standard),
  enter: bezier(motion.easing.enter),
  exit: bezier(motion.easing.exit),
} as const;

export const keyframes = {
  "nm-enter": { from: { opacity: "0", transform: "translateY(-6px)" }, to: { opacity: "1", transform: "none" } },
  "nm-exit": { from: { opacity: "1", transform: "none" }, to: { opacity: "0", transform: "translateY(6px)" } },
  "nm-fade": { from: { opacity: "0" }, to: { opacity: "1" } },
  "bin-grow": { from: { transform: "scaleY(0)" }, to: { transform: "scaleY(1)" } },
  // Skeleton shimmer is decorative: disabled under motion-reduce (use `motion-reduce:animate-none`).
  shimmer: { from: { backgroundPosition: "-200% 0" }, to: { backgroundPosition: "200% 0" } },
} as const;

export const animation = {
  "nm-enter": `nm-enter ${ms(motion.duration.base)} ${bezier(motion.easing.enter)} both`,
  "nm-exit": `nm-exit ${ms(motion.duration.fast)} ${bezier(motion.easing.exit)} both`,
  "nm-fade": `nm-fade ${ms(motion.duration.fade)} linear both`,
  "bin-grow": `bin-grow ${ms(motion.duration.bar)} ${bezier(motion.easing.standard)} both`,
  shimmer: "shimmer 1600ms linear infinite", // loading only, not a data change
} as const;

export const themeExtension = {
  colors,
  boxShadow,
  borderRadius,
  spacing,
  fontFamily,
  fontSize,
  letterSpacing,
  zIndex,
  transitionDuration,
  transitionTimingFunction,
  keyframes,
  animation,
} satisfies ThemeExtension;

/**
 * Optional plugin: neumorphic surface utilities so pages never hand-roll shadows.
 * `.nm-raised`, `.nm-raised-sm`, `.nm-well`, `.nm-pressed`, `.nm-overlay`, `.nm-control`.
 * Typed loosely so this file has no runtime import.
 */
export const motionPlugin = {
  handler({ addUtilities }: { addUtilities: (u: Record<string, Record<string, string>>) => void }) {
    addUtilities({
      ".nm-raised": { backgroundColor: colors.surface.raised, boxShadow: boxShadow.raised },
      ".nm-raised-sm": { backgroundColor: colors.surface.raised, boxShadow: boxShadow["raised-sm"] },
      ".nm-well": { backgroundColor: colors.surface.well, boxShadow: boxShadow.inset },
      ".nm-pressed": { boxShadow: boxShadow.pressed },
      ".nm-overlay": {
        backgroundColor: colors.surface.overlay,
        boxShadow: boxShadow.overlay,
        border: `1px solid ${colors.edge.control}`,
      },
      // Every interactive control: neumorphic surface PLUS a 4:1 edge, so the boundary never relies on shadow.
      ".nm-control": { border: `1px solid ${colors.edge.control}` },
      ".tabular": { fontVariantNumeric: "tabular-nums" },
    });
  },
};

export default themeExtension;
