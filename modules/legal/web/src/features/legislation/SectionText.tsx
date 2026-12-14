/**
 * Statute text as the server keeps it: plain text, one provision per line, each starting with its
 * label ("(1)", "(a)", "(i)", "(A)"), indented two spaces per level. Labels go in a hanging column, indented by level, so the
 * structure reads as in the official text. Lines without a label are continuation text.
 */

const LABEL = /^\((\d+(?:\.\d+)*|[a-z]{1,4}(?:\.\d+)?|[A-Z](?:\.\d+)?)\)\s+/;
const ROMAN = /^(?:i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii|xiii|xiv|xv|xvi|xvii|xviii|xix|xx)$/;

interface Line {
  label?: string;
  level: number;
  text: string;
}

export function parseProvisions(text: string): Line[] {
  const out: Line[] = [];
  let lastLetter = ""; // the last (a), (b)… seen, to tell (i) the letter from (i) the roman numeral
  let level = 0;
  // The server indents each nesting level by two spaces; use that when present.
  const indented = /\n {2,}\S/.test(text);
  for (const raw of text.split(/\n+/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = line.match(LABEL);
    if (indented) {
      const lv = Math.min(3, Math.floor((raw.length - raw.trimStart().length) / 2));
      out.push(m ? { label: `(${m[1]})`, level: lv, text: line.slice(m[0].length) } : { level: lv, text: line });
      continue;
    }
    if (!m) {
      out.push({ level, text: line });
      continue;
    }
    const lab = m[1];
    const base = lab.split(".")[0];
    let lv: number;
    if (/^\d/.test(base)) lv = 0;
    else if (/^[A-Z]$/.test(base)) lv = 3;
    else if (ROMAN.test(base) && !(base === "i" && lastLetter === "h") && !(base === "v" && lastLetter === "u") && !(base === "x" && lastLetter === "w"))
      lv = lastLetter ? 2 : 1;
    else {
      lv = 1;
      lastLetter = base;
    }
    level = lv;
    out.push({ label: `(${lab})`, level: lv, text: line.slice(m[0].length) });
  }
  return out;
}

export function SectionText({ text }: { text: string }) {
  const lines = parseProvisions(text);
  if (!lines.length) return <p className="muted">No text.</p>;
  return (
    <div className="lg-text">
      {lines.map((l, i) => (
        <div key={i} className={`lg-prov lg-lv${l.level}${l.label || l.level ? "" : " lg-prov-plain"}`}>
          <span className="lg-prov-label">{l.label ?? ""}</span>
          <span className="lg-prov-text">{l.text}</span>
        </div>
      ))}
    </div>
  );
}
