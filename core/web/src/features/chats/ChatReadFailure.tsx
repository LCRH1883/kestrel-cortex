import { Alert, Button, Space } from "antd";
import { useSaveSettings, type ChatRef } from "./api";

/** Retry the stored version, even when the page was opened without a version in the URL. */
export function ChatReadFailure({ chat, empty, reason, readOnly, settings }: {
  chat: ChatRef;
  empty: boolean;
  reason?: string;
  readOnly: boolean;
  settings: () => void;
}) {
  const retry = useSaveSettings(chat);
  return (
    <div className="chat-pad" style={{ overflow: "auto", overflowWrap: "anywhere" }}>
      <Alert type={empty ? "warning" : "error"} showIcon title={empty ? "No messages found" : "Couldn’t read this chat"} description={<>
        {reason && <p>{reason}</p>}
        <p>The original file is saved.{!readOnly && " Check the format in Settings and preview the messages."}</p>
        {!readOnly && (
          <Space wrap>
            <Button size="small" onClick={settings}>Open settings</Button>
            <Button size="small" loading={retry.isPending}
              onClick={() => retry.mutate({ reread: true })}>
              Try again
            </Button>
          </Space>
        )}
        {retry.error && <p role="alert">{retry.error.message}</p>}
      </>} />
    </div>
  );
}
