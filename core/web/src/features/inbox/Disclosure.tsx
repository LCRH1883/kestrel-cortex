import { DownOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useId, useState, type ReactNode } from "react";
import "./inboxForms.css";

/** A plain disclosure: a text button that shows or hides its content. */
export function Disclosure({ label, hint, children, defaultOpen = false }: {
  label: ReactNode;
  /** A quiet word on what is inside. */
  hint?: string;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className="inbox-disclosure">
      <Button type="link" size="small" aria-expanded={open} aria-controls={id}
        icon={open ? <DownOutlined /> : <RightOutlined />} onClick={() => setOpen(!open)}>
        {label}{hint && <span className="muted">{hint}</span>}
      </Button>
      <div id={id} hidden={!open} className="inbox-disclosure-body">{children}</div>
    </div>
  );
}
