import { Input, Radio } from "antd";
import { useId } from "react";
import type { DueDraft } from "./dueDraft";
import "./dueDate.css";

const ANSWERS: { value: DueDraft["basis"]; label: string }[] = [
  { value: "court", label: "It is written in the order" },
  { value: "worked_out", label: "I worked it out" },
  { value: "none", label: "The order gives no date" },
];

/** A date to do something by, and where it comes from. The app counts no days: a worked-out date keeps its working. */
export function DueDateFields({ value, onChange }: { value: DueDraft; onChange: (v: DueDraft) => void }) {
  const id = useId();
  const set = (patch: Partial<DueDraft>) => onChange({ ...value, ...patch });
  const day = (name: "due" | "from", label: string) => (
    <div className="due-field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      <Input id={`${id}-${name}`} type="date" value={value[name]} onChange={(e) => set({ [name]: e.target.value })} />
    </div>
  );
  return (
    <>
      <div className="due-field" role="group" aria-labelledby={`${id}-basis`}>
        <span id={`${id}-basis`} className="due-label">Where does this date come from?</span>
        <Radio.Group value={value.basis || undefined} options={ANSWERS} onChange={(e) => set({ basis: e.target.value })} />
      </div>
      {value.basis === "none" ? (
        <div className="due-field">
          <label htmlFor={`${id}-starts`}>What starts the time (optional)</label>
          <Input id={`${id}-starts`} maxLength={200} placeholder="e.g. After costs are assessed" value={value.starts}
            onChange={(e) => set({ starts: e.target.value })} />
        </div>
      ) : (value.basis || value.due) && (
        <div className="due-row">
          {day("due", "Due")}
          {value.basis === "worked_out" && <>
            {day("from", "Counted from")}
            <div className="due-field due-how">
              <label htmlFor={`${id}-how`}>How</label>
              <Input id={`${id}-how`} maxLength={300} placeholder="e.g. 21 days after the order was served" value={value.note}
                onChange={(e) => set({ note: e.target.value })} />
            </div>
          </>}
        </div>
      )}
    </>
  );
}
