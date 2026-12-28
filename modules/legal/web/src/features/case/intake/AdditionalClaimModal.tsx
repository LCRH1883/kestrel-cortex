import { useMutation } from "@tanstack/react-query";
import { Alert, Form, Modal, Select } from "antd";
import { Link } from "react-router-dom";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { intakeApi, type AdditionalClaimForm } from "./api";

interface DraftValues {
  filers: number[];
  recipients: number[];
  relatedFamilyId?: number;
}

export function AdditionalClaimModal({
  proceeding,
  form,
  notices,
  onClose,
  onDone,
}: {
  proceeding: Proceeding;
  form: AdditionalClaimForm;
  notices: { value: number; label: string }[];
  onClose: () => void;
  onDone: () => Promise<unknown>;
}) {
  const [fields] = Form.useForm<DraftValues>();
  const counterclaim = form === "counterclaim";
  const parties = proceeding.parties.filter((party) => party.status !== "removed");
  const filers = parties.filter(
    (party) => party.side === "ours" && (counterclaim ? party.role === "defendant" : party.role !== "witness"),
  );
  const recipients = parties.filter(
    (party) => counterclaim
      ? ["plaintiff", "defendant", "defendant_cc"].includes(party.role)
      : party.role === "third_party",
  );
  const selectedFilers = Form.useWatch("filers", fields) ?? [];
  const filerIds = new Set(filers.filter((party) => selectedFilers.includes(party.id)).map((party) => party.party_id));
  const recipientOptions = recipients.filter((party) => !filerIds.has(party.party_id));
  const canStart = filers.length > 0 && (counterclaim
    ? recipientOptions.some((party) => party.role === "plaintiff")
    : recipientOptions.length > 0);
  const save = useMutation({
    mutationFn: (values: DraftValues) =>
      intakeApi.startAdditionalClaim(proceeding.code, form, values.filers, values.recipients, values.relatedFamilyId),
    onSuccess: async () => {
      await onDone();
      onClose();
    },
  });

  return (
    <Modal
      open
      title={counterclaim ? "Draft counterclaim (Form 3)" : "Draft third party notice (Form 5)"}
      okText="Create Word draft"
      okButtonProps={{ disabled: !canStart }}
      onOk={() => fields.submit()}
      onCancel={onClose}
      confirmLoading={save.isPending}
    >
      {save.error && <Alert type="error" showIcon title={save.error instanceof ApiError ? save.error.message : "Could not create the draft."} />}
      {!canStart && (
        <p>
          {counterclaim
            ? "Add a defendant on our side and a plaintiff to draft a counterclaim."
            : "Add a filing party on our side and a party with the Third party role."}{" "}
          <Link to={`/c/${encodeURIComponent(proceeding.code)}/case/parties`} onClick={onClose}>Open parties</Link>
        </p>
      )}
      <Form<DraftValues> form={fields} layout="vertical" size="small" onFinish={(values) => save.mutate(values)}>
        <Form.Item name="filers" label="Filed by" rules={[{ required: true, message: "Choose the filing parties." }]}>
          <PartyIdsSelect
            label="Filed by"
            parties={filers}
            onChange={(selected) => {
              const keys = new Set(filers.filter((party) => selected.includes(party.id)).map((party) => party.party_id));
              fields.setFieldValue("recipients", (fields.getFieldValue("recipients") ?? []).filter(
                (id: number) => !recipients.some((party) => party.id === id && keys.has(party.party_id)),
              ));
            }}
          />
        </Form.Item>
        <Form.Item
          name="recipients"
          label="Against"
          extra={counterclaim ? "Include a plaintiff from the main action." : undefined}
          rules={[
            { required: true, message: "Choose the recipients." },
            {
              validator: (_, selected?: number[]) =>
                counterclaim && selected?.length && !recipientOptions.some((party) => party.role === "plaintiff" && selected.includes(party.id))
                  ? Promise.reject(new Error("Choose a plaintiff from the main action."))
                  : Promise.resolve(),
            },
          ]}
        >
          <PartyIdsSelect label="Against" parties={recipientOptions} />
        </Form.Item>
        {notices.length > 0 && (
          <Form.Item name="relatedFamilyId" label="Related notice of civil claim">
            <Select allowClear options={notices} />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}
