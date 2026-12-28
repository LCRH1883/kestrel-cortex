import { Radio } from "antd";
import type { ProceedingParty } from "@caseorg/api-client/api";
import { EMPTY_PARTY_SELECTION } from "@caseorg/ui/parties/PartySelections";
import type { Dispatch, SetStateAction } from "react";

interface Props {
  filedBy: "" | "us" | "other";
  setFiledBy: (side: "" | "us" | "other") => void;
  parties: ProceedingParty[];
  setFilers: Dispatch<SetStateAction<typeof EMPTY_PARTY_SELECTION>>;
}

/** Which side filed the document; parties of the other side are taken out of "Filed / sent by". */
export function WhoFiledField({ filedBy, setFiledBy, parties, setFilers }: Props) {
  return (
    <div className="reg-field">
      <span className="reg-field-label">Who filed it</span>
      <Radio.Group
        aria-label="Who filed it"
        value={filedBy || "unknown"}
        onChange={(e) => {
          const next: "" | "us" | "other" = e.target.value === "unknown" ? "" : e.target.value;
          setFiledBy(next);
          if (next) {
            const otherPartyIds = new Set(parties.filter((p) => p.side !== (next === "us" ? "ours" : "opposing")).map((p) => p.id));
            setFilers((current) => ({ ...current, party_ids: current.party_ids.filter((id) => !otherPartyIds.has(id)) }));
          }
        }}
        options={[
          { value: "us", label: "Us" },
          { value: "other", label: "Another party" },
          { value: "unknown", label: "Not stated" },
        ]}
      />
      <span className="muted" style={{ fontSize: 12 }}>
        Known before the parties are recorded; it decides which side the parties in the pleading are on.
      </span>
    </div>
  );
}
