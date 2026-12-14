import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Modal } from "antd";
import { useState } from "react";
import { ApiError, type ProceedingParty } from "@caseorg/api-client/api";
import { groupsApi, groupsQueryKey, type PartySelection } from "@caseorg/ui/parties/api";
import { PartyPicker } from "@caseorg/ui/parties/PartyPicker";
import { sideSummary } from "../case/parties/sides";
import { updateApplication } from "./api";
import type { ApplicationDetail } from "./types";

/** "Against: the Defendants" in the application header, with a dialog to change it using the party picker. */
export function Respondents({ code, application, parties }: { code: string; application: ApplicationDetail; parties: ProceedingParty[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState<PartySelection>({ party_ids: [], group_ids: [] });
  const [error, setError] = useState<string | null>(null);
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: open });
  const side = application.respondent_side;
  const summary = sideSummary(side) || (application.respondents ?? []).map((r) => r.name).join(", ");
  const later = (side?.covered ?? []).filter((c) => c.added_after_selection).map((c) => c.short_name || c.name);

  const save = useMutation({
    mutationFn: () =>
      updateApplication(code, application.id, { respondent_ids: value.party_ids, respondent_group_ids: value.group_ids }),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["application", code, application.id] }),
        qc.invalidateQueries({ queryKey: ["applications", code] }),
      ]);
      setOpen(false);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Couldn't save who it is against."),
  });

  return (
    <>
      <span>
        Against: {summary || "not chosen"}
        {later.length > 0 && ` (includes ${later.join(", ")}, added later)`}{" "}
        <Button
          type="link"
          size="small"
          style={{ padding: 0, height: "auto" }}
          onClick={() => {
            setValue({ party_ids: side?.party_ids ?? application.respondent_ids ?? [], group_ids: side?.group_ids ?? [] });
            setError(null);
            setOpen(true);
          }}
        >
          Change
        </Button>
      </span>
      <Modal open={open} title="Who the application is against" okText="Save" confirmLoading={save.isPending} onOk={() => save.mutate()} onCancel={() => setOpen(false)} destroyOnHidden>
        {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
        <PartyPicker label="Against" groups={groups.data ?? []} parties={parties} value={value} onChange={setValue} />
      </Modal>
    </>
  );
}
