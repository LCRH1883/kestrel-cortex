import { Alert, Button, Skeleton } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { PopItem } from "@caseorg/ui/popout/popOut";
import { usePopTitle } from "@caseorg/ui/popout/popOut";
import { useEvidenceDetail } from "../evidence/evidenceDetail";
import { EvidencePreview } from "../evidence/EvidencePreview";
import { FlagBadges } from "../evidence/FlagBadges";
import { fileTag } from "../evidence/kinds";
import "./popContents.css";

/** A file in a window of its own: its flags and its pages, from the same scoped requests as the details panel. */
export default function FilePop({ item }: { item: PopItem }) {
  const detail = useEvidenceDetail(item.code, item.id);
  const file = detail.data;
  const latest = file && [...file.versions].sort((a, b) => b.number - a.number)[0];
  usePopTitle(file && {
    label: <RefLink className="id" to={evidenceUrl(item.code, file.label)}>{file.label}</RefLink>,
    labelText: file.label,
    tag: latest && fileTag(latest.original_name, latest.kind),
    title: file.title || latest?.original_name || file.label,
  });
  if (detail.isPending) return <Skeleton active className="pop-pad" />;
  if (detail.isError) return (
    <div className="pop-pad"><Alert type="error" showIcon title={detail.error.message}
      action={<Button size="small" onClick={() => void detail.refetch()}>Retry</Button>} /></div>
  );
  return (
    <div className="pop-file">
      {!!file!.flags?.length && <div className="pop-file-flags"><FlagBadges flags={file!.flags} /></div>}
      <EvidencePreview code={item.code} label={file!.label} version={latest} />
    </div>
  );
}
