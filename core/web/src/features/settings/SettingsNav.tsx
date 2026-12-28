import {
  CloudDownloadOutlined,
  CodeOutlined,
  DatabaseOutlined,
  FileSearchOutlined,
  HddOutlined,
  HistoryOutlined,
  InboxOutlined,
  InfoCircleOutlined,
  KeyOutlined,
  MailOutlined,
  MedicineBoxOutlined,
  NumberOutlined,
  RobotOutlined,
  ShareAltOutlined,
  SoundOutlined,
  SyncOutlined,
  TranslationOutlined,
  UserOutlined,
} from "@caseorg/ui/icons";
import { ListRow } from "@caseorg/ui/shell/parts";
import { useId, type ReactNode } from "react";
import type { SectionKey } from "./settingsTypes";

const GROUPS: { title: string; rows: [SectionKey, string, ReactNode][] }[] = [
  {
    title: "You and this computer",
    rows: [
      ["account", "Account", <UserOutlined />],
      ["backups", "Backups", <CloudDownloadOutlined />],
      ["storage", "Storage", <HddOutlined />],
      ["sync", "Sync", <SyncOutlined />],
      ["share", "Share on my network", <ShareAltOutlined />],
      ["general", "General & updates", <InfoCircleOutlined />],
    ],
  },
  {
    title: "AI",
    rows: [
      ["ai-providers", "AI models", <RobotOutlined />],
      ["ai-agents", "Command-line agents", <CodeOutlined />],
      ["mcp-tokens", "MCP tokens", <KeyOutlined />],
      ["speech", "Local AI: speech", <SoundOutlined />],
      ["meaning-search", "Local AI: meaning search", <FileSearchOutlined />],
      ["chat-languages", "Chat languages", <TranslationOutlined />],
    ],
  },
  {
    title: "Cases",
    rows: [
      ["numbering", "Numbering", <NumberOutlined />],
      ["mail-accounts", "Mail accounts", <InboxOutlined />],
      ["correspondence-receipt", "Correspondence receipt", <MailOutlined />],
      ["demo-data", "Demo data", <DatabaseOutlined />],
    ],
  },
  {
    title: "Troubleshooting",
    rows: [
      ["diagnostics", "Diagnostics", <MedicineBoxOutlined />],
      ["activity", "Activity log", <HistoryOutlined />],
    ],
  },
];

export const sectionName = (key: SectionKey) => GROUPS.flatMap((g) => g.rows).find((row) => row[0] === key)?.[1] ?? "Settings";

/** The sections of Settings, each with its present state at the right. */
export function SettingsNav({ section, states, offers, onSelect }: {
  section: SectionKey;
  states: Partial<Record<SectionKey, ReactNode>>;
  /** Sections that do not work here are left out. */
  offers: (key: SectionKey) => boolean;
  onSelect: (key: SectionKey) => void;
}) {
  const id = useId();
  const groups = GROUPS.map((g) => ({ ...g, rows: g.rows.filter(([key]) => offers(key)) })).filter((g) => g.rows.length > 0);
  return (
    <nav className="set-nav" aria-label="Settings sections">
      {groups.map((g, i) => (
        <section key={g.title} aria-labelledby={`${id}-${i}`}>
          <h2 id={`${id}-${i}`}>{g.title}</h2>
          {g.rows.map(([key, name, icon]) => (
            <ListRow
              key={key}
              selected={section === key}
              onClick={() => onSelect(key)}
              title={<span className="set-nav-name">{icon}{name}</span>}
              trailing={states[key]}
            />
          ))}
        </section>
      ))}
    </nav>
  );
}
