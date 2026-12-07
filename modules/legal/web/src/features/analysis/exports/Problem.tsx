import type { ReactNode } from "react";

/** A refusal or failure in words with the error mark (shape and colour), using the shared .warn-line. */
export function Problem({ children, alert = true }: { children: ReactNode; alert?: boolean }) {
  return (
    <p className="warn-line ex-error" role={alert ? "alert" : undefined}>
      <span className="dot m-err" aria-hidden />
      <span>{children}</span>
    </p>
  );
}
