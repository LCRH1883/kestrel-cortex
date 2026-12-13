import { useQueryClient } from "@tanstack/react-query";
import { api, type ClaimSides } from "@caseorg/api-client/api";
import { PartySidesSection, type SideDef } from "../case/parties/PartySides";

const DEFS: SideDef<keyof ClaimSides>[] = [
  { key: "advanced_by", label: "Brought by", role: "plaintiff", joinder: true },
  { key: "against", label: "Against", role: "defendant", joinder: true },
];

/** Who a claim is brought by and against: groups with their current members, and parties on their own. */
export function ClaimParties({ code, localId, sides }: { code: string; localId: string; sides: ClaimSides }) {
  const qc = useQueryClient();
  return (
    <PartySidesSection
      code={code}
      title={`Parties to ${localId}`}
      defs={DEFS}
      sides={sides}
      onSave={(relation, body) =>
        api(`proceedings/${encodeURIComponent(code)}/claims/${encodeURIComponent(localId)}/parties`, {
          method: "PUT",
          body: JSON.stringify({ relation, ...body }),
        })
      }
      onSaved={() =>
        Promise.all([
          qc.invalidateQueries({ queryKey: ["brief", code, localId] }),
          qc.invalidateQueries({ queryKey: ["claims", code] }),
          qc.invalidateQueries({ queryKey: ["matrix", code] }),
        ])
      }
    />
  );
}
