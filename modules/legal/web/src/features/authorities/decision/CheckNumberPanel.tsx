import { App, Button, Form, Input } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { isParagraphNumber, reasonWords, runOn, shorten } from "./decisionKeys";
import type { NumberInQuestion } from "./numberChecks";
import "./decision.css";

/** Which paragraph is this? The person looks at the page and types the number the app was not sure of. */
export function CheckNumberPanel({ code, at, typed, onType, onByPage }: {
  code: string;
  at: NumberInQuestion;
  typed: string;
  onType: (number: string) => void;
  onByPage: () => void;
}) {
  const { message } = App.useApp();
  const { piece, copy } = at;
  const [value, setValue] = useState(typed);
  const [bad, setBad] = useState(false);
  const where = readerUrl(code, copy.label, copy.version, piece.page);
  return (
    <div className="u5-pad">
      <h3 className="dt-check-title">Which paragraph is this?</h3>
      <p>
        {reasonWords(piece.reason)} {piece.read_as && <>The app read “{piece.read_as}”. </>}
        Look at the {piece.page ? "page" : "copy"} and type the number you see.
      </p>
      <blockquote className="dt-check-words">{shorten(piece.parts.map((p) => runOn(p.text)).join(" "), 260)}</blockquote>
      <p><RefLink to={where}>{piece.page ? `Open page ${piece.page} in the reader` : "Open the copy in the reader"}</RefLink></p>
      <Form layout="vertical" className="u5-form" onFinish={() => {
        const n = value.trim();
        setBad(!isParagraphNumber(n));
        if (!isParagraphNumber(n)) return;
        onType(n);
        message.success(`Paragraph ${n}. You can now cite it or copy its citation.`);
      }}>
        <Form.Item label="Paragraph number" htmlFor="dt-check-number" validateStatus={bad ? "error" : undefined}
          help={bad ? "Type one number, such as 10." : undefined}>
          <Input id="dt-check-number" className="au-w-year" autoFocus autoComplete="off" value={value}
            onChange={(e) => { setValue(e.target.value); setBad(false); }} />
        </Form.Item>
        <p className="au-sub">You need to type the number before you can cite this paragraph or copy its citation. It is kept only while this page is open.</p>
        <div className="u5-form-actions">
          <Button type="primary" htmlType="submit">Use this number</Button>
          {typed && <Button onClick={() => { setValue(""); onType(""); }}>Take it away</Button>}
          <Button onClick={onByPage}>Cite by page instead</Button>
        </div>
      </Form>
    </div>
  );
}
