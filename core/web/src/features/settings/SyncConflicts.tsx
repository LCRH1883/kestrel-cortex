/** Settings › Sync: records two copies disagree on, and each way out. The words are in syncConflictCopy.ts. */
import { WarningFilled } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button } from "antd";
import { useNavigate } from "react-router-dom";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { ConflictMerge } from "./ConflictMerge";
import { fieldValue, visibleConflictRows, type ConflictChoice, type LinkedReview, type MergePicks, type SyncConflict } from "./sync";
import { getConflicts, resolveConflict } from "./syncApi";
import { conflictCopy, type ConflictAction } from "./syncConflictCopy";
import { Block } from "./SettingsParts";

function LinkedDecisions({ review }: { review: LinkedReview }) {
  return (
    <dl className="settings-proc-meta">
      <dt>On the server</dt>
      <dd>{review.server}</dd>
      <dt>On the desktop</dt>
      <dd>{review.desktop}</dd>
    </dl>
  );
}

/** The two links side by side, oldest first (the one a merge keeps). */
function DuplicateLinks({ review }: { review: LinkedReview }) {
  const links = review.links ?? [];
  return (
    <table className="set-table set-table--top set-compare">
      <thead>
        <tr>
          <th>Link</th>
          <th>Direction</th>
          <th>Note</th>
          <th>Made</th>
          <th>Cited by</th>
        </tr>
      </thead>
      <tbody>
        {links.map((link, index) => (
          <tr key={link.uuid}>
            <td>{index === 0 ? "Older (kept if merged)" : "Newer"}</td>
            <td>{link.direction}{link.reviewed ? " · reviewed" : " · draft"}</td>
            <td>{link.note ? fieldValue(link.note) : "(no note)"}</td>
            <td>
              {formatDateTime(link.created_at)}{link.author ? ` by ${link.author}` : ""}
            </td>
            <td>{link.citations === 1 ? "1 record" : `${link.citations} records`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function FieldTable({ c }: { c: SyncConflict }) {
  const deletedOnServer = c.op === "U" && Object.keys(c.server_fields || {}).length === 0;
  return (
    <table className="set-table set-table--top set-compare">
      <thead>
        <tr>
          <th>Field</th>
          <th>On the server</th>
          <th>On the desktop</th>
        </tr>
      </thead>
      <tbody>
        {c.changed_fields.map((f) => {
          const server = deletedOnServer ? "(deleted on server)" : fieldValue(c.server_fields[f]);
          const desktop = fieldValue(c.desktop_fields[f]);
          const differs = server === desktop ? undefined : "set-differs";
          return (
            <tr key={f}>
              <td>{f.replace(/_/g, " ")}</td>
              <td className={differs}>{server}</td>
              <td className={differs}>{desktop}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function ConflictRow({ c, review, onChoose, busy }: {
  c: SyncConflict;
  review?: LinkedReview;
  onChoose: (action: ConflictAction, picks?: MergePicks) => void;
  busy: boolean;
}) {
  const navigate = useNavigate();
  const copy = conflictCopy(c, review);
  const merge = !review && copy.merge ? copy.merge : null;
  const showFields = !merge && !c.withheld && !review && (copy.kind === "edited_both" || copy.kind === "deleted_on_server")
    && c.changed_fields.length > 0;
  return (
    <li id={`sync-conflict-${c.id}`} className="set-conflict">
      <div className="settings-backup-main">
        <div className="set-mark-line">
          <WarningFilled className="set-mark-warn" aria-hidden />
          <strong>{copy.title}</strong> <span className="settings-proc-meta">· {formatDateTime(c.created_at)}</span>
        </div>
        <span className="settings-proc-meta">{copy.explanation}</span>
        {review && !review.kind && <LinkedDecisions review={review} />}
        {review?.kind === "duplicate_link" && <DuplicateLinks review={review} />}
        {showFields && <FieldTable c={c} />}
        {merge && <ConflictMerge key={c.shown_token} c={c} action={merge} busy={busy} onSave={(picks) => onChoose(merge, picks)} />}
        {copy.links.length > 0 && (
          <div className="set-inline">
            {copy.links.map((link) => (
              <a
                key={link.href}
                href={link.href}
                onClick={(event) => {
                  if (link.href.startsWith("#")) return; // another conflict in this list
                  event.preventDefault();
                  navigate(link.href);
                }}
              >
                {link.label}
              </a>
            ))}
          </div>
        )}
        {copy.actions.length > 0 && (
          <ul className="settings-result-list">
            {copy.actions.map((action) => (
              <li key={action.choice}>
                <strong>{action.label}:</strong> {!action.enabled && action.reason ? action.reason : action.effect}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="settings-actions">
        {copy.actions.map((action) => (
          <Button key={action.choice} disabled={busy || !action.enabled} onClick={() => onChoose(action)}>
            {action.label}
          </Button>
        ))}
      </div>
      {!!copy.refused?.length && (
        <ul className="settings-result-list settings-proc-meta" aria-label="Not possible here">
          {copy.refused.map((choice) => (
            <li key={choice.label}>
              <strong>Not possible: {choice.label}.</strong> {choice.reason}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

const DONE: Record<string, string> = {
  duplicate_link_apply_desktop: "Merged the two links into one.",
  duplicate_link_keep_server: "Kept both links.",
  linked_review_apply_desktop: "Applied the linked desktop decision.",
  linked_review_keep_server: "Kept the linked server decision.",
  deferred_delete_keep_server: "Deleted the record on this computer, as on the server.",
  missing_target_keep_server: "Discarded the desktop's change.",
  edited_both_merge: "Saved the merged record.",
  edited_both_keep_both: "Kept both records.",
};

function SyncConflicts() {
  const { message, modal } = AntApp.useApp();
  const queryClient = useQueryClient();
  const conflicts = useQuery({ queryKey: ["sync-conflicts"], queryFn: getConflicts, retry: false });
  const resolve = useMutation({
    mutationFn: ({ id, choice, reviewToken, shownToken, picks }: {
      id: number; choice: ConflictChoice; reviewToken?: string; shownToken?: string | null; picks?: MergePicks;
    }) => resolveConflict(id, choice, reviewToken, shownToken, picks),
    onSuccess: async (c) => {
      await queryClient.invalidateQueries({ queryKey: ["sync-conflicts"] });
      const done = DONE[`${c.kind}_${c.status}`];
      message.success(done ?? (c.status === "keep_server" ? "Kept the server version." : "Used the desktop version."));
    },
    onError: (err: Error) => {
      message.error(err.message || "Could not resolve the conflict.");
      return queryClient.invalidateQueries({ queryKey: ["sync-conflicts"] });
    },
  });
  const list = visibleConflictRows(conflicts.data?.conflicts ?? []);
  if (conflicts.isError || list.length === 0) return null; // staff only; shown only when something waits

  function choose(c: SyncConflict, action: ConflictAction, review?: LinkedReview, picks?: MergePicks) {
    if (!review) {
      resolve.mutate({ id: c.id, choice: action.choice, shownToken: c.shown_token, picks });
      return;
    }
    const duplicate = review.kind === "duplicate_link";
    modal.confirm({
      title: duplicate ? `${action.label}?` : action.choice === "keep_server"
        ? "Keep the server decision and its linked records?"
        : "Apply the desktop decision and its linked records?",
      content: (
        <>
          {duplicate ? <DuplicateLinks review={review} /> : <LinkedDecisions review={review} />}
          <p>{action.effect}</p>
        </>
      ),
      okText: action.label,
      onOk: () => resolve.mutateAsync({ id: c.id, choice: action.choice, reviewToken: review.token }).catch(() => undefined),
    });
  }

  return (
    <Block
      title={`${list.length} ${list.length === 1 ? "sync conflict needs" : "sync conflicts need"} your choice`}
      hint="Two copies of a case disagree. Your choice reaches every computer on its next sync."
    >
      <ul className="settings-proc-list" aria-label="Sync conflicts">
        {list.map(({ conflict, review }) => (
          <ConflictRow
            key={conflict.id}
            c={conflict}
            review={review}
            busy={resolve.isPending}
            onChoose={(action, picks) => choose(conflict, action, review, picks)}
          />
        ))}
      </ul>
    </Block>
  );
}

/** Conflicts on this copy: on the server all of them, on a desktop its own (e.g. a server delete that waits for local work). */
export function SyncConflictsBlock() {
  return <SyncConflicts />;
}
