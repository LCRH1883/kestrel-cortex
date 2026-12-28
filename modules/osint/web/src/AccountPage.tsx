import { AuditLog } from "./AuditLog";
import { useMutation } from "@tanstack/react-query";
import { useRef, type FormEvent } from "react";
import { Failure } from "./controls";
import { submit, type Session } from "./data";
import { workspaceApp } from "./workspaceApp";

function PasswordForm({ username }: { username: string }) {
  const form = useRef<HTMLFormElement>(null);
  const change = useMutation({
    mutationFn: (fields: object) => submit<Session>("auth/password", "POST", fields),
    onSuccess: () => form.current?.reset(),
  });
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const { repeat_password: repeated, ...fields } = Object.fromEntries(new FormData(event.currentTarget));
    if (repeated !== fields.new_password) {
      const field = event.currentTarget.elements.namedItem("repeat_password") as HTMLInputElement;
      field.setCustomValidity("Passwords must match.");
      field.reportValidity();
      return;
    }
    change.mutate(fields);
  }
  return <form ref={form} className="account-form" onSubmit={handleSubmit} onInput={(event) => {
    (event.currentTarget.elements.namedItem("repeat_password") as HTMLInputElement).setCustomValidity("");
    if (!change.isPending) change.reset();
  }}>
    <input type="text" name="username" autoComplete="username" value={username} readOnly hidden />
    <label>Current password<input name="current_password" type="password" autoComplete="current-password" required /></label>
    <label>New password<input name="new_password" type="password" autoComplete="new-password" required minLength={8} /></label>
    <label>Repeat new password<input name="repeat_password" type="password" autoComplete="new-password" required /></label>
    {change.isError && <Failure error={change.error} />}
    {change.isSuccess && <p role="status">Password changed. Other signed-in windows have been signed out.</p>}
    <button type="submit" className="primary" disabled={change.isPending}>{change.isPending ? "Saving…" : "Change password"}</button>
  </form>;
}

export function AccountPage({ username }: { username: string }) {
  return <div className="reading-width">
    <header className="page-heading"><h1>Account and backups</h1></header>
    <section className="settings-section"><h2>Backups</h2>
      <p>A backup is one file with every investigation, preserved original, report and your account. The Mac app asks for a separate backup password.
        Keep it safe. Lost backup passwords cannot be reset.</p>
      {workspaceApp ? <div className="compact-actions">
        <button type="button" className="primary" onClick={() => workspaceApp?.("backup")}>Back up…</button>
        <button type="button" className="secondary" onClick={() => workspaceApp?.("restore")}>Restore a backup…</button>
      </div> : <>
        <p>Run these commands in the folder where OSINT is installed:</p>
        <code className="command-line">{"./osint backup ~/Documents/investigations.osintbackup\n./osint restore ~/Documents/investigations.osintbackup"}</code>
      </>}
      <p className="muted">Restoring replaces the whole workspace. OSINT saves a copy of the current one first.</p>
    </section>
    <AuditLog />
    <section className="settings-section"><h2>Password</h2>
      <p>Signed in as {username}.</p>
      <PasswordForm username={username} />
    </section>
  </div>;
}
