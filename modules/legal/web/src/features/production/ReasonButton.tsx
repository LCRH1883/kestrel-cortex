import { Button, Tooltip } from "antd";
import type { ReactNode } from "react";
import type { Control } from "./words";

/** A header button that says why it can't be used yet. */
export function ReasonButton({ label, icon, control, onClick, primary, loading }: {
  label: string; icon: ReactNode; control: Control; onClick: () => void; primary?: boolean; loading?: boolean;
}) {
  const blocked = control.disabled && control.reason;
  const button = (
    <Button icon={icon} type={primary ? "primary" : "default"} disabled={control.disabled} loading={loading} onClick={onClick}
      aria-label={blocked ? `${label} (${control.reason})` : undefined}>
      {label}
    </Button>
  );
  // A disabled button can't hold focus or show a tooltip by itself; the wrapper can.
  return blocked ? <Tooltip title={control.reason}><span tabIndex={0} className="prd-disabled">{button}</span></Tooltip> : button;
}
