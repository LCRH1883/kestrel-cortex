import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Input } from "antd";
import { useEffect, useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { ArrowLeftOutlined } from "./icons";
import { SignInFrame } from "./SignInFrame";
import { waitSeconds, waitWords } from "./signInWait";

export interface LoginPageProps {
  /** Signing in again over the screen someone was working on (session/SessionGuard). */
  username?: string;
  notice?: string;
  onSignIn?: () => Promise<void>;
  onSignedIn?: () => Promise<void>;
}

type Credentials = { username: string; password: string };

export function LoginPage({ username, notice, onSignIn, onSignedIn }: LoginPageProps = {}) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // After too many failures the server asks for a wait: count it down. The button stays usable; the server decides.
  const [waitUntil, setWaitUntil] = useState<number | null>(null);
  const [now, setNow] = useState(0);
  const left = waitUntil === null ? null : Math.max(0, Math.ceil((waitUntil - now) / 1000));
  // The password was right and this account also wants a code (two-step sign-in).
  const [asked, setAsked] = useState<Credentials | null>(null);
  const counting = left !== null && left > 0;

  useEffect(() => {
    if (!counting) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [counting]);

  async function onFinish(values: Credentials & { code?: string }) {
    setBusy(true);
    setError(null);
    setWaitUntil(null);
    try {
      await onSignIn?.();
      await api("auth/login", { method: "POST", body: JSON.stringify({ ...asked, ...values }) });
      if (onSignedIn) await onSignedIn();
      else await queryClient.invalidateQueries({ queryKey: ["session"] });
    } catch (e) {
      if (e instanceof ApiError && e.data?.code === "code_required") {
        setAsked({ username: values.username, password: values.password });
        return;
      }
      const seconds = waitSeconds(e);
      if (seconds !== null) {
        setNow(Date.now());
        setWaitUntil(Date.now() + seconds * 1000);
        return;
      }
      setError(e instanceof ApiError ? e.message : "Could not reach the server. Is the app container running?");
    } finally {
      setBusy(false);
    }
  }

  return (
    <SignInFrame
      title={asked ? "One more step" : "Sign in"}
      lead={asked ? "This account also asks for a code." : (notice ?? "Open your private workspace.")}
    >
        {error && <Alert type="error" title={error} showIcon />}
        {left !== null && (
          <Alert
            type={counting ? "warning" : "info"}
            title={<span aria-live="off">{waitWords(left)}</span>}

            showIcon
          />
        )}
        {asked ? (
          <Form key="code" layout="vertical" size="large" onFinish={onFinish} requiredMark={false}>
            <Form.Item
              label="Code"
              name="code"
              rules={[{ required: true, message: "Enter a code." }]}
              extra="The 6 digits in your authenticator app, or one of your recovery codes."
            >
              <Input className="sign-in-code" autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false} autoFocus />
            </Form.Item>
            <Button type="primary" htmlType="submit" block loading={busy}>
              Sign in
            </Button>
            <Button
              className="sign-in-back"
              type="text"
              block
              icon={<ArrowLeftOutlined />}
              onClick={() => {
                setAsked(null);
                setError(null);
                setWaitUntil(null);
              }}
            >
              Back
            </Button>
          </Form>
        ) : (
          <Form key="password" layout="vertical" size="large" onFinish={onFinish} requiredMark={false} initialValues={{ username }}>
            <Form.Item label="Username" name="username" rules={[{ required: true }]}>
              <Input autoComplete="username" autoFocus={!username} />
            </Form.Item>
            <Form.Item label="Password" name="password" rules={[{ required: true }]}>
              <Input.Password autoComplete="current-password" autoFocus={!!username} />
            </Form.Item>
            <Button type="primary" htmlType="submit" block loading={busy}>
              Sign in
            </Button>
          </Form>
        )}
    </SignInFrame>
  );
}
