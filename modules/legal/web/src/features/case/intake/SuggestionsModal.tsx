import { CheckOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, App as AntApp, Button, Modal, Popconfirm, Select, Space, Spin } from "antd";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { peopleApi } from "@caseorg/ui/people/api";
import { partiesApi, SIDE_OPTIONS } from "../parties/api";
import { intakeApi, type PleadingRow, type Suggestions } from "./api";
import { LocalSuggestions } from "./LocalSuggestions";
import { addLawyer, lawyerNote } from "./lawyerSuggestion";

const COURT_LABELS = { court: "Court", registry: "Registry", court_file_number: "Court file number" } as const;
type PartyRow = Suggestions["parties"][number];

/**
 * What the pleading's heading and endorsement say, next to what the case holds. Each suggestion is applied
 * only when the user clicks it, through the ordinary case APIs; nothing is saved by opening this.
 */
export function SuggestionsModal({
  proceeding: p,
  pleading,
  onClose,
}: {
  proceeding: Proceeding;
  pleading: PleadingRow | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const open = pleading !== null;
  const s = useQuery({
    queryKey: ["pleading-suggestions", p.code, pleading?.id],
    queryFn: () => intakeApi.suggestions(p.code, pleading!.id),
    enabled: open,
  });

  async function run(key: string, action: () => Promise<unknown>, done: string) {
    setBusy(key);
    try {
      const said = await action();
      message.success(typeof said === "string" ? said : done);
      await Promise.all([
        s.refetch(),
        refreshCase(qc, p.code, "parties", "pleadings"),
        qc.invalidateQueries({ queryKey: ["case-roles", p.code] }),
      ]);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(null);
    }
  }

  const setCourt = (field: keyof typeof COURT_LABELS, value: string) =>
    run(
      `court-${field}`,
      () => api<Proceeding>(`proceedings/${encodeURIComponent(p.code)}`, { method: "PATCH", body: JSON.stringify({ [field]: value }) }),
      `${COURT_LABELS[field]} saved.`,
    );

  const data = s.data;
  return (
    <Modal open={open} title={`Suggestions from ${pleading?.label ?? ""}`} footer={<Button onClick={onClose}>Done</Button>} onCancel={onClose} width={720} destroyOnHidden>
      <p className="case-sub">
        Read from the pleading's heading and endorsement. Check each one against the document before adding it.
      </p>
      {open && pleading && data?.version_id && (
        <LocalSuggestions key={`${p.code}:${pleading.id}:${data.version_id}`} code={p.code} familyId={pleading.id} versionId={data.version_id} />
      )}
      {s.isPending && <Spin />}
      {s.isError && <Alert type="error" showIcon title="Couldn't read the suggestions." />}
      {data?.message && <Alert type="info" showIcon title={data.message} className="case-alert" />}
      {data && (
        <>
          {data.court.length > 0 && (
            <Section title="Court details">
              {data.court.map((c) => (
                <Row key={c.field} main={`${COURT_LABELS[c.field]}: ${c.value}`} note={c.state === "differs" ? `The case has ${c.current}` : undefined}>
                  {c.state === "same" ? (
                    <Done>Same as the case</Done>
                  ) : c.state === "empty" ? (
                    <Button size="small" loading={busy === `court-${c.field}`} onClick={() => setCourt(c.field, c.value)}>
                      Use
                    </Button>
                  ) : (
                    <Popconfirm title={`Replace ${c.current} with ${c.value}?`} okText="Replace" onConfirm={() => setCourt(c.field, c.value)}>
                      <Button size="small" loading={busy === `court-${c.field}`}>Use this instead</Button>
                    </Popconfirm>
                  )}
                </Row>
              ))}
            </Section>
          )}

          {data.parties.length > 0 && (
            <Section title="Parties in the style of proceeding">
              {data.parties.map((row, i) => (
                <PartySuggestion key={`${row.name}-${row.role}`} row={row} busy={busy === `party-${i}`} onAdd={(spec, done) => run(`party-${i}`, () => partiesApi.add(p.code, spec), done)} />
              ))}
            </Section>
          )}

          {data.filer && pleading && (
            <Section title="Who filed it">
              <Row main={`${data.filer.name} filed this pleading`}>
                <Button size="small" loading={busy === "filer"} onClick={() => run("filer", () => intakeApi.setFiler(p.code, pleading.id, data.filer!.proceeding_party_id), "Filing party saved.")}>
                  Set as filer
                </Button>
              </Row>
            </Section>
          )}

          {data.service.length > 0 && (
            <Section title="Address for service">
              {data.service.map((a, i) => (
                <Row
                  key={i}
                  main={<span className="case-note">{a.text}</span>}
                  note={a.party ? `${a.label} address, for ${a.party.name} in this case${a.email ? ` · email ${a.email}` : ""}` : "Add the filing party first, then this address."}
                >
                  {a.party && (
                    <Space direction="vertical" size={4} align="end">
                      {a.recorded ? (
                        <Done>Address recorded</Done>
                      ) : (
                        <Button
                          size="small"
                          loading={busy === `addr-${i}`}
                          onClick={() =>
                            run(
                              `addr-${i}`,
                              () => peopleApi.addAddress(a.party!.party_id, { kind: "service", proceeding: p.code, source: pleading?.label ?? "", ...a.address }),
                              "Address for service added.",
                            )
                          }
                        >
                          Add address
                        </Button>
                      )}
                      {a.email &&
                        (a.email_recorded ? (
                          <Done>Email recorded</Done>
                        ) : (
                          <Button size="small" loading={busy === `email-${i}`} onClick={() => run(`email-${i}`, () => peopleApi.addIdentifier(a.party!.party_id, { kind: "email", value: a.email }), "Email added.")}>
                            Add email
                          </Button>
                        ))}
                    </Space>
                  )}
                </Row>
              ))}
            </Section>
          )}

          {data.lawyers.length > 0 && (
            <Section title="Lawyer">
              {data.lawyers.map((l, i) => (
                <Row key={l.name} main={`${l.name}${l.firm ? `, ${l.firm}` : ""}`} note={lawyerNote(l)}>
                  {l.state === "in_case" ? (
                    <Done>In the case</Done>
                  ) : (
                    l.acts_for.length > 0 && (
                      <Button size="small" loading={busy === `lawyer-${i}`} onClick={() => run(`lawyer-${i}`, () => addLawyer(p.code, l), "Lawyer added.")}>
                        {l.state === "partly" ? "Add clients" : "Add lawyer"}
                      </Button>
                    )
                  )}
                </Row>
              ))}
            </Section>
          )}

          {pleading && (
            <Section title="Numbered paragraphs">
              <Row
                main={data.paragraphs.stored ? `${data.paragraphs.stored} paragraphs recorded` : "Paragraphs not found yet"}
                note="Link paragraphs to claims, or find them, in the pleading's worksheet under Court case → Documents."
              >
                <Link to={documentsUrl(p.code, pleading.id)}>Open in Court case → Documents</Link>
              </Row>
            </Section>
          )}
        </>
      )}
    </Modal>
  );
}

function PartySuggestion({
  row,
  busy,
  onAdd,
}: {
  row: PartyRow;
  busy: boolean;
  onAdd: (spec: Parameters<typeof partiesApi.add>[1], done: string) => void;
}) {
  const [side, setSide] = useState(row.side);
  const base = { kind: row.kind, role: row.role, side };
  const close = row.similar.filter((x) => !x.exact);
  return (
    <Row
      main={`${row.name} · ${row.role_label}`}
      note={
        row.state === "other_role"
          ? "In the case with another role"
          : row.state === "known"
            ? "Recorded in another case"
            : close.length
              ? `Similar name already recorded: ${close.map((x) => x.name).join(", ")}`
              : undefined
      }
    >
      {row.state === "in_case" ? (
        <Done>In the case</Done>
      ) : (
        <Space size={6} wrap>
          <Select size="small" value={side} onChange={setSide} options={SIDE_OPTIONS} className="case-side" aria-label={`Side for ${row.name}`} />
          {row.party_id ? (
            <Button size="small" loading={busy} onClick={() => onAdd({ ...base, party_id: row.party_id! }, `${row.name} added as ${row.role_label.toLowerCase()}.`)}>
              {row.state === "other_role" ? "Add this role" : "Add"}
            </Button>
          ) : (
            <>
              {close.map((x) => (
                <Button key={x.party_id} size="small" loading={busy} onClick={() => onAdd({ ...base, party_id: x.party_id }, `${x.name} added.`)}>
                  Use {x.name}
                </Button>
              ))}
              <Button size="small" loading={busy} onClick={() => onAdd({ ...base, name: row.name, create_new: close.length > 0 }, `${row.name} added.`)}>
                {close.length ? "Add as new" : "Add"}
              </Button>
            </>
          )}
        </Space>
      )}
    </Row>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <h3 className="case-h">{title}</h3>
      <div className="case-suggest-list">{children}</div>
    </>
  );
}

function Row({ main, note, children }: { main: ReactNode; note?: string; children?: ReactNode }) {
  return (
    <div className="case-suggest-row">
      <div className="case-suggest-text">
        <div>{main}</div>
        {note && <div className="case-missing">{note}</div>}
      </div>
      <div className="case-suggest-action">{children}</div>
    </div>
  );
}

function Done({ children }: { children: ReactNode }) {
  return (
    <span className="case-missing">
      <CheckOutlined /> {children}
    </span>
  );
}
