import { InboxOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Form, Input, Modal, Radio, Select, Typography, Upload } from "antd";
import type { UploadFile } from "antd";
import { useEffect, useMemo, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { METHODS } from "../../inbox/types";
import { MAX_UPLOAD_BYTES, errorText, fetchProfiles, formatBytes, importPath, importPurview, newRequestId, profilesKey, uploadChats } from "./api";
import { FormatCheck } from "../../formatCheck/FormatCheck";
import { FolderPicker } from "./FolderPicker";
import { DATE_ORDER_LABELS, ImportResults } from "./ImportResults";
import { mergePurviewPages } from "./purview";
import { PurviewResults } from "./PurviewResults";
import type { ChatImportFields, ChatImportResult, DateOrderValue, PickedPath, PurviewResponse } from "./types";
import "./chatImport.css";

const INBOX = "__inbox__";
type Source = "upload" | "folder";

interface Props {
  open: boolean;
  onClose: () => void;
  /**
   * Called when the user chooses "Open chat" after importing one file into a proceeding, with the evidence
   * label and the proceeding it went into (which may differ from `proceeding` if the user changed it).
   */
  onImported?: (label: string, proceeding: string) => void;
  /** Proceeding code to import into by default; omitted means the Evidence Inbox. */
  proceeding?: string;
  /** Files dropped on the screen; added to the upload list. */
  droppedFiles?: File[];
}

interface FormValues {
  proceeding: string;
  method: string;
  received_from?: string;
  received_on?: string;
  timezone: string;
  timezone_confirmed: boolean;
  date_order: DateOrderValue;
  self_name?: string;
  profile_key: string;
  title?: string;
}

function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function zoneOptions(current: string): { value: string; label: string }[] {
  let zones: string[] = [];
  try {
    zones = Intl.supportedValuesOf("timeZone");
  } catch {
    zones = [];
  }
  const all = new Set(zones);
  all.add("UTC");
  all.add(current);
  return [...all].sort().map((z) => ({ value: z, label: z.replace(/_/g, " ") }));
}

/**
 * Import WhatsApp, SMS and similar chat exports. A fresh dialog session starts each time it opens, so
 * request ids (and therefore idempotent retries) last exactly as long as one session.
 */
export function ChatImportModal(props: Props) {
  const [session, setSession] = useState(0);
  const [wasOpen, setWasOpen] = useState(props.open);
  if (props.open !== wasOpen) {
    setWasOpen(props.open);
    if (props.open) setSession((s) => s + 1);
  }
  return <ChatImportDialog key={session} {...props} />;
}

function ChatImportDialog({ open, onClose, onImported, proceeding, droppedFiles }: Props) {
  const queryClient = useQueryClient();
  const [form] = Form.useForm<FormValues>();
  const [source, setSource] = useState<Source>("upload");
  const [files, setFiles] = useState<UploadFile[]>([]);
  useEffect(() => {
    if (!open || !droppedFiles?.length) return;
    setFiles((prev) => [
      ...prev,
      ...droppedFiles.map((f, i) => ({
        uid: `drop-${Date.now()}-${i}`,
        name: f.name,
        size: f.size,
        type: f.type,
        originFileObj: f as UploadFile["originFileObj"],
      })),
    ]);
  }, [open, droppedFiles]);
  const [picked, setPicked] = useState<PickedPath | null>(null);
  const [destinations] = useState(() => new Map<string, string>());
  const [fileIds] = useState(() => new Map<string, string>());
  const [pathIds] = useState(() => new Map<string, string>());
  const [results, setResults] = useState<ChatImportResult[]>([]);
  const [purview, setPurview] = useState<PurviewResponse | null>(null);
  const [importedInto, setImportedInto] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const profiles = useQuery({ queryKey: profilesKey, queryFn: fetchProfiles, staleTime: 5 * 60_000 });
  const zone = useMemo(browserZone, []);
  const zones = useMemo(() => zoneOptions(zone), [zone]);

  const folders = !!profiles.data?.import_folders;
  const tooBig = files.filter((f) => (f.size ?? 0) > MAX_UPLOAD_BYTES);
  const ready = source === "upload" ? files.length > 0 && tooBig.length === 0 : !!picked;
  const isPurview = source === "folder" && !!picked?.purview;
  const single = (source === "folder" && !isPurview) || files.length === 1;

  function resultForDestination(result: ChatImportResult): ChatImportResult {
    if (result.chat !== false) return result;
    return { ...result, status: "error", errors: [result.detail + " Nothing was filed here. Check the original destination."] };
  }

  async function submit() {
    const values = await form.validateFields();
    const keys = source === "upload" ? files.map(f => `file:${f.uid}`) : picked ? [`path:${picked.path}`] : [];
    if (keys.some(key => destinations.has(key) && destinations.get(key) !== values.proceeding)) {
      setResults([]);
      setPurview(null);
      setError("These files were already submitted to another destination. Check the original destination before importing again.");
      return;
    }
    keys.forEach(key => destinations.set(key, values.proceeding));
    setBusy(true);
    setError(undefined);
    const fields: ChatImportFields = {
      proceeding: values.proceeding === INBOX ? "" : values.proceeding,
      method: values.method,
      received_from: values.received_from?.trim() ?? "",
      received_on: values.received_on ?? "",
      timezone: values.timezone ?? zone,
      timezone_confirmed: !!values.timezone_confirmed,
      date_order: values.date_order ?? "",
      self_name: values.self_name?.trim() ?? "",
      profile_key: values.profile_key ?? "",
      title: single ? values.title?.trim() ?? "" : "",
    };
    try {
      if (source === "upload") {
        const batch = files.map((f) => {
          if (!fileIds.has(f.uid)) fileIds.set(f.uid, newRequestId());
          return { file: f.originFileObj as File, name: f.name, requestId: fileIds.get(f.uid)! };
        });
        const res = await uploadChats(batch, fields);
        setResults(res.results.map(resultForDestination));
        setPurview(null);
        setImportedInto(res.proceeding);
      } else if (picked?.purview) {
        // A page of the export at a time; a page sent again stores nothing twice, so Retry starts over safely.
        setResults([]);
        let all: PurviewResponse | null = null;
        let offset: number | null = 0;
        while (offset !== null) {
          all = mergePurviewPages(all, await importPurview(picked.path, fields, offset));
          setPurview(all);
          offset = all.next_offset;
        }
        setImportedInto(all?.proceeding ?? null);
      } else if (picked) {
        if (!pathIds.has(picked.path)) pathIds.set(picked.path, newRequestId());
        const res = await importPath(picked.path, pathIds.get(picked.path)!, fields);
        setResults([{ ...res, filename: picked.dir ? `${picked.name} (folder)` : picked.name }].map(resultForDestination));
        setPurview(null);
        setImportedInto(res.proceeding);
      }
      queryClient.invalidateQueries({ queryKey: ["chats"] });
      queryClient.invalidateQueries({ queryKey: ["evidence"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    } catch (e) {
      setError(`${errorText(e)}. Retrying is safe: ${isPurview ? "files already stored are not stored again" : "the same files keep their request ids"}.`);
    } finally {
      setBusy(false);
    }
  }

  const ok = results.filter((r) => r.status !== "error");
  const openLabel = results.length === 1 && ok.length === 1 && importedInto && onImported ? ok[0].label : undefined;
  const hasErrors = results.some((r) => r.status === "error") || (isPurview && !!purview && (!!error || purview.failed.length > 0));

  return (
    <Modal
      open={open}
      title="Import chats"
      onCancel={onClose}
      width={800}
      destroyOnHidden
      mask={{ closable: !busy }}
      footer={[
        <FormatCheck key="check" size="middle" path="chats/check-format" accept=".txt,.zip,.html,.htm" what="a chat export (.txt, .zip or .html)" />,
        <Button key="close" onClick={onClose}>
          Close
        </Button>,
        openLabel && (
          <Button
            key="open"
            type="primary"
            onClick={() => {
              onImported?.(openLabel, importedInto!);
              onClose();
            }}
          >
            Open chat
          </Button>
        ),
        <Button
          key="import"
          type={openLabel ? "default" : "primary"}
          disabled={!ready}
          loading={busy}
          onClick={submit}
        >
          {hasErrors ? "Retry" : "Import"}
        </Button>,
      ]}
    >
      <Form<FormValues>
        form={form}
        className="chat-imp-form"
        layout="horizontal"
        labelCol={{ flex: "168px" }}
        labelAlign="start"
        labelWrap
        colon={false}
        disabled={busy}
        initialValues={{
          proceeding: proceeding || INBOX,
          method: "own_records",
          timezone: zone,
          timezone_confirmed: false,
          date_order: "",
          profile_key: "",
        }}
      >
        {folders && (
          <Radio.Group
            aria-label="Import from"
            className="chat-imp-source"
            value={source}
            onChange={(e) => setSource(e.target.value as Source)}
            options={[
              { value: "upload", label: "Upload files" },
              { value: "folder", label: "From import folder" },
            ]}
          />
        )}
        {source === "upload" ? (
          <>
            <Upload.Dragger
              className="chat-imp-dragger"
              multiple
              accept=".txt,.zip,.html,.htm,text/plain,text/html,application/zip"
              fileList={files}
              beforeUpload={() => false}
              onChange={({ fileList }) => setFiles(fileList)}
            >
              <div>
                <InboxOutlined aria-hidden /> Drop WhatsApp, SMS or KakaoTalk exports (.txt or .zip) or Teams transcripts (.html) here, or click to choose
              </div>
              <Typography.Text type="secondary" className="chat-imp-hint">
                The original is stored unchanged before anything is parsed. Uploads are limited to{" "}
                {formatBytes(MAX_UPLOAD_BYTES)} per file.{" "}
                {folders
                  ? "Use the import folder for larger exports and for unzipped folders with media."
                  : "Larger exports and unzipped folders with media need an import folder on the server, which is not set up here."}
              </Typography.Text>
            </Upload.Dragger>
            {tooBig.length > 0 && (
              <Alert
                className="chat-imp-alert"
                type="warning"
                showIcon
                title={`${tooBig.map((f) => f.name).join(", ")} ${tooBig.length === 1 ? "is" : "are"} over ${formatBytes(MAX_UPLOAD_BYTES)}. ${
                  folders ? "Import from the import folder instead." : "Ask for an import folder to be set up on the server."
                }`}
              />
            )}
          </>
        ) : (
          <>
            <div className="chat-imp-hint chat-imp-folder-intro">
              Files the server can read directly, with no upload size limit. Choose a single .txt, .html or .zip, or open an
              unzipped export folder and use it whole so its photos and files are kept as attachments. A Microsoft Purview
              eDiscovery export folder is offered as "Import Purview export" and brings in all of its Teams chats at once.
            </div>
            <FolderPicker value={picked} onChange={setPicked} disabled={busy} />
          </>
        )}

        <div className="chat-imp-section">Where and from whom</div>
        <Form.Item name="proceeding" label="Use in" rules={[{ required: true }]}>
          <Select
            showSearch={{ optionFilterProp: "label" }}
            loading={proceedings.isPending}
            options={[
              ...(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })),
              { value: INBOX, label: "Evidence Inbox — decide later" },
            ]}
          />
        </Form.Item>
        <Form.Item name="method" label="How was it obtained?">
          <Select options={METHODS} />
        </Form.Item>
        <Form.Item name="received_from" label="Who produced it" tooltip="The person or party whose phone or account this came from">
          <Input placeholder="Source of the chat export" maxLength={200} />
        </Form.Item>
        <Form.Item name="received_on" label="Date received">
          <Input type="date" />
        </Form.Item>

        <div className="chat-imp-section">How to read it</div>
        {isPurview && (
          <div className="chat-imp-hint chat-imp-under">
            Not used for a Purview export: Teams transcripts state their own times (UTC) and whose mailbox they came from.
          </div>
        )}
        <Form.Item
          label="Phone or account time zone"
          tooltip="Times in an export have no offset. Use the time zone the phone or account was set to when the chat was exported."
          style={{ marginBottom: 0 }}
        >
          <div className="chat-imp-zone">
            <Form.Item name="timezone" noStyle rules={[{ required: true, message: "Choose a time zone" }]}>
              <Select showSearch={{ optionFilterProp: "label" }} options={zones} aria-label="Time zone" />
            </Form.Item>
            <Form.Item name="timezone_confirmed" valuePropName="checked" noStyle>
              <Checkbox>Confirmed</Checkbox>
            </Form.Item>
          </div>
          <div className="chat-imp-hint chat-imp-under">
            Leave unconfirmed if you are not sure; the chat will say so until you confirm it.
          </div>
        </Form.Item>
        <Form.Item name="date_order" label="Date order">
          <Select options={Object.entries(DATE_ORDER_LABELS).map(([value, label]) => ({ value, label }))} />
        </Form.Item>
        <Form.Item
          name="self_name"
          label="Owner's name"
          extra="Optional. The name the phone or account owner appears under. You can also choose it after import from the senders found."
        >
          <Input placeholder="Phone or account owner’s name" maxLength={200} />
        </Form.Item>
        <Form.Item name="profile_key" label="Format">
          <Select
            loading={profiles.isPending}
            options={[
              { value: "", label: "Detect" },
              ...(profiles.data?.profiles ?? []).map((p) => ({ value: p.key, label: p.label })),
            ]}
          />
        </Form.Item>
        {single && (
          <Form.Item name="title" label="Title" tooltip="Defaults to the chat's own name or the file name">
            <Input maxLength={300} />
          </Form.Item>
        )}
      </Form>
      {profiles.isError && (
        <Alert className="chat-imp-alert" type="warning" showIcon title={`Formats could not be loaded: ${errorText(profiles.error)}`} />
      )}
      {error && <Alert className="chat-imp-alert" type="error" showIcon title={error} />}
      {busy && source === "folder" && (
        <div className="chat-imp-hint">Storing the original. Large exports can take a few minutes.</div>
      )}
      {purview && <PurviewResults result={purview} running={busy} />}
      {(error || results.some(r => r.chat === false)) && (
        <p>If the item is in the <RefLink to="/inbox" onClick={onClose}>Evidence Inbox</RefLink>, assign it to the case there.</p>
      )}
      <ImportResults results={results} profiles={profiles.data?.profiles ?? []} />
    </Modal>
  );
}
