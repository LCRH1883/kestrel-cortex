import { useMutation } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Input, InputNumber, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Field } from "./binderParts";
import { LEAF_KIND_LABEL, type EditionDetail, type LeafKind } from "./types";

/** Right (Add tab): map a leaf or a range of leaves of a draft edition. */
export function AddLeavesForm({ code, editionId, onAdded }: { code: string; editionId: number; onAdded: () => void }) {
  const [volume, setVolume] = useState<number | null>(1);
  const [tab, setTab] = useState("");
  const [first, setFirst] = useState<number | null>(null);
  const [last, setLast] = useState<number | null>(null);
  const [kind, setKind] = useState<LeafKind>("source");
  const [label, setLabel] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const [page, setPage] = useState<number | null>(1);
  const [printed, setPrinted] = useState("");
  const [note, setNote] = useState("");
  const [passage, setPassage] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { message } = App.useApp();
  const add = useMutation({
    mutationFn: () =>
      api<EditionDetail>(`proceedings/${code}/binder-editions/${editionId}/leaves`, {
        method: "POST",
        body: JSON.stringify({
          volume,
          tab,
          leaf_start: first,
          leaf_end: last ?? first,
          kind,
          label: kind === "source" ? label : "",
          version: kind === "source" ? version : null,
          page_start: kind === "source" ? page : null,
          printed_label: printed,
          note,
          passage: kind === "source" && passage,
        }),
      }),
    onSuccess: (ed) => {
      setError(null);
      // Added, but flagged: this copy will stop a court-shared edition being frozen.
      const end = last ?? first;
      const problem = ed.leaves.find(
        (l) => l.volume === volume && first != null && end != null && l.leaf >= first && l.leaf <= end && l.sharing_problem,
      )?.sharing_problem;
      if (problem) message.warning(`Added and flagged: ${problem} Clear it for sharing before freezing.`, 6);
      setFirst(last ? last + 1 : first ? first + 1 : null);
      setLast(null);
      onAdded();
    },
    onError: (e) => setError((e as Error).message),
  });

  const count = first ? (last ?? first) - first + 1 : 0;
  const backwards = first != null && last != null && last < first;
  const summary =
    first && count > 0
      ? kind === "source" && label && page
        ? `Volume ${volume ?? "?"}, tab ${tab || "?"}, leaves ${first}–${last ?? first} = ${label}${version ? ` v${version}` : ""} PDF pages ${page}–${page + count - 1}`
        : `Volume ${volume ?? "?"}, tab ${tab || "?"}, leaves ${first}–${last ?? first}: ${LEAF_KIND_LABEL[kind].toLowerCase()}`
      : "";

  return (
    <form
      aria-label="Add a leaf or range"
      className="u4-form"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <div className="u4-grid">
        <Field label="Volume" htmlFor="add-volume">
          <InputNumber id="add-volume" className="num" min={1} value={volume} onChange={setVolume} />
        </Field>
        <Field label="Tab" htmlFor="add-tab">
          <Input id="add-tab" className="num" value={tab} onChange={(e) => setTab(e.target.value)} />
        </Field>
        <Field label="First binder leaf" htmlFor="add-first">
          <InputNumber id="add-first" className="num" min={1} value={first} onChange={setFirst} />
        </Field>
        <Field label="Last binder leaf" htmlFor="add-last">
          <InputNumber id="add-last" className="num" min={1} value={last} onChange={setLast} placeholder="same" />
        </Field>
        <Field label="Type" htmlFor="add-kind" wide>
          <Select
            id="add-kind"
            value={kind}
            onChange={setKind}
            options={(Object.keys(LEAF_KIND_LABEL) as LeafKind[]).map((k) => ({ value: k, label: LEAF_KIND_LABEL[k] }))}
          />
        </Field>
        {kind === "source" && (
          <>
            <Field label="Evidence or case label" htmlFor="add-label" wide>
              <Input id="add-label" className="mono" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Evidence label" />
            </Field>
            <Field label="Version" htmlFor="add-version">
              <InputNumber id="add-version" className="num" min={1} value={version} onChange={setVersion} placeholder="latest" />
            </Field>
            <Field label="First PDF page" htmlFor="add-page">
              <InputNumber id="add-page" className="num" min={1} value={page} onChange={setPage} />
            </Field>
          </>
        )}
        <Field label="Printed label on first leaf" htmlFor="add-printed" wide>
          <Input id="add-printed" className="num" value={printed} onChange={(e) => setPrinted(e.target.value)} placeholder="e.g. 1 (counts up)" />
        </Field>
        <Field label="Note" htmlFor="add-note" wide>
          <Input id="add-note" value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
      {kind === "source" && (
        <Checkbox checked={passage} onChange={(e) => setPassage(e.target.checked)}>
          Mark as cited passage
        </Checkbox>
      )}
      {summary && <p className="muted num u4-p">{summary}</p>}
      {backwards && <p className="muted u4-p">The last leaf comes before the first. Clear it to map one leaf.</p>}
      {error && <Alert type="error" showIcon title={error} />}
      <div>
        <Button type="primary" htmlType="submit" loading={add.isPending} disabled={!first || !volume || backwards}>
          Add {count > 1 ? `${count} leaves` : "leaf"}
        </Button>
      </div>
    </form>
  );
}
