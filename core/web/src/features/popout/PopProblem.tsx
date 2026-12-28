import { Alert, Button } from "antd";
import { ApiError } from "@caseorg/api-client/api";

/** A popped-out item that cannot be shown: not in this case (or not open to this person), or a failed request with Retry. */
export function PopProblem({ missing, error, onRetry }: {
  /** What to say when the item is not there, e.g. "A99 is not in C1." */
  missing: string;
  /** Left out when the server answered and the item was not in the answer. */
  error?: Error | null;
  onRetry?: () => void;
}) {
  const gone = !error || (error instanceof ApiError && error.status === 404);
  return (
    <div className="pop-pad">
      <Alert type={gone ? "warning" : "error"} showIcon title={gone ? missing : error.message}
        action={!gone && onRetry && <Button size="small" onClick={onRetry}>Retry</Button>} />
    </div>
  );
}
