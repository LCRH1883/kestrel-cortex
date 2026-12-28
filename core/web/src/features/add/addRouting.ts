/**
 * Where each file in the Add window goes. Pure rules, so they can be tested without a browser.
 *
 * - evidence:       POST /imports (the case's evidence, or the Evidence Inbox when no case is chosen)
 * - correspondence: POST /imports with placed_in=correspondence; saved email (always here) goes to POST
 *                   /imports/mail-files instead, with its custodian (whose mailbox)
 * - chats:          handed to the chat review (in a case) or the chat import window (Inbox)
 * - court:          handed to Court documents → Add document, one file at a time, in a case only
 */
export type AddDest = "evidence" | "correspondence" | "chats" | "court";
export type GuessAddDestination = (name: string) => AddDest | undefined;

/** Files are uploaded here; the other destinations open their own screen with the file chosen. */
export const UPLOADED: ReadonlySet<AddDest> = new Set(["evidence", "correspondence"]);

const MAIL_FILE = /\.(eml|msg|mbox|maildir\.zip)$/i;

/** Saved email (.eml, .msg, .mbox, .maildir.zip): sent to the mail import, which also records whose mailbox it came from. */
export const isMailFile = (name: string) => MAIL_FILE.test(name);
const CHAT_FILE = /\.(txt|zip|html?)$/i;
// Names the export tools give their files, e.g. "WhatsApp Chat - R Okafor.zip" or "KakaoTalk_Chats_2025.txt".
// Anything else stays a document; the line can still be changed to Chats.
const CHAT_NAME = /whats\s*app|kakao\s*talk|(^|[^a-z])chats?([^a-z]|$)|(^|[^a-z])sms([^a-z]|$)/i;

/** The first guess for one file. `screen` is the destination the window was opened for, if any. */
export function guessDest(name: string, screen?: AddDest, guessProductDestination?: GuessAddDestination): AddDest {
  if (MAIL_FILE.test(name)) return "correspondence";
  if (CHAT_FILE.test(name) && CHAT_NAME.test(name)) return "chats";
  if (screen === "correspondence" || screen === "court") return screen;
  return (!screen && guessProductDestination?.(name)) || "evidence";
}

/** The destination the window starts with for files of no clear kind, from the screen it was opened on. */
export function screenDest(pathname: string): AddDest | undefined {
  if (/^\/(c\/[^/]+\/)?(correspondence|letters)(\/|$)/.test(pathname)) return "correspondence";
  if (/^\/c\/[^/]+\/documents(\/|$)/.test(pathname)) return "court";
  return undefined;
}

export interface DestOption {
  value: AddDest;
  label: string;
  disabled?: boolean;
}

/** The choices on each line. Court documents belong to a case; mail files can only be correspondence. */
export function destOptions(name: string, inCase: boolean): DestOption[] {
  const mail = MAIL_FILE.test(name);
  return [
    { value: "evidence", label: "Evidence", disabled: mail },
    { value: "correspondence", label: "Correspondence" },
    { value: "chats", label: "Chats", disabled: mail },
    { value: "court", label: "Court document", disabled: mail || !inCase },
  ];
}

/** Why the chosen lines can't be added together, or null when they can. */
export function planProblem(dests: AddDest[], inCase: boolean): string | null {
  const court = dests.filter((d) => d === "court").length;
  const chats = dests.some((d) => d === "chats");
  if (court && !inCase) return "Court documents belong to a case. Choose a case, or change those lines.";
  if (court > 1) return "Add court documents one at a time: each needs its own type and date.";
  if (court && chats) return "Add the court document and the chat export separately: each opens its own screen.";
  return null;
}

/** The button text: "Add 3 files", "Add 1 file", or "Add" with nothing chosen. */
export function addLabel(count: number): string {
  if (count === 0) return "Add";
  return `Add ${count} file${count === 1 ? "" : "s"}`;
}
