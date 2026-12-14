import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import {
  ApartmentOutlined,
  CheckSquareOutlined,
  DownOutlined,
  LeftOutlined,
  PartitionOutlined,
  RightOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Result, Skeleton, Tabs, Tooltip } from "antd";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, type ClaimRow, type ParagraphRef } from "@caseorg/api-client/api";
import { documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, newTabItem, tidy, useMenuKit } from "./menuKit";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { MemoButton } from "../authorities/memo/MemoButton";
import { TurnIntoTaskModal } from "@caseorg/core-web/features/tasks/TurnIntoTaskModal";
import { ArgumentsTab } from "./ArgumentsTab";
import { ClaimAuthorities } from "./ClaimAuthorities";
import { ClaimChronology } from "./ClaimChronology";
import { ClaimRelief, claimReliefQuery } from "./ClaimRelief";
import { EvidenceUses } from "./EvidenceUses";
import type { LegalBrief, RegisterPleaded } from "./legalApi";
import { sideSummary } from "../case/parties/sides";
import { Dot, StanceDot, TextAction } from "./ui";

const TABS = ["evidence", "arguments", "chronology", "authorities", "relief"] as const;
type TabKey = (typeof TABS)[number];

interface Props {
  code: string;
  localId: string;
  claims?: ClaimRow[];
}

export const briefQuery = (code: string, localId: string) => ({
  queryKey: ["brief", code, localId],
  queryFn: () => api<LegalBrief>(`proceedings/${code}/claims/${localId}/brief`),
});

/** Centre of the workbench: what is pleaded, each party's position, gaps, then the working tabs. */
export function ClaimWorksheet({ code, localId, claims }: Props) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tabParam = params.get("tab") as TabKey | null;
  const tab: TabKey = tabParam && TABS.includes(tabParam) ? tabParam : "evidence";
  const [taskOpen, setTaskOpen] = useState(false);
  const brief = useQuery(briefQuery(code, localId));
  const relief = useQuery(claimReliefQuery(code, localId));

  function selectTab(key: string) {
    // Kept in the URL (with any open source) so returning to the claim restores it.
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (key === "evidence") next.delete("tab");
        else next.set("tab", key);
        return next;
      },
      { replace: true },
    );
  }

  const index = claims?.findIndex((c) => c.local_id === localId) ?? -1;
  const prev = index > 0 ? claims![index - 1] : undefined;
  const next = claims && index >= 0 && index < claims.length - 1 ? claims[index + 1] : undefined;
  const go = (id: string) => navigate(`/c/${code}/claims/${id}${tab === "evidence" ? "" : `?tab=${tab}`}`);

  if (brief.isPending) return <Skeleton active style={{ padding: 16 }} />;
  if (brief.isError) {
    const notFound = brief.error instanceof ApiError && brief.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? `${code} has no allegation ${localId}` : "Could not load this allegation"}
        subTitle={notFound ? undefined : brief.error.message}
      />
    );
  }

  const b = brief.data;
  const uses = b.evidence_uses;
  const bySide = (side: string) => b.arguments.filter((a) => a.side === side).length;
  const current = b.pleaded.filter((p) => p.is_current);
  const earlier = b.pleaded.filter((p) => !p.is_current);
  const allegations = current.filter((p) => p.doc_type !== "Response to civil claim");
  const registerPleaded = (b.register_pleaded ?? []).filter((p) => p.is_current);
  const registerEarlier = (b.register_pleaded ?? []).filter((p) => !p.is_current);
  const pleadedCount = allegations.length + registerPleaded.length;

  const count = (n: number | string) => <span className="num">{n}</span>;

  return (
    <div className="cl-sheet">
      <header className="cl-head">
        <div className="cl-head-line">
          <span className="mono muted">{b.local_id}</span>
          <h1 title={b.title}>{b.title}</h1>
          <RecordLinks code={code} source={`claim:${localId}`} />
          {b.status === "agreed" && (
            <span className="cl-stance">
              <Dot kind="admits" />
              Admitted
            </span>
          )}
          <span className="cl-step">
            <Tooltip title={prev ? `${prev.local_id} · ${prev.title}` : undefined}>
              <Button
                size="small"
                icon={<LeftOutlined />}
                disabled={!prev}
                aria-label={prev ? `Previous allegation ${prev.local_id}` : "No previous allegation"}
                onClick={() => prev && go(prev.local_id)}
              >
                <span className="mono">{prev?.local_id ?? "Prev"}</span>
              </Button>
            </Tooltip>
            <Tooltip title={next ? `${next.local_id} · ${next.title}` : undefined}>
              <Button
                size="small"
                disabled={!next}
                aria-label={next ? `Next allegation ${next.local_id}` : "No next allegation"}
                onClick={() => next && go(next.local_id)}
              >
                <span className="mono">{next?.local_id ?? "Next"}</span> <RightOutlined />
              </Button>
            </Tooltip>
          </span>
        </div>
        <span className="cl-by">
          {sideSummary(b.sides.advanced_by) ? `Brought by ${sideSummary(b.sides.advanced_by)}` : "No party chosen yet"}
          {sideSummary(b.sides.against) && ` · against ${sideSummary(b.sides.against)}`}
        </span>
        <div className="cl-actions">
          <Button size="small" icon={<CheckSquareOutlined />} onClick={() => setTaskOpen(true)}>
            Task
          </Button>
          <Tooltip title="Elements, propositions and both sides' sources in the evidence matrix">
            <Button
              size="small"
              icon={<ApartmentOutlined />}
              onClick={() => navigate(`/c/${code}/analysis/matrix?claim=${encodeURIComponent(localId)}`)}
            >
              Matrix
            </Button>
          </Tooltip>
          <Tooltip title="Reasoning steps, grouped premises and challenges on this allegation">
            <Button
              size="small"
              icon={<PartitionOutlined />}
              onClick={() => navigate(`/c/${code}/analysis/proof?claim=${encodeURIComponent(localId)}`)}
            >
              Proof
            </Button>
          </Tooltip>
          <MemoButton code={code} localId={localId} />
        </div>
      </header>

      <div className="cl-sections">
        <PanelSection title="Pleaded" count={pleadedCount}>
          <div className="cl-pleaded">
            {pleadedCount === 0 && <span className="muted">No current pleaded paragraph.</span>}
            {allegations.map((p) => (
              <PleadedParagraph key={p.id} p={p} />
            ))}
            {registerPleaded.map((p) => (
              <RegisterParagraph key={`r${p.id}`} p={p} code={code} />
            ))}
            {earlier.length > 0 && <EarlierWording earlier={earlier} />}
            {registerEarlier.map((p) => (
              <RegisterParagraph key={`r${p.id}`} p={p} code={code} />
            ))}
          </div>
        </PanelSection>

        <PanelSection title="Positions" count={b.positions.length}>
          <PropertyList labelWidth={132}>
            {b.positions.map((pos) => (
              <Prop
                key={pos.id}
                label={
                  <span title={`${pos.party.name} (${pos.party.role_label})`}>
                    {pos.party.short_name || pos.party.name}
                    <span className="muted"> · {pos.party.role_label}</span>
                  </span>
                }
              >
                <div className="cl-pos-val">
                  <StanceDot stance={pos.stance} />
                  {pos.paragraph && (
                    <span className="cl-meta">
                      {pos.paragraph.version_title} <span className="mono">¶ {pos.paragraph.label}</span>
                    </span>
                  )}
                </div>
                {pos.stance !== "alleges" &&
                  (pos.summary ? (
                    <div className="quote cl-q cl-pos-summary">{pos.summary}</div>
                  ) : (
                    <div className="cl-meta">No responding paragraph recorded.</div>
                  ))}
              </Prop>
            ))}
          </PropertyList>
        </PanelSection>

        {b.gaps.length > 0 && (
          <PanelSection title="Gaps" count={b.gaps.length}>
            {b.gaps.map((g) => (
              <div key={g} className="cl-gap">
                <Dot kind="warn" />
                <span>{g}</span>
              </div>
            ))}
          </PanelSection>
        )}
      </div>

      <Tabs
        className="cl-tabs"
        size="small"
        activeKey={tab}
        onChange={selectTab}
        items={[
          {
            key: "evidence",
            label: <>Evidence{count(uses.length)}</>,
            children: <EvidenceUses code={code} localId={localId} uses={uses} />,
          },
          {
            key: "arguments",
            label: (
              <span aria-label={`Arguments: ${bySide("ours")} ours, ${bySide("opposing")} opposing`}>
                Arguments{count(`${bySide("ours")} · ${bySide("opposing")}`)}
              </span>
            ),
            children: <ArgumentsTab code={code} brief={b} />,
          },
          {
            key: "chronology",
            label: <>Chronology{count(b.events.length)}</>,
            children: <ClaimChronology code={code} localId={localId} events={b.events} claims={claims} />,
          },
          {
            key: "authorities",
            label: <>Authorities{count(b.authorities.length)}</>,
            children: <ClaimAuthorities code={code} localId={localId} uses={b.authorities} />,
          },
          {
            key: "relief",
            label: <>Relief{count(relief.data?.length ?? 0)}</>,
            children: <ClaimRelief code={code} localId={localId} items={relief.data ?? []} />,
          },
        ]}
      />
      <TurnIntoTaskModal
        code={code}
        open={taskOpen}
        onClose={() => setTaskOpen(false)}
        defaults={{
          title: `Work on ${b.local_id}: ${b.title}`,
          source_kind: "claim",
          source_label: b.local_id,
          source_url: `/c/${code}/claims/${b.local_id}`,
          claim_local_id: b.local_id,
        }}
      />
    </div>
  );
}

function EarlierWording({ earlier }: { earlier: ParagraphRef[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="cl-disclose">
      <TextAction
        aria-expanded={open}
        icon={open ? <DownOutlined style={{ fontSize: 9 }} /> : <RightOutlined style={{ fontSize: 9 }} />}
        onClick={() => setOpen(!open)}
        style={{ marginLeft: -4 }}
      >
        Earlier filed wording <span className="num">({earlier.length})</span>
      </TextAction>
      {open && (
        <div style={{ marginTop: 4 }}>
          {earlier.map((p) => (
            <PleadedParagraph key={p.id} p={p} />
          ))}
        </div>
      )}
    </div>
  );
}

function PleadedParagraph({ p }: { p: ParagraphRef }) {
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  return (
    <div
      className="cl-para"
      {...bind(() => [
        copyItem(kit, "copy-text", "Copy paragraph text", p.text),
        copyItem(kit, "copy-cite", "Copy citation", `${p.version_title} ¶ ${p.label}`),
      ])}
    >
      {menu}
      <span className="cl-para-meta">
        {p.version_title} · <span className="mono">¶ {p.label}</span>
        {p.filed_on && (
          <>
            {" "}
            · filed <span className="mono">{p.filed_on}</span>
          </>
        )}
        {!p.is_current && " · superseded"}
      </span>
      <div className={`quote${p.is_current ? "" : " superseded cl-q"}`}>{p.text}</div>
    </div>
  );
}

/** A paragraph from an imported pleading in the document register, with a link to its page. */
function RegisterParagraph({ p, code }: { p: RegisterPleaded; code: string }) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const where = [p.part, `¶ ${p.label}`].filter(Boolean).join(" ");
  const page =
    p.evidence_label && p.evidence_version != null
      ? readerUrl(code, p.evidence_label, p.evidence_version, p.page ?? 1)
      : null;
  return (
    <div
      className="cl-para"
      {...bind(() =>
        tidy([
          !!page && { key: "page", label: p.page ? `Open page ${p.page}` : "Open the file", onSelect: () => navigate(page) },
          !!page && newTabItem(kit, page),
          { key: "doc", label: `Open ${p.family_title} in documents`, onSelect: () => navigate(documentsUrl(code, p.family_id)) },
          { type: "divider" },
          copyItem(kit, "copy-text", "Copy paragraph text", p.text),
          copyItem(kit, "copy-cite", "Copy citation", `${p.family_title} ${where}`),
        ]),
      )}
    >
      {menu}
      <span className="cl-para-meta">
        {p.family_title} · <span className="mono">{where}</span>
        {p.filed_on && (
          <>
            {" "}
            · <span className="mono">{p.filed_on}</span>
          </>
        )}
        {p.role !== "material_fact" && ` · ${p.role_label}`}
        {!p.is_current && " · superseded"}
        {p.evidence_label && p.evidence_version != null && (
          <TextAction
            onClick={() => navigate(readerUrl(code, p.evidence_label!, p.evidence_version!, p.page ?? 1))}
            style={{ marginLeft: 4 }}
          >
            {p.page ? `page ${p.page}` : "open"}
          </TextAction>
        )}
      </span>
      <div className={`quote${p.is_current ? "" : " superseded cl-q"}`}>{p.text}</div>
    </div>
  );
}
