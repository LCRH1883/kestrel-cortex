import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Progress } from "antd";
import { UploadOutlined } from "@caseorg/ui/icons";
import { api, ApiError } from "@caseorg/api-client/api";
import { StatusBand } from "./SettingsParts";

const endpoint = "settings/updates/server";
const key = ["server-package"] as const;
type Status = {
  phase: "idle" | "receiving" | "verifying" | "ready" | "installing" | "done" | "failed";
  message: string;
  version?: string;
  package_id?: string;
};

function post<T>(payload: FormData | Record<string, unknown>) {
  return api<T>(endpoint, {
    method: "POST",
    body: payload instanceof FormData ? payload : JSON.stringify(payload),
  });
}

export function ServerUpdates({ current }: { current?: string }) {
  const input = useRef<HTMLInputElement>(null);
  const client = useQueryClient();
  const [percent, setPercent] = useState<number>();
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  // Only the server owner may install updates: ask the update service only then, so others see no 403.
  const session = useQuery({ queryKey: ["session"], queryFn: () => api<{ server_owner?: boolean }>("auth/session") });
  const owner = session.data?.server_owner === true;
  const status = useQuery({
    queryKey: key,
    queryFn: () => api<Status>(endpoint),
    enabled: owner,
    retry: false,
    refetchInterval: (q) => ["verifying", "installing", "receiving"].includes(q.state.data?.phase ?? "") ? 2500 : false,
  });
  const state = status.data;
  const busy = confirming || percent !== undefined || state?.phase === "installing" || state?.phase === "verifying";
  const denied = (session.isSuccess && !owner) || (status.error instanceof ApiError && status.error.status === 403);

  async function upload(file: File) {
    setError("");
    if (!file.name.toLowerCase().endsWith(".cortex") || !file.size || file.size > 6 * 1024 ** 3 + 8192) {
      return setError("Choose a .cortex server update up to 6 GB.");
    }
    setPercent(0);
    try {
      const { token } = await post<{ token: string }>({ action: "begin", size: file.size });
      client.setQueryData(key, { phase: "receiving", message: "Uploading…" });
      const chunk = 4 * 1024 ** 2;
      for (let offset = 0; offset < file.size; offset += chunk) {
        const form = new FormData();
        form.set("action", "chunk");
        form.set("token", token);
        form.set("offset", String(offset));
        form.set("file", file.slice(offset, offset + chunk), "chunk");
        await post(form);
        setPercent(Math.floor(100 * Math.min(file.size, offset + chunk) / file.size));
      }
      await status.refetch();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload interrupted. Choose the file again.");
    } finally {
      setPercent(undefined);
    }
  }

  async function install() {
    if (!state?.package_id || busy) return;
    setConfirming(true);
    setError("");
    try {
      const next = await post<Status>({ action: "install", package_id: state.package_id });
      client.setQueryData(key, next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Check the update status.");
      await status.refetch();
    } finally {
      setConfirming(false);
    }
  }

  return (
    <>
      <input hidden ref={input} type="file" accept=".cortex" onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = "";
        if (file) void upload(file);
      }} />
      <StatusBand
        tone={state?.phase === "done" ? "ok" : state?.phase === "failed" ? "bad" : "info"}
        role="status"
        title={current ? `Version ${current}` : "This server"}
        actions={!denied && <>
        {status.isError ? <Button onClick={() => void status.refetch()}>Retry</Button> : <>
          {state?.phase === "ready" && state.package_id && !error && percent === undefined &&
            <Button type="primary" loading={confirming} onClick={install}>Install update</Button>}
          {state?.phase === "done" && current !== state.version &&
            <Button type="primary" onClick={() => window.location.reload()}>Reload application</Button>}
          {!busy && <Button type={state?.phase === "ready" ? "default" : "primary"}
            disabled={!state} icon={<UploadOutlined />} onClick={() => input.current?.click()}>
            {state?.phase === "ready" ? "Choose another file" : "Upload update"}
          </Button>}
        </>}
        </>}
      >
        {denied ? "Sign in as the server owner to install updates."
          : percent !== undefined ? "Uploading server update…"
          : status.isError && busy ? "Waiting for the server to reconnect. Keep this page open."
          : status.isError ? "The server update service is unavailable."
          : state?.phase === "ready" ? state.package_id
            ? `Verified version ${state.version}. Save your work and finish syncing. The server will back up and restart.`
            : "Another administrator is reviewing an update."
          : state?.phase === "done" ? `Version ${state.version} is installed and verified.`
          : state?.phase === "receiving" ? "An upload is incomplete. Choose the file again to restart."
          : state && state.phase !== "idle" ? state.message
          : "Choose a .cortex file to check it before installation."}
      </StatusBand>
      {percent !== undefined && <Progress percent={percent} />}
      {error && <div className="warn-line" role="alert">{error}</div>}
    </>
  );
}
