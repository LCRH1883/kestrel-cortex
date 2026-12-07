import { CloseOutlined, DownOutlined, RightOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Input, Radio, Select, Skeleton, Switch } from "antd";
import { useEffect, useId, useState, type ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { FlagBadges } from "../evidence/FlagBadges";
import { StatusDot } from "../evidence/StatusDot";
import "../evidence/dense.css";
import {
  GROUNDS,
  PRIVILEGE_STATES,
  RELEVANCE,
  RESTRICTION_CATEGORIES,
  type Flag,
  type ItemReview,
  type TagRow,
} from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const DESTINATION_LABEL: Record<string, string> = {
  ui: "Case work in the app",
  local_ai: "AI on this computer",
  hosted_ai: "Cloud AI / outside tools",
  export_private: "Private copy / export",
  export_shared: "Shared with court or parties",
};

const REASON_TEXT: Record<string, string> = {
  ok: "Allowed",
  sealed: "Blocked: sealed",
  privilege_asserted: "Kept out: you marked it privileged (not for court)",
  privilege_disputed: "Kept out: privilege disputed",
  privilege_potential: "Kept out: possible privilege, needs review",
  restricted: "Blocked: use restriction",
  family_hold: "Note: its email or an attachment is tagged separately",
  not_shareable: "Blocked: not approved for sharing",
  no_grant: "Not assigned to this proceeding",
};

/** Review flags as dots with text (kept for callers of the old name). */
export function FlagTags({ flags, dots = false }: { flags: Flag[]; dots?: boolean }) {
  return <FlagBadges flags={flags} dots={dots} />;
}

function when(s: string) {
  return formatDateTime(s);
}

/** A plain disclosure: a text button that shows or hides its content. */
function Disclosure({ label, children, defaultOpen = false }: { label: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div>
      <Button
        type="link"
        size="small"
        style={{ padding: 0, height: 24 }}
        aria-expanded={open}
        aria-controls={id}
        icon={open ? <DownOutlined style={{ fontSize: 9 }} /> : <RightOutlined style={{ fontSize: 9 }} />}
        onClick={() => setOpen(!open)}
      >
        {label}
      </Button>
      <div id={id} hidden={!open} style={{ paddingTop: 4 }}>
        {children}
      </div>
    </div>
  );
}

/**
 * Private review for one item as panel sections: privilege (a simple switch, with the
 * detailed assessment behind a disclosure), relevance, tags, restrictions, family and history.
 * With `proceeding`, history and decisions are limited to that proceeding (evidence screen).
 */
export function ReviewPanel({ label, proceeding }: { label: string; proceeding?: string }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const key = ["item-review", label, proceeding ?? ""];
  const review = useQuery({
    queryKey: key,
    queryFn: () => api<ItemReview>(`items/${label}/review${proceeding ? `?proceeding=${proceeding}` : ""}`),
  });
  const tags = useQuery({ queryKey: ["tags"], queryFn: () => api<TagRow[]>("tags") });
  const switchLabel = useId();

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["item-review", label] });
    queryClient.invalidateQueries({ queryKey: ["inbox"] });
    queryClient.invalidateQueries({ queryKey: ["tags"] });
    if (proceeding) queryClient.invalidateQueries({ queryKey: ["evidence", proceeding] });
  };
  const post = (path: string, body: unknown) => api(path, { method: "POST", body: JSON.stringify(body) });
  const onError = (e: Error) => message.error(e.message);

  // ---- relevance
  const [relevance, setRelevance] = useState("unreviewed");
  const [relRationale, setRelRationale] = useState("");
  // ---- privilege
  const [state, setState] = useState("not_assessed");
  const [grounds, setGrounds] = useState<string[]>([]);
  const [otherGround, setOtherGround] = useState("");
  const [privRationale, setPrivRationale] = useState("");
  const [publicDescription, setPublicDescription] = useState("");
  const [privScope, setPrivScope] = useState<"all" | "here">("all");
  const [needGround, setNeedGround] = useState(false);
  // ---- restriction
  const [category, setCategory] = useState<string>();
  const [audience, setAudience] = useState<"all" | "shared">("all");
  const [basis, setBasis] = useState("");
  const [otherText, setOtherText] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const [restrictHere, setRestrictHere] = useState(false);

  const d = review.data;
  const currentRel = d?.relevance.find((r) => r.current && (r.proceeding ?? "") === (proceeding ?? ""));
  const currentPriv = d?.privilege.find((p) => p.current && !p.version && !p.acquisition && !p.proceeding);
  // Every current "privilege claimed" assessment that applies here (item-wide or this proceeding).
  const asserted = (d?.privilege ?? []).filter(
    (p) => p.current && p.state === "asserted" && (!p.proceeding || !proceeding || p.proceeding === proceeding),
  );
  const isPrivileged = asserted.length > 0;

  useEffect(() => {
    if (currentRel) setRelevance(currentRel.relevance);
  }, [currentRel?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (currentPriv) {
      setState(currentPriv.state);
      setGrounds(currentPriv.grounds);
      setOtherGround(currentPriv.other_ground);
      setPublicDescription(currentPriv.approved_public_description);
    }
  }, [currentPriv?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveRelevance = useMutation({
    mutationFn: () =>
      post("review-decisions", { label, proceeding: proceeding ?? null, relevance, rationale: relRationale }),
    onSuccess: () => {
      message.success("Relevance recorded");
      setRelRationale("");
      refresh();
    },
    onError,
  });
  const savePrivilege = useMutation({
    mutationFn: () =>
      post("privilege-assessments", {
        label,
        proceeding: privScope === "here" ? proceeding : null,
        state,
        grounds,
        other_ground: otherGround,
        private_rationale: privRationale,
        approved_public_description: publicDescription,
      }),
    onSuccess: () => {
      message.success("Privilege review recorded");
      setPrivRationale("");
      refresh();
    },
    onError,
  });
  // The switch: on records "privilege claimed" item-wide (a claim needs a ground);
  // off records "reviewed — no privilege claimed" for each claim that applies here.
  const togglePrivilege = useMutation({
    mutationFn: async (on: boolean) => {
      if (on) {
        return post("privilege-assessments", {
          label,
          proceeding: null,
          state: "asserted",
          grounds,
          other_ground: otherGround,
          private_rationale: "",
          approved_public_description: publicDescription,
        });
      }
      for (const a of asserted) {
        await post("privilege-assessments", {
          label,
          proceeding: a.proceeding,
          version: a.version,
          acquisition: a.acquisition,
          state: "reviewed_no_privilege",
          grounds: [],
        });
      }
    },
    onSuccess: (_, on) => {
      message.success(on ? "Marked privileged — kept out of court" : "Privilege claim removed");
      setNeedGround(false);
      if (on) setState("asserted");
      else setState("reviewed_no_privilege");
      refresh();
    },
    onError,
  });
  const addRestriction = useMutation({
    mutationFn: () =>
      post("restrictions", {
        label,
        category,
        audience,
        basis,
        other_text: otherText,
        effective_to: effectiveTo || null,
        proceedings: restrictHere && proceeding ? [proceeding] : [],
      }),
    onSuccess: () => {
      message.success("Restriction added");
      setCategory(undefined);
      setBasis("");
      setOtherText("");
      setEffectiveTo("");
      refresh();
    },
    onError,
  });
  const liftRestriction = useMutation({
    mutationFn: (id: number) => post(`restrictions/${id}/lift`, { reason: "Lifted from review panel" }),
    onSuccess: () => {
      message.success("Restriction lifted");
      refresh();
    },
    onError,
  });
  const addTag = useMutation({
    mutationFn: (value: string) => {
      const existing = tags.data?.find((t) => String(t.id) === value || t.name === value);
      return post(`items/${label}/tags`, existing ? { tag: existing.id } : { name: value });
    },
    onSuccess: refresh,
    onError,
  });
  const removeTag = useMutation({
    mutationFn: (id: number) => api(`items/${label}/tags/${id}`, { method: "DELETE" }).catch(() => null),
    onSuccess: refresh,
  });

  if (review.isPending) return <Skeleton active style={{ padding: 12 }} />;
  if (review.isError || !d)
    return (
      <div className="pad">
        <Alert type="error" showIcon title={review.error?.message ?? "Not available"} />
      </div>
    );

  const history = [
    ...d.relevance.map((r) => ({
      at: r.reviewed_at,
      key: `r${r.id}`,
      current: r.current,
      text: `Relevance: ${r.relevance_label}${r.proceeding ? ` (${r.proceeding})` : ""}`,
      who: r.reviewer,
      note: r.rationale,
    })),
    ...d.privilege.map((p) => ({
      at: p.reviewed_at,
      key: `p${p.id}`,
      current: p.current,
      text: `Privilege review: ${p.state_label}${p.grounds_labels.length ? ` — ${p.grounds_labels.join(", ")}` : ""}${
        p.proceeding ? ` (${p.proceeding})` : ""
      }`,
      who: p.reviewer,
      note: p.private_rationale,
    })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  const hasFamily =
    d.family.parents.length > 0 || d.family.children.length > 0 || !!d.family.parents_hidden || !!d.family.children_hidden;
  const latestPriv = d.privilege.find((p) => p.current);

  return (
    <>
      <div className="pad" style={{ display: "grid", gap: 4, borderBottom: "1px solid var(--c-line)" }}>
        <FlagBadges flags={d.flags} />
        <p className="note" style={{ margin: 0 }}>
          Your private review. The app does not decide whether anything is privileged, admissible or must be
          disclosed. Notes here stay private and are never exported.
        </p>
      </div>

      <PanelSection title="Privilege">
        <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
          <Switch
            size="small"
            style={{ marginTop: 2, ...(isPrivileged ? { background: "var(--c-privileged)" } : {}) }}
            checked={isPrivileged || needGround}
            loading={togglePrivilege.isPending}
            aria-labelledby={switchLabel}
            onChange={(on) => {
              if (!on) {
                if (needGround) setNeedGround(false);
                else togglePrivilege.mutate(false);
              } else if (grounds.length && (!grounds.includes("other") || otherGround.trim())) {
                togglePrivilege.mutate(true);
              } else {
                setNeedGround(true);
              }
            }}
          />
          <div style={{ minWidth: 0 }}>
            <div id={switchLabel} style={{ fontWeight: 600 }}>
              Privileged — keep out of court
            </div>
            <div className="note" style={{ margin: 0 }}>
              You still see and use it. It is kept out of court binders, exhibits and shared exports.
              {latestPriv ? ` Current review: ${latestPriv.state_label}.` : ""}
            </div>
          </div>
        </div>
        {needGround && (
          <div className="form-rows" style={{ marginTop: 8 }}>
            <div>
              <span className="field-label">A privilege claim needs a ground</span>
              <Checkbox.Group options={GROUNDS} value={grounds} onChange={(v) => setGrounds(v as string[])} />
            </div>
            {grounds.includes("other") && (
              <Input
                size="small"
                aria-label="Other ground"
                placeholder="Other ground"
                value={otherGround}
                onChange={(e) => setOtherGround(e.target.value)}
              />
            )}
            <div className="row-end">
              <Button size="small" onClick={() => setNeedGround(false)}>
                Cancel
              </Button>
              <Button
                size="small"
                type="primary"
                disabled={!grounds.length || (grounds.includes("other") && !otherGround.trim())}
                loading={togglePrivilege.isPending}
                onClick={() => togglePrivilege.mutate(true)}
              >
                Mark privileged
              </Button>
            </div>
          </div>
        )}
        <div style={{ marginTop: 4 }}>
          <Disclosure label="Detailed assessment">
            <div className="form-rows">
              <div>
                <label className="field-label" htmlFor={`${switchLabel}-state`}>
                  Assessment
                </label>
                <Select
                  id={`${switchLabel}-state`}
                  size="small"
                  aria-label="Privilege review state"
                  value={state}
                  onChange={setState}
                  options={PRIVILEGE_STATES}
                  style={{ width: "100%" }}
                />
              </div>
              <div>
                <span className="field-label">Grounds</span>
                <Checkbox.Group options={GROUNDS} value={grounds} onChange={(v) => setGrounds(v as string[])} />
              </div>
              {grounds.includes("other") && (
                <Input
                  size="small"
                  aria-label="Other ground"
                  placeholder="Other ground"
                  value={otherGround}
                  onChange={(e) => setOtherGround(e.target.value)}
                />
              )}
              <Input.TextArea
                aria-label="Private reasons"
                autoSize={{ minRows: 1, maxRows: 5 }}
                placeholder="Private reasons (never exported or shown in schedules)"
                value={privRationale}
                onChange={(e) => setPrivRationale(e.target.value)}
              />
              <Input.TextArea
                aria-label="Approved public description"
                autoSize={{ minRows: 1, maxRows: 5 }}
                placeholder="Approved description safe to show others (for a list of documents, Form 22 Part 4)"
                value={publicDescription}
                onChange={(e) => setPublicDescription(e.target.value)}
              />
              {proceeding && (
                <Radio.Group
                  size="small"
                  value={privScope}
                  onChange={(e) => setPrivScope(e.target.value)}
                  options={[
                    { value: "all", label: "Applies everywhere" },
                    { value: "here", label: `Only in ${proceeding}` },
                  ]}
                />
              )}
              <p className="note" style={{ margin: 0 }}>
                Flagging possible or claimed privilege holds the whole email/family back from AI and sharing.
                Attachments keep their own review — nothing is copied to them.
              </p>
              <div className="row-end">
                <Button
                  size="small"
                  loading={savePrivilege.isPending}
                  disabled={state === "asserted" && grounds.length === 0}
                  onClick={() => savePrivilege.mutate()}
                >
                  Record privilege review
                </Button>
              </div>
            </div>
          </Disclosure>
        </div>
      </PanelSection>

      <PanelSection title="Relevance">
        <div className="form-rows">
          <PropertyList labelWidth={72}>
            <Prop label="Relevance">
              <Select
                size="small"
                aria-label="Relevance"
                value={relevance}
                onChange={setRelevance}
                options={RELEVANCE}
                style={{ width: "100%" }}
              />
            </Prop>
            <Prop label="Why">
              <Input.TextArea
                aria-label="Why (private note, optional)"
                autoSize={{ minRows: 1, maxRows: 4 }}
                placeholder="Private note, optional"
                value={relRationale}
                onChange={(e) => setRelRationale(e.target.value)}
              />
            </Prop>
          </PropertyList>
          <div className="row-end">
            <Button size="small" loading={saveRelevance.isPending} onClick={() => saveRelevance.mutate()}>
              Record relevance{proceeding ? ` for ${proceeding}` : ""}
            </Button>
          </div>
        </div>
      </PanelSection>

      <PanelSection title="Tags" count={d.tags.length}>
        <div className="form-rows">
          {d.tags.length > 0 && (
            <div className="dot-list" style={{ fontSize: 13 }}>
              {d.tags.map((t) => (
                <span key={t.id} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  <span className="dot" style={t.color ? { background: tagColor(t.color) } : undefined} aria-hidden />
                  {t.name}
                  {t.proceeding && <span className="muted"> ({t.proceeding})</span>}
                  <Button
                    type="text"
                    size="small"
                    style={{ width: 20, height: 20, minWidth: 20 }}
                    icon={<CloseOutlined style={{ fontSize: 10 }} />}
                    aria-label={`Remove tag ${t.name}`}
                    onClick={() => removeTag.mutate(t.id)}
                  />
                </span>
              ))}
            </div>
          )}
          <Select
            aria-label="Add tag"
            mode="tags"
            size="small"
            value={[]}
            placeholder="Add a tag…"
            style={{ width: "100%" }}
            options={(tags.data ?? []).map((t) => ({ value: String(t.id), label: t.name }))}
            onSelect={(v: string) => addTag.mutate(v)}
          />
        </div>
      </PanelSection>

      <PanelSection title="Restrictions" count={d.restrictions.filter((r) => r.active).length}>
        <div className="form-rows">
          {d.restrictions.length === 0 && <span className="muted">No restrictions.</span>}
          {d.restrictions.map((r) => (
            <div key={r.id} style={{ color: r.active ? undefined : "var(--c-text-3)" }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                <StatusDot tone={!r.active ? "neutral" : r.category === "sealed" ? "err" : "warn"}>{r.category_label}</StatusDot>
                <span style={{ flex: 1 }} />
                {r.active && (
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, height: 20 }}
                    onClick={() => liftRestriction.mutate(r.id)}
                    loading={liftRestriction.isPending && liftRestriction.variables === r.id}
                  >
                    Lift
                  </Button>
                )}
              </div>
              <div className="note" style={{ margin: 0 }}>
                {[
                  r.audience === "shared" && "Only blocks sharing and cloud AI",
                  r.proceedings.length > 0 && `In ${r.proceedings.join(", ")}`,
                  r.acquisition && "One copy only",
                  r.effective_to && `Until ${r.effective_to}`,
                  !r.active && `Lifted ${r.lifted_at ? when(r.lifted_at) : ""}`,
                  r.basis,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </div>
          ))}
          <Disclosure label="Add a restriction" defaultOpen={!!category}>
            <div className="form-rows">
              <Select
                size="small"
                aria-label="Restriction category"
                placeholder="Category"
                value={category}
                onChange={setCategory}
                options={RESTRICTION_CATEGORIES}
                style={{ width: "100%" }}
              />
              <Select
                size="small"
                aria-label="Restriction applies to"
                value={audience}
                onChange={setAudience}
                style={{ width: "100%" }}
                options={[
                  { value: "all", label: "Blocks AI and all exports" },
                  { value: "shared", label: "Blocks only sharing and cloud AI" },
                ]}
              />
              {category === "other" && (
                <Input
                  size="small"
                  aria-label="Describe the restriction"
                  placeholder="Describe the restriction"
                  value={otherText}
                  onChange={(e) => setOtherText(e.target.value)}
                />
              )}
              <Input.TextArea
                aria-label="Basis"
                autoSize={{ minRows: 1, maxRows: 4 }}
                placeholder="Basis — order, undertaking or reason (private)"
                value={basis}
                onChange={(e) => setBasis(e.target.value)}
              />
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span className="field-label" style={{ margin: 0 }}>
                  Until
                </span>
                <Input
                  size="small"
                  type="date"
                  aria-label="Restriction ends"
                  value={effectiveTo}
                  onChange={(e) => setEffectiveTo(e.target.value)}
                  style={{ width: 150 }}
                />
                {proceeding && (
                  <Checkbox checked={restrictHere} onChange={(e) => setRestrictHere(e.target.checked)}>
                    Only in {proceeding}
                  </Checkbox>
                )}
              </div>
              {category === "sealed" && (
                <Alert
                  type="warning"
                  showIcon
                  title="Sealed items disappear from case work. They stay visible only here, in your private review."
                />
              )}
              <div className="row-end">
                <Button
                  size="small"
                  disabled={!category}
                  loading={addRestriction.isPending}
                  onClick={() => addRestriction.mutate()}
                >
                  Add restriction
                </Button>
              </div>
            </div>
          </Disclosure>
        </div>
      </PanelSection>

      {hasFamily && (
        <PanelSection title="Email / family">
          <div style={{ display: "grid", gap: 2 }}>
            {d.family.parents.map((m) => (
              <div key={`p-${m.label}-${m.filename}`}>
                Part of <FamilyRef proceeding={proceeding} label={m.label} email={m.role !== "archive_member"} />{" "}
                {m.title} <span className="muted">· {m.role}</span>
              </div>
            ))}
            {d.family.children.map((m) => (
              <div key={`c-${m.label}-${m.filename}`}>
                Contains <FamilyRef proceeding={proceeding} label={m.label} email={m.role === "embedded_message"} />{" "}
                {m.filename || m.title}{" "}
                <span className="muted">· {m.role}</span>
              </div>
            ))}
            {!!(d.family.parents_hidden || d.family.children_hidden) && (
              <span className="note">Other family members exist but are not part of {proceeding}.</span>
            )}
          </div>
        </PanelSection>
      )}

      {proceeding && Object.keys(d.destinations).length > 0 && (
        <PanelSection title={`Where this can go from ${proceeding}`}>
          <PropertyList labelWidth={150}>
            {Object.entries(d.destinations).map(([dest, v]) => (
              <Prop key={dest} label={DESTINATION_LABEL[dest] ?? dest}>
                <StatusDot
                  tone={v.allowed ? (v.reason_code === "ok" ? "ok" : "warn") : "err"}
                  title={REASON_TEXT[v.reason_code] ?? v.reason_code}
                >
                  {v.allowed ? (v.reason_code === "ok" ? "Allowed" : "Allowed, flagged") : "Kept back"}
                </StatusDot>
                {!v.allowed && <div className="note" style={{ margin: 0 }}>{REASON_TEXT[v.reason_code] ?? v.reason_code}</div>}
              </Prop>
            ))}
          </PropertyList>
        </PanelSection>
      )}

      <PanelSection title="History" count={history.length}>
        {history.length === 0 ? (
          <span className="muted">No review recorded yet.</span>
        ) : (
          <ul className="history">
            {history.map((h) => (
              <li key={h.key} className={h.current ? undefined : "is-replaced"}>
                <span>
                  {h.text}
                  {!h.current && <span className="muted"> · replaced</span>}
                </span>
                <span className="meta">
                  <span className="num">{when(h.at)}</span> · {h.who}
                  {h.note ? ` · ${h.note}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>
    </>
  );
}

// Tag colours are antd preset names or hex values; show them as a dot.
const PRESET: Record<string, string> = {
  red: "#cf222e",
  volcano: "#d4380d",
  orange: "#d46b08",
  gold: "#b7791f",
  yellow: "#d4b106",
  lime: "#7cb305",
  green: "#2e7d4f",
  cyan: "#08979c",
  blue: "#2f5d8a",
  geekblue: "#1d39c4",
  purple: "#7b4fb8",
  magenta: "#c41d7f",
};
function tagColor(c: string) {
  return PRESET[c] ?? c;
}

/**
 * A family member's label; a link when the panel is shown inside a proceeding. `email` says the
 * member is a message (an attachment's or inline part's parent, or an embedded message).
 */
function FamilyRef({ proceeding, label, email }: { proceeding?: string; label: string; email: boolean }) {
  const text = <span className="mono">{label}</span>;
  if (!proceeding) return text;
  return (
    <RefLink
      to={email ? correspondenceUrl(proceeding, label) : evidenceUrl(proceeding, label)}
      title={email ? "Open this message" : "Open the evidence details"}
    >
      {text}
    </RefLink>
  );
}
