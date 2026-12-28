import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Modal, Typography } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Prop } from "@caseorg/ui/shell/parts";

/** What the direction means for the mailbox owner, in words. */
export const DIRECTION_WORDS: Record<string, string> = {
  incoming: "they received it",
  outgoing: "they sent it",
  internal: "they sent it to themselves",
};

/**
 * The email's "Mailbox" line: whose mailbox it came from (the custodian), what that makes it (sent or received),
 * and Change… to correct it after import. An email address tells sent from received; the change is logged.
 */
export function CustodianProp({ code, label, custodian, direction }: {
  code: string;
  label: string;
  custodian: string;
  direction: string;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(custodian);
  const save = useMutation({
    mutationFn: (next: string) =>
      api<{ custodian: string; direction: string }>(
        `proceedings/${encodeURIComponent(code)}/correspondence/${encodeURIComponent(label)}/custodian`,
        { method: "PATCH", body: JSON.stringify({ custodian: next }) },
      ),
    onSuccess: () => {
      setOpen(false);
      void qc.invalidateQueries({ queryKey: ["correspondence"] });
      void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
    },
  });
  const words = DIRECTION_WORDS[direction];
  return (
    <Prop label="Mailbox">
      {custodian ? <span>{custodian}</span> : <span className="muted">Not recorded</span>}
      {words && <span className="corr-note"> {words}</span>}{" "}
      <Button
        type="link"
        size="small"
        className="corr-inline-link"
        onClick={() => {
          setValue(custodian);
          save.reset();
          setOpen(true);
        }}
      >
        Change…
      </Button>
      <Modal
        title="Whose mailbox did this email come from?"
        open={open}
        okText="Save"
        confirmLoading={save.isPending}
        onOk={() => save.mutate(value.trim())}
        onCancel={() => setOpen(false)}
        destroyOnHidden
      >
        <Typography.Paragraph type="secondary">
          Give an email address to tell the mail they sent from the mail they received. The email itself is not
          changed; the change is kept in the activity log.
        </Typography.Paragraph>
        <Input
          autoFocus
          aria-label="Whose mailbox (custodian)"
          placeholder="Mailbox owner or email address"
          maxLength={200}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onPressEnter={() => save.mutate(value.trim())}
        />
        {save.isError && <Alert className="corr-form-alert" type="error" showIcon title={(save.error as Error).message} />}
      </Modal>
    </Prop>
  );
}
