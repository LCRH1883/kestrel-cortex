import { WarningFilled } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Form, Input, Modal, QRCode } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { copyText } from "@caseorg/ui/menus/copy";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { recoveryWords, type Protection } from "./protectionWords";
import { Block } from "./SettingsParts";

type Setup = { key: string; uri: string; minutes: number };
type Answer = Protection & { recovery_codes?: string[] };
type Doing = "start" | "turn-off" | "recovery-codes";
type Values = { current_password?: string; code?: string };

const KEY = ["settings", "sign-in-protection"];
const post = <T,>(step: string, body: Values) =>
  api<T>(`settings/sign-in-protection/two-step/${step}`, { method: "POST", body: JSON.stringify(body) });

const TITLES: Record<Doing, string> = {
  start: "Set up two-step sign-in",
  "turn-off": "Turn off two-step sign-in",
  "recovery-codes": "Make new recovery codes",
};
const SUBMIT: Record<Doing, string> = { start: "Continue", "turn-off": "Turn off", "recovery-codes": "Make new codes" };

export function TwoStepBlock({ state }: { state: Protection["two_step"] }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [doing, setDoing] = useState<Doing | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);

  function close() {
    setDoing(null);
    setSetup(null);
  }
  const act = useMutation({
    gcTime: 0, // the answers hold the setup key and the recovery codes: keep no copy
    mutationFn: async (values: Values) => {
      if (doing === "start" && !setup) return setSetup(await post<Setup>("start", values));
      const { recovery_codes, ...next } = await post<Answer>(doing === "start" ? "confirm" : doing!, values);
      client.setQueryData(KEY, next);
      setCodes(recovery_codes ?? null);
      if (doing === "turn-off") message.success("Two-step sign-in is off.");
      close();
    },
  });

  return (
    <Block
      title={<>Two-step sign-in <StatusChip tone={!state.on ? "neutral" : state.readable ? "ok" : "warn"}>{state.on ? "On" : "Off"}</StatusChip></>}
      hint={`Signing in also asks for a 6-digit code from an app on your phone.${state.on ? ` Recovery codes: ${recoveryWords(state.recovery_left)}` : ""}`}
      action={
        state.on ? (
          <>
            <Button onClick={() => setDoing("recovery-codes")}>Make new recovery codes</Button>
            <Button danger onClick={() => setDoing("turn-off")}>Turn off</Button>
          </>
        ) : (
          <Button onClick={() => setDoing("start")}>Set up</Button>
        )
      }
    >
      <p className="settings-note">
        Turning it on or off, or making new codes, signs you out of your other browsers. Paired desktops and AI agents are
        not affected.
      </p>
      {!state.readable && (
        <p className="settings-note">
          The server can no longer read your authenticator setup, so its codes don&apos;t work (this can follow moving to a
          new server). Turn two-step sign-in off with a recovery code, then set it up again.
        </p>
      )}

      <Modal
        open={doing !== null}
        title={doing ? TITLES[doing] : ""}
        onCancel={close}
        afterClose={act.reset}
        mask={{ closable: false }}
        footer={null}
        destroyOnHidden
      >
        <Form key={setup ? "code" : "password"} layout="vertical" onFinish={(values: Values) => act.mutate(values)}>
          {setup ? (
            <>
              <p>
                In your authenticator app, add an account and scan this picture. Then type the code the app shows. Nothing
                changes until that code is right; this setup ends after {setup.minutes} minutes.
              </p>
              <QRCode value={setup.uri} type="svg" size={200} />
              <p className="set-gap">
                Can&apos;t scan? Type this key into the app: <code>{setup.key}</code>{" "}
                <a href={setup.uri}>or open it in an app on this device</a>
              </p>
            </>
          ) : (
            <>
              {doing === "recovery-codes" && <p>The recovery codes you have now stop working.</p>}
              {doing === "turn-off" && <p>Your password alone will then be enough to sign in.</p>}
              <Form.Item
                label="Current password"
                name="current_password"
                rules={[{ required: true, message: "Enter your current password." }]}
              >
                <Input.Password autoComplete="current-password" autoFocus />
              </Form.Item>
            </>
          )}
          {(setup || doing !== "start") && (
            <Form.Item
              label="Code"
              name="code"
              rules={[{ required: true, message: "Enter a code." }]}
              extra={setup ? undefined : "The 6 digits in your authenticator app, or a recovery code."}
            >
              <Input autoComplete="one-time-code" spellCheck={false} autoFocus={!!setup} />
            </Form.Item>
          )}
          {act.error && <p role="alert"><WarningFilled aria-hidden /> {act.error.message}</p>}
          <div className="settings-actions">
            <Button type="primary" htmlType="submit" loading={act.isPending} danger={doing === "turn-off"}>
              {setup ? "Turn on" : doing ? SUBMIT[doing] : ""}
            </Button>
            <Button onClick={close}>Cancel</Button>
          </div>
        </Form>
      </Modal>

      <Modal
        open={codes !== null}
        title="Save your recovery codes"
        closable={false}
        keyboard={false}
        mask={{ closable: false }}
        footer={[
          <Button key="copy" onClick={() => void copyText(message, (codes ?? []).join("\n"), "Recovery codes")}>Copy</Button>,
          <Button key="done" type="primary" onClick={() => setCodes(null)}>I have saved them</Button>,
        ]}
      >
        <p>
          Each code signs you in once if you lose your phone. They are shown only now. Print them or keep them in a password
          manager, not on the phone.
        </p>
        <ul className="set-codes">
          {codes?.map((code) => <li key={code}>{code}</li>)}
        </ul>
      </Modal>
    </Block>
  );
}
