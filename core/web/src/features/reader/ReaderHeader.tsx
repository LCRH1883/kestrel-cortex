import { AiIcon, CheckOutlined, LeftOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { Link, useNavigate } from "react-router-dom";
import type { ReadingProgress } from "@caseorg/api-client/reading";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { agentRunsUrl } from "../ai/aiLinks";
import { kindLabel } from "../evidence/kinds";
import { reviewedText } from "./readingProgress";

/** The reader's one header row: back to Files, the file, how much of it was read, Check with AI, and ⋯. */
export function ReaderHeader({ code, label, title, version, kind, reading, onLatest, canAsk, menu }: {
  code: string;
  label: string;
  title: string;
  version?: number;
  kind?: string;
  reading?: ReadingProgress;
  /** Set while an earlier reading is open: goes to the current one. */
  onLatest?: () => void;
  canAsk: boolean;
  menu: ContextMenuItem[];
}) {
  const navigate = useNavigate();
  return (
    <PageHeader
      lead={<>
        <Link className="rd-back" to={evidenceUrl(code, label)}><LeftOutlined aria-hidden />Files</Link>
        <RefLink className="id" to={evidenceUrl(code, label)} title="Open the evidence record">{label}</RefLink>
      </>}
      title={title}
      sub={version ? [`Version ${version}`, kind && kindLabel(kind)].filter(Boolean).join(" · ") : undefined}
      actions={<>
        {reading?.percent != null && (
          <span className={`progress-thin rd-read${reading.complete ? " is-done" : ""}`}
            title={`${reading.pages_seen} of ${reading.page_count} pages seen`}>
            <span className="progress-thin-bar"><span style={{ width: `${reading.percent}%` }} /></span>
            {reading.complete && <CheckOutlined aria-hidden />}{reviewedText(reading.percent)}
          </span>
        )}
        {onLatest && <Button onClick={onLatest}>Open latest reading</Button>}
        {canAsk && (
          <Button icon={<AiIcon />} onClick={() => {
            // No label, title or version in the prompt or URL: the agent's destination has not been checked yet.
            const prompt =
              "Review the document I name below: summarise the key facts, dates and issues " +
              "with inline page citations.";
            navigate(agentRunsUrl(code, { prompt }));
          }}>
            Check with AI
          </Button>
        )}
        {menu.length > 0 && <MoreMenu label={`More actions for ${label}`} items={menu} />}
      </>}
    />
  );
}
