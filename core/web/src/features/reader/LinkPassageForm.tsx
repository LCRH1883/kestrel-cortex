import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Radio } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { readerUrl } from "@caseorg/ui/links/urls";
import { Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { claimTarget, LinkTargetSelect, targetBody, usePassageTargets, type LinkTarget } from "@caseorg/viewers/pdf/LinkTargetSelect";
import { refreshPassageLinks } from "@caseorg/viewers/pdf/passageLinks";
import { createUse, DIRECTIONS, existingUseOf, type Anchor, type Direction } from "@caseorg/viewers/pdf/types";

/** Link an existing passage to an allegation, inline in the right panel. */
export function LinkPassageForm({ code, anchor, defaultClaim }: { code: string; anchor: Anchor; defaultClaim?: string }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const [claim, setClaim] = useState<LinkTarget | undefined>(claimTarget(defaultClaim));
  const targets = usePassageTargets(code, anchor, claim);
  const [direction, setDirection] = useState<Direction>("supports");
  const [explanation, setExplanation] = useState("");
  useEffect(() => {
    setClaim(claimTarget(defaultClaim));
    setDirection("supports");
    setExplanation("");
  }, [anchor.id, defaultClaim]);
  const save = useMutation({
    mutationFn: () => createUse(code, { ...targetBody(targets.selected!), anchor_id: anchor.id, direction, explanation }),
    onSuccess: (use) => {
      void refreshPassageLinks(qc, code, use);
      message.success(`Linked to ${use.target} (${use.direction_label})`);
      setClaim(undefined);
      setExplanation("");
    },
    onError: (e: Error) => {
      qc.invalidateQueries({ queryKey: ["uses", code] });
      const existing = existingUseOf(e);
      if (!existing) return void message.error(e.message);
      // The same passage of the same file is already linked through another item: the user may open it.
      const open = readerUrl(code, existing.label, existing.version, existing.page_start, { anchor: existing.anchor_id });
      message.error({
        duration: 10,
        content: (
          <>
            {e.message}{" "}
            <Button type="link" size="small" className="rd-inline-link" onClick={() => navigate(open)}>
              Open the existing link ({existing.label})
            </Button>
          </>
        ),
      });
    },
  });
  return (
    <div className="form-rows">
      <PropertyList labelWidth={76}>
        <Prop label="Link to">
          <LinkTargetSelect targets={targets} onChange={setClaim} size="small" />
        </Prop>
        <Prop label="Bears on it">
          <Radio.Group
            size="small"
            aria-label="How the passage relates to the allegation or proposition"
            value={direction}
            onChange={(e) => setDirection(e.target.value)}
            optionType="button"
            options={DIRECTIONS.map((d) => ({ value: d.value, label: d.label }))}
          />
        </Prop>
        <Prop label="Why">
          <Input.TextArea
            aria-label="Explanation"
            autoSize={{ minRows: 1, maxRows: 5 }}
            value={explanation}
            onChange={(e) => setExplanation(e.target.value)}
            placeholder="Why this passage matters (optional)"
          />
        </Prop>
      </PropertyList>
      <div className="row-end">
        <Button size="small" type="primary" disabled={!targets.selected} loading={save.isPending} onClick={() => save.mutate()}>
          Link passage
        </Button>
      </div>
    </div>
  );
}
