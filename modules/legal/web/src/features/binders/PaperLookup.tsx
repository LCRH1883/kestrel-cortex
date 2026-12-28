import { SearchOutlined } from "@caseorg/ui/icons";
import { Button, Input, InputNumber, Select } from "antd";
import { useEffect, useState } from "react";
import { Field } from "./binderParts";

type NumberMeaning = "leaf" | "printed" | "unsure";

const MEANING_HELP: Record<NumberMeaning, string> = {
  leaf: "Binder leaf: the physical sheet's position in the volume",
  printed: "Printed page label: the number printed on the page",
  unsure: "Not sure: try both and show each match",
};

/** Above the leaf map: one box for any lookup (label and page, exhibit, or a paper location). */
export function LookupBox({ code, query, onQuery }: { code: string; query: string; onQuery: (q: string) => void }) {
  const [text, setText] = useState(query);
  useEffect(() => setText(query), [query]);
  return (
    <form
      role="search"
      className="u4-lookup"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onQuery(text.trim());
      }}
    >
      <label htmlFor="bl-text" className="sr-only">
        Find a page on paper
      </label>
      <Input
        id="bl-text"
        allowClear
        prefix={<SearchOutlined aria-hidden className="muted" />}
        placeholder="Document and page, or volume, tab and leaf"
        title={`Evidence or ${code} label and page, an exhibit, or volume, tab and leaf. Enter to find.`}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (!e.target.value && query) onQuery(""); // clearing the box ends the lookup
        }}
      />
    </form>
  );
}

/** Under the search box: the same lookup built from fields. */
export function FieldLookup({ code, onQuery }: { code: string; onQuery: (q: string) => void }) {
  const [edition, setEdition] = useState<number | null>(null);
  const [volume, setVolume] = useState<number | null>(null);
  const [tab, setTab] = useState("");
  const [number, setNumber] = useState<number | null>(null);
  const [meaning, setMeaning] = useState<NumberMeaning>("leaf");
  const [label, setLabel] = useState("");
  const [page, setPage] = useState<number | null>(null);

  function submitPaper() {
    const parts: string[] = [];
    if (edition) parts.push(`edition ${edition}`);
    if (volume) parts.push(`vol ${volume}`);
    if (tab.trim()) parts.push(`tab ${tab.trim()}`);
    if (number) parts.push(meaning === "leaf" ? `leaf ${number}` : meaning === "printed" ? `printed ${number}` : `page ${number}`);
    if (parts.length) onQuery(parts.join(" "));
  }

  return (
    <div className="bl-fields">
      <form
        className="u4-form"
        aria-label="Find by paper location"
        onSubmit={(e) => {
          e.preventDefault();
          submitPaper();
        }}
      >
        <h3 className="u4-sub">By paper location</h3>
        <div className="u4-grid">
          <Field label="Edition (optional)" htmlFor="bl-edition">
            <InputNumber id="bl-edition" className="num" min={1} value={edition} onChange={setEdition} />
          </Field>
          <Field label="Volume" htmlFor="bl-volume">
            <InputNumber id="bl-volume" className="num" min={1} value={volume} onChange={setVolume} />
          </Field>
          <Field label="Tab" htmlFor="bl-tab">
            <Input id="bl-tab" className="num" value={tab} onChange={(e) => setTab(e.target.value)} />
          </Field>
          <Field label="Number" htmlFor="bl-number">
            <InputNumber id="bl-number" className="num" min={1} value={number} onChange={setNumber} />
          </Field>
          <Field label="The number is a" htmlFor="bl-meaning" wide>
            <Select
              id="bl-meaning"
              value={meaning}
              onChange={setMeaning}
              options={[
                { value: "leaf", label: "Binder leaf" },
                { value: "printed", label: "Printed page label" },
                { value: "unsure", label: "Not sure" },
              ]}
            />
          </Field>
        </div>
        <p className="muted u4-help">{MEANING_HELP[meaning]}</p>
        <div>
          <Button htmlType="submit">
            Find
          </Button>
        </div>
      </form>
      <form
        className="u4-form"
        aria-label="Find by evidence label"
        onSubmit={(e) => {
          e.preventDefault();
          if (label.trim()) onQuery(page ? `${label.trim()} p ${page}` : label.trim());
        }}
      >
        <h3 className="u4-sub">By evidence label</h3>
        <div className="u4-grid">
          <Field label={`Evidence label, ${code} case label or exhibit`} htmlFor="ev-label" wide>
            <Input id="ev-label" className="mono" placeholder="Evidence label, case label or exhibit" value={label} onChange={(e) => setLabel(e.target.value)} />
          </Field>
          <Field label="PDF page (optional)" htmlFor="ev-page">
            <InputNumber id="ev-page" className="num" min={1} value={page} onChange={setPage} />
          </Field>
        </div>
        <p className="muted u4-help">Shows every binder leaf where the document is printed in {code}.</p>
        <div>
          <Button htmlType="submit">
            Find
          </Button>
        </div>
      </form>
    </div>
  );
}
