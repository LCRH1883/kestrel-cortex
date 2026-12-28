import { Button } from "antd";
import { useState, type ReactNode } from "react";

/** The first few of a list, and the rest under "Show all 12 events". */
export function Few<T>({ items, first, noun, children }: {
  items: T[];
  first: number;
  /** Plural, e.g. "claims". */
  noun: string;
  children: (shown: T[]) => ReactNode;
}) {
  const [all, setAll] = useState(false);
  const cut = items.length > first + 1; // never a button for one more line
  return (
    <>
      {children(all || !cut ? items : items.slice(0, first))}
      {cut && (
        <Button type="link" size="small" className="pw-textlink" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length.toLocaleString("en-CA")} ${noun}`}
        </Button>
      )}
    </>
  );
}
