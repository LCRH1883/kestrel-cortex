import { passageText } from "@caseorg/viewers/pdf/cite";
import { DeleteOutlined, FilePdfOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Popconfirm } from "antd";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { DIRECTIONS } from "@caseorg/viewers/pdf/types";
import { CiteAuthorityModal } from "../authorities/CiteAuthorityModal";
import { LinkEvidenceForm, NewArgumentForm, SIDES } from "./ArgumentForms";
import { AuthorityUseRow } from "./AuthorityUseRow";
import { argumentEvidenceItems, argumentItems } from "./claimMenus";
import { useMenuKit, withMenu } from "./menuKit";
import { locatorOf } from "./EvidenceUses";
import { apiDelete, type ArgumentRow, type ArgumentSide, type LegalBrief, type UseWithPaper } from "./legalApi";
import { Dot, PaperLine, StanceChip, TextAction, usePanelForm } from "./ui";

interface Props {
  code: string;
  brief: LegalBrief;
}

/** Arguments for both sides, side by side, each with its evidence, paper location and law. */
export function ArgumentsTab({ code, brief }: Props) {
  const panel = usePanelForm();
  // Without the workbench's right panel, forms open in place above the arguments.
  const [inline, setInline] = useState<{ key: string; node: ReactNode } | null>(null);
  const [citing, setCiting] = useState<ArgumentRow | null>(null);
  const args = brief.arguments;
  const sides = SIDES.filter((s) => s.value !== "neutral" || args.some((a) => a.side === "neutral"));

  function openForm(key: string, title: string, render: (close: () => void) => ReactNode) {
    if (panel) {
      const close = () => panel.close(key);
      panel.open({ key, title, node: render(close) });
    } else {
      setInline({ key, node: render(() => setInline(null)) });
    }
  }

  const addArgument = (side: ArgumentSide) =>
    openForm(`argument-new-${brief.local_id}-${side}`, "New argument", (close) => (
      <NewArgumentForm key={side} code={code} brief={brief} side={side} onClose={close} />
    ));
  const linkEvidence = (a: ArgumentRow) =>
    openForm(`argument-link-${a.id}`, "Link evidence", (close) => (
      <LinkEvidenceForm key={a.id} code={code} argument={a} onClose={close} />
    ));

  return (
    <div>
      {inline?.node}
      <div className="cl-sides">
        {sides.map((s) => {
          const group = args.filter((a) => a.side === s.value);
          const positions = brief.positions.filter((p) => p.party.side === s.value);
          return (
            <section key={s.value} aria-label={`${s.label} arguments (${group.length})`}>
              <div className="cl-group-h">
                {s.label} <span className="num">{group.length}</span>
                <span className="cl-acts">
                  <TextAction icon={<PlusOutlined />} onClick={() => addArgument(s.value)}>
                    Argument
                  </TextAction>
                </span>
              </div>
              {positions.map((p) => (
                <div key={p.id} className="cl-row">
                  <div className="cl-line">
                    <b>{p.party.short_name || p.party.name}</b>
                    <StanceChip stance={p.stance} />
                    <span className="cl-meta">
                      pleaded response
                      {p.paragraph && (
                        <>
                          {" "}
                          · {p.paragraph.version_title} ¶{p.paragraph.label}
                        </>
                      )}
                    </span>
                  </div>
                </div>
              ))}
              {group.length === 0 ? (
                <div className="cl-none">No argument recorded for this side.</div>
              ) : (
                group.map((a) => (
                  <ArgumentItem
                    key={a.id}
                    code={code}
                    localId={brief.local_id}
                    a={a}
                    onLink={() => linkEvidence(a)}
                    onCite={() => setCiting(a)}
                  />
                ))
              )}
            </section>
          );
        })}
      </div>

      {citing && (
        <CiteAuthorityModal
          code={code}
          open={!!citing}
          onClose={() => setCiting(null)}
          target={{ claim: brief.local_id, argumentId: citing.id, argumentTitle: citing.title }}
        />
      )}
    </div>
  );
}

function ArgumentItem({
  code,
  localId,
  a,
  onLink,
  onCite,
}: {
  code: string;
  localId: string;
  a: ArgumentRow;
  onLink: () => void;
  onCite: () => void;
}) {
  const src = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const refresh = () => qc.invalidateQueries({ queryKey: ["brief", code, localId] });
  const setStatus = useMutation({
    mutationFn: (status: string) =>
      api(`proceedings/${code}/arguments/${a.id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: refresh,
    onError: (e: Error) => message.error(e.message),
  });
  const remove = useMutation({
    mutationFn: (path: string) => apiDelete(path),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["argument-evidence-options", code, a.id] });
      void qc.invalidateQueries({ queryKey: ["record-links", code] });
      return refresh();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const argMenu = bind(() =>
    argumentItems(kit, code, a, {
      open: () => navigate(argumentUrl(code, a.id)),
      setStatus: (st) => setStatus.mutate(st),
      link: onLink,
      cite: onCite,
      remove: () => remove.mutate(`proceedings/${code}/arguments/${a.id}`),
    }),
  );
  const passageMenu = (u: UseWithPaper, linkId: number) =>
    withMenu(
      {},
      bind(() =>
        argumentEvidenceItems(kit, code, u, {
          openHere: () => src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id }),
          openReader: () => navigate(readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })),
          unlink: () => remove.mutate(`proceedings/${code}/arguments/${a.id}/evidence/${linkId}`),
        }),
      ),
      true,
    );

  return (
    <article id={`argument-${a.id}`} className="cl-row" aria-label={a.title} {...argMenu}>
      <div className="cl-arg-title">
        <RefLink to={argumentUrl(code, a.id)} title="Open this argument in Authorities">
          {a.title}
        </RefLink>
      </div>
      <div className="cl-line">
        {a.party && (
          <span className="cl-meta">
            Advanced by {a.party.name} ({a.party.role_label})
          </span>
        )}
        <PickMenu
          label="Argument status"
          hideLabel
          value={a.status}
          onChange={(v) => setStatus.mutate(v)}
          options={[
            { value: "draft", label: "Draft" },
            { value: "final", label: "Final" },
          ]}
        />
      </div>
      {a.text && <div className="cl-arg-text">{a.text}</div>}
      {a.open_questions && (
        <div className="cl-gap">
          <Dot kind="warn" />
          <span>
            <span className="cl-strong">
              Open questions:
            </span>{" "}
            {a.open_questions}
          </span>
        </div>
      )}

      <div className="cl-sub-h">Evidence</div>
      {a.evidence.length === 0 ? (
        <div className="cl-meta">None linked.</div>
      ) : (
        <div className="cl-sub cl-sub--flush">
          {a.evidence.map((e) => {
            const d = DIRECTIONS.find((x) => x.value === e.role);
            const u = e.use;
            return (
              <div key={e.link_id} className="cl-stack" {...passageMenu(u, e.link_id)}>
                <div className="cl-line">
                  <Dot kind={e.role} />
                  <span className="cl-meta">{d?.label}</span>
                  <RefLink
                    to={readerUrl(code, u.label, u.version, u.page_start, { anchor: u.anchor_id })}
                    title={`Open ${u.label} in the reader`}
                  >
                    <span className="mono">
                      {u.label} v{u.version} · {locatorOf(u)}
                    </span>
                  </RefLink>
                  <span className="cl-acts">
                    <TextAction
                      icon={<FilePdfOutlined />}
                      onClick={() =>
                        src.open({ label: u.label, v: u.version, page: u.page_start ?? 1, anchor: u.anchor_id })
                      }
                    >
                      Open
                    </TextAction>
                    <Popconfirm
                      title="Unlink this passage from the argument?"
                      okText="Unlink"
                      onConfirm={() => remove.mutate(`proceedings/${code}/arguments/${a.id}/evidence/${e.link_id}`)}
                    >
                      <TextAction icon={<DeleteOutlined />} aria-label="Unlink evidence" />
                    </Popconfirm>
                  </span>
                </div>
                <div className="quote cl-q">
                  {passageText(u)}
                </div>
                {e.note && <div className="cl-note">{e.note}</div>}
                {u.paper && <PaperLine code={code} paper={u.paper} />}
              </div>
            );
          })}
        </div>
      )}

      <div className="cl-sub-h">Law</div>
      {a.authorities.length === 0 ? (
        <div className="cl-meta">No authority cited.</div>
      ) : (
        a.authorities.map((u) => (
          <AuthorityUseRow
            key={u.id}
            code={code}
            use={u}
            nested
            onOpenSource={(label, v, page, anchor) => src.open({ label, v, page, anchor })}
            onRemove={(id) => remove.mutate(`proceedings/${code}/pinpoint-uses/${id}`)}
          />
        ))
      )}

      <div className="cl-line cl-line--acts">
        <TextAction onClick={onLink}>Link evidence</TextAction>
        <TextAction onClick={onCite}>Cite authority</TextAction>
        <Popconfirm
          title="Delete this argument?"
          description="Its evidence and authority links go with it; the evidence and authorities stay."
          okText="Delete"
          onConfirm={() => remove.mutate(`proceedings/${code}/arguments/${a.id}`)}
        >
          <TextAction>Delete</TextAction>
        </Popconfirm>
      </div>
      {menu}
    </article>
  );
}
