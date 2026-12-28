import type { ReactNode } from "react";
import { CheckOutlined } from "../icons";
import { MoreMenu } from "./MoreMenu";

export interface PickOption<T extends string = string> {
  value: T;
  label: string;
  icon?: ReactNode;
  disabled?: boolean;
  /** Why it is disabled, on hover. */
  reason?: string;
}

/**
 * A menu button that shows its current choice: "View: Table ⌄", "Show: All ⌄". It replaces a row of sliding buttons
 * for a layout, a filter or a mode. Two to about twelve options; the chosen one carries a tick.
 *
 * Use tabs (ViewTabs) for different content, at most one row per screen, and radio buttons for a choice in a form.
 */
export function PickMenu<T extends string>({ label, options, value, onChange, outlined, hideLabel }: {
  /** What is being chosen, e.g. "View", "Show", "Direction". */
  label: string;
  options: PickOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** With an outline, where the button stands alone in a panel. */
  outlined?: boolean;
  /** Show only the value, e.g. "Pages ⌄" as a pane's heading. The label stays for screen readers. */
  hideLabel?: boolean;
}) {
  const current = options.find((o) => o.value === value) ?? options[0];
  return (
    <MoreMenu
      label={`${label}: ${current?.label ?? ""}`}
      className={outlined ? "pick--line" : undefined}
      selectedKeys={[value]}
      items={options.map((o) => ({
        key: o.value,
        icon: o.icon,
        label: (
          <span className="pick-option">
            <span>{o.label}</span>
            {o.value === value ? <><CheckOutlined className="pick-tick" /><span className="sr-only"> (chosen)</span></> : null}
          </span>
        ),
        disabled: o.disabled,
        reason: o.reason,
        onSelect: () => onChange(o.value),
      }))}
    >
      {!hideLabel && <span className="pick-label">{label}:</span>}
      <span className="pick-value">{current?.label}</span>
    </MoreMenu>
  );
}
