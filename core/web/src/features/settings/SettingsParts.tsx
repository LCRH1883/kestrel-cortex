import { CheckCircleFilled, CloseCircleFilled, InfoCircleOutlined, WarningFilled } from "@caseorg/ui/icons";
import { Button, Modal } from "antd";
import { useState, type ReactNode } from "react";

/** The top of a settings section: its name, one grey line, "How this works" (longer text in a window) and one button. */
export function SectionHead({ title, lead, how, howLabel = "How this works", action }: {
  title: string;
  lead?: ReactNode;
  how?: ReactNode;
  howLabel?: string;
  action?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <header className="set-head">
      <div className="set-head-row">
        <h2>{title}</h2>
        {action && <div className="set-head-action">{action}</div>}
      </div>
      {(lead || how) && (
        <p className="set-head-lead">
          {lead}{" "}
          {how && <button type="button" className="link-button" onClick={() => setOpen(true)}>{howLabel}</button>}
        </p>
      )}
      {how && (
        <Modal open={open} title={`${title}: how this works`} footer={<Button onClick={() => setOpen(false)}>Close</Button>}
          onCancel={() => setOpen(false)} destroyOnHidden>
          <div className="set-how">{how}</div>
        </Modal>
      )}
    </header>
  );
}

/** One group of settings under a small heading, with a grey line and a button at the right. */
export function Block({ title, hint, action, children }: {
  title?: ReactNode;
  hint?: ReactNode;
  action?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <section className="settings-block">
      {(title || action) && (
        <div className="set-block-head">
          <div>
            {title && <h3>{title}</h3>}
            {hint && <p className="settings-note">{hint}</p>}
          </div>
          {action && <div className="set-block-action">{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/** One setting: what it is at the left, its control at the right. With `htmlFor` the words belong to the control. */
export function SettingRow({ label, hint, htmlFor, children }: {
  label: ReactNode;
  hint?: ReactNode;
  htmlFor?: string;
  children?: ReactNode;
}) {
  return (
    <div className="set-row">
      <div className="set-row-text">
        {htmlFor ? <label htmlFor={htmlFor}>{label}</label> : <span className="set-row-label">{label}</span>}
        {hint && <span className="settings-note">{hint}</span>}
      </div>
      {children && <div className="set-row-control">{children}</div>}
    </div>
  );
}

const MARK = {
  ok: <CheckCircleFilled aria-hidden />,
  warn: <WarningFilled aria-hidden />,
  bad: <CloseCircleFilled aria-hidden />,
  info: <InfoCircleOutlined aria-hidden />,
};

/** The state of the whole section in one band: a mark, a bold line, a quiet line, and its buttons. */
export function StatusBand({ tone = "info", title, children, actions, role }: {
  tone?: keyof typeof MARK;
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
  role?: "status" | "alert" | "note";
}) {
  return (
    <div className={`set-band set-band--${tone}`} role={role}>
      <span className="set-band-mark">{MARK[tone]}</span>
      <div className="set-band-text">
        <strong>{title}</strong>
        {children && <span>{children}</span>}
      </div>
      {actions && <div className="set-band-actions">{actions}</div>}
    </div>
  );
}

/** A labelled field above its control, for fields side by side. */
export function Field({ label, htmlFor, wide, children }: { label: ReactNode; htmlFor: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className={wide ? "set-field set-field--wide" : "set-field"}>
      <label className="settings-field-label" htmlFor={htmlFor}>{label}</label>
      {children}
    </div>
  );
}
