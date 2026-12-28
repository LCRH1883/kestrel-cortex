import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Modal } from "antd";
import { useId, useState } from "react";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { connectAdd, connectAddress, connectForget, connectList, connectOpen, type OtherComputer } from "./shareBridge";
import { addressProblem, inviteProblem, problemText, withPort } from "./shareWords";
import "./settings.css";
import "./settingsForms.css";

const KEY = ["other-computers"] as const;

function AddForm() {
  const id = useId();
  const { message } = AntApp.useApp();
  const client = useQueryClient();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => connectAdd(code.trim(), name.trim()),
    onSuccess: (list) => {
      client.setQueryData(KEY, list);
      setCode("");
      setName("");
      message.success("Computer added. Choose Open to see its app.");
    },
    onError: (error) => setProblem(problemText(error)),
  });
  return (
    <form
      className="settings-backup-controls set-gap"
      onSubmit={(e) => {
        e.preventDefault();
        if (add.isPending) return;
        const wrong = inviteProblem(code);
        setProblem(wrong);
        if (!wrong) add.mutate();
      }}
    >
      <div>
        <label className="settings-field-label" htmlFor={`${id}-code`}>Invite code</label>
        <Input.TextArea
          id={`${id}-code`}
          autoSize={{ minRows: 2, maxRows: 5 }}
          spellCheck={false}
          autoComplete="off"
          placeholder="CORTEX-…"
          value={code}
          status={problem ? "error" : undefined}
          aria-invalid={!!problem}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(e) => {
            setCode(e.target.value);
            setProblem(null);
          }}
        />
        {problem && <div id={`${id}-problem`} className="warn-line" role="alert">{problem}</div>}
      </div>
      <div>
        <label className="settings-field-label" htmlFor={`${id}-name`}>Name for this computer (optional)</label>
        <Input id={`${id}-name`} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        <span className="settings-note">The other computer shows this name in its list.</span>
      </div>
      <div><Button htmlType="submit" loading={add.isPending}>Add computer</Button></div>
    </form>
  );
}

function AddressDialog({ computer, onClose }: { computer: OtherComputer; onClose: () => void }) {
  const id = useId();
  const client = useQueryClient();
  const [address, setAddress] = useState(computer.addresses[0] ? withPort(computer.addresses[0], computer.port) : "");
  const [problem, setProblem] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => connectAddress(computer.id, address.trim()),
    onSuccess: (list) => {
      client.setQueryData(KEY, list);
      onClose();
    },
    onError: (error) => setProblem(problemText(error)),
  });
  const submit = () => {
    if (save.isPending) return;
    const wrong = addressProblem(address);
    setProblem(wrong);
    if (!wrong) save.mutate();
  };
  return (
    <Modal open title={`Change the address of ${computer.name}`} okText="Save address" confirmLoading={save.isPending} onOk={submit} onCancel={onClose}>
      <label className="settings-field-label" htmlFor={`${id}-address`}>Address</label>
      <Input
        id={`${id}-address`}
        autoFocus
        spellCheck={false}
        value={address}
        status={problem ? "error" : undefined}
        aria-invalid={!!problem}
        aria-describedby={`${id}-help`}
        onPressEnter={submit}
        onChange={(e) => {
          setAddress(e.target.value);
          setProblem(null);
        }}
      />
      <span id={`${id}-help`} className="settings-note">The other computer shows it in Settings › Share on my network.</span>
      {problem && <div className="warn-line" role="alert">{problem}</div>}
    </Modal>
  );
}

function ComputerRow({ computer, onAddress }: { computer: OtherComputer; onAddress: () => void }) {
  const { message, modal } = AntApp.useApp();
  const client = useQueryClient();
  const open = useMutation({
    mutationFn: () => connectOpen(computer.id),
    onSuccess: () => client.invalidateQueries({ queryKey: KEY }),
  });
  const forget = useMutation({
    mutationFn: () => connectForget(computer.id),
    onSuccess: (list) => client.setQueryData(KEY, list),
    onError: (error) => message.error(problemText(error)),
  });
  return (
    <li className="settings-backup-row">
      <div className="settings-backup-main">
        <span className="set-name">
          <strong>{computer.name}</strong>
          {computer.open && <StatusChip tone="ok">Window open</StatusChip>}
        </span>
        <span className="settings-proc-meta">{computer.addresses.map((a) => withPort(a, computer.port)).join(", ")}</span>
      </div>
      <div className="settings-backup-actions">
        <Button aria-label={`Open ${computer.name}`} loading={open.isPending} onClick={() => open.mutate()}>Open</Button>
        <MoreMenu
          label={`More actions for ${computer.name}`}
          items={[
            { key: "address", label: "Change address…", onSelect: onAddress },
            {
              key: "forget",
              label: "Forget…",
              danger: true,
              onSelect: () =>
                void modal.confirm({
                  title: `Forget ${computer.name}?`,
                  content: "Its window closes. You need a new invite code to open it again. Nothing changes on that computer.",
                  okText: "Forget",
                  okType: "danger",
                  onOk: () => forget.mutateAsync().catch(() => undefined),
                }),
            },
          ]}
        />
      </div>
      {open.isError && <div className="warn-line settings-row-below" role="alert">{problemText(open.error)}</div>}
    </li>
  );
}

/** Add another computer with its invite code, and open the ones already added. Used in Settings and before the first account. */
export function OpenAnotherComputer() {
  const [changing, setChanging] = useState<OtherComputer | null>(null);
  // Its windows are closed outside this screen: look again on coming back to it.
  const list = useQuery({ queryKey: KEY, queryFn: () => connectList(), staleTime: 0, refetchOnWindowFocus: "always", retry: false });
  return (
    <>
      {list.isError && <div className="warn-line" role="alert">{problemText(list.error)}</div>}
      {!!list.data?.length && (
        <ul className="settings-proc-list" aria-label="Other computers">
          {list.data.map((c) => <ComputerRow key={c.id} computer={c} onAddress={() => setChanging(c)} />)}
        </ul>
      )}
      <AddForm />
      {changing && <AddressDialog key={changing.id} computer={changing} onClose={() => setChanging(null)} />}
    </>
  );
}
