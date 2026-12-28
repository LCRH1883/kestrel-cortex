import { CheckSquareOutlined } from "@caseorg/ui/icons";
import { useState } from "react";
import type { BinderRow } from "./types";

/** Collapsible rule-profile checklist shown above the leaf map. */
export function RuleChecklist({ binder }: { binder: Omit<BinderRow, "editions"> }) {
  const [open, setOpen] = useState(binder.record_profile !== "private_prep");
  const guidance = binder.profile_guidance;
  if (!guidance) return null;

  return (
    <section className="u4-profile-card" aria-label="Rule checklist">
      <button
        type="button"
        className="u4-profile-toggle"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <CheckSquareOutlined aria-hidden />
        <span className="u4-profile-title">Rule checklist</span>
        <span className="u4-ell num" title={guidance.rule_ref}>
          {guidance.required_sections.length} {guidance.required_sections.length === 1 ? "section" : "sections"} required · {guidance.excluded_items.length} excluded · {guidance.rule_ref}
        </span>
        <span className="u4-grow" />
        <span className="bl-show">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <div className="u4-profile-body">
          <div className="u4-profile-col">
            <div className="u4-profile-h">Must include</div>
            <ul className="u4-profile-list">
              {guidance.required_sections.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
          <div className="u4-profile-col">
            <div className="u4-profile-h">Leave out</div>
            <ul className="u4-profile-list">
              {guidance.excluded_items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
