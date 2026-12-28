import { PlusOutlined } from "@caseorg/ui/icons";
import type { UseReaderSelectionAction } from "@caseorg/core-web/features/reader/readerSelectionAction";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { useAsMenu, useCaseDetailFromText } from "../../case/details/useCaseDetailFromText";
import { listVersionParagraphs, pleadingVersionsForSource } from "../api";
import { addSelectionAsParagraph } from "./selectionToParagraph";
import { useParagraphEdits } from "./useParagraphEdits";

/**
 * "Add as pleading paragraph" in the full reader, when the open file is a pleading's. It does what
 * the worksheet's "Add as paragraph" does: split a paragraph in place, or add one by PDF position.
 */
export const useReaderParagraphAction: UseReaderSelectionAction = ({ code, label, version }) => {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const found = useQuery({
    queryKey: ["pleading-versions", code, label, version],
    queryFn: () => pleadingVersionsForSource(code, label, version!),
    enabled: !!code && !!label && !!version,
    staleTime: 60_000,
  });
  const target = found.data?.[0];
  const familyId = target?.family_id ?? 0;
  const versionId = target?.version_id ?? 0;
  const edits = useParagraphEdits(code, familyId, versionId);
  const useAs = useCaseDetailFromText(code);
  if (!target) return undefined;
  return {
    label: "Add as pleading paragraph",
    icon: <PlusOutlined />,
    more: useAsMenu(useAs),
    onSelect: async (sel) => {
      const list = await queryClient.fetchQuery({
        queryKey: ["register-paragraphs", code, familyId, versionId],
        queryFn: () => listVersionParagraphs(code, familyId, versionId),
      });
      const note = await addSelectionAsParagraph(list.paragraphs, sel, (call) => edits.send(call));
      if (note) (note.ok ? message.success : message.info)(`${target.display_label}: ${note.text}`);
    },
  };
};
