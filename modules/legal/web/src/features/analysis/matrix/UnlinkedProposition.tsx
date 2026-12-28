import { passageText } from "@caseorg/viewers/pdf/cite";
import type { ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Select } from "antd";
import { useState } from "react";
import { analysisApi, matrixQuery, ROLE_OPTIONS, type LinkRole, type PropositionDetail } from "../api";

interface Props {
  code: string;
  proposition: PropositionDetail;
  claims: ClaimRow[];
  onLinked: (claim: string) => void;
}

export function UnlinkedProposition({ code, proposition, claims, onLinked }: Props) {
  const qc = useQueryClient();
  const [claim, setClaim] = useState<string>();
  const [element, setElement] = useState<number>();
  const [role, setRole] = useState<LinkRole>("background");
  const matrix = useQuery({ ...matrixQuery(code, claim), enabled: !!claim });
  const elements = matrix.data?.claims[0]?.elements ?? [];
  const link = useMutation({
    mutationFn: (target: string) => analysisApi.linkProposition(code, proposition.local_id, {
      claim: target, element_id: element ?? null, role,
    }),
    onSuccess: async ({ claim: target }) => {
      await qc.invalidateQueries({ queryKey: ["matrix", code, target] });
      void qc.invalidateQueries({ queryKey: ["matrix", code, "*"] });
      void qc.invalidateQueries({ queryKey: ["proposition", code, proposition.local_id], refetchType: "none" });
      onLinked(target);
    },
  });

  return (
    <section aria-label="Unlinked proposition" className="an-unlinked">
      <h2>Proposition {proposition.local_id}</h2>
      <p>{proposition.text}</p>
      {proposition.evidence_uses.map((use) => (
        <blockquote key={use.id}>
          {use.direction_label} · <RefLink to={readerUrl(code, use.label, use.version, use.page_start, { anchor: use.anchor_id })}>
            {[use.label, use.locator_label].filter(Boolean).join(" ")}
          </RefLink>
          <p>{passageText(use)}</p>
        </blockquote>
      ))}
      <p>This proposition is not linked to an allegation yet.</p>
      {!claims.length ? <p>Add an allegation before linking this proposition.</p> : (
        <Form layout="vertical" disabled={link.isPending} onFinish={() => {
          if (claim && !link.isPending) link.mutate(claim);
        }}>
          <Form.Item label="Allegation" required>
            <Select aria-label="Allegation" showSearch optionFilterProp="label" value={claim}
              placeholder="Choose an allegation" onChange={(id: string) => { setClaim(id); setElement(undefined); }}
              options={claims.map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))} />
          </Form.Item>
          {!!elements.length && (
            <Form.Item label="Element">
              <Select aria-label="Element" allowClear placeholder="Whole allegation" value={element}
                onChange={setElement} options={elements.map((e) => ({ value: e.id, label: e.label }))} />
            </Form.Item>
          )}
          <Form.Item label="Role">
            <Select aria-label="Role" value={role} options={ROLE_OPTIONS} onChange={setRole} />
          </Form.Item>
          {matrix.isError && <Alert type="error" title={matrix.error.message} />}
          {link.isError && <Alert type="error" title={link.error.message} />}
          <Button htmlType="submit" type="primary" loading={link.isPending} disabled={!claim || !matrix.isSuccess}>
            Link to allegation
          </Button>
        </Form>
      )}
    </section>
  );
}
