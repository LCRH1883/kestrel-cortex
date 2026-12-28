import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, Skeleton } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { DateFormatBlock } from "./DateFormatSection";
import { Block, SectionHead, StatusBand } from "./SettingsParts";
import { HOST_ONLY } from "./shareWords";
import { useSharedWindow } from "./useSharedWindow";
import { SignInProtection } from "./SignInProtection";
import type { AccountInfo } from "./settingsTypes";

const post = <T,>(path: string, values: object) => api<T>(path, { method: "POST", body: JSON.stringify(values) });

function UsernameBlock({ account, isPending }: { account?: AccountInfo; isPending: boolean }) {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<{ username: string; current_password: string }>();
  const change = useMutation({
    mutationFn: (values: { username: string; current_password: string }) =>
      post<{ username: string }>("settings/account/username", values),
    onSuccess: async (res) => {
      form.resetFields(["current_password"]);
      setOpen(false);
      queryClient.setQueryData<AccountInfo | undefined>(["settings-account"], (prev) =>
        prev ? { ...prev, username: res.username } : prev,
      );
      message.success(`Username updated to ${res.username}.`);
      await queryClient.invalidateQueries({ queryKey: ["session"] });
      await queryClient.invalidateQueries({ queryKey: ["settings-account"] });
    },
    onError: (err: Error) => message.error(err.message || "Could not update username."),
  });
  if (isPending) return <Block title="Username"><Skeleton active paragraph={{ rows: 1 }} /></Block>;
  return (
    <Block
      title="Username"
      hint={<>You sign in as <strong>{account?.username ?? "—"}</strong>. Your cases, notes and drafts stay linked to you if you change it.</>}
      action={<Button aria-expanded={open} onClick={() => setOpen(!open)}>Change username</Button>}
    >
      {open && (
        <Form
          name="change-username"
          form={form}
          layout="vertical"
          className="settings-form settings-form--wide"
          initialValues={{ username: account?.username ?? "" }}
          onFinish={(vals) => change.mutate(vals)}
        >
          <div className="set-two">
            <Form.Item
              label="New username"
              name="username"
              rules={[
                { required: true, message: "Enter a username." },
                { pattern: /^[\w.@+-]{1,150}$/, message: "Use letters, digits, or @/./+/-/_ only." },
              ]}
            >
              <Input autoComplete="username" placeholder={account?.username} />
            </Form.Item>
            <Form.Item
              label="Current password"
              name="current_password"
              rules={[{ required: true, message: "Enter your current password." }]}
            >
              <Input.Password autoComplete="current-password" />
            </Form.Item>
          </div>
          <div className="settings-actions">
            <Button type="primary" htmlType="submit" loading={change.isPending}>Update username</Button>
            <Button onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </Form>
      )}
    </Block>
  );
}

type Passwords = { current_password: string; new_password: string; confirm_password: string };

function PasswordBlock() {
  const { message } = AntApp.useApp();
  const [done, setDone] = useState(false);
  const [form] = Form.useForm<Passwords>();
  const change = useMutation({
    mutationFn: (values: Passwords) => post<{ ok: boolean; username: string }>("settings/account/password", values),
    onSuccess: () => {
      setDone(true);
      form.resetFields();
      message.success("Password updated. Your session remains signed in.");
    },
    onError: (err: Error) => {
      setDone(false);
      message.error(err.message || "Could not update password.");
    },
  });
  return (
    <Block title="Password" hint="This browser stays signed in; your other browsers are signed out.">
      <Form
        name="change-password"
        form={form}
        layout="vertical"
        className="settings-form settings-form--wide"
        onFinish={(values) => change.mutate(values)}
      >
        <div className="set-two">
          <Form.Item
            label="Current password"
            name="current_password"
            rules={[{ required: true, message: "Enter your current password." }]}
          >
            <Input.Password autoComplete="current-password" />
          </Form.Item>
        </div>
        <div className="set-two">
          <Form.Item
            label="New password"
            name="new_password"
            rules={[
              { required: true, message: "Enter a new password." },
              { min: 8, message: "Use at least 8 characters." },
            ]}
          >
            <Input.Password autoComplete="new-password" placeholder="At least 8 characters" />
          </Form.Item>
          <Form.Item
            label="Confirm new password"
            name="confirm_password"
            dependencies={["new_password"]}
            rules={[
              { required: true, message: "Confirm your new password." },
              ({ getFieldValue }) => ({
                validator: (_, value) =>
                  !value || getFieldValue("new_password") === value
                    ? Promise.resolve()
                    : Promise.reject(new Error("Passwords do not match.")),
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
        </div>
        <div className="settings-actions">
          <Button htmlType="submit" loading={change.isPending}>Update password</Button>
        </div>
      </Form>
      {done && <StatusBand tone="ok" title="Password updated." role="status" />}
    </Block>
  );
}

/** Settings › Account: date format, name, password, two-step sign-in and automatic sign-out. */
export function AccountCentre({ account, isPending }: { account?: AccountInfo; isPending: boolean }) {
  if (useSharedWindow()) {
    return (
      <>
        <SectionHead title="Account" lead="How dates are shown." />
        <DateFormatBlock />
        <Block title="Username, password and sign-in protection" hint={HOST_ONLY} />
      </>
    );
  }
  return (
    <>
      <SectionHead
        title="Account"
        lead="How you sign in, and how dates are shown."
        how={
          <>
            <p>Your current password is required before changing either your username or your password.</p>
            <p>
              Changing your username keeps all of your proceedings, notes, drafts, and audit records linked to your
              account.
            </p>
            <p>
              Weak or common passwords are refused. The app never stores your password itself, only a scrambled form of it.
            </p>
          </>
        }
      />
      <DateFormatBlock />
      <UsernameBlock account={account} isPending={isPending} />
      <PasswordBlock />
      <SignInProtection />
    </>
  );
}
