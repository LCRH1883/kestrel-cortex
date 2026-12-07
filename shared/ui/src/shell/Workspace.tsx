import { MenuFoldOutlined, MenuUnfoldOutlined } from "@ant-design/icons";
import { Button, Splitter, Tabs, Tooltip } from "antd";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import "./shell.css";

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
}

export interface SidePanel {
  /** Shown in the 36px panel header when there are no tabs. */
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
  /** When one of these values changes to something truthy, that side opens
   *  (e.g. selecting a source opens the panel that shows it). */
  reveal?: { left?: unknown; right?: unknown };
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
  // Saved widths may come from another screen size or older limits.
  const layout: Layout = { ...stored, left: clamp(stored.left, "left"), right: clamp(stored.right, "right") };
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const rootRef = useRef<HTMLDivElement>(null);

  const update = useCallback(
    (next: Partial<Layout>) => {
      setLayout((prev) => {
        const merged = { ...prev, ...next };
        save(id, merged);
        return merged;
      });
    },
    [id],
  );

  const toggle = useCallback(
    (side: "left" | "right") => {
      const key = side === "left" ? "leftOpen" : "rightOpen";
      const opening = !layoutRef.current[key];
      update({ [key]: opening } as Partial<Layout>);
      // Collapsing with focus inside: move focus to the reopen control.
      requestAnimationFrame(() => {
        const root = rootRef.current;
        if (!root) return;
        const target = opening
          ? root.querySelector<HTMLElement>(`[data-panel="${side}"] [role="tab"], [data-panel="${side}"] button`)
          : root.querySelector<HTMLElement>(`[data-reopen="${side}"]`);
        if (opening || root.querySelector(`[data-panel="${side}"]`)?.contains(document.activeElement)) {
          target?.focus();
        }
      });
    },
    [update],
  );

  // Open a side when the screen asks for it (e.g. a source was selected).
  const revealLeft = reveal?.left;
  const revealRight = reveal?.right;
  useEffect(() => {
    if (revealLeft && !layoutRef.current.leftOpen) update({ leftOpen: true });
  }, [revealLeft, update]);
  useEffect(() => {
    if (revealRight && !layoutRef.current.rightOpen) update({ rightOpen: true });
  }, [revealRight, update]);

  // Panel shortcuts, only when not typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(document.activeElement)) return;
      if (e.key === "[" && left) {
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
  }, [left, right, toggle, update]);

  const showLeft = !!left;
  const showRight = !!right;
  const leftOpen = showLeft && layout.leftOpen;
  const rightOpen = showRight && layout.rightOpen;

  const onResize = (sizes: number[]) => {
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
      const open = side === "left" ? leftOpen : rightOpen;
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

  const panel = (side: "left" | "right", spec: SidePanel, open: boolean) => (
    <Splitter.Panel
      key={side}
      size={open ? layout[side] : 0}
      min={open ? LIMITS[side].min : 0}
      max={open ? LIMITS[side].max : 0}
      resizable={open}
    >
      <section
        id={`${id}-${side}`}
        data-panel={side}
        className={`ws-side ws-${side}`}
        aria-label={spec.label ?? (typeof spec.title === "string" ? spec.title : `${side} panel`)}
        hidden={!open}
      >
        <PanelBody spec={spec} side={side} onCollapse={() => toggle(side)} />
      </section>
    </Splitter.Panel>
  );

  return (
    <div className="ws" ref={rootRef}>
      {showLeft && !leftOpen && (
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
        <Splitter.Panel min={CENTRE_MIN}>
          <div className="ws-centre">{children}</div>
        </Splitter.Panel>
        {showRight && panel("right", right, rightOpen)}
      </Splitter>
      {showRight && !rightOpen && (
        <EdgeToggle side="right" title={right.title ?? right.label} onClick={() => toggle("right")} />
      )}
    </div>
  );
}

function PanelBody({ spec, side, onCollapse }: { spec: SidePanel; side: "left" | "right"; onCollapse: () => void }) {
  const collapse = (
    <Tooltip title={`Hide panel (${side === "left" ? "[" : "]"})`} placement={side === "left" ? "right" : "left"}>
      <Button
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
