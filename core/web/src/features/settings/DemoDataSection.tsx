import { DeleteOutlined, ExclamationCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Skeleton } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { copyText } from "@caseorg/ui/menus/copy";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { Block, SectionHead, StatusBand } from "./SettingsParts";
import { demoProceedingMenuItems } from "./settingsMenus";
import type { DemoDataStatus } from "./settingsTypes";

const LAST_PROCEEDING = "caseorg:lastProceeding";
const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

interface Removed {
  removed_proceedings: number;
  removed_evidence: number;
  summary: string[];
  status: DemoDataStatus;
}

/** Settings › Demo data: what made-up data is here, and removing it. */
export function DemoDataCentre({ data: st, isPending }: { data?: DemoDataStatus; isPending: boolean }) {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const [lastResult, setLastResult] = useState<Removed | null>(null);

  const remove = useMutation({
    mutationFn: () => api<Removed>("settings/demo-data/remove", { method: "POST", body: JSON.stringify({ confirm: true }) }),
    onSuccess: async (res) => {
      setLastResult(res);
      const remembered = rememberedProceeding();
      if (remembered && st?.synthetic_proceedings.some((p) => p.code === remembered)) {
        try {
          localStorage.removeItem(LAST_PROCEEDING);
        } catch {
          /* ignore storage errors */
        }
      }
      queryClient.setQueryData(["demo-data-status"], res.status);
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      await queryClient.invalidateQueries({ queryKey: ["demo-data-status"] });
      message.success(`Removed ${count(res.removed_proceedings, "demo case")} and ${count(res.removed_evidence, "demo evidence item")}.`);
    },
    onError: (err: Error) => message.error(err.message || "Could not remove demo data."),
  });

  function confirmRemove() {
    if (!st?.has_demo_data) return;
    const codes = st.synthetic_proceedings.map((p) => p.code).join(", ");
    modal.confirm({
      title: "Remove the demo data?",
      icon: <ExclamationCircleOutlined />,
      content: (
        <>
          <p>
            This permanently deletes the made-up cases{codes ? ` (${codes})` : ""} and{" "}
            {count(st.synthetic_evidence_count, "made-up evidence item")}, with their claims, drafts, citations, chronology,
            analysis and binders.
          </p>
          <p>
            Your own cases ({st.real_proceedings_count}) and evidence items ({st.real_evidence_count}) are not deleted.
          </p>
        </>
      ),
      okText: "Remove demo data",
      okType: "danger",
      cancelText: "Cancel",
      onOk: () => remove.mutateAsync(),
    });
  }

  const items = (code: string) =>
    demoProceedingMenuItems(code, { open: () => navigate(`/c/${code}`), copy: (text, what) => copyText(message, text, what) });

  return (
    <>
      <SectionHead
        title="Demo data"
        lead="Made-up cases, so you can try the app without using your own files."
        how={
          <>
            <p>
              Made-up cases (such as <strong>C1</strong>, <strong>C2</strong> and <strong>C3</strong>) and their evidence
              items are marked as made up in the database.
            </p>
            <p>
              Removing demo data deletes only those records. If you imported a real file while viewing a demo case, the file
              stays with you and its link to the demo case is removed.
            </p>
            <p>To load the demo data again later, from the command line:</p>
            <p><code>docker compose -f apps/legal/server/compose.yaml exec app python manage.py seed_demo</code></p>
          </>
        }
      />
      {isPending ? (
        <Skeleton active paragraph={{ rows: 3 }} />
      ) : !st ? (
        <StatusBand tone="warn" title="Could not load demo data status." role="alert" />
      ) : (
        <>
          {st.has_demo_data ? (
            <StatusBand title={`Made-up demo data is present (${count(st.synthetic_proceedings.length, "case")}, ${count(st.synthetic_evidence_count, "evidence item")})`}>
              Take it out before you start on your own work, or keep it to practise.
            </StatusBand>
          ) : (
            <StatusBand tone="ok" title="No made-up demo data is present." />
          )}
          {lastResult && (
            <>
              <StatusBand
                tone="ok"
                role="status"
                title={`Removed ${count(lastResult.removed_proceedings, "demo case")} and ${count(lastResult.removed_evidence, "demo evidence item")}.`}
              />
              {lastResult.summary.length > 0 && (
                <ul className="settings-result-list">{lastResult.summary.map((line, i) => <li key={i}>{line}</li>)}</ul>
              )}
            </>
          )}
          {st.synthetic_proceedings.length > 0 && (
            <Block title="Demo cases">
              <ul className="settings-proc-list" aria-label="Demo cases">
                {st.synthetic_proceedings.map((p) => (
                  <li key={p.code} {...rowMenu.bind(() => items(p.code))}>
                    <RefLink to={`/c/${p.code}`}>{p.code}</RefLink>
                    <span>{p.title}</span>
                    <span className="settings-proc-meta set-end">{p.court_file_number}</span>
                    <MoreMenu label={`More actions for ${p.code}`} items={items(p.code)} />
                  </li>
                ))}
              </ul>
            </Block>
          )}
          <Block
            title="Your own work"
            hint={`${count(st.real_proceedings_count, "case")} and ${count(st.real_evidence_count, "evidence item")} of your own. Removing the demo data does not touch them.`}
          />
          <Block
            title="Remove demo data"
            hint={st.has_demo_data ? "Deletes the demo cases and their files for good. Your own cases and files stay." : "Nothing to remove."}
            action={
              <Button danger icon={<DeleteOutlined />} disabled={!st.has_demo_data} loading={remove.isPending} onClick={confirmRemove}>
                Remove demo data
              </Button>
            }
          />
        </>
      )}
      {rowMenu.menu}
    </>
  );
}
