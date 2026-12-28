import { PanelLeftIcon, PanelRightIcon } from "../icons";
import { Button, Splitter, Tooltip } from "antd";
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ContextMenuItem } from "../menus/ContextMenu";
import { PagePanels } from "./pageSlots";
import { PanelBody } from "./PanelBody";
import type { PopItem } from "../popout/popOut";
import "./shell.css";
import "./parts.css";
import "./inspector.css";

/**
 * The one screen layout: a collapsible LEFT panel for
 * navigation and tools, the CENTRE work area, and a collapsible RIGHT panel for
 * details and editing. Both side panels resize, remember their width and open
 * state per screen, and keep their content mounted while collapsed so scroll
 * position and unsaved edits survive.
 *
 * The buttons that show or hide each panel sit at the right of the page header (PageHeader.tsx).
 * Keyboard: `[` toggles the left panel, `]` the right one, `\` both (focus
 * mode), whenever focus is not in a text field. Dividers take focus: arrows
 * resize (Shift = larger steps), Home/End jump to min/max, Enter collapses.
 */

export interface PanelTab {
  key: string;
  label: ReactNode;
  /** Plain name for the ⋯ menu when `label` is not a string. */
  name?: string;
  children: ReactNode;
  destroyOnHidden?: boolean;
}

export interface SidePanel {
  /** Shown in the panel header when there are no tabs. */
  title?: ReactNode;
  /** Tabs in the panel header; the ones that do not fit go under ⋯. */
  tabs?: PanelTab[];
  activeTab?: string;
  onTabChange?: (key: string) => void;
  /** Small actions on the right of the header. */
  extra?: ReactNode;
  /** The item's less frequent actions, under ⋯ at the end of the header (with any tabs that do not fit). */
  menu?: ContextMenuItem[];
  /** The panel's item can leave the panel for a window of its own (popout/popOut.ts). */
  popOut?: PopItem;
  /** Content when there are no tabs. */
  content?: ReactNode;
  /** Accessible name for the panel region; defaults to the title. */
  label?: string;
}

/**
 * Views every screen's right panel offers besides its own, supplied once by the app (for example the AI view inside
 * a case). Each is a button in the panel header, always visible however many tabs the screen has; it covers the
 * screen's own content (which stays mounted) until pressed again or one of the screen's tabs is chosen. A screen
 * without a right panel gets one holding just the extra view, closed until opened from its edge or with `]`.
 */
export interface PanelExtra {
  key: string;
  /** Button text, e.g. "AI"; left out where the header is short of room. */
  label: ReactNode;
  icon?: ReactNode;
  /** Plain name for the button, the panel and its edge toggle, e.g. "AI". */
  name: string;
  children: ReactNode;
  popOut?: PopItem;
}

export const RightPanelExtras = createContext<PanelExtra[]>([]);

/**
 * Content a layout puts at the top of the left panel of every screen under it, above the screen's own content
 * (e.g. the analysis views' "This view" section: case comparison and Prepare presentation). Screens without a
 * left panel don't show it.
 */
export const LeftPanelLead = createContext<ReactNode>(null);

/**
 * Ask the open screen to show one of the extra views (e.g. AI activity → Open answer). A new `seq` is a new
 * request; a screen that appears later ignores the request that was current when it appeared.
 */
export const RightPanelRequest = createContext<{ key: string; seq: number } | null>(null);

export interface ExtraState {
  extras: PanelExtra[];
  active: string | null;
  choose: (key: string | null) => void;
}

interface Props {
  /** Storage key for this screen's layout, e.g. "claims". */
  id: string;
  /** Leave out for no left panel: no column, resize handle, edge toggle or `[` shortcut. List screens with view
   * tabs and a FilterBar (lists/ViewTabs.tsx, lists/FilterBar.tsx) have none; their filters live in the bar. */
  left?: SidePanel;
  right?: SidePanel;
  children: ReactNode;
  /** Start with this side collapsed the first time the screen opens. */
  defaultCollapsed?: { left?: boolean; right?: boolean };
  /** Per-screen size limits, e.g. a wider right panel for a document viewer. */
  limits?: { left?: Partial<Limit>; right?: Partial<Limit> };
  /** A new truthy value opens that side. With a centre selection, small screens show one
   * panel at a time. Use inlineRight when details should only open alongside the selection. */
  reveal?: { left?: unknown; right?: unknown; centre?: string; inlineRight?: unknown };
}

interface Limit {
  def: number;
  min: number;
  max: number;
}

const DEFAULT_LIMITS: { left: Limit; right: Limit } = {
  left: { def: 280, min: 200, max: 440 },
  right: { def: 340, min: 280, max: 720 },
};
const CENTRE_MIN = 420;

interface Layout {
  left: number;
  right: number;
  leftOpen: boolean;
  rightOpen: boolean;
}

function load(id: string, fallback: Layout): Layout {
  try {
    const raw = localStorage.getItem(`caseorg:layout:${id}`);
    if (raw) return { ...fallback, ...JSON.parse(raw) };
  } catch {
    /* storage unavailable: use defaults */
  }
  return fallback;
}

function save(id: string, layout: Layout) {
  try {
    localStorage.setItem(`caseorg:layout:${id}`, JSON.stringify(layout));
  } catch {
    /* storage unavailable: layout just isn't remembered */
  }
}


function isTyping(el: Element | null) {
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (el as HTMLElement).isContentEditable;
}

function focusPanel(root: HTMLElement, side: "left" | "right") {
  const panel = root.querySelector<HTMLElement>(`[data-panel="${side}"]`);
  const target = panel?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')
    ?? panel;
  target?.focus({ preventScroll: true });
}

export function Workspace({ id, left, right, children, defaultCollapsed, limits, reveal }: Props) {
  const LIMITS = {
    left: { ...DEFAULT_LIMITS.left, ...limits?.left },
    right: { ...DEFAULT_LIMITS.right, ...limits?.right },
  };
  const clamp = (n: number, side: "left" | "right") => Math.min(LIMITS[side].max, Math.max(LIMITS[side].min, n));
  const [stored, setLayout] = useState<Layout>(() => {
    const narrow = typeof window !== "undefined" ? window.innerWidth : 1440;
    return load(id, {
      left: LIMITS.left.def,
      right: LIMITS.right.def,
      leftOpen: !defaultCollapsed?.left && narrow >= 1100,
      rightOpen: !defaultCollapsed?.right && narrow >= 1280,
    });
  });
  const rootRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState<number>(() =>
    typeof window !== "undefined" ? Math.max(0, window.innerWidth - 52) : 1388,
  );

  const centre = reveal?.centre;
  const compact = centre !== undefined && containerWidth < 600;
  const [compactSide, setCompactSide] = useState<"left" | "right" | null>(null);
  useLayoutEffect(() => {
    if (compact) setCompactSide(centre ? null : "left");
  }, [compact, centre]);

  // Saved widths may come from another screen size or older limits.
  const layout: Layout = {
    left: clamp(stored.left, "left"), right: clamp(stored.right, "right"),
    leftOpen: compact ? compactSide === "left" : stored.leftOpen,
    rightOpen: compact ? compactSide === "right" : stored.rightOpen,
  };
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  // When the window is too narrow for both side panels at their minimum widths, show one at a
  // time (details first) instead of squeezing both until their controls run out of view.
  const [squeezePrefer, setSqueezePrefer] = useState<"left" | "right">("right");
  const squeezeRef = useRef<"left" | "right" | null>(null);

  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const sync = () => {
      const w = Math.round(el.getBoundingClientRect().width);
      if (w > 0) setContainerWidth(w);
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const update = useCallback(
    (next: Partial<Layout>) => {
      if (compact) {
        setCompactSide(next.leftOpen ? "left" : next.rightOpen ? "right" : null);
        return;
      }
      setLayout((prev) => {
        const merged = { ...prev, ...next };
        save(id, merged);
        return merged;
      });
    },
    [compact, id],
  );

  // A screen without a right panel of its own still offers the extra tabs, in a panel that starts closed and
  // whose open state is kept apart from the screen's saved layout.
  const [extraOpen, setExtraOpen] = useState(false);
  const extraOnlyRef = useRef(false);
  const extraOpenRef = useRef(false);
  extraOpenRef.current = extraOpen;

  const toggle = useCallback(
    (side: "left" | "right") => {
      if (side === "right" && extraOnlyRef.current) {
        const opening = !extraOpenRef.current;
        setExtraOpen(opening);
        if (opening) setSqueezePrefer("right");
        requestAnimationFrame(() => rootRef.current && opening && focusPanel(rootRef.current, "right"));
        return;
      }
      if (squeezeRef.current === side) {
        // Hidden only for lack of room: swap which panel is shown, keeping the saved layout.
        setSqueezePrefer(side);
        requestAnimationFrame(() => rootRef.current && focusPanel(rootRef.current, side));
        return;
      }
      const key = side === "left" ? "leftOpen" : "rightOpen";
      const opening = !layoutRef.current[key];
      if (opening) setSqueezePrefer(side);
      // Hiding the panel can send focus to the document before the next frame.
      const restoreFocus = rootRef.current?.querySelector(`[data-panel="${side}"]`)?.contains(document.activeElement)
        || document.activeElement?.getAttribute("aria-controls") === `${id}-${side}`;
      update({ [key]: opening } as Partial<Layout>);
      requestAnimationFrame(() => {
        const root = rootRef.current;
        if (!root) return;
        if (opening) focusPanel(root, side);
        else if (restoreFocus) document.querySelector<HTMLElement>(`[data-reopen="${side}"]`)?.focus();
      });
    },
    [id, update],
  );

  // Open a side when the screen asks for it (e.g. a source was selected).
  const revealLeft = reveal?.left;
  const revealRight = reveal?.right;
  const inlineRight = compact ? undefined : reveal?.inlineRight;
  useEffect(() => {
    if (!revealLeft) return;
    setSqueezePrefer("left");
    if (!layoutRef.current.leftOpen) update({ leftOpen: true });
  }, [revealLeft, update]);
  useEffect(() => {
    if (!(revealRight || inlineRight)) return;
    setSqueezePrefer("right");
    if (!layoutRef.current.rightOpen) update({ rightOpen: true });
  }, [revealRight, inlineRight, update]);

  // The app's extra views. A chosen one gives way when the screen picks or reveals its own content.
  const extras = useContext(RightPanelExtras);
  const leftLead = useContext(LeftPanelLead);
  const [extraActive, setExtraActive] = useState<string | null>(null);
  const screenTab = right?.activeTab;
  useEffect(() => setExtraActive(null), [screenTab, revealRight, inlineRight]);
  const rightSpec = useMemo<SidePanel | undefined>(
    () => right ?? (extras.length ? { title: extras[0].name, label: extras[0].name, content: extras[0].children } : undefined),
    [right, extras],
  );
  const extraState: ExtraState | undefined = right && extras.length ? { extras, active: extraActive, choose: setExtraActive } : undefined;
  const request = useContext(RightPanelRequest);
  const seenRequest = useRef(request?.seq);
  useEffect(() => {
    if (!request || request.seq === seenRequest.current) return;
    seenRequest.current = request.seq;
    if (!extras.some((e) => e.key === request.key)) return;
    setSqueezePrefer("right");
    if (!right) return setExtraOpen(true);
    setExtraActive(request.key);
    if (!layoutRef.current.rightOpen) update({ rightOpen: true });
  }, [request, extras, right, update]);

  const showLeft = !!left;
  const extraOnly = !right && !!rightSpec;
  extraOnlyRef.current = extraOnly;
  const showRight = !!rightSpec;
  const rightWanted = showRight && (extraOnly ? extraOpen : layout.rightOpen);
  // Keep the other panes mounted until the inspector closes or the window widens.
  const rightOnly = rightWanted && containerWidth < 600;
  const leftWanted = showLeft && layout.leftOpen && !rightOnly;
  const effectiveCentreMin =
    containerWidth > 0 ? Math.min(CENTRE_MIN, Math.max(260, Math.floor(containerWidth * 0.42))) : CENTRE_MIN;
  const squeezed =
    leftWanted && rightWanted && !compact && containerWidth > 0
    && containerWidth - effectiveCentreMin - 16 < LIMITS.left.min + LIMITS.right.min;
  const squeezedOut = squeezed ? (squeezePrefer === "left" ? "right" : "left") : null;
  squeezeRef.current = squeezedOut;
  const rightOpen = rightWanted && squeezedOut !== "right";
  const leftOpen = leftWanted && squeezedOut !== "left";
  const singlePanel = rightOnly || (compact && leftOpen);
  const hasRightTabs = !!right?.tabs?.length;

  // A selection can reveal details and make the focused list inert. A loading
  // header can also be replaced by tabs once the selected item arrives.
  useLayoutEffect(() => {
    const root = rootRef.current;
    const active = document.activeElement;
    if (rightOnly && root && (active === document.body || root.contains(active) && !active?.closest(".ws-right"))) {
      focusPanel(root, "right");
    }
  }, [rightOnly, hasRightTabs]);

  // Panel shortcuts, only when not typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(document.activeElement)) return;
      if (e.key === "[" && left && !rightOnly) {
        e.preventDefault();
        toggle("left");
      } else if (e.key === "]" && rightSpec) {
        e.preventDefault();
        toggle("right");
      } else if (e.key === "\\") {
        e.preventDefault();
        const anyOpen = (left && layoutRef.current.leftOpen) || (right && layoutRef.current.rightOpen);
        update({ leftOpen: !anyOpen, rightOpen: !anyOpen });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [left, right, rightSpec, rightOnly, toggle, update]);

  // Scale side-panel sizes and minimums smoothly when the window is narrower than the saved layout,
  // without overwriting the user's saved widths in localStorage.
  const lines = 2;
  const sideBudget = containerWidth > 0 ? Math.max(0, containerWidth - effectiveCentreMin - lines) : Infinity;

  let effLeft = leftOpen ? layout.left : 0;
  let effRight = rightOpen ? layout.right : 0;
  if (Number.isFinite(sideBudget) && effLeft + effRight > sideBudget) {
    if (leftOpen && rightOpen) {
      const total = effLeft + effRight || 1;
      const reserveRight = Math.min(224, LIMITS.right.min, sideBudget);
      effLeft = Math.min(sideBudget - reserveRight, Math.floor((effLeft / total) * sideBudget));
      effRight = Math.max(0, sideBudget - effLeft);
    } else if (leftOpen) {
      effLeft = Math.min(effLeft, sideBudget);
    } else if (rightOpen) {
      effRight = Math.min(effRight, sideBudget);
    }
  }
  const effLeftMin = leftOpen ? Math.min(LIMITS.left.min, effLeft) : 0;
  const effRightMin = rightOpen ? Math.min(LIMITS.right.min, effRight) : 0;

  const onResize = (sizes: number[]) => {
    if (singlePanel) return;
    const next: Partial<Layout> = {};
    if (showLeft && leftOpen) next.left = Math.round(sizes[0]);
    if (showRight && rightOpen) next.right = Math.round(sizes[sizes.length - 1]);
    setLayout((prev) => ({ ...prev, ...next }));
  };

  // antd 6.7's divider can't take focus or arrow keys (WAI-ARIA window splitter):
  // add both. Bars are in DOM order: [left|centre] then [centre|right].
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const bars = Array.from(root.querySelectorAll<HTMLElement>(":scope > .ws-split > .ant-splitter-bar"));
    const sides: ("left" | "right")[] = [];
    if (showLeft) sides.push("left");
    if (showRight) sides.push("right");
    const cleanups = bars.map((bar, i) => {
      const side = sides[i];
      const dragger = bar.querySelector<HTMLElement>(".ant-splitter-bar-dragger");
      if (!dragger || !side) return () => {};
      const open = !singlePanel && (side === "left" ? leftOpen : rightOpen);
      dragger.tabIndex = open ? 0 : -1;
      dragger.setAttribute("aria-label", side === "left" ? "Resize left panel" : "Resize right panel");
      dragger.setAttribute("aria-controls", `${id}-${side}`);
      dragger.setAttribute("aria-valuemin", String(LIMITS[side].min));
      dragger.setAttribute("aria-valuemax", String(LIMITS[side].max));
      dragger.setAttribute("aria-valuenow", String(layout[side]));
      const onKey = (e: KeyboardEvent) => {
        const step = e.shiftKey ? 64 : 16;
        const grow = side === "left" ? 1 : -1; // ArrowRight widens the left panel, narrows the right one
        const cur = layoutRef.current[side];
        let next: number | null = null;
        if (e.key === "ArrowRight") next = cur + step * grow;
        else if (e.key === "ArrowLeft") next = cur - step * grow;
        else if (e.key === "Home") next = LIMITS[side].min;
        else if (e.key === "End") next = LIMITS[side].max;
        else if (e.key === "Enter") {
          e.preventDefault();
          toggle(side);
          return;
        }
        if (next !== null) {
          e.preventDefault();
          update({ [side]: clamp(next, side) } as Partial<Layout>);
        }
      };
      dragger.addEventListener("keydown", onKey);
      return () => dragger.removeEventListener("keydown", onKey);
    });
    return () => cleanups.forEach((c) => c());
  });

  const panel = (side: "left" | "right", spec: SidePanel, open: boolean) => {
    const size = side === "left" ? effLeft : effRight;
    const min = side === "left" ? effLeftMin : effRightMin;
    const max = open ? Math.max(min, Math.min(LIMITS[side].max, Number.isFinite(sideBudget) ? sideBudget : LIMITS[side].max)) : 0;
    return (
      <Splitter.Panel
        key={side}
        size={!open ? 0 : singlePanel ? "100%" : size}
        min={open && !singlePanel ? min : 0}
        max={open && singlePanel ? "100%" : max}
        resizable={open && !singlePanel}
      >
        <section
          id={`${id}-${side}`}
          data-panel={side}
          className={`ws-side ws-${side}${side === "right" ? " ws-inspector" : ""}`}
          aria-label={spec.label ?? (typeof spec.title === "string" ? spec.title : `${side} panel`)}
          tabIndex={-1}
          hidden={!open}
        >
          <PanelBody
            spec={spec}
            extra={side === "right" ? extraState : undefined}
            lead={side === "left" ? leftLead : undefined}
          />
        </section>
      </Splitter.Panel>
    );
  };

  return (
    <div className="ws" ref={rootRef}>
      <PagePanels>
        {showLeft && !rightOnly && (
          <PanelToggle side="left" id={id} open={leftOpen} title={left.title ?? left.label} onClick={() => toggle("left")} />
        )}
        {showRight && (
          <PanelToggle side="right" id={id} open={rightOpen} title={rightSpec?.label ?? rightSpec?.title} onClick={() => toggle("right")} />
        )}
      </PagePanels>
      <Splitter
        className="ws-split"
        onResize={onResize}
        onResizeEnd={() => save(id, layoutRef.current)}
        onDraggerDoubleClick={(i) => {
          const side = showLeft && i === 0 ? "left" : "right";
          update({ [side]: LIMITS[side].def } as Partial<Layout>);
        }}
      >
        {showLeft && panel("left", left, leftOpen)}
        <Splitter.Panel min={singlePanel ? 0 : effectiveCentreMin} size={singlePanel ? 0 : undefined}>
          <div className="ws-centre" inert={singlePanel}>{children}</div>
        </Splitter.Panel>
        {showRight && rightSpec && panel("right", rightSpec, rightOpen)}
      </Splitter>
    </div>
  );
}

/** Shows or hides a side panel, from the page header. Pressed-looking while the panel is open. */
function PanelToggle({ side, id, open, title, onClick }: {
  side: "left" | "right";
  id: string;
  open: boolean;
  title?: ReactNode;
  onClick: () => void;
}) {
  const what = open ? `Hide ${side} panel` : `Show ${typeof title === "string" ? title : `${side} panel`}`;
  return (
    <Tooltip title={`${what} (${side === "left" ? "[" : "]"})`} placement="bottomRight">
      <Button
        type="text"
        className="panel-toggle"
        data-reopen={side}
        aria-label={what}
        aria-expanded={open}
        aria-controls={`${id}-${side}`}
        icon={side === "left" ? <PanelLeftIcon /> : <PanelRightIcon />}
        onClick={onClick}
      />
    </Tooltip>
  );
}
