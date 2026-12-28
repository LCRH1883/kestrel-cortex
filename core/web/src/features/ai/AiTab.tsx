import { api, type EvidenceDetail } from "@caseorg/api-client/api";
import { DesktopOutlined, ExportOutlined } from "@caseorg/ui/icons";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useMatch, useSearchParams } from "react-router-dom";
import "./aiTab.css";
import { AiAnswer } from "./AiAnswer";
import { useAiHereValue } from "./aiHere";
import { agentRunsUrl } from "./aiLinks";
import { AskOptions } from "./AskOptions";
import { askBody, type AskChoice, NO_CHOICE } from "./askChoice";
import { browserStore, rememberAsk, rememberedChoice, rememberedProfile } from "./askMemory";
import { inFlight, privacyNote, readerSelection, summariseQuestion } from "./aiTabWords";
import type { AgentRegistryEntry, AiProfile, AiQuestion } from "./types";

const SHOWN = 5;

/**
 * The AI tab in every case screen's right panel (supplied by the app through RightPanelExtras): ask about this
 * case, see where the question goes before it is sent, and read the latest answers with their verbatim quotes,
 * each linked to its source. AI never changes the case from here. Questions are the same records as on the AI
 * screen (proceedings/<code>/ai/questions), so both stay in step.
 *
 * The open screen can offer a selection (asked about by default, or the whole case) and the jobs that fit there
 * (useAiHere); those show here too, so AI is started from the place it works on.
 */
export function AiTab({
  code,
  focus,
  waiting,
}: {
  code: string;
  focus?: { seq: number; question?: number } | null;
  /**
   * CF7: "Waiting for you": the product's AI suggestions still to decide, shown above the question box. The app
   * supplies it (the legal module's tray), so core never imports a product module.
   */
  waiting?: ReactNode;
}) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  // The signed-in user (the app's own session query), whose last service and options are remembered.
  const session = useQuery({ queryKey: ["session"], queryFn: () => api<{ username?: string }>("auth/session") });
  const username = session.data?.username ?? "";
  const [profileId, setProfileId] = useState<number | null>(null);
  useEffect(() => {
    if (username) setProfileId((id) => id ?? rememberedProfile(browserStore(), username));
  }, [username]);
  const [choice, setChoice] = useState<AskChoice>(NO_CHOICE);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const here = useAiHereValue();
  // Share the reader's scoped detail query. The URL alone does not establish a visible label or version.
  const reader = useMatch("/c/:code/read/:label");
  const [params] = useSearchParams();
  const readerLabel = reader?.params.code === code ? reader.params.label : undefined;
  const detail = useQuery({
    queryKey: ["evidence", code, readerLabel],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${encodeURIComponent(readerLabel!)}`),
    enabled: !!readerLabel,
    staleTime: Infinity,
  });
  const selection = reader
    ? readerSelection(detail.isSuccess && readerLabel ? detail.data : undefined, params)
    : here?.selection?.labels.length ? here.selection : null;
  const [wholeCase, setWholeCase] = useState(false);
  const selectionKey = selection?.labels.join("\u0000") ?? "";
  // A new selection is asked about by default again.
  useEffect(() => setWholeCase(false), [selectionKey]);
  const labels = selection && !wholeCase ? selection.labels : [];
  // AI activity → Open answer: show that answer expanded.
  const focusSeq = focus?.seq;
  const focusQuestion = focus?.question;
  useEffect(() => {
    if (focusSeq && focusQuestion) {
      setAll(true);
      setOpen(focusQuestion);
    }
  }, [focusSeq, focusQuestion]);

  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<(AiProfile & { enabled?: boolean; is_default?: boolean })[]>("ai/profiles"),
    staleTime: 60_000,
  });
  const agents = useQuery({
    queryKey: ["ai-agent-registry"],
    queryFn: () => api<{ agents: AgentRegistryEntry[] }>("ai/agents/registry"),
    staleTime: 60_000,
  });
  const questions = useQuery({
    queryKey: ["ai-questions", code],
    queryFn: () => api<AiQuestion[]>(`proceedings/${code}/ai/questions`),
    refetchInterval: (q) => ((q.state.data ?? []).some((x) => inFlight(x.status)) ? 2000 : false),
  });

  const usable = (profiles.data ?? []).filter((p) => p.enabled);
  const profile = usable.find((p) => p.id === profileId) ?? usable.find((p) => p.is_default) ?? usable[0] ?? null;
  // Each service has its own options: the ones last used with it, else its defaults (AskOptions drops any the
  // service no longer offers, and shows the choice in words).
  const chosenProfile = profile?.id;
  useEffect(() => setChoice(rememberedChoice(browserStore(), username, chosenProfile)), [chosenProfile, username]);
  const chooseOptions = (c: AskChoice) => {
    setChoice(c);
    if (chosenProfile != null) rememberAsk(browserStore(), username, chosenProfile, c);
  };
  const agent = (agents.data?.agents ?? []).find((a) => a.available && (a.auth?.signed_in || a.has_api_key || a.api_key_present));

  // Asks the typed question, or a preset one (Summarise) about the selection.
  const ask = useMutation({
    mutationFn: (question: string) =>
      api<AiQuestion>(`proceedings/${code}/ai/questions`, {
        method: "POST",
        body: JSON.stringify({ ...askBody(question, profile, labels, choice), destination: profile?.destination }),
      }),
    onSuccess: (q, question) => {
      qc.setQueryData<AiQuestion[]>(["ai-questions", code], (old) => [q, ...(old ?? []).filter((x) => x.id !== q.id)]);
      qc.invalidateQueries({ queryKey: ["ai-questions", code] });
      if (question === text) setText("");
      setOpen(q.id);
    },
  });
  const send = () => text.trim() && profile && !ask.isPending && ask.mutate(text);

  const asked = questions.data ?? [];
  const recent = all ? asked : asked.slice(0, SHOWN);
  const shown = open ?? recent[0]?.id ?? null;

  return (
    <div className="ait">
      {waiting}
      <PanelSection title={labels.length ? "Ask about the selection" : "Ask about this case"}>
        {readerLabel && detail.isPending ? (
          <p className="ait-note">Checking the open document…</p>
        ) : profiles.isPending ? (
          <p className="ait-note">Checking the AI set-up…</p>
        ) : !profile ? (
          <p className="ait-note">
            No AI service is set up for questions. Set one up in{" "}
            <Link to="/settings?section=ai-providers">Settings → AI models</Link>
            {agent ? (
              <>
                , or ask {agent.display_name} under <Link to={agentRunsUrl(code)}>Agent runs</Link>
              </>
            ) : null}
            .
          </p>
        ) : (
          <>
            {reader && !selection && (
              <p className="ait-note">This view offers whole-case questions only. Open the latest document in its own case to ask about it.</p>
            )}
            {selection && (
              <div className="ait-about">
                <PickMenu
                  outlined
                  label="About"
                  value={wholeCase ? "case" : "selection"}
                  onChange={(v) => setWholeCase(v === "case")}
                  options={[
                    { value: "selection", label: selection.title },
                    { value: "case", label: "Whole case" },
                  ]}
                />
              </div>
            )}
            <Input.TextArea
              aria-label="Your question"
              autoSize={{ minRows: 2, maxRows: 8 }}
              placeholder="For example: what did the other side say about the delay, and where?"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onPressEnter={(e) => {
                if (e.metaKey || e.ctrlKey) {
                  e.preventDefault();
                  send();
                }
              }}
            />
            <div className="ait-row">
              {usable.length > 1 && (
                <Select
                  className="ait-service"
                  aria-label="AI service"
                  value={profile.id}
                  onChange={(id: number) => {
                    setProfileId(id);
                    rememberAsk(browserStore(), username, id, rememberedChoice(browserStore(), username, id));
                  }}
                  options={usable.map((p) => ({ value: p.id, label: p.name }))}
                  popupMatchSelectWidth={false}
                />
              )}
              <Button type="primary" disabled={!text.trim()} loading={ask.isPending && ask.variables === text} onClick={send}>
                Ask
              </Button>
              {selection && !wholeCase && (
                <Button
                  disabled={ask.isPending}
                  onClick={() => ask.mutate(summariseQuestion())}
                  title={`Ask for a short summary of ${selection.title}, quoting its passages`}
                >
                  Summarise
                </Button>
              )}
              <span className="ait-hint">⌘/Ctrl+Enter</span>
            </div>
            <AskOptions profile={profile} value={choice} onChange={chooseOptions} />
            <p className="ait-privacy">
              {profile.destination === "local_ai" ? <DesktopOutlined aria-hidden /> : <ExportOutlined aria-hidden />}
              <span>{privacyNote(profile)}</span>
            </p>
            {ask.isError && <p className="ait-error">{(ask.error as Error).message}</p>}
          </>
        )}
      </PanelSection>

      {here?.jobs && (
        <PanelSection title={here.jobsTitle ?? "Jobs here"}>
          <div className="ait-jobs">{here.jobs}</div>
        </PanelSection>
      )}

      <PanelSection title="Answers" count={questions.data?.length ?? 0}>
        {questions.isPending ? (
          <p className="ait-note">Loading…</p>
        ) : recent.length === 0 ? (
          <p className="ait-note">No questions asked in this case yet. Answers quote the case's own documents.</p>
        ) : (
          <ol className="ait-list">
            {recent.map((q) => (
              <AiAnswer key={q.id} code={code} q={q} expanded={q.id === shown} onToggle={() => setOpen(q.id === shown ? -1 : q.id)} />
            ))}
          </ol>
        )}
        <p className="ait-note ait-more">
          {asked.length > SHOWN && (
            <Button type="link" size="small" onClick={() => setAll(!all)}>
              {all ? `Show the latest ${SHOWN}` : `Show the latest ${asked.length} questions`}
            </Button>
          )}
          <Link to={agentRunsUrl(code)}>Agent runs</Link>
        </p>
      </PanelSection>
    </div>
  );
}
