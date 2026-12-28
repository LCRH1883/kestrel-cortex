import { Input } from "antd";

/** The draft's title in the page header: read like a heading, edited in place. */
export function DraftTitle({ label, value, onChange, readOnly, disabled }: {
  label: string;
  value: string;
  onChange: (title: string) => void;
  readOnly?: boolean;
  disabled?: boolean;
}) {
  return (
    <Input
      aria-label={label}
      title={value}
      value={value}
      maxLength={300}
      htmlSize={Math.max(10, value.length)}
      readOnly={readOnly}
      disabled={disabled}
      variant="borderless"
      className="u4-title u4-title--page"
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
