import { MenuFoldOutlined, MenuUnfoldOutlined } from "@ant-design/icons";
import { Button, Splitter, Tabs, Tooltip } from "antd";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import "./shell.css";
import "./inspector.css";

/**
 * The one screen layout: a collapsible LEFT panel for
 * navigation and tools, the CENTRE work area, and a collapsible RIGHT panel for
 * details and editing. Both side panels resize, remember their width and open
 * state per screen, and keep their content mounted while collapsed so scroll
 * position and unsaved edits survive.
 *
 * Keyboard: `[` toggles the left panel, `]` the right one, `\` both (focus
 * mode), whenever focus is not in a text field. Dividers take focus: arrows
 * resize (Shift = larger steps), Home/End jump to min/max, Enter collapses.
 */

export interface PanelTab {
  key: string;
  label: ReactNode;
  children: ReactNode;
  destroyOnHidden?: boolean;
}

export interface SidePanel {
  /** Shown in the panel header when there are no tabs. */
  title?: ReactNode;
  /** Tabs in the panel header (at most five; the rest go to the overflow menu). */
  tabs?: PanelTab[];
  activeTab?: string;
  onTabChange?: (key: string) => void;
  /** Small actions on the right of the header. */
  extra?: ReactNode;
  /** Content when there are no tabs. */
  content?: ReactNode;
  /** Accessible name for the panel region; defaults to the title. */
  label?: string;
}

interface Props {
  /** Storage key for this screen's layout, e.g. "claims". */
  id: string;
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
  right: { def: 340, min: 280, max: 560 },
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
    ?? panel?.querySelector<HTMLElement>("[data-collapse]");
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

  const toggle = useCallback(
    (side: "left" | "right") => {
      const key = side === "left" ? "leftOpen" : "rightOpen";
      const opening = !layoutRef.current[key];
      // Hiding the panel can send focus to the document before the next frame.
      const restoreFocus = rootRef.current?.querySelector(`[data-panel="${side}"]`)?.contains(document.activeElement)
        || document.activeElement?.getAttribute("aria-controls") === `${id}-${side}`;
      update({ [key]: opening } as Partial<Layout>);
      requestAnimationFrame(() => {
        const root = rootRef.current;
        if (!root) return;
        if (opening) focusPanel(root, side);
        else if (restoreFocus) root.querySelector<HTMLElement>(`[data-reopen="${side}"]`)?.focus();
      });
    },
    [id, update],
  );

  // Open a side when the screen asks for it (e.g. a source was selected).
  const revealLeft = reveal?.left;
  const revealRight = reveal?.right;
  const inlineRight = compact ? undefined : reveal?.inlineRight;
  useEffect(() => {
    if (revealLeft && !layoutRef.current.leftOpen) update({ leftOpen: true });
  }, [revealLeft, update]);
  useEffect(() => {
    if ((revealRight || inlineRight) && !layoutRef.current.rightOpen) update({ rightOpen: true });
  }, [revealRight, inlineRight, update]);

  const showLeft = !!left;
  const showRight = !!right;
  const rightOpen = showRight && layout.rightOpen;
  // Keep the other panes mounted until the inspector closes or the window widens.
  const rightOnly = rightOpen && containerWidth < 600;
  const leftOpen = showLeft && layout.leftOpen && !rightOnly;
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
      } else if (e.key === "]" && right) {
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
  }, [left, right, rightOnly, toggle, update]);

  // Scale side-panel sizes and minimums smoothly when the window is narrower than the saved layout,
  // without overwriting the user's saved widths in localStorage.
  const effectiveCentreMin =
    containerWidth > 0 ? Math.min(CENTRE_MIN, Math.max(260, Math.floor(containerWidth * 0.42))) : CENTRE_MIN;
  const edgeReserve = (showLeft && !leftOpen ? 27 : 0) + (showRight && !rightOpen ? 27 : 0) + 16;
  const sideBudget = containerWidth > 0 ? Math.max(0, containerWidth - effectiveCentreMin - edgeReserve) : Infinity;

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
          hidden={!open}
        >
          <PanelBody spec={spec} side={side} onCollapse={() => toggle(side)} />
        </section>
      </Splitter.Panel>
    );
  };

  return (
    <div className="ws" ref={rootRef}>
      {showLeft && !leftOpen && !rightOnly && (
        <EdgeToggle side="left" title={left.title ?? left.label} onClick={() => toggle("left")} />
      )}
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
        {showRight && panel("right", right, rightOpen)}
      </Splitter>
      {showRight && !rightOpen && !singlePanel && (
        <EdgeToggle side="right" title={right.title ?? right.label} onClick={() => toggle("right")} />
      )}
    </div>
  );
}

function PanelBody({ spec, side, onCollapse }: { spec: SidePanel; side: "left" | "right"; onCollapse: () => void }) {
  const collapse = (
    <Tooltip title={`Hide panel (${side === "left" ? "[" : "]"})`} placement={side === "left" ? "right" : "left"}>
      <Button
        data-collapse={side}
        type="text"
        size="small"
        aria-label={`Hide ${side} panel`}
        aria-expanded
        icon={side === "left" ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
        onClick={onCollapse}
      />
    </Tooltip>
  );
  if (spec.tabs?.length) {
    return (
      <Tabs
        className="ws-tabs"
        size="small"
        activeKey={spec.activeTab}
        onChange={spec.onTabChange}
        items={spec.tabs}
        tabBarExtraContent={{
          right: (
            <span className="ws-head-extra">
              {spec.extra}
              {collapse}
            </span>
          ),
        }}
      />
    );
  }
  return (
    <>
      <header className="ws-head">
        <span className="ws-head-title">{spec.title}</span>
        <span className="ws-head-extra">
          {spec.extra}
          {collapse}
        </span>
      </header>
      <div className="ws-body">{spec.content}</div>
    </>
  );
}

function EdgeToggle({ side, title, onClick }: { side: "left" | "right"; title?: ReactNode; onClick: () => void }) {
  const name = typeof title === "string" ? title : `${side} panel`;
  return (
    <Tooltip title={`Show ${name} (${side === "left" ? "[" : "]"})`} placement={side === "left" ? "right" : "left"}>
      <button
        type="button"
        className={`ws-edge ws-edge-${side}`}
        data-reopen={side}
        aria-label={`Show ${name}`}
        aria-expanded={false}
        onClick={onClick}
      >
        {side === "left" ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
      </button>
    </Tooltip>
  );
}
