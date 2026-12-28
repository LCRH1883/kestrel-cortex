import { useMutation } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { Failure } from "./controls";
import { submit, type Session } from "./data";
import { workspaceApp } from "./workspaceApp";

export function AuthPage({ setup, onSession }: { setup: boolean; onSession: (value: Session) => void }) {
  const signIn = useMutation({
    mutationFn: (fields: Record<string, FormDataEntryValue>) => submit<Session>(setup ? "setup" : "auth/login", "POST", fields),
    onSuccess: onSession,
  });
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    if (setup && fields.password !== fields.confirm_password) {
      const confirm = form.elements.namedItem("confirm_password") as HTMLInputElement;
      confirm.setCustomValidity("Passwords must match.");
      confirm.reportValidity();
      return;
    }
    signIn.mutate(fields);
  }
  return <main className="auth-page"><div className="auth-content">
    <div className="brand"><img src="/kestrel.svg" alt="" /><span>Kestrel Cortex <b>OSINT</b></span></div>
    <h1>{setup ? "Create your owner account" : "Sign in"}</h1>
    <p className="section-lead">{setup ? "Use this account to open your local investigations." : "Open your investigation workspace."}</p>
    <form onSubmit={handleSubmit} onInput={(event) => {
      const confirm = event.currentTarget.elements.namedItem("confirm_password") as HTMLInputElement | null;
      confirm?.setCustomValidity("");
    }}>
      <label>Username<input name="username" autoComplete="username" required maxLength={150} autoFocus /></label>
      <label>Password<input name="password" type="password" autoComplete={setup ? "new-password" : "current-password"}
        required minLength={setup ? 8 : undefined} /></label>
      {setup && <label>Confirm password<input name="confirm_password" type="password" autoComplete="new-password" required /></label>}
      {signIn.isError && <Failure error={signIn.error} />}
      <button type="submit" className="primary" disabled={signIn.isPending}>{setup ? "Create account" : "Sign in"}</button>
    </form>
    {setup ? <p className="auth-help">Moving from another computer?{" "}
      {workspaceApp ? <button type="button" className="link-button" onClick={() => workspaceApp?.("restore")}>Restore a backup</button>
        : <>Run <code>./osint restore</code> in the OSINT folder.</>}</p>
      : <p className="auth-help">Forgot your password?{" "}
        {workspaceApp ? <button type="button" className="link-button" onClick={() => workspaceApp?.("password")}>Set a new one</button>
          : <>Run <code>./osint reset-password</code> in the OSINT folder.</>}</p>}
  </div></main>;
}
