import { CheckCircleFilled, CopyOutlined, MinusCircleOutlined, WarningFilled } from "@caseorg/ui/icons";
import { App, Button } from "antd";
import { Fragment, type ReactNode } from "react";
import type { HealthCheck } from "@caseorg/api-client/api";
import { copyText } from "@caseorg/ui/menus/copy";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { rowKeys } from "./rowKeys";
import { STATE_WORDS, fixCommand, serviceMeaning, serviceName, serviceState, shortDetail, type ServiceState } from "./healthWords";

const MARK: Record<ServiceState, ReactNode> = {
  attention: <WarningFilled className="hl-warn" aria-hidden />,
  working: <CheckCircleFilled className="hl-ok" aria-hidden />,
  not_checked: <MinusCircleOutlined aria-hidden />,
};

function StateChip({ check }: { check: HealthCheck }) {
  const state = STATE_WORDS[serviceState(check)];
  return <StatusChip tone={state.tone}>{state.title}</StatusChip>;
}

/** The services as one table, the ones that need attention first. */
export function ServicesTable({ checks, only, selected, onSelect }: {
  checks: [string, HealthCheck][];
  only?: ServiceState;
  selected?: string;
  onSelect: (key: string) => void;
}) {
  const groups = (Object.keys(STATE_WORDS) as ServiceState[])
    .filter((state) => !only || only === state)
    .map((state) => ({ state, rows: checks.filter(([, c]) => serviceState(c) === state) }))
    .filter((g) => g.rows.length > 0);
  if (groups.length === 0) return <p className="hl-note" role="status">Everything is running.</p>;
  return (
    <table className="hl-table" aria-label="Services">
      <colgroup>
        <col className="hl-col-name" />
        <col className="hl-col-state" />
        <col />
      </colgroup>
      <thead>
        <tr>
          <th>Service</th>
          <th>State</th>
          <th>What it means</th>
        </tr>
      </thead>
      <tbody>
        {groups.map((g) => (
          <Fragment key={g.state}>
            <tr className="hl-group">
              <th colSpan={3} scope="rowgroup">
                <span>{MARK[g.state]} {STATE_WORDS[g.state].title} <span className="num">{g.rows.length}</span></span>
              </th>
            </tr>
            {g.rows.map(([key, c]) => (
              <tr
                key={key}
                className="hl-row"
                tabIndex={0}
                aria-selected={key === selected}
                onClick={() => onSelect(key)}
                onKeyDown={(e) => rowKeys(e, () => onSelect(key))}
              >
                <td>
                  <span className="hl-name">{serviceName(key)}</span>
                  <span className="hl-small mono" title={c.detail}>{shortDetail(c.detail)}</span>
                </td>
                <td><StateChip check={c} /></td>
                <td className="hl-quiet">{serviceMeaning(key, c)}</td>
              </tr>
            ))}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

/** The selected service: what is wrong, and how to fix it when the check says so. */
export function ServiceDetail({ name, check, onCheckAgain }: { name: string; check: HealthCheck; onCheckAgain: () => void }) {
  const { message } = App.useApp();
  const command = fixCommand(check.detail);
  const broken = serviceState(check) === "attention";
  return (
    <>
      <div className="hl-detail-head">
        <h2>{serviceName(name)}</h2>
        <StateChip check={check} />
      </div>
      <PanelSection title={broken ? "What is wrong" : "What the app sees"}>
        <p>{serviceMeaning(name, check)}.</p>
        <p className="hl-detail">{check.detail}</p>
        {broken && check.optional && <p className="hl-quiet">The rest of the app works without it.</p>}
      </PanelSection>
      {broken && (
        <PanelSection title="How to fix it">
          {command && (
            <>
              <p>If you use the office server, ask the person who looks after it to run this command:</p>
              <div className="hl-command">
                <code>{command}</code>
                <Button size="small" icon={<CopyOutlined />} onClick={() => copyText(message, command, "Command")}>Copy</Button>
              </div>
            </>
          )}
          <p>
            {command ? "Then press " : "When it is put right, press "}
            <button type="button" className="hl-link" onClick={onCheckAgain}>Check again</button>.
          </p>
        </PanelSection>
      )}
    </>
  );
}
