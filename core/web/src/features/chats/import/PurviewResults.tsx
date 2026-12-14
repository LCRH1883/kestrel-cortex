import type { ReactNode } from "react";
import { groupByConversation, plural, purviewDone } from "./purview";
import type { PurviewFile, PurviewResponse } from "./types";

const FACT_NAMES: Record<string, string> = {
  conversation_name: "conversation name",
  thread_id: "ThreadId",
  participants: "participants",
  custodian: "custodian",
  status: "item status",
  date: "date",
};

/** A shaped mark plus a visible word: state is never shown by colour alone. */
function State({ mark, children }: { mark: string; children: ReactNode }) {
  return (
    <span className="chat-imp-state">
      <span className={`dot ${mark}`} aria-hidden />
      {children}
    </span>
  );
}

function FileState({ f }: { f: PurviewFile }) {
  return f.status === "imported" ? <State mark="ok">Imported</State> : <State mark="m-ring">Already imported</State>;
}

function Label({ f }: { f: PurviewFile }) {
  if (f.label) return <span className="id">{f.label}</span>;
  return <span className="chat-imp-muted">Stored earlier, not in this proceeding</span>;
}

function ChatsTable({ chats }: { chats: PurviewFile[] }) {
  const groups = groupByConversation(chats);
  return (
    <table className="chat-imp-table chat-imp-pv-table">
      <caption>
        {plural(chats.length, "chat transcript")} in {plural(groups.length, "conversation")}. Each file is its own
        evidence item and is being read now.
      </caption>
      <thead>
        <tr>
          <th scope="col">Conversation</th>
          <th scope="col">File</th>
          <th scope="col">Custodian</th>
          <th scope="col">Evidence</th>
          <th scope="col">State</th>
        </tr>
      </thead>
      <tbody>
        {groups.flatMap((g) =>
          g.files.map((f, i) => (
            <tr key={f.file}>
              {i === 0 && (
                <th scope="rowgroup" rowSpan={g.files.length} className="chat-imp-pv-conv">
                  {g.name}
                  {!f.in_report && <div className="chat-imp-muted">Not in the item report</div>}
                </th>
              )}
              <td title={f.file}>{f.name} {f.reason}</td>
              <td>{f.custodian || <span className="chat-imp-muted">Not stated</span>}</td>
              <td>
                <Label f={f} />
              </td>
              <td>
                <FileState f={f} />
              </td>
            </tr>
          )),
        )}
      </tbody>
    </table>
  );
}

/** What importing a Purview export folder did: chats, other HTML kept, failures and the export's own gaps. */
export function PurviewResults({ result, running }: { result: PurviewResponse; running: boolean }) {
  const done = purviewDone(result);
  const { export: exp, chats, kept, failed, gaps } = result;
  return (
    <div className="chat-imp-results" aria-live="polite">
      <div className="chat-imp-results-title">
        Purview export {exp.name || exp.folder}
        {exp.date ? ` (${exp.date})` : ""}: {done} of {plural(result.total, "HTML file")} {running ? "so far" : "done"}
      </div>
      <div className="chat-imp-line">
        {running ? (
          <State mark="m-running">Importing, {result.total - done} to go</State>
        ) : result.next_offset !== null ? (
          <State mark="warn">Stopped early. Choose Import again to continue; nothing is stored twice.</State>
        ) : failed.length ? (
          <State mark="warn">Finished, with {plural(failed.length, "file")} that could not be stored</State>
        ) : (
          <State mark="ok">Finished</State>
        )}
      </div>
      <dl className="chat-imp-facts">
        <dt>Chats</dt>
        <dd>{plural(chats.length, "transcript")} imported as chats</dd>
        <dt>Other HTML</dt>
        <dd>{plural(kept.length, "file")} kept as ordinary evidence</dd>
        <dt>Known gaps</dt>
        <dd>
          {result.gap_count === 0
            ? "None reported by Purview"
            : `${plural(result.gap_count, "item")} Purview could not retrieve`}
        </dd>
        <dt>Left in folder</dt>
        <dd>
          {plural(result.other_files, "other file")} (pictures and attachments next to the transcripts) not imported
        </dd>
        {exp.columns_missing.length > 0 && (
          <>
            <dt>Item report</dt>
            <dd>
              <State mark="warn">
                No column for: {exp.columns_missing.map((c) => FACT_NAMES[c] ?? c).join(", ")}. Those facts are left blank.
              </State>
            </dd>
          </>
        )}
      </dl>

      {chats.length > 0 && <ChatsTable chats={chats} />}

      {kept.length > 0 && (
        <table className="chat-imp-table chat-imp-pv-table">
          <caption>Kept as ordinary evidence</caption>
          <thead>
            <tr>
              <th scope="col">File</th>
              <th scope="col">Custodian</th>
              <th scope="col">Evidence</th>
              <th scope="col">State</th>
            </tr>
          </thead>
          <tbody>
            {kept.map((f) => (
              <tr key={f.file}>
                <td title={f.file}>{f.name} {f.reason}</td>
                <td>{f.custodian || <span className="chat-imp-muted">Not stated</span>}</td>
                <td>
                  <Label f={f} />
                </td>
                <td>
                  <FileState f={f} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {failed.length > 0 && (
        <table className="chat-imp-table chat-imp-pv-table">
          <caption>Could not be stored. Fix the file and import the export again.</caption>
          <thead>
            <tr>
              <th scope="col">File</th>
              <th scope="col">What went wrong</th>
            </tr>
          </thead>
          <tbody>
            {failed.map((f) => (
              <tr key={f.file}>
                <td title={f.file}>{f.name}</td>
                <td>
                  <State mark="error">{f.error}</State>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {gaps.length > 0 && (
        <table className="chat-imp-table chat-imp-pv-table">
          <caption>
            Known gaps: {plural(result.gap_count, "item")} the export's own report says Purview could not retrieve.
            {result.gap_count > gaps.length ? ` The first ${gaps.length} are listed.` : ""} These messages are not in
            the export.
          </caption>
          <thead>
            <tr>
              <th scope="col">Conversation</th>
              <th scope="col">Custodian</th>
              <th scope="col">Date</th>
              <th scope="col">Purview status</th>
              <th scope="col">Report row</th>
            </tr>
          </thead>
          <tbody>
            {gaps.map((g) => (
              <tr key={`${g.report}:${g.row}`}>
                <td>{g.conversation_name || <span className="chat-imp-muted">Not named</span>}</td>
                <td>{g.custodian || <span className="chat-imp-muted">Not stated</span>}</td>
                <td className="chat-imp-num">{g.date}</td>
                <td>
                  <State mark="warn">{g.status}</State>
                </td>
                <td className="chat-imp-num" title={g.report}>
                  {g.row}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
