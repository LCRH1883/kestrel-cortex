import {
  BookOutlined,
  ClaimsIcon,
  CourtIcon,
  FieldTimeOutlined,
  FolderOpenOutlined,
  HomeOutlined,
  InboxOutlined,
  MailOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SettingOutlined,
  TeamOutlined,
  WriteIcon,
} from "../icons";
import { Popover, Tooltip } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { activeNav, NAV_GROUPS, SETTINGS_PLACE, subHref, type NavIcon, type NavPlace } from "./navPlaces";

const ICONS: Record<NavIcon, ReactNode> = {
  overview: <HomeOutlined />,
  inbox: <InboxOutlined />,
  evidence: <FolderOpenOutlined />,
  correspondence: <MailOutlined />,
  chronology: <FieldTimeOutlined />,
  people: <TeamOutlined />,
  claims: <ClaimsIcon />,
  court: <CourtIcon />,
  law: <BookOutlined />,
  drafts: <WriteIcon />,
  settings: <SettingOutlined />,
};

const COLLAPSED = "caseorg:navCollapsed";

/** So narrow that the words would leave no room for the page: icons only, until they are asked for. */
const NARROW = "(max-width: 760px)";
const isNarrow = () => typeof window !== "undefined" && window.matchMedia(NARROW).matches;

function initiallyCollapsed(): boolean {
  if (isNarrow()) return true;
  try {
    const saved = localStorage.getItem(COLLAPSED);
    if (saved !== null) return saved === "1";
  } catch {
    /* storage unavailable: fall back to the window width */
  }
  return typeof window !== "undefined" && window.innerWidth < 1100;
}

/**
 * The sidebar: the open case, search, Add and Note at the top (`top`), then Overview and Inbox and three groups
 * (Evidence, Investigation, Court case), and at the foot what is running (`status`), Settings and who is signed in
 * (`account`). The open place lists its screens beneath it. It collapses to icons, which is remembered; then a place's
 * screens open from its icon.
 *
 * `counts`: how many items wait on a screen, by the screen's `id` (navPlaces). Shown in words beside the screen
 * ("Mail, 12 waiting" to screen readers), and as a total beside the place while its screens are hidden.
 */
type Part = (a: { collapsed: boolean }) => ReactNode;

export function Rail({ code, counts = {}, top, status, account }: {
  code?: string;
  counts?: Partial<Record<string, number>>;
  top?: Part;
  status?: Part;
  account?: Part;
}) {
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(initiallyCollapsed);
  const here = activeNav(location.pathname);

  useEffect(() => {
    const narrow = window.matchMedia(NARROW);
    const fit = () => setCollapsed(initiallyCollapsed());
    narrow.addEventListener("change", fit);
    return () => narrow.removeEventListener("change", fit);
  }, []);

  function toggle() {
    const next = !collapsed;
    setCollapsed(next);
    if (isNarrow()) return; // a choice for this window size only
    try {
      localStorage.setItem(COLLAPSED, next ? "1" : "0");
    } catch {
      /* not remembered; still applies now */
    }
  }

  const waiting = (s: { id?: string }) => (s.id ? counts[s.id] ?? 0 : 0);
  const place = (p: NavPlace) => {
    const open = here?.place.key === p.key;
    const listed = p.subs.length > 1;
    const total = p.subs.reduce((n, s) => n + waiting(s), 0);
    const showTotal = total > 0 && (collapsed || !open);
    const head = (
      <Link
        to={subHref(p.subs[0], code)}
        className={`nav-place${open ? " is-open" : ""}${open && listed && !collapsed ? " has-subs" : ""}`}
        aria-label={collapsed || showTotal ? `${p.label}${showTotal ? `, ${total} waiting` : ""}` : undefined}
        aria-current={open && (!listed || collapsed) ? "page" : undefined}
      >
        <span className="nav-icon" aria-hidden>
          {ICONS[p.key]}
        </span>
        {!collapsed && <span className="nav-label">{p.label}</span>}
        {showTotal && (
          <span className="nav-count" aria-hidden>
            {total}
          </span>
        )}
      </Link>
    );
    const subs = (
      <ul className="nav-subs" aria-label={p.label}>
        {p.subs.map((s) => (
          <li key={s.label}>
            <Link
              to={subHref(s, code)}
              className="nav-sub"
              aria-current={here?.sub === s ? "page" : undefined}
              aria-label={waiting(s) ? `${s.label}, ${waiting(s)} waiting` : undefined}
            >
              {s.label}
              {waiting(s) > 0 && (
                <span className="nav-count" aria-hidden>
                  {waiting(s)}
                </span>
              )}
            </Link>
          </li>
        ))}
      </ul>
    );
    return (
      <li key={p.key}>
        {collapsed ? (
          listed ? (
            <Popover
              placement="right"
              mouseEnterDelay={0.15}
              arrow={false}
              title={p.label}
              content={subs}
              rootClassName="nav-flyout"
            >
              {head}
            </Popover>
          ) : (
            <Tooltip title={`${p.label}: ${p.hint}`} placement="right" mouseEnterDelay={0.3}>
              {head}
            </Tooltip>
          )
        ) : (
          head
        )}
        {!collapsed && open && listed && subs}
      </li>
    );
  };

  return (
    <div className={`rail${collapsed ? " rail--collapsed" : ""}`}>
      {top?.({ collapsed })}
      <nav className="rail-nav" aria-label="Main">
        {NAV_GROUPS.map((g, i) => (
          <div key={g.label ?? i} className="rail-group" role="group" aria-label={g.label ?? "Whole case"}>
            {g.label && (collapsed ? <span className="rail-rule" aria-hidden /> : <div className="nav-group">{g.label}</div>)}
            <ul className="nav-places">{g.places.map(place)}</ul>
          </div>
        ))}
      </nav>
      <div className="rail-foot">
        {status?.({ collapsed })}
        <ul className="nav-places">{place(SETTINGS_PLACE)}</ul>
        <div className="rail-last">
          {account?.({ collapsed })}
          <Tooltip title={collapsed ? "Show labels" : "Hide labels"} placement="right" mouseEnterDelay={0.3}>
            <button
              type="button"
              className="nav-collapse"
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!collapsed}
              onClick={toggle}
            >
              {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            </button>
          </Tooltip>
        </div>
      </div>
    </div>
  );
}
