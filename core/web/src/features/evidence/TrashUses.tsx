import { useItemUses, usedInCase } from "./itemUses";
import { inDateStyle, LockedMark } from "./EvidenceOverview";

/** In "Move to Trash?": where the file is used in this case. Information only: it never holds up the button. */
export function TrashUses({ code, label }: { code: string; label: string }) {
  const uses = useItemUses(code, label);
  if (uses.isPending) return <p className="note" role="status">Checking where it is used…</p>;
  if (uses.isError) return <p className="note" role="status">Couldn’t check where it is used. You can still move it to Trash.</p>;
  const heading = usedInCase(uses.data);
  return (
    <div className="trash-uses">
      {heading && <>
        <strong id="trash-uses-heading">{heading}</strong>
        <div className="trash-uses-list" role="region" aria-labelledby="trash-uses-heading" tabIndex={0}>
          {uses.data.groups.map((group) => (
            <section key={group.group}>
              <h3>{group.heading} · {group.links.length}</h3>
              <ul className="ev-places" aria-label={group.heading}>
                {group.links.map((link) => (
                  <li key={`${link.kind} ${link.url} ${link.title} ${link.detail}`}>
                    <span>
                      {link.reference && link.reference !== link.detail && <span className="mono">{link.reference} </span>}
                      {link.title}
                      {link.detail && <span className="ev-place-detail"> · {inDateStyle(link, link.detail)}</span>}
                    </span>
                    {link.locked && <LockedMark />}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </>}
      {uses.data.incomplete && <p className="note" role="status">Some places could not be checked. You can still move it to Trash.</p>}
    </div>
  );
}
