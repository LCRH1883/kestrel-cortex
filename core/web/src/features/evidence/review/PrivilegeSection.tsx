import { useMutation } from "@tanstack/react-query";
import { Button, Checkbox, Input, Radio, Select, Switch } from "antd";
import { useEffect, useId, useState, type ReactNode } from "react";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { GROUNDS, PRIVILEGE_STATES, type ItemReview } from "../../inbox/types";
import type { Copies, ReviewActions } from "./reviewActions";

const DECISION: Record<string, { words: string; tone: "ok" | "warn" | "info" | "neutral" }> = {
  not_assessed: { words: "Not assessed", tone: "neutral" },
  potential: { words: "Not decided", tone: "warn" },
  asserted: { words: "Not for court", tone: "info" },
  reviewed_no_privilege: { words: "No privilege", tone: "ok" },
  disputed: { words: "Disputed", tone: "warn" },
  released: { words: "Released", tone: "neutral" },
};

/** The decision in two words; the full state is its hover text and in the assessment form. */
function decisionChip(state: string, label?: string) {
  const d = DECISION[state];
  return <StatusChip tone={d?.tone} title={label}>{d?.words ?? label}</StatusChip>;
}

/** Keep out of court: one switch, the decision under it, and the full assessment form behind any of its rows. */
export function PrivilegeSection({ review: d, actions }: { review: ItemReview; actions: ReviewActions }) {
  const { label, proceeding, where, post, onError, said, refresh } = actions;
  const id = useId();
  const [state, setState] = useState("not_assessed");
  const [grounds, setGrounds] = useState<string[]>([]);
  const [otherGround, setOtherGround] = useState("");
  const [rationale, setRationale] = useState("");
  const [publicDescription, setPublicDescription] = useState("");
  const [scope, setScope] = useState<"all" | "here">("all");
  const [needGround, setNeedGround] = useState(false);
  const [detailed, setDetailed] = useState(false);

  const current = d.privilege.find((p) => p.current && !p.version && !p.acquisition && !p.proceeding);
  // Every current "privilege claimed" assessment that applies here (item-wide or this proceeding).
  const asserted = d.privilege.filter(
    (p) => p.current && p.state === "asserted" && (!p.proceeding || !proceeding || p.proceeding === proceeding),
  );
  const isPrivileged = asserted.length > 0;
  const shown = asserted[0] ?? current ?? d.privilege.find((p) => p.current);
  useEffect(() => {
    if (!current) return;
    setState(current.state);
    setGrounds(current.grounds);
    setOtherGround(current.other_ground);
    setPublicDescription(current.approved_public_description);
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useMutation({
    mutationFn: () => post("privilege-assessments", {
      ...where,
      label,
      proceeding: scope === "here" ? proceeding : null,
      state,
      grounds,
      other_ground: otherGround,
      private_rationale: rationale,
      approved_public_description: publicDescription,
    }),
    onSuccess: (saved) => {
      said("Privilege review recorded.", saved);
      setRationale("");
      setDetailed(false);
      refresh();
    },
    onError,
  });
  // The switch: on records "privilege claimed" item-wide (a claim needs a ground);
  // off records "reviewed — no privilege claimed" for each claim that applies here.
  const toggle = useMutation({
    mutationFn: async (on: boolean) => {
      if (on) {
        return post("privilege-assessments", {
          ...where, label, proceeding: null, state: "asserted", grounds, other_ground: otherGround, private_rationale: "",
          approved_public_description: publicDescription,
        });
      }
      let last: Copies = {};
      for (const a of asserted) {
        last = await post("privilege-assessments", {
          ...where, label, proceeding: a.proceeding, version: a.version, acquisition: a.acquisition,
          state: "reviewed_no_privilege", grounds: [],
        });
      }
      return last;
    },
    onSuccess: (saved, on) => {
      said(on ? "Marked privileged — kept out of court." : "Privilege claim removed.", saved);
      setNeedGround(false);
      setState(on ? "asserted" : "reviewed_no_privilege");
      refresh();
    },
    onError,
  });
  const groundsMissing = !grounds.length || (grounds.includes("other") && !otherGround.trim());

  const groundFields = (question: string) => (
    <>
      <div>
        <span className="field-label">{question}</span>
        <Checkbox.Group className="review-grounds" options={GROUNDS} value={grounds} onChange={(v) => setGrounds(v as string[])} />
      </div>
      {grounds.includes("other") && (
        <Input size="small" aria-label="Other ground" placeholder="Other ground" value={otherGround}
          onChange={(e) => setOtherGround(e.target.value)} />
      )}
    </>
  );
  /** A row that opens the assessment form: the decision, its reason and its description are recorded together. */
  const row = (name: string, value: ReactNode, empty: string) => (
    <Prop label={name}>
      <button type="button" className={`edit-prop${value ? "" : " is-empty"}`} aria-expanded={detailed}
        title={`Change ${name.toLowerCase()}`} onClick={() => { setNeedGround(false); setDetailed(true); }}>
        <span className="sr-only">{name}: </span>{value || empty}
      </button>
    </Prop>
  );

  return (
    <PanelSection title="Privilege" extra={
      <Button size="small" type="link" aria-expanded={detailed} onClick={() => setDetailed(!detailed)}>Detailed assessment</Button>
    }>
      <div className="review-switch">
        <Switch size="small" checked={isPrivileged || needGround} loading={toggle.isPending} aria-labelledby={id}
          onChange={(on) => {
            if (!on) {
              if (needGround) setNeedGround(false);
              else toggle.mutate(false);
            } else if (!groundsMissing) toggle.mutate(true);
            else {
              setDetailed(false);
              setNeedGround(true);
            }
          }} />
        <div>
          <div id={id} className="review-switch-label">Privileged — keep out of court</div>
          <p className="note">You still see and use it. It stays out of court binders, exhibits and shared copies.</p>
        </div>
      </div>
      {needGround && (
        <div className="form-rows review-form">
          {groundFields("A privilege claim needs a ground")}
          <div className="row-end">
            <Button size="small" type="primary" disabled={groundsMissing} loading={toggle.isPending} onClick={() => toggle.mutate(true)}>
              Mark privileged
            </Button>
            <Button size="small" onClick={() => setNeedGround(false)}>Cancel</Button>
          </div>
        </div>
      )}
      {!detailed && !needGround && (
        <PropertyList>
          {row("Decision", decisionChip(shown?.state ?? "not_assessed", shown?.state_label), "")}
          {row("Reason", shown?.grounds_labels.join(", "), "Add a reason")}
          {row("Safe description", shown?.approved_public_description, "Add a description")}
        </PropertyList>
      )}
      {detailed && (
        <div className="form-rows review-form">
          <div>
            <label className="field-label" htmlFor={`${id}-state`}>Assessment</label>
            <Select id={`${id}-state`} size="small" className="review-wide" aria-label="Privilege review state" value={state}
              onChange={setState} options={PRIVILEGE_STATES} />
          </div>
          {groundFields("Grounds")}
          <Input.TextArea aria-label="Private reasons" autoSize={{ minRows: 1, maxRows: 5 }}
            placeholder="Private reasons (never exported or shown in schedules)" value={rationale}
            onChange={(e) => setRationale(e.target.value)} />
          <Input.TextArea aria-label="Approved public description" autoSize={{ minRows: 1, maxRows: 5 }}
            placeholder="Description safe to show others (for a list of documents, Form 22 Part 4)" value={publicDescription}
            onChange={(e) => setPublicDescription(e.target.value)} />
          {proceeding && (
            <Radio.Group size="small" value={scope} onChange={(e) => setScope(e.target.value)}
              options={[{ value: "all", label: "Applies everywhere" }, { value: "here", label: `Only in ${proceeding}` }]} />
          )}
          <p className="note">Possible or claimed privilege holds the whole email family back from AI and sharing.</p>
          <div className="row-end">
            <Button size="small" type="primary" loading={save.isPending} disabled={state === "asserted" && grounds.length === 0}
              onClick={() => save.mutate()}>Record privilege review</Button>
            <Button size="small" onClick={() => setDetailed(false)}>Cancel</Button>
          </div>
        </div>
      )}
      <p className="note">Attachments and copies keep their own decision.</p>
    </PanelSection>
  );
}
