import { DownOutlined, UpOutlined } from "@ant-design/icons";
import { Button } from "antd";

type Props = {
  count: number;
  position: number;
  move: (index: number) => void;
  back: () => void;
  clearsSelection: boolean;
};

export function ReviewMatches({ count, position, move, back, clearsSelection }: Props) {
  return <div className="review-match review-context">
    <Button size="small" type="link" onClick={back}>
      {clearsSelection ? "Clear selection and return to results" : "Back to results"}
    </Button>
    <span role="status">{position < 0 ? "No longer a match" : `Match ${position + 1} of ${count}`}</span>
    <Button size="small" aria-label="Previous match" icon={<UpOutlined />}
      disabled={position <= 0} onClick={() => move(position - 1)} />
    <Button size="small" aria-label="Next match" icon={<DownOutlined />}
      disabled={position + 1 >= count} onClick={() => move(position + 1)} />
  </div>;
}

export function matchedText(text: string, query: string) {
  const term = query.trim();
  if (!term || !text) return text;
  const literal = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return text.split(new RegExp(`(${literal})`, "iu")).map((part, i) =>
    i % 2 ? <mark key={i}>{part}</mark> : part);
}
