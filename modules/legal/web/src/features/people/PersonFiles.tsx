import { FlagChips } from "@caseorg/core-web/features/evidence/FlagBadges";
import { PanelLines } from "@caseorg/core-web/features/things/PanelWho";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { documentDate } from "@caseorg/core-web/features/evidence/filesTable";
import { Few } from "./Few";
import { PersonAppearances } from "./PersonAppearances";
import { ProfileWait } from "./SpeaksTo";
import { usePersonProfile } from "./summaryApi";
import "@caseorg/core-web/features/evidence/itemPanel.css";

/** The Files tab: the files of theirs and why, the emails and letters they sent, then the chats they come up in. */
export function PersonFiles({ code, partyId, name }: { code: string; partyId: number; name: string }) {
  const found = usePersonProfile(code, partyId);
  const data = found.data;
  const sent = data && data.emails + data.letters;
  const listed = data?.messages_records ?? [];
  return (
    <>
      <PanelSection title="Files" count={data?.files}>
        {!data ? <ProfileWait found={found} /> : data.files_records.length === 0 ? (
          <p className="pw-line muted">No file is tied to {name} yet. Confirm their name in a file, or link one to them.</p>
        ) : (
          <Few items={data.files_records} first={20} noun="files">
            {(files) => <div className="pw-list"><PanelLines label={`Files of ${name}`} rows={files.map((f) => ({
              key: f.label,
              lead: documentDate(f.date, f.precision) || "No date",
              main: <RefLink to={f.url}><span className="id">{f.label}</span> {f.title}</RefLink>,
              under: <>{f.reasons.join(" · ")}{f.flags.length > 0 && <span className="pw-flags"><FlagChips flags={f.flags} /></span>}</>,
            }))} /></div>}
          </Few>
        )}
      </PanelSection>
      <PanelSection title="Emails and letters sent" count={sent}>
        {!data ? <ProfileWait found={found} /> : listed.length === 0 ? (
          <p className="pw-line muted">None from an address recorded for them.</p>
        ) : (
          <>
            <Few items={listed} first={10} noun="emails and letters">
              {(messages) => <div className="pw-list"><PanelLines label={`Emails and letters ${name} sent`} rows={messages.map((m) => ({
                key: m.url,
                lead: m.date ? formatDate(m.date) : "No date",
                main: <RefLink to={m.url}>{m.title}</RefLink>,
                under: m.kind === "letter" ? "Letter" : <>Email <span className="id">{m.label}</span></>,
              }))} /></div>}
            </Few>
            {listed.length < sent! && <p className="pw-line muted">The newest {listed.length} of {sent!.toLocaleString("en-CA")}.</p>}
          </>
        )}
      </PanelSection>
      <PersonAppearances key={`${code}:${partyId}`} partyId={partyId} caseCode={code} />
    </>
  );
}
