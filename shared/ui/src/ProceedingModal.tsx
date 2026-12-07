import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Col, Divider, Form, Input, Modal, Row, Select } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "stayed", label: "Stayed" },
  { value: "closed", label: "Closed" },
];

const ROLE_OPTIONS = [
  { value: "plaintiff", label: "Plaintiff" },
  { value: "defendant", label: "Defendant" },
  { value: "petitioner", label: "Petitioner" },
  { value: "respondent", label: "Respondent" },
  { value: "plaintiff_cc", label: "Plaintiff by counterclaim" },
  { value: "defendant_cc", label: "Defendant by counterclaim" },
  { value: "third_party", label: "Third party" },
];

const KIND_OPTIONS = [
  { value: "person", label: "Person" },
  { value: "organization", label: "Organization" },
];

interface FormValues {
  code: string;
  title: string;
  court_file_number: string;
  court: string;
  registry?: string;
  status?: string;
  our_party_name?: string;
  our_party_kind?: "person" | "organization";
  our_party_role?: string;
  opposing_party_name?: string;
  opposing_party_kind?: "person" | "organization";
  opposing_party_role?: string;
}

export interface ProceedingModalProps {
  open: boolean;
  proceeding?: Proceeding | null;
  onClose: () => void;
}

export function ProceedingModal({ open, proceeding, onClose }: ProceedingModalProps) {
  const isEdit = Boolean(proceeding);
  const [form] = Form.useForm<FormValues>();
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => {
    if (!open) return;
    setError(null);
    if (proceeding) {
      form.setFieldsValue({
        code: proceeding.code,
        title: proceeding.title,
        court_file_number: proceeding.court_file_number,
        court: proceeding.court,
        registry: proceeding.registry,
        status: proceeding.status,
      });
    } else {
      form.resetFields();
      form.setFieldsValue({
        status: "active",
        our_party_kind: "person",
        our_party_role: "plaintiff",
        opposing_party_kind: "organization",
        opposing_party_role: "defendant",
      });
    }
  }, [open, proceeding, form]);

  const mutation = useMutation({
    mutationFn: async (values: FormValues) => {
      if (isEdit && proceeding) {
        return api<Proceeding>(`proceedings/${encodeURIComponent(proceeding.code)}`, {
          method: "PATCH",
          body: JSON.stringify({
            title: values.title.trim(),
            court_file_number: values.court_file_number.trim(),
            court: values.court.trim(),
            registry: (values.registry ?? "").trim(),
            status: values.status,
          }),
        });
      }

      const parties: { name: string; kind: string; role: string; side: string }[] = [];
      if (values.our_party_name?.trim()) {
        parties.push({
          name: values.our_party_name.trim(),
          kind: values.our_party_kind ?? "person",
          role: values.our_party_role ?? "plaintiff",
          side: "ours",
        });
      }
      if (values.opposing_party_name?.trim()) {
        parties.push({
          name: values.opposing_party_name.trim(),
          kind: values.opposing_party_kind ?? "organization",
          role: values.opposing_party_role ?? "defendant",
          side: "opposing",
        });
      }

      return api<Proceeding>("proceedings", {
        method: "POST",
        body: JSON.stringify({
          code: values.code.trim(),
          title: values.title.trim(),
          court_file_number: values.court_file_number.trim(),
          court: values.court.trim(),
          registry: (values.registry ?? "").trim(),
          ...(parties.length > 0 ? { parties } : {}),
        }),
      });
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      onClose();
      if (!isEdit) {
        navigate(`/c/${saved.code}`);
      }
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "Could not save proceeding.");
    },
  });

  return (
    <Modal
      open={open}
      title={isEdit ? `Edit proceeding · ${proceeding?.code}` : "New proceeding"}
      okText={isEdit ? "Save changes" : "Create proceeding"}
      confirmLoading={mutation.isPending}
      onCancel={onClose}
      onOk={() => form.submit()}
      width={560}
      destroyOnHidden
    >
      {error && (
        <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />
      )}
      <Form<FormValues>
        form={form}
        size="small"
        layout="vertical"
        onFinish={(values) => {
          setError(null);
          mutation.mutate(values);
        }}
      >
        <Row gutter={12}>
          <Col span={8}>
            <Form.Item
              name="code"
              label="Code"
              rules={[
                { required: true, message: "Enter a short code" },
                { max: 20, message: "Max 20 characters" },
                {
                  pattern: /^[A-Za-z0-9_-]+$/,
                  message: "Letters, digits, - or _ only",
                },
              ]}
            >
              <Input placeholder="e.g. M1 or SC-01" disabled={isEdit} />
            </Form.Item>
          </Col>
          <Col span={16}>
            <Form.Item
              name="court_file_number"
              label="Court file number"
              rules={[
                { required: true, message: "Enter the court file number" },
                { max: 60, message: "Max 60 characters" },
              ]}
            >
              <Input placeholder="e.g. S-261234" />
            </Form.Item>
          </Col>
        </Row>

        <Form.Item
          name="title"
          label="Title"
          rules={[
            { required: true, message: "Enter the proceeding title" },
            { max: 300, message: "Max 300 characters" },
          ]}
        >
          <Input placeholder="e.g. Smith v. Acme Holdings Ltd." />
        </Form.Item>

        <Row gutter={12}>
          <Col span={isEdit ? 12 : 14}>
            <Form.Item
              name="court"
              label="Court"
              rules={[
                { required: true, message: "Enter the court name" },
                { max: 120, message: "Max 120 characters" },
              ]}
            >
              <Input placeholder="e.g. Supreme Court of British Columbia" />
            </Form.Item>
          </Col>
          <Col span={isEdit ? 6 : 10}>
            <Form.Item
              name="registry"
              label="Registry"
              rules={[{ max: 60, message: "Max 60 characters" }]}
            >
              <Input placeholder="e.g. Vancouver" />
            </Form.Item>
          </Col>
          {isEdit && (
            <Col span={6}>
              <Form.Item name="status" label="Status" rules={[{ required: true }]}>
                <Select options={STATUS_OPTIONS} />
              </Form.Item>
            </Col>
          )}
        </Row>

        {!isEdit && (
          <>
            <Divider style={{ margin: "8px 0 12px" }} titlePlacement="start" plain>
              Initial parties (optional)
            </Divider>
            <Row gutter={8}>
              <Col span={11}>
                <Form.Item name="our_party_name" label="Our party">
                  <Input placeholder="Name" maxLength={200} />
                </Form.Item>
              </Col>
              <Col span={6}>
                <Form.Item name="our_party_kind" label="Kind">
                  <Select options={KIND_OPTIONS} />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="our_party_role" label="Role">
                  <Select options={ROLE_OPTIONS} />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={8}>
              <Col span={11}>
                <Form.Item name="opposing_party_name" label="Opposing party">
                  <Input placeholder="Name" maxLength={200} />
                </Form.Item>
              </Col>
              <Col span={6}>
                <Form.Item name="opposing_party_kind" label="Kind">
                  <Select options={KIND_OPTIONS} />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="opposing_party_role" label="Role">
                  <Select options={ROLE_OPTIONS} />
                </Form.Item>
              </Col>
            </Row>
          </>
        )}
      </Form>
    </Modal>
  );
}
