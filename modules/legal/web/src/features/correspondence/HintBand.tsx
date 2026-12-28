import { App, Button } from "antd";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RequestMarks } from "./RequestMarks";
import { answerHint, useRequestHint, type RequestHint } from "./requestsApi";
import { maybeMark, maybeTitle } from "./requestWords";

/** An open email that may ask for something: the sentence, and the person's answer. Nothing is recorded until then. */
export function HintBand({ code, label, onKeep }: { code: string; label: string; onKeep: (hint: RequestHint) => void }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const hint = useRequestHint(code, label, true).data?.hint;
  const answer = useMutation({
    mutationFn: (dismissed: boolean) => answerHint(code, label, dismissed),
    onSuccess: (_, dismissed) => {
      void client.invalidateQueries({ queryKey: ["correspondence-requests", code] });
      const key = `hint-${label}`;
      if (dismissed) {
        message.success({ key, duration: 10, content: <>{label} is not a request.{" "}
          <Button type="link" size="small" onClick={() => { message.destroy(key); answer.mutate(false); }}>Undo</Button></> });
      } else message.success({ key, content: `${label} may ask for something again.` });
    },
    onError: (e: Error) => message.error(e.message),
  });
  if (!hint) return null;
  return (
    <section className="request-band" aria-label="This email may ask for something">
      <RequestMarks marks={[{ ...maybeMark, text: maybeTitle(hint.asked_by) }]} />
      <blockquote className="request-hint-quote">“{hint.quote}”</blockquote>
      <div className="letter-note">Found by its wording, not by AI. Nothing is recorded yet.</div>
      <div className="request-hint-actions">
        <Button onClick={() => onKeep(hint)}>Yes, keep track…</Button>
        <Button type="text" loading={answer.isPending} onClick={() => answer.mutate(true)}>Not a request</Button>
      </div>
    </section>
  );
}
