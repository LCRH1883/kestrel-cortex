import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Modal } from "antd";
import { useState } from "react";
import type { PartyGroupRow, PartySelection } from "@caseorg/ui/parties/api";
import type { PartyOption } from "@caseorg/ui/parties/PartySelect";
import { PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { partyGroupLabel } from "@caseorg/ui/parties/selection";
import { updateRegisterFamily } from "./api";
import type { RegisterFamilyDetail, RegisterItem } from "./types";

export function documentFilerNames(document: RegisterItem | RegisterFamilyDetail): string[] {
  const groups = document.filers?.groups ?? (document.party_group ? [document.party_group] : []);
  const parties = document.filers?.parties ?? (document.party ? [document.party] : []);
  return [...groups.map(partyGroupLabel), ...parties.map((party) => party.name)];
}

export function DocumentFilers({ code, document, parties, groups }: {
  code: string;
  document: RegisterFamilyDetail;
  parties: PartyOption[];
  groups: PartyGroupRow[];
}) {
  const [selection, setSelection] = useState<PartySelection | null>(null);
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (value: PartySelection) => updateRegisterFamily(code, document.id, { ...value }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["register-detail", code, document.id], updated);
      void queryClient.invalidateQueries({ queryKey: ["register", code] });
      void queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
      setSelection(null);
    },
  });
  function open() {
    save.reset();
    setSelection({
      party_ids: document.filers?.parties.map((party) => party.id) ?? (document.party ? [document.party.id] : []),
      group_ids: document.filers?.groups.map((group) => group.id) ?? (document.party_group ? [document.party_group.id] : []),
    });
  }

  return (
    <>
      {documentFilerNames(document).map((name) => <span key={name} className="chip chip--person">{name}</span>)}
      <Button size="small" type="link" onClick={open}>Edit filers</Button>
      {selection && (
        <Modal
          open
          title="Filed / sent by"
          okText="Save"
          confirmLoading={save.isPending}
          onOk={() => save.mutate(selection)}
          onCancel={() => setSelection(null)}
        >
          {save.error && <Alert type="error" title={save.error.message} showIcon />}
          <PartySelectionSelect
            label="Filed / sent by"
            parties={parties}
            groups={groups}
            value={selection}
            onChange={setSelection}
          />
        </Modal>
      )}
    </>
  );
}
