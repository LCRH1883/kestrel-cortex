import { useEffect, useEffectEvent, useState } from "react";
import { Alert, Button, Modal, Space, Typography } from "antd";
import { api } from "@caseorg/api-client/api";

export interface SignInCode {
  user_code: string;
  verification_uri: string;
  interval: number;
}

export function startGraphSignIn(accountId: number) {
  return api<SignInCode>(`correspondence/accounts/${accountId}/graph-sign-in`, {
    method: "POST",
    body: JSON.stringify({ action: "start" }),
  });
}

export function GraphSignIn({ accountId, code, onClose, onConnected }: {
  accountId: number;
  code: SignInCode;
  onClose: () => void;
  onConnected: () => void;
}) {
  const [error, setError] = useState<string>();
  const finish = useEffectEvent(onConnected);

  useEffect(() => {
    const controller = new AbortController();
    const delay = Math.max(code.interval, 5) * 1000;
    let timer = window.setTimeout(check, delay);

    async function check() {
      try {
        const result = await api<{ connected: boolean }>(`correspondence/accounts/${accountId}/graph-sign-in`, {
          method: "POST",
          body: JSON.stringify({ action: "complete" }),
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        if (result.connected) finish();
        else timer = window.setTimeout(check, delay);
      } catch (err) {
        if (!controller.signal.aborted) setError((err as Error).message);
      }
    }

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [accountId, code]);

  return (
    <Modal open title="Sign in to Outlook" footer={null} onCancel={onClose}>
      <Space orientation="vertical">
        <Typography.Text>Open Microsoft and enter this code. Cortex Case will continue when you approve access.</Typography.Text>
        <Typography.Text copyable code>{code.user_code}</Typography.Text>
        <Button type="primary" href={code.verification_uri} target="_blank" rel="noopener noreferrer">Open Microsoft</Button>
        {error && <Alert type="error" title={error} />}
      </Space>
    </Modal>
  );
}
