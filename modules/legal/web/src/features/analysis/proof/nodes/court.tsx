import { memo } from "react";
import { Link } from "react-router-dom";
import { ProofNodeBox, type ProofNodeProps } from "./ProofNodeBox";

/** Opens the real record from inside the box: Tab reaches it, Enter follows it, and neither moves the box. */
function OpenRecord({ href }: { href?: string | null }) {
  if (!href) return null;
  return (
    <Link to={href} className="pf-open nodrag nopan" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      Open record
    </Link>
  );
}

/** Relief sought: the result a party asks for. Dotted outline with a heavy base; its status is the user's own mark. */
export const ReliefNode = memo(function ReliefNode({ data, selected }: ProofNodeProps) {
  return (
    <ProofNodeBox data={data} selected={selected} shape="relief"
      meta={<><div className="pf-meta">{data.node.sublabel}</div><OpenRecord href={data.node.href} /></>} />
  );
});

/** What the court decided, with where it said so. Solid bar across the top; it says "Made by the court" and carries no
 * review state, because nobody using the app can change what it is. */
export const RulingNode = memo(function RulingNode({ data, selected }: ProofNodeProps) {
  const where = data.node.detail?.where;
  return (
    <ProofNodeBox data={data} selected={selected} shape="ruling"
      meta={<><div className="pf-meta">{typeof where === "string" ? where : data.node.sublabel}</div><OpenRecord href={data.node.href} /></>} />
  );
});
