import { useId, type ReactNode } from "react";

/** A plain section of the worksheet: a heading with a count, a quiet hint or link at its right, and the content. */
export function ClaimSection({ title, count, extra, children }: {
  title: string;
  count?: number;
  extra?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section className="cl-sec" aria-labelledby={id}>
      <div className="cl-sec-head">
        <h2 id={id}>{title}</h2>
        {count !== undefined && <span className="num">{count}</span>}
        {extra && <span className="cl-sec-end">{extra}</span>}
      </div>
      {children}
    </section>
  );
}
