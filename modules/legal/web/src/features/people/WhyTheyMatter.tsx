import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input } from "antd";
import { useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { ProfileWait } from "./SpeaksTo";
import { useWhySuggestion, WhySuggestion } from "./WhySuggestion";
import { personProfileKey, saveWhy, usePersonProfile, type PersonProfile, type Why } from "./summaryApi";

const MAX = 2000;

/**
 * Why this person matters in this case, in the user's own words. ⌘Enter saves and Escape cancels. When the text was
 * changed meanwhile the server refuses, and the words typed stay in the box.
 */
export function WhyTheyMatter({ code, partyId }: { code: string; partyId: number }) {
  const client = useQueryClient();
  const found = usePersonProfile(code, partyId);
  const asking = useWhySuggestion(code, partyId);
  const [draft, setDraft] = useState<{ text: string; was: string; loaded?: boolean } | null>(null);
  const edit = useRef<HTMLButtonElement>(null);
  const save = useMutation({
    mutationFn: (body: { why: string; was: string; added?: number }) => saveWhy(code, partyId, body),
    onSuccess: (why) => client.setQueryData<PersonProfile>(personProfileKey(code, partyId), (old) => old && { ...old, why }),
  });
  const why = found.data?.why;
  const changed = save.error instanceof ApiError && save.error.status === 409;

  const open = () => {
    save.reset();
    setDraft({ text: why!.text, was: why!.text });
  };
  const close = () => {
    setDraft(null);
    save.reset();
    requestAnimationFrame(() => edit.current?.focus());
  };
  const commit = () => {
    if (!draft || save.isPending) return;
    if (draft.text.trim() === draft.was) return close();
    save.mutate({ why: draft.text, was: draft.was }, { onSuccess: close });
  };
  const add = (note: Why["from_merged"][number]) =>
    save.mutate({ why: [why!.text, note.text].filter(Boolean).join("\n\n"), was: why!.text, added: note.id });
  const loadSaved = async () => {
    const next = await found.refetch();
    if (!next.data) return;
    save.reset();
    // Their own words stay in the box; the saved text is shown above it.
    setDraft((d) => d && { ...d, was: next.data.why.text, loaded: true });
  };
  const problem = save.isError && (
    <Alert type="error" showIcon title={<>
      {save.error instanceof ApiError ? save.error.message : "Could not save."}
      {changed && <>{" "}
        <Button type="link" size="small" className="pw-textlink ref-link" loading={found.isFetching} onClick={() => void loadSaved()}>Show the saved text</Button>
      </>}
    </>} />
  );

  return (
    <PanelSection title="Why they matter"
      extra={why && !draft && (
        <span className="why-ask">
          {asking.canAsk && <Button type="link" size="small" className="pw-textlink" onClick={asking.ask}>Ask AI</Button>}
          <Button ref={edit} type="link" size="small" className="pw-textlink" onClick={open}>{why.text ? "Edit" : "Write it yourself"}</Button>
        </span>
      )}>
      {!why ? <ProfileWait found={found} /> : draft ? (
        <div className="why-edit" onKeyDown={(e) => {
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            commit();
          } else if (e.key === "Escape" && !e.defaultPrevented && !e.nativeEvent.isComposing) {
            e.stopPropagation();
            close();
          }
        }}>
          {draft.loaded && <Clamped key={draft.was} text={draft.was || "(empty)"} label="The saved text now. Saving replaces it with yours." />}
          <Input.TextArea autoFocus aria-label="Why they matter" value={draft.text} maxLength={MAX} readOnly={save.isPending}
            placeholder="Say in a sentence why this person matters" autoSize={{ minRows: 3, maxRows: 14 }}
            onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
          {problem}
          <div className="why-buttons">
            <Button size="small" type="primary" loading={save.isPending} onClick={commit}>Save</Button>
            <Button size="small" onClick={close}>Cancel</Button>
            <span className="muted">⌘Enter saves</span>
          </div>
        </div>
      ) : (
        <>
          {why.text ? <Clamped key={why.text} text={why.text} />
            : <p className="pw-line muted">Say in a sentence why this person matters. Only you see it.</p>}
          {why.from_merged.map((note) => (
            <div key={note.id} className="why-merged">
              <Clamped text={note.text} label={`From the merged record, ${note.name}`} />
              <Button size="small" loading={save.isPending} onClick={() => add(note)}>Add to mine</Button>
            </div>
          ))}
          {problem}
          <WhySuggestion key={asking.suggestion?.id ?? 0} code={code} asking={asking} />
        </>
      )}
    </PanelSection>
  );
}

/** Text with its own line breaks, cut after six lines with "Show more". */
function Clamped({ text, label }: { text: string; label?: string }) {
  const body = useRef<HTMLParagraphElement>(null);
  const [long, setLong] = useState(false);
  const [all, setAll] = useState(false);
  useLayoutEffect(() => {
    const at = body.current!;
    const measure = () => { if (!at.classList.contains("is-all")) setLong(at.scrollHeight > at.clientHeight + 1); };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(at);
    return () => watch.disconnect();
  }, [text]);
  return (
    <div>
      {label && <p className="pw-under">{label}</p>}
      <p ref={body} className={`why-text${all ? " is-all" : ""}`}>{text}</p>
      {long && <Button type="link" size="small" className="pw-textlink" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show less" : "Show more"}</Button>}
    </div>
  );
}
