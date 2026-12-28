import { Button, Popover } from "antd";
import type { ReactNode } from "react";

/** A filter with its own small form or list, as a dashed button beside "+ Filter". */
export function FilterPopover({ icon, label, children, open, onOpenChange }: {
  icon?: ReactNode;
  label: string;
  children: ReactNode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Popover trigger="click" placement="bottomLeft" arrow={false} destroyOnHidden open={open} onOpenChange={onOpenChange}
      content={<div className="filter-menu" role="group" aria-label={label}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onOpenChange(false); } }}>{children}</div>}>
      <Button size="small" type="link" className="filter-bar-add" icon={icon} aria-haspopup="dialog" aria-expanded={open}>{label}</Button>
    </Popover>
  );
}
