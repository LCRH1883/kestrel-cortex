import { DeleteOutlined, FilePdfOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Popconfirm } from "antd";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { DIRECTIONS } from "@caseorg/viewers/pdf/types";
import { evidenceUseItems } from "./claimMenus";
import { apiDelete, type UseWithPaper } from "./legalApi";
import { useMenuKit } from "./menuKit";
import { Dot, PaperLine, TextAction } from "./ui";

interface Props {
  code: string;
  localId: string;
  uses: UseWithPaper[];
}

export function locatorOf(u: { locator_label?: string; page_start: number | null; page_end: number | null }) {
  return (
    u.locator_label ?? `PDF p. ${u.page_start}${u.page_end && u.page_end !== u.page_start ? `–${u.page_end}` : ""}`
  );
}

/** Evidence tab: linked passages grouped Supports / Contradicts / Context, one dense row each. */
export function EvidenceUses({ code, localId, uses }: Props) {
  const src = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const openHere = (u: UseWithPaper) =>
    src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id });
  const remove = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/evidence-uses/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["brief", code, localId] });
      qc.invalidateQueries({ queryKey: ["claims", code] });
      qc.invalidateQueries({ queryKey: ["uses", code] });
      message.success("Link removed");
    },
    onError: (e: Error) => message.error(e.message),
  });

  if (uses.length === 0) {
    return (
      <div className="cl-empty">
        No evidence linked yet. Open a source, select a passage, then choose <b>Link to claim</b>.
      </div>
    );
  }

  return (
    <div>
      {DIRECTIONS.map((d) => {
        const group = uses.filter((u) => u.direction === d.value);
        return (
          <section key={d.value} aria-label={`${d.label} (${group.length})`}>
            <div className="cl-group-h">
              <Dot kind={d.value} />
              {d.label} <span className="num">{group.length}</span>
            </div>
            {group.length === 0 ? (
              <div className="cl-none">None linked.</div>
            ) : (
              group.map((u) => {
                const isOpen = src.anchor === u.anchor_id && src.label === u.label;
                return (
                  <article
                    key={u.id}
                    className="cl-row"
                    aria-current={isOpen ? "true" : undefined}
                    {...bind(() =>
                      evidenceUseItems(kit, code, u, {
                        openHere: () => openHere(u),
                        openReader: () => navigate(readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })),
                        remove: () => remove.mutate(u.id),
                      }),
                    )}
                  >
                    <div className="cl-line">
                      <Dot kind={u.direction} label={d.label} />
                      <RefLink
                        to={readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })}
                        title={`Open ${u.label} in the reader`}
                      >
                        <span className="mono">
                          {u.label} v{u.version} · {locatorOf(u)}
                        </span>
                      </RefLink>
                      {u.origin !== "embedded" && (
                        <span className="cl-meta">{u.origin === "ocr" ? "OCR text" : u.origin}</span>
                      )}
                      {u.review_status === "draft" && <span className="cl-meta">Draft</span>}
                      <span className="cl-acts">
                        <TextAction
                          icon={<FilePdfOutlined />}
                          className={isOpen ? "is-on" : undefined}
                          aria-pressed={isOpen}
                          onClick={() => openHere(u)}
                        >
                          {u.page_start ? `Open at p. ${u.page_start}` : "Open passage"}
                        </TextAction>
                        {u.can_delete && (
                          <Popconfirm
                            title="Remove this link?"
                            description="The passage stays in the source; only the link to this allegation is removed."
                            okText="Remove"
                            onConfirm={() => remove.mutate(u.id)}
                          >
                            <TextAction icon={<DeleteOutlined />} aria-label="Remove link" />
                          </Popconfirm>
                        )}
                      </span>
                    </div>
                    <div className="quote cl-q">{u.quote}</div>
                    {u.explanation && <div className="cl-note">{u.explanation}</div>}
                    {u.paper && (
                      <div className="cl-line">
                        <span className="cl-meta">Paper</span>
                        <PaperLine code={code} paper={u.paper} />
                      </div>
                    )}
                  </article>
                );
              })
            )}
          </section>
        );
      })}
      {menu}
    </div>
  );
}
