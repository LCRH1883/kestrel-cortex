import type { ReactNode } from "react";
import "./signIn.css";

/** The page before anyone is signed in: the logo, a title, one line, and the form, straight on the page. */
export function SignInFrame({ title, lead, children }: { title: string; lead: string; children: ReactNode }) {
  return (
    <main className="sign-in">
      <div className="sign-in-column">
        <img className="sign-in-logo" src="/cortex-case-logo.svg" width={220} height={65} alt="Cortex Case" />
        <h1>{title}</h1>
        <p className="sign-in-lead">{lead}</p>
        {children}
      </div>
    </main>
  );
}
