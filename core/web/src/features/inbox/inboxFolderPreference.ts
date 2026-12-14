export interface OutlookFolderSelection {
  account: string;
  key: string;
}

const storageKey = (username: string) => `caseorg:correspondence:last-folder:${username}`;

export function inboxFolderFromParams(params: URLSearchParams): OutlookFolderSelection | undefined {
  const account = params.get("mail_account");
  const key = params.get("mail_folder");
  return account && /^[1-9]\d*$/.test(account) && key && key !== "all" ? { account, key } : undefined;
}

export function inboxFolderParams(params: URLSearchParams, folder?: OutlookFolderSelection): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("message");
  next.delete("pane");
  next.set("mail_folder", folder?.key ?? "all");
  if (folder) next.set("mail_account", folder.account);
  else next.delete("mail_account");
  return next;
}

export function rememberedInboxFolder(username: string): OutlookFolderSelection | undefined {
  try {
    return inboxFolderFromParams(new URLSearchParams(localStorage.getItem(storageKey(username)) ?? ""));
  } catch {
    return undefined;
  }
}

export function rememberInboxFolder(username: string, folder?: OutlookFolderSelection) {
  try {
    if (folder) localStorage.setItem(storageKey(username), inboxFolderParams(new URLSearchParams(), folder).toString());
    else localStorage.removeItem(storageKey(username));
  } catch {
    /* The folder still works through the URL when storage is unavailable. */
  }
}
