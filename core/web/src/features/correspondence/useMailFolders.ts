import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import type { FolderListResponse, MailAccountRow } from "./mailAccountTypes";

/** The folders of one mailbox, asked for only once its account can sign in. */
export function useMailFolders(account: MailAccountRow | null, mailbox: string, open: boolean) {
  const graph = account?.kind === "microsoft_graph";
  const savedMailbox = !graph || mailbox.toLowerCase() === account.shared_mailbox.toLowerCase();
  return useQuery({
    queryKey: ["correspondence", "mail-accounts", "folders", account?.id, mailbox],
    queryFn: ({ signal }) => {
      if (!account || !savedMailbox) throw new Error("Save the mailbox before loading its folders.");
      const qs = mailbox ? `?shared_mailbox=${encodeURIComponent(mailbox)}` : "";
      return api<FolderListResponse>(`correspondence/accounts/${account.id}/folders${qs}`, { signal });
    },
    enabled: open && graph && savedMailbox && account.enabled &&
      (account.graph_connected || account.client_secret_configured || account.secret_configured),
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
}
