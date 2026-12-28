import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Select, type InputRef } from "antd";
import { forwardRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { Field } from "./binderParts";
import { RECORD_PROFILE_OPTIONS, type BinderRow, type RecordProfile } from "./types";

/** Right (Add tab): a new binder with BC Supreme Court record profile selection; edition 1 is created as a draft. */
export const NewBinderForm = forwardRef<InputRef, { code: string; onCreated: (editionId: number) => void }>(
  function NewBinderForm({ code, onCreated }, ref) {
    const qc = useQueryClient();
    const [title, setTitle] = useState("");
    const [purpose, setPurpose] = useState("");
    const [hearing, setHearing] = useState("");
    const [recordProfile, setRecordProfile] = useState<RecordProfile>("private_prep");
    const [audience, setAudience] = useState<"private" | "shareable">("private");
    const create = useMutation({
      mutationFn: () =>
        api<BinderRow>(`proceedings/${code}/binders`, {
          method: "POST",
          body: JSON.stringify({ title, purpose, hearing, audience, record_profile: recordProfile }),
        }),
      onSuccess: (b) => {
        qc.invalidateQueries({ queryKey: ["binders", code] });
        setTitle("");
        setPurpose("");
        setHearing("");
        setRecordProfile("private_prep");
        setAudience("private");
        if (b.editions[0]) onCreated(b.editions[0].id);
      },
    });
    return (
      <form
        className="u4-form"
        aria-label={`New binder in ${code}`}
        onSubmit={(e) => {
          e.preventDefault();
          if (title.trim()) create.mutate();
        }}
      >
        <div className="u4-grid">
          <Field label="Title" htmlFor="nb-title" wide>
            <Input ref={ref} id="nb-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Trial record" />
          </Field>
          <Field label="Record profile" htmlFor="nb-profile" wide>
            <Select
              id="nb-profile"
              value={recordProfile}
              onChange={(value: RecordProfile) => {
                setRecordProfile(value);
                const opt = RECORD_PROFILE_OPTIONS.find((o) => o.value === value);
                if (opt) setAudience(opt.audienceDefault);
              }}
              options={RECORD_PROFILE_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            />
          </Field>
          <Field label="Purpose" htmlFor="nb-purpose" wide>
            <Input id="nb-purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} />
          </Field>
          <Field label="Hearing" htmlFor="nb-hearing" wide>
            <Input id="nb-hearing" value={hearing} onChange={(e) => setHearing(e.target.value)} />
          </Field>
          <Field label="Audience" htmlFor="nb-audience" wide>
            <Select
              id="nb-audience"
              value={audience}
              onChange={setAudience}
              options={[
                { value: "private", label: "Private work product" },
                { value: "shareable", label: "Shareable with the court and parties" },
              ]}
            />
          </Field>
        </div>
        <p className="muted u4-help">Edition 1 is created as a draft. Map its leaves, then freeze it.</p>
        {create.isError && <Alert type="error" showIcon title={(create.error as Error).message} />}
        <div>
          <Button htmlType="submit" loading={create.isPending} disabled={!title.trim()}>
            Create binder
          </Button>
        </div>
      </form>
    );
  },
);
