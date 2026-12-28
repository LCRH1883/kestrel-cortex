import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Input } from "antd";
import { useState, type ReactNode } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { SignInFrame } from "./SignInFrame";

/** `instead`: another way in, under the form, for someone who needs no account here. */
export function SetupWizardPage({ instead }: { instead?: ReactNode }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onFinish(values: { username: string; password: string; confirm_password: string }) {
    if (values.password !== values.confirm_password) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api("setup", {
        method: "POST",
        body: JSON.stringify({
          username: values.username.trim(),
          password: values.password,
          confirm_password: values.confirm_password,
        }),
      });
      await queryClient.invalidateQueries({ queryKey: ["session"] });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach the server. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <SignInFrame
      title="Create your owner account"
      lead="This is the name and password you will sign in with. You can change them later in Settings."
    >
        {error && <Alert type="error" title={error} showIcon />}
        <Form layout="vertical" size="large" onFinish={onFinish} requiredMark={false}>
          <Form.Item
            label="Username"
            name="username"
            rules={[{ required: true, message: "Enter a username." }]}
          >
            <Input autoComplete="username" autoFocus />
          </Form.Item>
          <Form.Item
            label="Password"
            name="password"
            extra="At least 8 characters"
            rules={[
              { required: true, message: "Enter a password." },
              { min: 8, message: "Password must be at least 8 characters." },
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            label="Confirm password"
            name="confirm_password"
            dependencies={["password"]}
            rules={[
              { required: true, message: "Re-enter your password." },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue("password") === value) {
                    return Promise.resolve();
                  }
                  return Promise.reject(new Error("Passwords do not match."));
                },
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={busy}>
            Create account and continue
          </Button>
        </Form>
        {instead}
    </SignInFrame>
  );
}
