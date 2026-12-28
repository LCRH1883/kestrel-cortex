import { passageText } from "./cite";
import { refreshPassageLinks } from "./passageLinks";
import { CloseOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Form, Input, Modal, Radio, Skeleton, Typography } from "antd";
import { useEffect, useState } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { useInlineForms } from "./inline";
import { claimTarget, LinkTargetSelect, targetBody, usePassageTargets, type LinkTarget } from "./LinkTargetSelect";
import {
  allegationReady,
  createAllegation,
  emptyAllegation,
  partyForAllegation,
  NewAllegationFields,
  titleFromText,
  type NewAllegationValue,
} from "./NewAllegation";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { anchorWhere, createUse, DIRECTIONS, existingUseOf, type Anchor, type Direction, type EvidenceUse } from "./types";

interface Props {
  open: boolean;
  code: string;
  /** Resolved by the server before the form can be saved; null while it loads. */
  anchor: Anchor | null;
  anchorError?: string | null;
  defaultClaim?: string;
  onClose: () => void;
  onLinked?: (use: EvidenceUse) => void;
  /** Render docked in the reader's panel instead of a modal (default: from InlineForms context). */
  inline?: boolean;
}

/**
 * Link a server-resolved passage to an allegation in this proceeding. Opens as a modal on the
 * full-page reader, and docked in the panel when the reader sits in a side panel (InlineForms).
 */
export function LinkToClaimModal({ open, code, anchor, anchorError, defaultClaim, onClose, onLinked, inline }: Props) {
  const docked = useInlineForms() || !!inline;
  const qc = useQueryClient();
  const [claim, setClaim] = useState<LinkTarget | undefined>(claimTarget(defaultClaim));
  const [direction, setDirection] = useState<Direction>("supports");
  const [explanation, setExplanation] = useState("");
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [draft, setDraft] = useState<NewAllegationValue>(emptyAllegation());
  const targets = usePassageTargets(code, open ? anchor : null, claim);
  const canSave = !!anchor && (mode === "existing" ? !!targets.selected : allegationReady(draft));
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: open,
  });

  useEffect(() => {
    if (open) {
      setClaim(claimTarget(defaultClaim));
      setDirection("supports");
      setExplanation("");
      setDraft(emptyAllegation());
    }
  }, [open, defaultClaim]);
  // Start on "New allegation" when the case has none to choose from.
  useEffect(() => {
    if (open && claims.data) setMode(claims.data.length === 0 && !defaultClaim ? "new" : "existing");
  }, [open, claims.data, defaultClaim]);
  // Prefill the new allegation's title from the passage once it is resolved.
  useEffect(() => {
    if (anchor?.quote) setDraft((d) => (d.title ? d : { ...d, title: titleFromText(passageText(anchor)) }));
  }, [anchor?.quote]);

  const save = useMutation({
    mutationFn: async () => {
      let target = targets.selected!;
      if (mode === "new") {
        const partyId = await partyForAllegation(code, draft);
        const created = await createAllegation(code, draft.title, partyId);
        target = `claim:${created.local_id}`;
      }
      try {
        return await createUse(code, { ...targetBody(target), anchor_id: anchor!.id, direction, explanation });
      } catch (error) {
        // Retrying a failed link should reuse any allegation just created.
        if (mode === "new") {
          setClaim(target);
          setMode("existing");
          qc.invalidateQueries({ queryKey: ["claims", code] });
          qc.invalidateQueries({ queryKey: ["proceedings"] });
        }
        qc.invalidateQueries({ queryKey: ["uses", code] });
        throw error;
      }
    },
    onSuccess: (use) => {
      qc.invalidateQueries({ queryKey: ["proceedings"] });
      void refreshPassageLinks(qc, code, use);
      onLinked?.(use);
      onClose();
    },
  });

  useEffect(() => {
    if (!open) save.reset();
  }, [open]);

  const passage = (
    <>
      {anchorError && <Alert type="error" showIcon title={anchorError} />}
      {!anchor && !anchorError && <Skeleton active paragraph={{ rows: 2 }} />}
      {anchor && (
        <div>
          <Typography.Text type="secondary" className="num" style={{ fontSize: 12 }}>
            <span className="mono">
              {anchor.label} v{anchor.version} · {anchorWhere(anchor)}
            </span>
            {anchor.origin !== "embedded" && <> · {anchor.origin_label}</>}
          </Typography.Text>
          <div
            className={docked ? "quote pdf-dock__quote" : "quote"}
            style={{ marginTop: 4 }}
            aria-label={anchor.words ? "Quoted passage" : "Quoted passage (as stored)"}
          >
            {passageText(anchor)}
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {anchor.words
              ? "Shown without the file's line numbers. The link quotes the text as it is stored."
              : "This is the text stored for the source, which is what the link will quote."}
          </Typography.Text>
        </div>
      )}
    </>
  );

  const fields = (
    <Form layout="vertical" requiredMark={false} className={docked ? "pdf-dock__form" : undefined}>
      <Form.Item label="Allegation or proposition" style={{ marginBottom: docked ? 8 : 12 }}>
        <Radio.Group
          className="pdf-link__mode"
          aria-label="Allegation or proposition"
          value={mode}
          onChange={(e) => setMode(e.target.value)}
          options={[
            { value: "existing", label: "Existing" },
            { value: "new", label: "New allegation" },
          ]}
        />
        {mode === "existing" ? (
          <LinkTargetSelect targets={targets} onChange={setClaim} />
        ) : (
          <NewAllegationFields code={code} value={draft} onChange={setDraft} size={docked ? "small" : undefined} allowLater />
        )}
      </Form.Item>
      <Form.Item label="How it bears on it" style={{ marginBottom: docked ? 8 : 12 }}>
        <Radio.Group
          value={direction}
          onChange={(e) => setDirection(e.target.value)}
          optionType="button"
          size={docked ? "small" : undefined}
          options={DIRECTIONS.map((d) => ({ value: d.value, label: d.label }))}
        />
      </Form.Item>
      <Form.Item label="Explanation (optional)" style={{ marginBottom: 0 }}>
        <Input.TextArea
          aria-label="Explanation"
          autoSize={{ minRows: 2, maxRows: 6 }}
          value={explanation}
          onChange={(e) => setExplanation(e.target.value)}
          placeholder="Why this passage matters"
        />
      </Form.Item>
    </Form>
  );

  const existing = existingUseOf(save.error);
  const error = save.isError && (
    <Alert
      type="error"
      showIcon
      title={(save.error as Error).message}
      description={existing && (
        <RefLink to={readerUrl(code, existing.label, existing.version, existing.page_start, { anchor: existing.anchor_id })} onClick={onClose}>
          Open the existing link ({existing.label})
        </RefLink>
      )}
    />
  );

  if (docked) {
    if (!open) return null;
    return (
      <section className="pdf-dock" aria-label="Link a passage">
        <div className="pdf-dock__head">
          <span className="pdf-dock__title">Link a passage</span>
          <Button size="small" type="text" icon={<CloseOutlined />} aria-label="Cancel linking" onClick={onClose} />
        </div>
        <div className="pdf-dock__body">
          {passage}
          {fields}
          {error}
          <div style={{ display: "flex", gap: 8 }}>
            <Button
              type="primary"
              size="small"
              disabled={!canSave}
              loading={save.isPending}
              onClick={() => save.mutate()}
            >
              {mode === "new" ? "Create and link" : "Link passage"}
            </Button>
            <Button size="small" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <Modal
      open={open}
      title="Link a passage"
      okText={mode === "new" ? "Create and link" : "Link passage"}
      onOk={() => save.mutate()}
      okButtonProps={{ disabled: !canSave, loading: save.isPending }}
      onCancel={onClose}
      destroyOnHidden
      width={620}
    >
      <div style={{ display: "grid", gap: 12 }}>
        {passage}
        <div style={{ marginTop: 4 }}>{fields}</div>
        {error}
      </div>
    </Modal>
  );
}
