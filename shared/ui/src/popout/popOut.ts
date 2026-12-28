import { createContext, useContext, useEffect, type ComponentType, type ReactNode } from "react";

/**
 * An item that can leave its place for a window of its own: a file, a note, an email or chat message, the AI panel,
 * or the details of a claim, an event or a person. Tables, maps and timelines stay pages.
 *
 * It opens over the app first (PopOutProvider); a button in that window moves it to a separate window (PopWindow),
 * which can sit on a second screen. Both draw the same content, looked up by `kind`, and read it from the server like
 * any screen, so the case's access rules apply there too.
 */
export interface PopItem {
  /** Which content to draw; the app supplies the kinds (PopKind). */
  kind: string;
  code: string;
  id: string;
}

export interface PopKind {
  /** What it is, for the window's name before the content has loaded: "File", "Claim". */
  name: string;
  /** Its page in the app: where "Put back" and the main button lead. */
  url: (item: PopItem) => string;
  /** The main button of the separate window, e.g. "Open in reader". */
  openLabel?: string;
  openUrl?: (item: PopItem) => string;
  Content: ComponentType<{ item: PopItem }>;
  /** First width of the floating window. */
  width?: number;
}
export type PopKinds = Record<string, PopKind>;

export interface PopOutApi {
  open: (item: PopItem) => void;
  /** Straight to a separate window. False when the browser refused it. */
  openApart: (item: PopItem) => Promise<boolean>;
  /** False when the app has no content for this kind: the button is then not offered. */
  can: (item: PopItem) => boolean;
}

export const PopOutContext = createContext<PopOutApi | null>(null);

/** Opens an item in a window of its own; undefined where the item cannot leave its place. */
export function usePopOut(item: PopItem | undefined): (() => void) | undefined {
  const api = useContext(PopOutContext);
  return item && api?.can(item) ? () => api.open(item) : undefined;
}

/** What the content tells its window: shown in the title bar of the floating and the separate window alike. */
export interface PopTitle {
  /** The item's label as a RefLink. */
  label?: ReactNode;
  /** The same label as plain text, for the window's name. */
  labelText?: string;
  tag?: string;
  title: string;
}
export const PopTitleContext = createContext<((title: PopTitle) => void) | null>(null);

/** Called by a kind's Content once it knows what it shows. */
export function usePopTitle(title: PopTitle | undefined) {
  const set = useContext(PopTitleContext);
  const key = title && [title.labelText, title.tag, title.title].join("\n");
  useEffect(() => {
    if (title) set?.(title);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [set, key]);
}
