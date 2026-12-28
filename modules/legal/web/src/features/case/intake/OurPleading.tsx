import { ReloadOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, App as AntApp, Button, Form, Input, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, type EvidenceRow, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { AdditionalClaimModal } from "./AdditionalClaimModal";
import { AnswersModal } from "./AnswersModal";
import { draftsKey, intakeApi, pleadingsKey, type AdditionalClaimForm, type FilingBody, type PleadingDraft } from "./api";

/**
 * Overview block for our own pleadings: a Notice of Civil Claim drafted from the case (Path A) and responses to
 * pleadings served on us (Path B). Open and rebuild the Word drafts, answer the claim, and record the filing
 * when the stamped copy comes back.
 */
export function OurPleading({ proceeding: p }: { proceeding: Proceeding }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message, modal } = AntApp.useApp();
  const [filing, setFiling] = useState<PleadingDraft | null>(null);
  const [answering, setAnswering] = useState<PleadingDraft | null>(null);
  const [additional, setAdditional] = useState<AdditionalClaimForm | null>(null);
  const drafts = useQuery({ queryKey: draftsKey(p.code), queryFn: () => intakeApi.list(p.code) });
  const refresh = () =>
    Promise.all([
      refreshCase(qc, p.code, "pleadings", "parties"),
    ]);
  const fail = (err: unknown) => message.error(err instanceof ApiError ? err.message : "Something went wrong.");
  const start = useMutation({ mutationFn: () => intakeApi.start(p.code), onSuccess: refresh, onError: fail });
  const rebuild = useMutation({
    mutationFn: (id: number) => intakeApi.rebuild(p.code, id),
    onSuccess: async () => {
      await refresh();
      message.success("Rebuilt from the case as a new revision.");
    },
    onError: fail,
  });

  const list = drafts.data ?? [];
  const open = list.filter((d) => !d.filed);
  const filed = list.filter((d) => d.filed);
  const hasClaim = list.some((d) => d.form === "nocc");
  // A claim served on us is answered with a response; a new notice of civil claim is then the unusual step.
  const pleadings = useQuery({ queryKey: pleadingsKey(p.code), queryFn: () => intakeApi.pleadings(p.code) });
  const servedOnUs = (pleadings.data ?? []).some((r) => r.can_answer);
  const notices = [
    ...(pleadings.data ?? []).filter((row) => row.type_code === "nocc").map((row) => ({ value: row.id, label: row.label })),
    ...filed.filter((draft) => draft.form === "nocc").map((draft) => ({ value: draft.family_id, label: draft.family_label })),
  ];

  return (
    <>
      <h2 className="case-h">Our pleadings</h2>
      {drafts.isSuccess && !hasClaim && (
        <p className="muted">
          {servedOnUs
            ? "This case answers a claim served on us: use Start response or Answer the claim above. Draft a notice only to start a claim of our own."
            : "Build a Word draft (Form 1) from the parties, claims, evidence and relief recorded so far, then record the filing here."}
        </p>
      )}
      <div className="case-buttons">
        {drafts.isSuccess && !hasClaim && <Button loading={start.isPending} onClick={() => start.mutate()}>Draft notice of civil claim</Button>}
        <Button onClick={() => setAdditional("counterclaim")}>Draft counterclaim</Button>
        <Button onClick={() => setAdditional("third_party")}>Draft third party notice</Button>
      </div>

      {open.map((d) => (
        <div key={d.id} className="case-draft">
          <div className="case-pleading">
            <div className="case-pleading-text">
              <RefLink to={documentsUrl(p.code, d.family_id)} title="In case documents">{d.title}</RefLink>
              <span className="muted">
                {d.register_status} · revision {d.revision}
                {d.answers && ` · answers ${d.answers.label}`}
                {d.parties.length > 0 && ` · for ${d.parties.map((x) => x.name).join(", ")}`}
                {d.recipients?.length > 0 && ` · against ${d.recipients.map((x) => x.name).join(", ")}`}
                {d.related_family && <> · <RefLink to={documentsUrl(p.code, d.related_family.id)}>{d.related_family.label}</RefLink></>}
              </span>
            </div>
            {d.form === "response" && <Button size="small" onClick={() => setAnswering(d)}>Answer the claim</Button>}
            <Button size="small" onClick={() => navigate(`/c/${p.code}/drafts/${d.document_id}`)}>Open the draft</Button>
            <Button size="small" onClick={() => setFiling(d)}>Record filing</Button>
            <MoreMenu label={`More for ${d.title}`} items={[{
              key: "rebuild", label: "Rebuild from the case…", icon: <ReloadOutlined />, disabled: rebuild.isPending,
              onSelect: () => modal.confirm({
                title: "Rebuild from the case?",
                content: "Makes a new revision from the case as it is now. Edits made in the draft stay in the earlier revision.",
                okText: "Rebuild", onOk: () => rebuild.mutateAsync(d.id),
              }),
            }]} />
          </div>
          {d.gaps.length > 0 ? (
            <>
              <div className="muted">Still missing <span className="num">{d.gaps.length}</span></div>
              <ul className="case-gaps">
                {d.missing.map((g) => (
                  <li key={g.text}>
                    {g.to === "answers" ? (
                      <Button type="link" size="small" className="case-gap-action" onClick={() => setAnswering(d)}>
                        {g.text}
                      </Button>
                    ) : g.to ? (
                      <Link to={`/c/${encodeURIComponent(p.code)}/${g.to}`}>{g.text}</Link>
                    ) : (
                      g.text
                    )}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <div className="muted">Nothing missing from the case's records.</div>
          )}
        </div>
      ))}

      {filed.map((d) => (
        <div key={d.id} className="case-pleading">
          <div className="case-pleading-text">
            <RefLink to={documentsUrl(p.code, d.family_id)} title="In case documents">{d.title}</RefLink>
            <span className="muted">
              Filed {formatDate(d.filed!.filed_on)} · {d.filed!.file_number}
              {d.filed!.has_copy ? " · stamped copy recorded" : " · stamped copy not added yet"}
            </span>
          </div>
        </div>
      ))}

      <RecordFilingModal proceeding={p} draft={filing} onClose={() => setFiling(null)} onDone={refresh} />
      {additional && (
        <AdditionalClaimModal
          proceeding={p}
          form={additional}
          notices={notices}
          onClose={() => setAdditional(null)}
          onDone={refresh}
        />
      )}
      <AnswersModal
        code={p.code}
        draftId={answering?.id ?? null}
        title={answering?.answers?.label ?? ""}
        onClose={() => setAnswering(null)}
      />
    </>
  );
}

interface FilingValues {
  court_file_number: string;
  filed_on: string;
  registry: string;
  evidence_label?: string;
  named_party_ids: number[];
}

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function RecordFilingModal({
  proceeding: p,
  draft,
  onClose,
  onDone,
}: {
  proceeding: Proceeding;
  draft: PleadingDraft | null;
  onClose: () => void;
  onDone: () => Promise<unknown>;
}) {
  const [form] = Form.useForm<FilingValues>();
  const [error, setError] = useState<string | null>(null);
  const open = draft !== null;
  const evidence = useQuery({
    queryKey: ["evidence", p.code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${p.code}/evidence?area=all`),
    enabled: open,
  });
  useEffect(() => {
    if (!draft) return;
    setError(null);
    form.resetFields();
    form.setFieldsValue({
      court_file_number: p.court_file_number,
      filed_on: today(),
      registry: p.registry,
      named_party_ids: draft.proposed_parties.map((x) => x.id),
    });
  }, [draft, form, p.court_file_number, p.registry]);

  const save = useMutation({
    mutationFn: (v: FilingValues) => {
      const body: FilingBody = {
        court_file_number: v.court_file_number.trim(),
        filed_on: v.filed_on,
        registry: (v.registry ?? "").trim(),
        evidence_label: v.evidence_label ?? "",
        named_party_ids: v.named_party_ids ?? [],
      };
      return intakeApi.file(p.code, draft!.id, body);
    },
    onSuccess: async () => {
      await onDone();
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not record the filing."),
  });

  return (
    <Modal open={open} title="Record filing" okText="Record" onOk={() => form.submit()} onCancel={onClose} confirmLoading={save.isPending} destroyOnHidden width={560}>
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <Form<FilingValues> form={form} name="record-filing" layout="vertical" size="small" onFinish={(v) => save.mutate(v)}>
        <Form.Item
          name="court_file_number"
          label="Court file number"
          extra={p.court_file_number ? "From the case's court details." : "Fills the case's court file number."}
          rules={[{ required: true, whitespace: true, message: "Enter the number from the stamped copy." }, { max: 60 }]}
        >
          <Input disabled={!!p.court_file_number} />
        </Form.Item>
        <Form.Item name="filed_on" label="Filed on" rules={[{ required: true, message: "Enter the filed date." }]}>
          <Input type="date" max={today()} />
        </Form.Item>
        <Form.Item name="registry" label="Registry" rules={[{ max: 60 }]}>
          <Input disabled={!!p.registry} placeholder="Registry location" />
        </Form.Item>
        <Form.Item
          name="evidence_label"
          label="Registry-stamped copy"
          extra={<>Use <Link to={documentsUrl(p.code) + "?add=1"}>Court case → Documents</Link> to add a stamped copy. You can also link it later.</>}
        >
          <Select
            showSearch
            allowClear
            loading={evidence.isPending}
            placeholder="Choose the imported stamped copy"
            filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
            options={(evidence.data ?? []).map((e) => ({ value: e.label, label: `${e.label} · ${e.title}` }))}
          />
        </Form.Item>
        {draft && draft.proposed_parties.length > 0 && (
          <Form.Item name="named_party_ids" label="Parties named in the filed pleading" extra="They change from Proposed to Named.">
            <PartyIdsSelect
              label="Parties named in the filed pleading"
              parties={draft.proposed_parties.map((party) => ({
                ...party,
                role: p.parties.find((caseParty) => caseParty.id === party.id)?.role,
              }))}
            />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}
