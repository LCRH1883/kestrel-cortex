import { useQuery } from "@tanstack/react-query";
import { Select } from "antd";
import { useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { MeaningIndexPanel } from "../search/MeaningIndexPanel";
import { AiAnswerIndex } from "../ai/AiAnswerIndex";
import { SectionHead } from "./SettingsParts";

/**
 * Settings → Local AI: meaning search. Meaning search finds passages that say the same thing in other words. It
 * needs a local model and an index of each case's passages; this is where that index is built (it used to sit in
 * the search screen's left panel). Ordinary search never needs it. Below it, the case's passages are prepared for
 * AI answers (this replaced "Reindex embeddings" on the old AI screen).
 */
export function MeaningSearchCentre() {
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const cases = proceedings.data ?? [];
  const [chosen, setChosen] = useState<string | null>(null);
  const last = rememberedProceeding();
  const code = chosen ?? (cases.some((p) => p.code === last) ? last : cases[0]?.code) ?? null;
  return (
    <>
      <SectionHead
        title="Local AI: meaning search"
        lead="Finds passages that say the same thing in other words."
        how={<MeaningSearchHow />}
      />
      <label className="set-case-pick">
        <span>Case</span>
        <Select
          aria-label="Case"
          value={code ?? undefined}
          onChange={setChosen}
          loading={proceedings.isPending}
          options={cases.map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
        />
      </label>
      {code && <MeaningIndexPanel key={code} code={code} />}
      {code && <AiAnswerIndex key={`ai-${code}`} code={code} />}
    </>
  );
}

function MeaningSearchHow() {
  return (
    <>
        <p>
          It uses a model on this computer, and each case's passages are prepared once; prepare again after adding
          evidence. Smart search and exact phrases work without it.
        </p>
        <p>
          Only passages you may use in the case are prepared. The model runs on this computer; passages are not sent
          anywhere.
        </p>
        <p>
          To use it, choose <strong>More options → Similar meaning</strong> or <strong>Words and meaning</strong> on the
          search screen.
        </p>
      </>
  );
}
