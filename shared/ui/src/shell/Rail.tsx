import {
  ApartmentOutlined,
  AuditOutlined,
  BookOutlined,
  CheckSquareOutlined,
  ContainerOutlined,
  EditOutlined,
  FieldTimeOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  HeartOutlined,
  InboxOutlined,
  ReadOutlined,
  MailOutlined,
  MessageOutlined,
  ProfileOutlined,
  RobotOutlined,
  SendOutlined,
  SettingOutlined,
  TeamOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import { Tooltip } from "antd";
import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";

type NavItem = { label: string; icon: ReactNode; to: string | ((code: string) => string); match: RegExp };

/**
 * Main navigation: a fixed 44px icon rail outside the panels, so a collapsed panel can always be reached.
 * Grouped by what the work is, with a short rule between groups. Search is not here: the header search
 * box (⌘K) opens it.
 */
const GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Correspondence",
    items: [
      {
        label: "Correspondence inbox",
        icon: <MailOutlined />,
        to: "/correspondence/inbox",
        match: /^\/correspondence\/inbox\/?$/,
      },
      {
        label: "Case correspondence",
        icon: <SendOutlined />,
        to: (c) => `/c/${c}/correspondence`,
        match: /^\/c\/[^/]+\/(correspondence|letters)(\/|$)/,
      },
    ],
  },
  {
    label: "Case",
    items: [
      { label: "Case page", icon: <ProfileOutlined />, to: (c) => `/c/${c}/case`, match: /^\/c\/[^/]+\/case(\/|$)/ },
      {
        label: "Case documents",
        icon: <FileTextOutlined />,
        to: (c) => `/c/${c}`,
        match: /^\/c\/[^/]+(\/documents.*)?$/,
      },
      { label: "Claims", icon: <UnorderedListOutlined />, to: (c) => `/c/${c}/claims`, match: /^\/c\/[^/]+\/claims/ },
      { label: "Applications", icon: <AuditOutlined />, to: (c) => `/c/${c}/applications`, match: /^\/c\/[^/]+\/applications/ },
      { label: "Chronology", icon: <FieldTimeOutlined />, to: (c) => `/c/${c}/chronology`, match: /^\/c\/[^/]+\/chronology/ },
      { label: "Analysis", icon: <ApartmentOutlined />, to: (c) => `/c/${c}/analysis/matrix`, match: /^\/c\/[^/]+\/analysis/ },
      { label: "People", icon: <TeamOutlined />, to: (c) => `/c/${c}/people`, match: /^\/(c\/[^/]+\/)?people/ },
    ],
  },
  {
    label: "Sources",
    items: [
      { label: "Evidence", icon: <FolderOpenOutlined />, to: (c) => `/c/${c}/evidence`, match: /^\/c\/[^/]+\/(evidence|read)/ },
      { label: "Chats", icon: <MessageOutlined />, to: (c) => `/c/${c}/chats`, match: /^\/c\/[^/]+\/chats/ },
      { label: "Inbox", icon: <InboxOutlined />, to: (c) => (c ? `/c/${c}/inbox` : "/inbox"), match: /^\/(c\/[^/]+\/)?inbox/ },
    ],
  },
  {
    label: "Law",
    items: [
      { label: "Arguments & law", icon: <BookOutlined />, to: (c) => `/c/${c}/authorities`, match: /^\/c\/[^/]+\/authorities/ },
      { label: "Legislation", icon: <ReadOutlined />, to: (c) => `/c/${c}/legislation`, match: /^\/c\/[^/]+\/legislation/ },
    ],
  },
  {
    label: "Output",
    items: [
      { label: "Notes", icon: <EditOutlined />, to: (c) => `/c/${c}/drafts`, match: /^\/c\/[^/]+\/drafts/ },
      { label: "Binders", icon: <ContainerOutlined />, to: (c) => `/c/${c}/binders`, match: /^\/c\/[^/]+\/binders/ },
    ],
  },
  {
    label: "Follow-up",
    items: [
      { label: "Tasks", icon: <CheckSquareOutlined />, to: (c) => `/c/${c}/tasks`, match: /^\/c\/[^/]+\/tasks/ },
      { label: "AI & Review", icon: <RobotOutlined />, to: (c) => `/c/${c}/ai`, match: /^\/c\/[^/]+\/ai/ },
    ],
  },
];

export function Rail({ code }: { code?: string }) {
  const location = useLocation();
  const item = (label: string, icon: ReactNode, to: string, current: boolean) => (
    <Tooltip key={label} title={label} placement="right" mouseEnterDelay={0.3}>
      <Link to={to} aria-label={label} aria-current={current ? "page" : undefined}>
        {icon}
      </Link>
    </Tooltip>
  );
  return (
    <nav className="rail" aria-label="Main">
      {GROUPS.map((g, i) => (
        <div key={g.label} className="rail-group" role="group" aria-label={g.label}>
          {i > 0 && <span className="rail-rule" aria-hidden />}
          {g.items.map((n) => item(
            n.label, n.icon, typeof n.to === "string" ? n.to : code ? n.to(code) : "/", n.match.test(location.pathname),
          ))}
        </div>
      ))}
      <span className="rail-spacer" />
      {item("System health", <HeartOutlined />, "/health", location.pathname.startsWith("/health"))}
      {item("Settings", <SettingOutlined />, "/settings", location.pathname.startsWith("/settings"))}
    </nav>
  );
}
