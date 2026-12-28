import { Alert, Button } from "antd";
import type { Anchor } from "@caseorg/viewers/pdf/types";
import { waitingWords } from "./ocrCitationReviewLogic";

/** Above a passage that waits for a person: it is shown as it was cited, and still needs checking. */
export function PassageWaiting({ passage, onCheck }: { passage: Anchor; onCheck: (version: number) => void }) {
  const { review } = passage;
  if (!review) return null;
  return <Alert type="warning" showIcon title="This passage needs checking" description={waitingWords(review)}
    style={{ marginBottom: 8 }}
    action={<Button size="small" onClick={() => onCheck(review.version)}>Check passage</Button>} />;
}
