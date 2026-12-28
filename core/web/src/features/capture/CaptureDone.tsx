import { Button } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, authorityUrl, claimUrl } from "@caseorg/ui/links/urls";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";

/** What a finished capture leaves in the history entry, so Back shows "Saved" rather than the form again. */
export interface SavedCapture {
  code: string;
  authorityId: number;
  styleOfCause: string;
  citation: string;
  pinpointLabel: string | null;
  attachedTo: { claim: string | null; argument: { id: number; title: string } | null } | null;
  noteSaved: boolean;
}

export function CaptureDone({ saved }: { saved: SavedCapture }) {
  const [closeFailed, setCloseFailed] = useState(false);
  const { code } = saved;
  return (
    <>
      <PageHeader title={`Saved to ${code}`} />
      <div className="cap-body">
        <StatusChip tone="ok">Saved</StatusChip>
        <PropertyList labelWidth={120}>
          <Prop label="Authority">
            <RefLink to={authorityUrl(code, saved.authorityId)} title="Open the authority">
              <i>{saved.styleOfCause}</i> <span className="mono">{saved.citation}</span>
            </RefLink>
          </Prop>
          <Prop label="Pinpoint">
            {saved.pinpointLabel ? (
              <RefLink to={authorityUrl(code, saved.authorityId)} title="Open the authority's pinpoints">
                <span className="mono">{saved.pinpointLabel}</span>
              </RefLink>
            ) : (
              <span className="muted">None</span>
            )}
          </Prop>
          <Prop label="Cited on">
            {saved.attachedTo?.argument ? (
              <RefLink to={argumentUrl(code, saved.attachedTo.argument.id)} title="Open the argument">
                {saved.attachedTo.argument.title}
              </RefLink>
            ) : saved.attachedTo?.claim ? (
              <RefLink to={`${claimUrl(code, saved.attachedTo.claim)}?tab=authorities`} title="Open the allegation">
                <span className="id">{saved.attachedTo.claim}</span>
              </RefLink>
            ) : (
              <span className="muted">Not cited yet</span>
            )}
          </Prop>
          <Prop label="Note for this case">{saved.noteSaved ? "Saved" : <span className="muted">None</span>}</Prop>
        </PropertyList>
        <div className="cap-close">
          <Button
            onClick={() => {
              window.close();
              // Browsers only let a page close a tab that a script opened; say so when it stays open.
              window.setTimeout(() => setCloseFailed(true), 200);
            }}
          >
            Close this tab
          </Button>
        </div>
        {closeFailed && <p className="cap-fine">This tab can't be closed from the page. Close it from the browser's tab bar.</p>}
      </div>
    </>
  );
}
