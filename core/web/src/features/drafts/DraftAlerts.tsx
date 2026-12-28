import { Alert, App, Button, Space } from "antd";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { linkedPictureWords, type DraftDetail, type ConflictBody } from "./draftsApi";

/** Work this browser kept that the server never saved: restore it or let it go. */
export function RecoveryAlert({ word, at, base, current, onRestore, onDiscard }: {
  word: boolean;
  at: number;
  /** The revision it was written on, and the draft's revision now. */
  base: number;
  current: number;
  onRestore: () => void;
  onDiscard: () => void;
}) {
  return (
    <Alert
      type="warning"
      showIcon
      banner
      className="u4-alert"
      title={`${word ? "An unsaved Word export" : "Unsaved text"} from ${formatDateTime(at)} was kept in this browser.`}
      description={
        base !== current
          ? `It was ${word ? "edited from" : "written on"} revision ${base}; the ${word ? "draft" : "note"} is now at revision ${current}. Restoring saves it as a separate revision for you to compare.`
          : "It was never acknowledged by the server."
      }
      action={
        <Space wrap>
          <Button size="small" type="primary" onClick={onRestore}>Restore it</Button>
          <Button size="small" danger onClick={onDiscard}>Discard</Button>
        </Space>
      }
    />
  );
}

/** The draft moved on elsewhere while it was edited here; both versions are kept until one is chosen. */
export function ConflictAlert({ word, conflict, onKeepCopy, onLoadLatest, onMakeLatest }: {
  word: boolean;
  conflict: Pick<ConflictBody, "saved_revision" | "head_revision">;
  onKeepCopy: () => void;
  onLoadLatest: () => void;
  onMakeLatest: () => void;
}) {
  const { modal } = App.useApp();
  return (
    <Alert
      type="error"
      showIcon
      banner
      className="u4-alert"
      title={`This ${word ? "draft" : "note"} was changed elsewhere.`}
      description={`Your ${word ? "document" : "text"} was kept on the server as revision ${conflict.saved_revision}; the current version is revision ${conflict.head_revision}. Nothing has been discarded.${word ? "" : " Choose how to continue:"}`}
      action={
        <Space orientation="vertical">
          <Button size="small" type="primary" onClick={onKeepCopy}>Keep mine as a copy</Button>
          <Button
            size="small"
            onClick={() =>
              word
                ? modal.confirm({
                    title: "Load the latest revision?",
                    content: `Your version stays on the server as revision ${conflict.saved_revision}.`,
                    onOk: onLoadLatest,
                  })
                : onLoadLatest()
            }
          >
            Load latest
          </Button>
          <Button size="small" onClick={onMakeLatest}>Make mine the latest</Button>
        </Space>
      }
    />
  );
}

/** Parts of the Word file that the browser cannot show, or that are safer to edit in Word. */
export function WordFileAlerts({ review, editing }: { review: DraftDetail["review"]; editing: boolean }) {
  return (
    <>
      {editing && !!review?.not_shown.length && (
        <Alert
          type="warning"
          showIcon
          banner
          className="u4-alert"
          title={`This file has parts you can't see here: ${review.not_shown.join(", ")}.`}
          description="They are kept when you save, unless you delete the text around them. Use Word to see or change them."
        />
      )}
      {editing && !!review?.may_change.length && (
        <Alert
          type="warning"
          showIcon
          banner
          className="u4-alert"
          title={`Edit these lines in Word, not here: ${review.may_change.join(", ")}.`}
          description="If you edit such a line here, a PDF can show a number as well as the mark. Other lines are safe to edit."
        />
      )}
      {!!review?.linked_pictures && (
        <Alert
          type="warning"
          showIcon
          banner
          className="u4-alert"
          title={linkedPictureWords(review.linked_pictures)}
          description="A linked picture is kept on the internet or on a computer, not in this file. To show it, insert the picture itself in Word."
        />
      )}
    </>
  );
}
