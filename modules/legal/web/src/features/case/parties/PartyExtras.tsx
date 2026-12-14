import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Space } from "antd";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { caseRolesApi } from "../people/api";
import { refreshCase } from "../refresh";
import { partiesApi, type CaseParty } from "./api";

/** Lawyers who act or acted for this party in this case (from the Lawyers section), current first. */
export function PartyLawyers({ code, partyId }: { code: string; partyId: number }) {
  const roles = useQuery({ queryKey: ["case-roles", code, "lawyer"], queryFn: () => caseRolesApi.list(code, { role: "lawyer" }) });
  const mine = (roles.data ?? [])
    .filter((r) => r.acts_for.some((a) => a.id === partyId))
    .sort((a, b) => Number(b.is_current) - Number(a.is_current));
  return (
    <PanelSection title="Lawyers" count={mine.length || undefined}>
      {mine.length === 0 ? (
        <p className="case-missing" style={{ margin: 0 }}>
          No lawyer recorded for this party. Add one in the <Link to={`/c/${encodeURIComponent(code)}/case/lawyers`}>Lawyers</Link> section.
        </p>
      ) : (
        <ul className="case-refs">
          {mine.map((r) => (
            <li key={r.id}>
              <Link to={`/c/${encodeURIComponent(code)}/case/lawyers?entry=${r.id}`}>{r.person.name}</Link>
              {r.firm && `, ${r.firm.name}`}
              <span className="case-missing">
                {" · "}
                {r.is_current ? "acting now" : "no longer acting"}
                {(r.valid_from || r.valid_to) && ` · ${r.valid_from ?? "…"} to ${r.valid_to ?? "now"}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}

/** Move a party up or down among parties in the same role; the title lists them in this order. */
export function PartyOrder({ code, party, parties }: { code: string; party: CaseParty; parties: CaseParty[] }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const same = parties
    .filter((x) => x.role === party.role && x.status !== "removed")
    .sort((a, b) => a.order - b.order || a.id - b.id);
  const at = same.findIndex((x) => x.id === party.id);
  const move = useMutation({
    mutationFn: async (step: -1 | 1) => {
      const next = [...same];
      [next[at], next[at + step]] = [next[at + step], next[at]];
      // Renumber the role so equal or missing orders can't tie; only changed rows are saved.
      await Promise.all(
        next.map((x, i) => (x.order === i ? null : partiesApi.update(code, x.id, { order: i }))).filter(Boolean),
      );
    },
    onSuccess: () => refreshCase(qc, code, "parties"),
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't change the order."),
  });
  if (party.status === "removed" || same.length < 2 || at < 0) return null;
  return (
    <PanelSection title="Order in the title">
      <p className="case-missing" style={{ margin: "0 0 6px" }}>
        {at + 1} of {same.length} {party.role_label.toLowerCase()} parties.
      </p>
      <Space>
        <Button size="small" disabled={at === 0} loading={move.isPending} onClick={() => move.mutate(-1)}>
          Move up
        </Button>
        <Button size="small" disabled={at === same.length - 1} loading={move.isPending} onClick={() => move.mutate(1)}>
          Move down
        </Button>
      </Space>
    </PanelSection>
  );
}
