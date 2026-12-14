import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { CiteAuthorityModal } from "../authorities/CiteAuthorityModal";
import { PINPOINT_ROLES, type AuthorityUse } from "../authorities/types";
import { AuthorityUseRow } from "./AuthorityUseRow";
import { apiDelete } from "./legalApi";
import { Dot, TextAction } from "./ui";

/** Every pinpoint cited on this allegation or one of its arguments, grouped by role. */
export function ClaimAuthorities({ code, localId, uses }: { code: string; localId: string; uses: AuthorityUse[] }) {
  const src = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [citing, setCiting] = useState(false);
  const remove = useMutation({
    mutationFn: (id: number) => apiDelete(`proceedings/${code}/pinpoint-uses/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["brief", code, localId] }),
    onError: (e: Error) => message.error(e.message),
  });

  return (
    <div>
      <div className="cl-tabbar">
        <span className="cl-hint">
          Propositions are in your own words. A paragraph can support one argument and be distinguished in another.
        </span>
        <Link to={`/c/${code}/authorities`} style={{ whiteSpace: "nowrap" }}>
          All authorities
        </Link>
        <TextAction icon={<PlusOutlined />} onClick={() => setCiting(true)}>
          Cite on allegation
        </TextAction>
      </div>
      {uses.length === 0 ? (
        <div className="cl-empty">No authority cited on this allegation yet.</div>
      ) : (
        PINPOINT_ROLES.map((r) => {
          const group = uses.filter((u) => u.role === r.value);
          if (group.length === 0) return null;
          return (
            <section key={r.value} aria-label={`${r.label} (${group.length})`}>
              <div className="cl-group-h">
                <Dot kind={r.value} />
                {r.label} <span className="num">{group.length}</span>
              </div>
              {group.map((u) => (
                <AuthorityUseRow
                  key={u.id}
                  code={code}
                  use={u}
                  showVia
                  onOpenSource={(label, v, page, anchor) => src.open({ label, v, page, anchor })}
                  onRemove={(id) => remove.mutate(id)}
                />
              ))}
            </section>
          );
        })
      )}
      {citing && (
        <CiteAuthorityModal code={code} open={citing} onClose={() => setCiting(false)} target={{ claim: localId }} />
      )}
    </div>
  );
}
