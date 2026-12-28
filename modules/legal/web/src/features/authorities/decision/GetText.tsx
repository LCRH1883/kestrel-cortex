import { ExportOutlined, FileTextOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { useSettings } from "../research/researchParts";
import { isDisabled, researchError } from "../research/types";
import type { AuthorityDetail } from "../types";
import { getCopy } from "./citing";

const why = (e: Error) => (isDisabled(e) ? "Case-law search is off. Turn it on in Find case law first." : researchError(e));

function useGetCopy(code: string, a: AuthorityDetail) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  return useMutation({
    mutationFn: () => getCopy(code, a.id),
    onSuccess: ({ result }) => {
      void qc.invalidateQueries({ queryKey: ["authority", code, a.id] });
      void qc.invalidateQueries({ queryKey: ["authorities", code] });
      if (result === "same") message.info("The text has not changed. Nothing was saved.");
      else message.success(result === "newer" ? "A newer text was saved as a new version. The earlier one is still there." : "The text was saved");
    },
  });
}

/** No copy is saved: get the text from A2AJ, or use a file. Nothing is asked for until the button is pressed. */
export function GetText({ code, a, onUseFile }: { code: string; a: AuthorityDetail; onUseFile: () => void }) {
  const navigate = useNavigate();
  const settings = useSettings();
  const get = useGetCopy(code, a);
  const citation = a.neutral_citation || a.reporter_citation;
  const own = <Button type="link" onClick={onUseFile}>Use a file I have</Button>;
  const on = settings.data?.a2aj_enabled;
  return (
    <EmptyState icon={<FileTextOutlined />} title="The text of this decision is not saved here" actions={<>
      {on && citation && <Button type="primary" loading={get.isPending} onClick={() => get.mutate()}>Get the text</Button>}
      {settings.data && !on && <Button onClick={() => navigate(`/c/${code}/authorities?view=research`)}>Turn on case-law search</Button>}
      {own}
      {get.isError && a.canlii_url && (
        <Button icon={<ExportOutlined />} href={a.canlii_url} target="_blank" rel="noopener noreferrer">Open on CanLII</Button>
      )}
    </>}>
      {get.isError ? <span role="alert">{why(get.error)}</span>
        : on && citation ? <>“Get the text” sends only the citation {citation} to A2AJ, nothing from your case. The text it returns is an unofficial copy.</>
          : on ? "Add its citation under Details first, or use a file you have."
            : "With case-law search on, the app can get the text by its citation. Or use a file you have."}
    </EmptyState>
  );
}

/** Beside "Your copy" when the app got that copy from A2AJ. */
export function CheckNewer({ code, a }: { code: string; a: AuthorityDetail }) {
  const get = useGetCopy(code, a);
  return (
    <div>
      <Button type="link" size="small" className="au-inline-btn" loading={get.isPending} onClick={() => get.mutate()}>Check for a newer text</Button>
      <p className="au-sub">Sends only the citation {a.neutral_citation || a.reporter_citation} to A2AJ, nothing from your case.</p>
      {get.isError && <p className="au-sub" role="alert">{why(get.error)}</p>}
    </div>
  );
}
