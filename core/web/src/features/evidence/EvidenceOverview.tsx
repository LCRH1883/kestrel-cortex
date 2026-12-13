import { useQuery } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import "./overview.css";

interface Destination {
  url: string;
  reference: string;
  title: string;
}

interface Group {
  heading: string;
  links: Destination[];
}

function DestinationLink({ link }: { link: Destination }) {
  return (
    <li>
      <RefLink to={link.url} title={[link.reference, link.title].filter(Boolean).join(" · ")}>
        {link.reference && <span className="mono">{link.reference} </span>}
        {link.title}
      </RefLink>
    </li>
  );
}

const PREVIEW = 3;

/** One link per destination. The Uses tab still shows each individual passage in its source version. */
export function EvidenceOverview({ code, label }: { code: string; label: string }) {
  const overview = useQuery({
    queryKey: ["uses", code, label, "overview"],
    queryFn: () => api<Group[]>(`proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/overview`),
    // Other screens can create records or withdraw access without changing this item's details.
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: true,
  });
  const title = "Used in this case";
  if (overview.isError) return (
    <PanelSection title={title}>
      <Alert type="error" title="Couldn’t load connected records."
        action={<Button size="small" onClick={() => overview.refetch()}>Retry</Button>} />
    </PanelSection>
  );
  if (overview.isPending || !overview.data.length) return null;
  const count = overview.data.reduce((total, group) => total + group.links.length, 0);
  return (
    <PanelSection key={label} title={title} count={count}>
      <div className="ev-overview">
        {overview.data.map(({ heading, links }) => (
          <div key={heading}>
            <div className="ev-overview-heading">{heading}</div>
            <ul aria-label={heading}>
              {links.slice(0, PREVIEW).map((link) => <DestinationLink key={link.url} link={link} />)}
            </ul>
            {links.length > PREVIEW && (
              <details>
                <summary>
                  <span>Show all {links.length}</span>
                  <span>Show fewer</span>
                </summary>
                <ul aria-label={`More ${heading.toLowerCase()}`}>
                  {links.slice(PREVIEW).map((link) => <DestinationLink key={link.url} link={link} />)}
                </ul>
              </details>
            )}
          </div>
        ))}
      </div>
    </PanelSection>
  );
}
