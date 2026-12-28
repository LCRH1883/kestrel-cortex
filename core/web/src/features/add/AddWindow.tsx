import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Modal, Select } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useRef, useState } from "react";
import { useLocation, useMatch, useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { LockOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, chatUrl, correspondenceUrl, documentsUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { ChatImportModal } from "../chats/import/ChatImportModal";
import { importQueue, newRequestId, type FileState } from "../evidence/importQueue";
import { INBOX, sendImport, sendMailImport, toUploadFiles } from "../evidence/importUpload";
import { DropZone, FileRows, StartTiles, WhereFrom } from "./AddParts";
import { UPLOADED, addLabel, guessDest, isMailFile, planProblem, screenDest, type AddDest, type GuessAddDestination } from "./addRouting";
import "../evidence/dense.css";
import "./add.css";

/**
 * The Add window: the one way in for files. Each file gets a first guess of where it goes (Evidence,
 * Correspondence, Chats or Court document), changeable on its line. Evidence and correspondence are uploaded
 * here; a chat export or court document opens the screen that adds it, with the file already chosen.
 */
export function AddWindow({
  proceeding,
  initialFiles,
  onConsumeInitialFiles,
  guessProductDestination,
  onClose,
}: {
  proceeding?: string;
  initialFiles?: UploadFile[];
  onConsumeInitialFiles?: () => void;
  guessProductDestination?: GuessAddDestination;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const match = useMatch("/c/:code/*");
  const [form] = Form.useForm();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [chosen, setChosen] = useState<string>(proceeding ?? match?.params.code ?? INBOX);
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [dests, setDests] = useState<Record<string, AddDest>>({});
  const [states, setStates] = useState<Record<string, FileState>>({});
  const [busy, setBusy] = useState(false);
  const [chatFiles, setChatFiles] = useState<File[] | null>(null);
  const uploading = useRef(false);
  const screen = screenDest(location.pathname);
  const toInbox = chosen === INBOX;

  function addFiles(raw: File[], dest?: AddDest) {
    const rows = toUploadFiles(raw);
    setFiles((prev) => [...prev, ...rows]);
    setDests((prev) => ({ ...prev, ...Object.fromEntries(rows.map((r) => [r.uid, guessDest(r.name, dest ?? screen, guessProductDestination)])) }));
  }

  // Files dropped on the window (or anywhere while it is open) arrive through the provider. Each dropped file is
  // taken once, even when the effect runs twice for the same drop (React's development checks do that).
  const taken = useRef(new WeakSet<File>());
  useEffect(() => {
    if (!initialFiles?.length) return;
    const fresh = initialFiles.map((f) => f.originFileObj as File).filter((f) => f && !taken.current.has(f));
    fresh.forEach((f) => taken.current.add(f));
    if (fresh.length) addFiles(fresh);
    onConsumeInitialFiles?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialFiles]);

  const destOf = (f: UploadFile): AddDest => dests[f.uid] ?? "evidence";
  const uploadRows = files.filter((f) => UPLOADED.has(destOf(f)));
  const handOff = files.filter((f) => !UPLOADED.has(destOf(f)));
  const { pending, hasErrors, lockDestination, destination } = importQueue(uploadRows, states, "evidence");
  const problem = planProblem(handOff.map(destOf), !toInbox);
  const toDo = pending.size + handOff.length;
  const allDone = files.length > 0 && !busy && toDo === 0;
  const update = (uid: string, state: FileState) => setStates((s) => ({ ...s, [uid]: state }));

  async function send(confirmUid?: string): Promise<boolean> {
    const values = form.getFieldsValue(true);
    let clean = true;
    for (const f of uploadRows) {
      if (confirmUid ? confirmUid !== f.uid : !pending.has(f.uid)) continue;
      const requestId = states[f.uid]?.requestId ?? newRequestId();
      const onProgress = (progress: number) => update(f.uid, { requestId, status: "uploading", progress });
      onProgress(0);
      try {
        const file = f.originFileObj as File;
        const origin = {
          method: values.method ?? "own_records",
          received_from: values.received_from ?? "",
          received_on: values.received_on ?? "",
          conditions: values.conditions ?? "",
        };
        // Saved email is read into Correspondence by the mail import, which also keeps whose mailbox it came from.
        const result = isMailFile(f.name)
          ? await sendMailImport(
              file,
              requestId,
              { ...origin, proceeding: toInbox ? "" : chosen, custodian: (values.custodian ?? "").trim() },
              onProgress,
            )
          : await sendImport(
              file,
              {
                ...origin,
                proceeding: chosen,
                request_id: requestId,
                check_duplicate: confirmUid ? "" : "true",
                title: files.length === 1 ? values.title ?? "" : "",
                placed_in: destOf(f) === "correspondence" ? "correspondence" : "",
              },
              onProgress,
            );
        update(f.uid, { requestId, ...result });
        if (result.status !== "done") clean = false;
      } catch (e) {
        update(f.uid, { requestId, status: "error", error: (e as Error).message });
        clean = false;
      }
    }
    for (const key of ["evidence", "inbox", "correspondence", "case-correspondence"]) {
      void queryClient.invalidateQueries({ queryKey: [key] });
    }
    return clean;
  }

  async function add(confirmUid?: string) {
    if (uploading.current || problem) return;
    uploading.current = true;
    setBusy(true);
    try {
      const clean = await send(confirmUid);
      // Hand-offs leave this window, so they wait until every upload is confirmed.
      if (!clean || confirmUid || handOff.length === 0) return;
      const raw = handOff.map((f) => f.originFileObj as File);
      const court = handOff.find((f) => destOf(f) === "court");
      if (court) {
        onClose();
        navigate(documentsUrl(chosen) + "?add=1", { state: { addFile: court.originFileObj } });
      } else if (!toInbox) {
        onClose();
        navigate(chatsUrl(chosen) + "?review=new", { state: { reviewFiles: raw } });
      } else {
        setChatFiles(raw);
      }
    } finally {
      uploading.current = false;
      setBusy(false);
    }
  }

  function areaUrl(area: AddDest, label?: string) {
    if (area === "correspondence") {
      if (toInbox) return "/correspondence/inbox?mail_folder=all";
      return label ? correspondenceUrl(chosen, label) : `/c/${chosen}/correspondence`;
    }
    if (toInbox) return "/inbox";
    return label ? evidenceUrl(chosen, label) : `/c/${chosen}/evidence`;
  }

  const link = (label: string, area: AddDest) => {
    const text = <span className="mono">{label}</span>;
    return busy ? text : (
      <RefLink to={areaUrl(area, label)} title={`Open ${label}`} onClick={onClose}>{text}</RefLink>
    );
  };

  const go = (to: string) => {
    onClose();
    navigate(to);
  };

  const footer = (
    <div className="add-foot">
      <label className="add-foot-case">
        <span>Save to</span>
        <Select
          aria-label="Case"
          value={chosen}
          disabled={busy || lockDestination}
          onChange={setChosen}
          popupMatchSelectWidth={false}
          options={[
            { value: INBOX, label: "Inbox — decide later" },
            ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: proceedingName(p) })),
          ]}
        />
      </label>
      {allDone && destination ? (
        <>
          <Button onClick={onClose}>Close</Button>
          <Button type="primary" onClick={() => go(areaUrl(destination))}>
            {destination === "correspondence" ? "Open Correspondence" : toInbox ? "Open the Inbox" : "Open Evidence"}
          </Button>
        </>
      ) : allDone ? (
        <Button onClick={onClose}>Close</Button>
      ) : (
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="primary" onClick={() => void add()} loading={busy} disabled={toDo === 0 || !!problem}>
            {busy ? "Adding…" : addLabel(toDo)}
          </Button>
        </>
      )}
    </div>
  );

  return (
    <>
      <Modal
        open={chatFiles === null}
        title={toInbox ? "Add to the Inbox" : "Add to the case"}
        onCancel={busy ? undefined : onClose}
        closable={!busy}
        mask={{ closable: !busy }}
        footer={footer}
        width={720}
        className="add-window"
        destroyOnHidden
      >
        <Form form={form} layout="vertical" disabled={busy} requiredMark="optional" className="import-form" initialValues={{ method: "own_records" }}>
          <DropZone onFiles={addFiles} compact={files.length > 0} />
          {files.length === 0 ? (
            <>
              <h3 className="add-or">Or pick what you are adding</h3>
              <StartTiles
                inCase={!toInbox}
                onFiles={addFiles}
                onChat={() => (toInbox ? setChatFiles([]) : go(chatsUrl(chosen) + "?review=new"))}
                onCourt={() => go(documentsUrl(chosen) + "?add=1")}
                onCaseLaw={() => go(`/c/${chosen}/authorities?view=research`)}
              />
            </>
          ) : (
            <>
              <h3 className="add-or">
                {files.length} file{files.length === 1 ? "" : "s"}
                <span className="add-quiet">Each one goes where it is marked. Change any line.</span>
              </h3>
              <FileRows
                files={files}
                dests={dests}
                states={states}
                inCase={!toInbox}
                toInbox={toInbox}
                busy={busy}
                link={link}
                onDest={(uid, dest) => setDests((d) => ({ ...d, [uid]: dest }))}
                onRemove={(uid) => setFiles((fs) => fs.filter((x) => x.uid !== uid))}
                onSeparate={(uid) => void add(uid)}
              />
              {/* An email's title is its subject, so the Title field is for one other file only. */}
              <WhereFrom
                single={files.length === 1 && !isMailFile(files[0].name)}
                mail={files.some((f) => isMailFile(f.name))}
              />
            </>
          )}
        </Form>
        {problem && <Alert type="warning" showIcon title={problem} />}
        {hasErrors && !busy && (
          <Alert
            type="warning"
            showIcon
            title="Check the files marked “Not confirmed”"
            description="Add again to retry them in the same place. Files already saved won’t be added twice."
          />
        )}
        <p className="add-promise"><LockOutlined aria-hidden /> Originals are kept unchanged. Correspondence is not evidence until you make an evidence copy.</p>
      </Modal>
      {chatFiles !== null && (
        <ChatImportModal
          open
          droppedFiles={chatFiles}
          onClose={onClose}
          onImported={(label, code) => go(chatUrl(code, label))}
        />
      )}
    </>
  );
}
