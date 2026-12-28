/**
 * The colour roles of the workbench, light and dark. One source: `tokens.css` carries the same values as CSS variables
 * (`palette.test.ts` checks that they match), and `shell/theme.ts` hands them to Ant Design.
 * Screens use the roles (`var(--c-text-2)`), never a colour value.
 */
export type Mode = "light" | "dark";

const light = {
  /** Sidebar tint. Everything else is `centre`. */
  side: "#f4f5f8",
  centre: "#ffffff",
  /** Menus, dialogs and floating windows. */
  raised: "#ffffff",
  /** Toasts and the selection bar. */
  inverse: "#1b1e25",
  /** Table headers and quiet fills. */
  paper: "#f7f8fa",
  /** Wells: what lies behind document pages. */
  ground: "#eef0f4",
  hover: "#eff1f5",
  /** The current item of a quiet list (sidebar, panel pills). */
  active: "#e6e9ef",
  selected: "#e9f2ff",
  "row-hover": "#f7f8fa",
  accent: "#0e66c8",
  "accent-hover": "#0553a6",
  "accent-soft": "#e1eeff",
  "accent-line": "#c5dfff",
  "on-accent": "#ffffff",
  link: "#0553a6",
  focus: "#337fe0",
  text: "#15171c",
  "text-2": "#474e5c",
  "text-3": "#5a6271",
  line: "#e4e7ec",
  /** Lines between panes and under bars. */
  "line-pane": "#dcdfe6",
  /** Lines between rows: quieter than pane lines. */
  "line-soft": "#eceef2",
  "line-strong": "#cfd4dc",
  /** Outlines of fields, tick boxes and radios (3:1 on the page). */
  "line-ctl": "#7d8595",
  ok: "#17663a",
  "ok-bg": "#e3f4ea",
  warn: "#8a5300",
  "warn-bg": "#fdf0d3",
  error: "#b3261e",
  "error-bg": "#fde8e6",
  info: "#0553a6",
  "info-bg": "#e1eeff",
  privileged: "#8f4304",
  "privileged-bg": "#ffeadb",
  supports: "#17663a",
  contradicts: "#6b3fb5",
  "contradicts-bg": "#efe8fb",
  ai: "#0b6b70",
  "ai-bg": "#e0f4f4",
  "ai-line": "#b3dddd",
} as const;

export type Role = keyof typeof light;

const dark: Record<Role, string> = {
  side: "#121419",
  centre: "#16181d",
  raised: "#20252d",
  inverse: "#303641",
  paper: "#1a1d23",
  ground: "#101216",
  hover: "#1f232a",
  active: "#272b34",
  selected: "#17283f",
  "row-hover": "#1a1d23",
  accent: "#2b6cd4",
  "accent-hover": "#3b7ce0",
  "accent-soft": "#17283f",
  "accent-line": "#24456f",
  "on-accent": "#ffffff",
  link: "#8ab8fb",
  focus: "#6aa5f5",
  text: "#e9ebef",
  "text-2": "#b1b7c3",
  "text-3": "#8c94a3",
  line: "#272b33",
  "line-pane": "#30353e",
  "line-soft": "#20242b",
  "line-strong": "#363b46",
  "line-ctl": "#6f7786",
  ok: "#6fd19b",
  "ok-bg": "#12301f",
  warn: "#f2c063",
  "warn-bg": "#33270d",
  error: "#f59a92",
  "error-bg": "#3a1614",
  info: "#8ab8fb",
  "info-bg": "#17283f",
  privileged: "#f5ab74",
  "privileged-bg": "#3a2110",
  supports: "#6fd19b",
  contradicts: "#c3a6f7",
  "contradicts-bg": "#2a1d45",
  ai: "#67cfd3",
  "ai-bg": "#0f2b2d",
  "ai-line": "#235054",
};

export const PALETTE: Record<Mode, Record<Role, string>> = { light, dark };

/** WCAG contrast ratio of two #rrggbb colours. */
export function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const v = parseInt(hex.slice(i, i + 2), 16) / 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
