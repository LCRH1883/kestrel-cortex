import { InboxFilesPage } from "./InboxFilesPage";
import { InboxMailPage } from "./InboxMailPage";

/** The Inbox: files waiting to be sorted and filed in a case, and the correspondence inbox (mail). */
export function InboxPage({ correspondence = false, username }: { correspondence?: boolean; username?: string }) {
  return correspondence ? <InboxMailPage username={username} /> : <InboxFilesPage />;
}
