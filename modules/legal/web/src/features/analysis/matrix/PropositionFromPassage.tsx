import { api } from "@caseorg/api-client/api";
import type { PropositionFromPassageProps } from "@caseorg/core-web/features/reader/PassageToolProvider";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { propositionUrl } from "@caseorg/ui/links/urls";
import { refreshPassageLinks } from "@caseorg/viewers/pdf/passageLinks";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Form, Input, Space } from "antd";
import { useId, useState } from "react";

export function PropositionFromPassage({ code, anchor, onClose }: PropositionFromPassageProps) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const field = useId();
  const [text, setText] = useState("");
  const save = useMutation({
    mutationFn: () => api<{ local_id: string; use: EvidenceUse }>(`proceedings/${code}/analysis/propositions/from-passage`, {
      method: "POST",
      body: JSON.stringify({ anchor_id: anchor.id, text: text.trim() }),
    }),
    onSuccess: ({ local_id, use }) => {
      void refreshPassageLinks(qc, code, use);
      void qc.invalidateQueries({ queryKey: ["propositions", code] });
      message.success(<RefLink to={propositionUrl(code, local_id)}>Open proposition {local_id}</RefLink>);
      onClose();
    },
  });
  return (
    <Form layout="vertical" onFinish={() => { if (text.trim() && !save.isPending) save.mutate(); }}>
      <Form.Item label="Factual proposition" required htmlFor={field} extra="The selected passage will be linked as context.">
        <Input.TextArea id={field} rows={3} maxLength={10000} value={text} onChange={(e) => setText(e.target.value)} />
      </Form.Item>
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}
      <Space>
        <Button type="primary" htmlType="submit" disabled={!text.trim()} loading={save.isPending}>Create proposition</Button>
        <Button onClick={onClose} disabled={save.isPending}>Cancel</Button>
      </Space>
    </Form>
  );
}
