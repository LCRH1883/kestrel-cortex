import { WarningFilled } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Modal } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { restoreBackup } from "./desktopBridge";
import { LostMarksList } from "./RestoreResult";
import { cancelRestore, compareBackup, confirmRestore, RESTORE_KEY, useRestoreStatus } from "./restoreApi";
import { kindLines, many, problems, STEPS, stepStates, STEP_WORDS, WORD, type RestorePlan } from "./restoreWords";
import { StatusBand } from "./SettingsParts";
import type { BackupRecordItem } from "./settingsTypes";
import "./restore.css";

const codeOf = (err: unknown) => (err instanceof ApiError ? err.data?.code : undefined);

/** "Restore…": check and compare, show what would change, ask for the word, then hand over to the desktop app. */
export function useRestore() {
  const queryClient = useQueryClient();
  const [backup, setBackup] = useState<BackupRecordItem | null>(null);
  const [typed, setTyped] = useState("");
  const compare = useMutation({ mutationFn: compareBackup });
  const run = useMutation({
    mutationFn: async (plan: RestorePlan) => {
      const { key } = await confirmRestore(plan.id, typed);
      const said = await restoreBackup({ plan: plan.id, word: typed, key }).catch((err: unknown) => {
        throw new Error(typeof err === "string" ? err : "The app did not say how the restore ended. Restart it to be sure.");
      });
      if (said.state === "failed") throw new Error(said.message ?? "Nothing was restored.");
    },
    onError: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings-backups"] }); // a safety backup may have been made
      void queryClient.invalidateQueries({ queryKey: RESTORE_KEY });
    },
  });

  function open(b: BackupRecordItem) {
    setBackup(b);
    setTyped("");
    run.reset();
    compare.mutate(b.id);
  }
  function close() {
    if (run.isPending || run.isSuccess) return;
    if (compare.isPending || compare.data) void cancelRestore().catch(() => undefined);
    setBackup(null);
    compare.reset();
  }
  const working = run.isPending || run.isSuccess;
  const plan = compare.data;
  const ready = !!plan && !working && !run.isError && !compare.isPending;

  const dialog = (
    <Modal
      open={backup !== null}
      title={backup ? `Restore the backup of ${formatDateTime(backup.created_at)}` : ""}
      width={720}
      closable={!working}
      mask={{ closable: false }}
      keyboard={!working}
      onCancel={close}
      destroyOnHidden
      footer={
        working ? null : (
          <>
            <Button key={ready ? "ready" : "other"} autoFocus onClick={close}>
              {ready || compare.isPending ? "Cancel" : "Close"}
            </Button>
            {backup && !ready && !compare.isPending && codeOf(compare.error) !== "damaged_evidence" && (
              <Button onClick={() => open(backup)}>Compare again</Button>
            )}
            {ready && (
              <Button danger type="primary" disabled={typed !== WORD} onClick={() => run.mutate(plan)}>
                Back up, then restore
              </Button>
            )}
          </>
        )
      }
    >
      {compare.isPending ? (
        <Checking />
      ) : compare.isError ? (
        <StatusBand
          tone="warn"
          role="alert"
          title={compare.error.message}
          actions={codeOf(compare.error) === "damaged_evidence" && <RefLink to="/settings?section=diagnostics">Open Diagnostics</RefLink>}
        />
      ) : working ? (
        <Restoring />
      ) : run.isError ? (
        <StatusBand tone="warn" role="alert" title="Nothing was restored">{run.error.message}</StatusBand>
      ) : (
        plan && <Comparison plan={plan} typed={typed} onType={setTyped} />
      )}
    </Modal>
  );
  return { open, dialog };
}

function Checking() {
  const status = useRestoreStatus(true);
  const states = stepStates(status.data?.comparing?.step ?? "");
  return (
    <div className="set-how">
      <p role="status">Checking. This changes nothing, and can take several minutes for a large backup.</p>
      <ol className="set-steps">
        {STEPS.map(([key, words], i) => (
          <li key={key} aria-current={states[i] === "now" ? "step" : undefined}>
            <span>{words}</span>
            <span className="set-step-state">{STEP_WORDS[states[i]]}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Restoring() {
  return (
    <>
      <StatusBand tone="info" role="status" title="Restoring. Keep the app open.">
        This can take several minutes. Screens say “reconnecting” meanwhile.
      </StatusBand>
      <div className="set-how set-gap">
        <ol>
          <li>The app’s services stop.</li>
          <li>A safety backup of the present state is made and checked.</li>
          <li>The backup takes its place, and missing evidence files are added.</li>
          <li>The app starts again, and you sign in.</li>
        </ol>
        <p>If any of this fails, the app goes back to your data as it is now.</p>
      </div>
    </>
  );
}

function Comparison({ plan, typed, onType }: { plan: RestorePlan; typed: string; onType: (word: string) => void }) {
  const found = problems(plan);
  const lines = kindLines(plan.kinds);
  return (
    <>
      {found.length > 0 && (
        <ul className="set-problems" aria-label="Before you decide">
          {found.map((p) => (
            <li key={p.key}>
              <WarningFilled className="set-mark-warn" aria-label="Note" />
              <div>
                <strong>{p.title}</strong>
                <span className="settings-note">{p.text}</span>
                {p.key === "erased" && <Erased plan={plan} />}
                {p.key === "marks" && plan.marks.named.length > 0 && (
                  <details>
                    <summary>Show which</summary>
                    <LostMarksList marks={plan.marks} />
                  </details>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <h3 className="set-dialog-head">What changes</h3>
      {lines.length === 0 ? (
        <p>Your records are the same as in the backup.</p>
      ) : (
        <table className="set-table" aria-label="What changes, by kind of record">
          <thead>
            <tr>
              <th>Kind</th>
              <th className="set-count">New since, will go</th>
              <th className="set-count">Changed since, go back</th>
              <th className="set-count">Only in the backup, come back</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.name}>
                <td>{l.name}</td>
                {[l.goes, l.back, l.comes].map((n, i) => <td key={i} className="num set-count">{n || "—"}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ul className="set-facts">
        <li>Evidence files are only added. None is changed or removed.</li>
        <li>A safety backup is made first. Restoring that one undoes this.</li>
        <li>Everyone is signed out, and AI agents need new access keys.</li>
      </ul>
      <label className="settings-field-label" htmlFor="restore-word">Type {WORD} to continue</label>
      <Input id="restore-word" className="set-word" value={typed} autoComplete="off" spellCheck={false} onChange={(e) => onType(e.target.value)} />
    </>
  );
}

function Erased({ plan }: { plan: RestorePlan }) {
  const { named, cases, items } = plan.erased;
  const unnamed = cases + items - named.length;
  return (
    <details>
      <summary>Show which</summary>
      <ul className="settings-result-list">
        {named.map((e, i) => <li key={i}>{e.model === "cases.Proceeding" ? `Case ${e.name}` : e.name}</li>)}
        {unnamed > 0 && <li>{many(unnamed, "sealed file")}, not named here</li>}
      </ul>
    </details>
  );
}
