import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Form, Input, Select, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { idleWords, lengthWords, type Protection } from "./protectionWords";
import { TwoStepBlock } from "./TwoStepBlock";
import { Block } from "./SettingsParts";

export const PROTECTION_KEY = ["settings", "sign-in-protection"] as const;

/** Settings › Account: two-step sign-in and automatic sign-out. */
export function SignInProtection() {
  const query = useQuery({ queryKey: PROTECTION_KEY, queryFn: () => api<Protection>("settings/sign-in-protection") });
  if (query.error) return <Alert type="error" showIcon title={query.error.message} />;
  if (query.isPending) return <Skeleton active paragraph={{ rows: 2 }} />;
  if (!query.data.available) {
    return (
      <Block
        title="Two-step sign-in and automatic sign-out"
        hint="These are for the server, which other computers can reach. This app only answers this computer: set the computer to lock itself when you step away."
      />
    );
  }
  return (
    <>
      <TwoStepBlock state={query.data.two_step} />
      <TimesBlock times={query.data.times} />
    </>
  );
}

type TimesForm = { idle_minutes: number; session_hours: number; current_password: string };

function TimesBlock({ times }: { times: Protection["times"] }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [form] = Form.useForm<TimesForm>();
  const save = useMutation({
    mutationFn: (values: TimesForm) =>
      api<Protection>("settings/sign-in-protection/times", { method: "PUT", body: JSON.stringify(values) }),
    onSuccess: (next) => {
      client.setQueryData(PROTECTION_KEY, next);
      void client.invalidateQueries({ queryKey: ["session"] }); // the warning follows the new times
      form.resetFields(["current_password"]);
      message.success("Automatic sign-out saved.");
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Block
      title="Automatic sign-out"
      hint="You are warned first, and anything you typed is still there after you sign in again. Paired desktops and AI agents are not affected."
    >
      <Form
        name="sign-in-times"
        form={form}
        layout="vertical"
        className="settings-form settings-form--wide"
        initialValues={{ idle_minutes: times.idle_minutes, session_hours: times.session_hours }}
        onFinish={(values) => save.mutate(values)}
      >
        <div className="set-two">
        <Form.Item label="Sign out when nobody uses the app for" name="idle_minutes">
          <Select options={times.idle_choices.map((value) => ({ value, label: idleWords(value) }))} />
        </Form.Item>
        <Form.Item
          label="Longest time before signing in again"
          name="session_hours"
          extra="Counts from signing in, even while you work. Other browsers that have been signed in longer are signed out."
        >
          <Select options={times.length_choices.map((value) => ({ value, label: lengthWords(value) }))} />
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
          <Button htmlType="submit" loading={save.isPending}>
            Save automatic sign-out
          </Button>
        </div>
      </Form>
    </Block>
  );
}
