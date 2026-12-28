import { ApiError } from "@caseorg/api-client/api";
import { Radio, Space } from "antd";
import { useLayoutEffect, useRef, useState } from "react";
import { editedTime } from "./courtDates";

type Field = "start_at" | "end_at" | "scheduled_for";
type Prompt = { message: string; choices: string[]; selected?: string };

function ClockQuestion({ prompt, onChoose }: { prompt: Prompt; onChoose: (selected: string) => void }) {
  const group = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!prompt.selected) {
      group.current?.focus({ preventScroll: true });
      group.current?.scrollIntoView({ block: "center", inline: "nearest" });
    }
  }, [prompt]);
  return (
    <div ref={group} tabIndex={-1} role="group" aria-label={prompt.message}>
      <div role="status">{prompt.message}</div>
      {prompt.choices.length > 0 && (
        <Radio.Group aria-label={prompt.message} value={prompt.selected} onChange={(event) => onChoose(event.target.value)}>
          <Space orientation="vertical" size={0}>
            {prompt.choices.map((instant, i) => (
              <Radio key={instant} value={instant}>
                {i === 0 ? "First" : "Second"} occurrence (UTC{instant.match(/[+-]\d\d:\d\d(?::\d\d)?$/)?.[0]})
              </Radio>
            ))}
          </Space>
        </Radio.Group>
      )}
    </div>
  );
}

/** The server knows the court's clock rules. Ask about each repeated hour
 * separately, even if a hearing starts and ends in the same hour. */
export function useCourtTimeChoice() {
  const [prompts, setPrompts] = useState<Partial<Record<Field, Prompt>>>({});

  function ask(error: unknown) {
    if (!(error instanceof ApiError)) return false;
    const field = error.data?.field;
    const choices = error.data?.time_choices ?? [];
    if (field !== "start_at" && field !== "end_at" && field !== "scheduled_for") return false;
    if (!Array.isArray(choices) || !choices.every((v) => typeof v === "string")) return false;
    setPrompts((old) => ({ ...old, [field]: { message: error.message, choices } }));
    return true;
  }

  function clear(field?: Field) {
    setPrompts((old) => field ? { ...old, [field]: undefined } : {});
  }

  function question(field: Field) {
    const prompt = prompts[field];
    if (!prompt) return null;
    return <ClockQuestion prompt={prompt} onChoose={(selected) =>
      setPrompts((old) => ({ ...old, [field]: { ...prompt, selected } }))} />;
  }

  function value(field: Field, input: string, original?: string) {
    return editedTime(input, original, prompts[field]?.selected);
  }

  return { ask, clear, question, value };
}
