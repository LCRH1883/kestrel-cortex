import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Modal, Skeleton } from "antd";
import { useState } from "react";
import { lostMarks, markRestoreSeen, RESTORE_KEY, type RestoreStatus } from "./restoreApi";
import { hiddenMarks, many, markWords, type LostMarks } from "./restoreWords";
import { StatusBand } from "./SettingsParts";
import type { BackupRecordItem } from "./settingsTypes";

/** On the Backups page after a restore: how it went, how to undo it, and the marks to set again. */
export function RestoreResult({ status, backups, onUndo }: {
  status?: RestoreStatus;
  backups: BackupRecordItem[];
  onUndo: (backup: BackupRecordItem) => void;
}) {
  const queryClient = useQueryClient();
  const [listing, setListing] = useState(false);
  const seen = useMutation({
    mutationFn: markRestoreSeen,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: RESTORE_KEY }),
  });
  if (!status) return null;
  const { last, undone_at: undoneAt } = status;
  const ok = <Button loading={seen.isPending} onClick={() => seen.mutate()}>OK</Button>;
  const undo = status.offered ? backups.find((b) => b.id === last?.undo_id) : undefined;
  const actions = last && (
    <>
      {last.marks_lost > 0 && <Button onClick={() => setListing(true)}>Lost marks…</Button>}
      {undo && <Button onClick={() => onUndo(undo)}>Undo this restore…</Button>}
    </>
  );
  return (
    <>
      {undoneAt && (
        <StatusBand tone="warn" role="status" title="The last restore did not finish" actions={ok}>
          It was stopped on {formatDateTime(undoneAt)}. Your data is as it was before it.
        </StatusBand>
      )}
      {last && !last.seen && !undoneAt && (
        <StatusBand
          tone={last.marks_lost || last.pair_again || last.files_away ? "warn" : "ok"}
          role="status"
          title={`Restored on ${formatDateTime(last.at)}: your data is as it was on ${formatDateTime(last.backup_made_at)}`}
          actions={<>{actions}{ok}</>}
        >
          The state from just before is in the safety backup {last.safety_name}.{" "}
          {last.files_added > 0 && `${many(last.files_added, "evidence file")} added. `}
          {last.files_away > 0 && `${many(last.files_away, "file")} not added, because the drive was away. `}
          {last.marks_lost > 0 && `${many(last.marks_lost, "mark")} set since the backup ${last.marks_lost === 1 ? "is" : "are"} gone; set ${last.marks_lost === 1 ? "it" : "them"} again. `}
          {last.pair_again && <>Sync has stopped. <RefLink to="/settings?section=sync">Pair again</RefLink></>}
        </StatusBand>
      )}
      {last && last.seen && !undoneAt && (
        <div className="set-last-restore">
          <span className="settings-note">Last restore: {formatDateTime(last.at)}, to the backup of {formatDateTime(last.backup_made_at)}.</span>
          {actions}
        </div>
      )}
      <Modal open={listing} title="Marks that were lost in the restore" footer={<Button onClick={() => setListing(false)}>Close</Button>}
        onCancel={() => setListing(false)} destroyOnHidden>
        <LostMarksNow />
      </Modal>
    </>
  );
}

function LostMarksNow() {
  const marks = useQuery({ queryKey: [...RESTORE_KEY, "marks"], queryFn: lostMarks, staleTime: 0 });
  if (marks.isPending) return <Skeleton active title={false} />;
  if (marks.isError) return <StatusBand tone="warn" role="alert" title={marks.error.message} />;
  return (
    <>
      <p>These were set after the backup was made. Open each file and set its mark again.</p>
      <LostMarksList marks={marks.data} />
    </>
  );
}

export function LostMarksList({ marks }: { marks: LostMarks }) {
  const hidden = hiddenMarks(marks.hidden);
  return (
    <>
      {marks.named.length > 0 && (
        <ul className="set-lost">
          {marks.named.map((m) => (
            <li key={`${m.case} ${m.label} ${m.kind}`}>
              {m.url ? <RefLink to={m.url} newTab>{m.label}</RefLink> : m.label} {m.title}
              <span className="settings-note">{markWords(m.kind)}, in {m.case}</span>
            </li>
          ))}
        </ul>
      )}
      {hidden && <p className="settings-note">{hidden}</p>}
      {marks.again > 0 && <p className="settings-note">{many(marks.again, "mark")} set again already.</p>}
    </>
  );
}
