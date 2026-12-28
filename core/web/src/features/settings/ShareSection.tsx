import { CopyOutlined, DesktopOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Skeleton, Switch } from "antd";
import { copyText } from "@caseorg/ui/menus/copy";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";
import { isDesktopApp } from "./desktopBridge";
import { OpenAnotherComputer } from "./OpenAnotherComputer";
import { Block, SectionHead, SettingRow, StatusBand } from "./SettingsParts";
import { shareCancelInvite, shareInvite, shareRemove, shareSet, shareStatus, type SharedComputer, type ShareStatus } from "./shareBridge";
import { lastConnected, liveInvite, orderComputers, problemText, STATE, withPort } from "./shareWords";

const KEY = ["share-status"] as const;

/** Asked every 3 seconds only while its section is on screen (`watch`). */
export function useShareStatus(watch: boolean) {
  return useQuery({
    queryKey: KEY,
    queryFn: () => shareStatus(),
    enabled: isDesktopApp(),
    refetchInterval: watch ? 3000 : false,
    staleTime: watch ? 0 : 30_000,
    retry: false,
  });
}

/** One command that answers with the new status. */
function useShareCommand<T = void>(run: (value: T) => Promise<ShareStatus>) {
  const { message } = AntApp.useApp();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (value: T) => {
      await client.cancelQueries({ queryKey: KEY }); // an older answer must not replace this one
      return run(value);
    },
    onSuccess: (status) => client.setQueryData(KEY, status),
    onError: (error) => {
      message.error(problemText(error));
      void client.invalidateQueries({ queryKey: KEY });
    },
  });
}

const BEFORE = (
  <ul className="settings-result-list">
    <li>Computers you invite on the same network can open this app.</li>
    <li>People there sign in with your name and password and see everything you see, including items marked not for court.</li>
    <li>This computer must stay on with Cortex Case open.</li>
  </ul>
);

function Invite({ status, now }: { status: ShareStatus; now: number }) {
  const { message } = AntApp.useApp();
  const invite = useShareCommand(() => shareInvite());
  const cancel = useShareCommand(() => shareCancelInvite());
  const live = liveInvite(status.invite, now);
  return (
    <Block
      title="Invite a computer"
      hint="On the other computer, open Cortex Case and paste the code under “Connect to another computer”."
      action={!live && (
        <Button type="primary" disabled={status.state !== "on"} loading={invite.isPending} onClick={() => invite.mutate()}>
          Invite a computer
        </Button>
      )}
    >
      {live && (
        <div role="group" aria-label="Invite code">
          <code className="set-code share-code">{live.code}</code>
          <div className="settings-actions">
            <Button type="primary" icon={<CopyOutlined />} onClick={() => copyText(message, live.code, "Invite code")}>Copy</Button>
            <Button loading={cancel.isPending} onClick={() => cancel.mutate()}>Cancel</Button>
            <span className="settings-proc-meta" role="status">Works once, until {formatTime(live.expires_at)}</span>
          </div>
        </div>
      )}
    </Block>
  );
}

function AllowedComputers({ list }: { list: SharedComputer[] }) {
  const { modal } = AntApp.useApp();
  const remove = useShareCommand((id: string) => shareRemove(id));
  const ask = (c: SharedComputer) =>
    void modal.confirm({
      title: `Remove ${c.name}?`,
      content: `It can no longer open this app${c.connected ? " and is disconnected now" : ""}. It needs a new invite to come back.`,
      okText: "Remove",
      okType: "danger",
      onOk: () => remove.mutateAsync(c.id).catch(() => undefined),
    });
  if (list.length === 0) return <Block title="Allowed computers" hint="None yet." />;
  return (
    <Block title="Allowed computers">
      <ul className="settings-proc-list" aria-label="Allowed computers">
        {orderComputers(list).map((c) => (
          <li key={c.id} className="settings-backup-row">
            <div className="settings-backup-main">
              <strong>{c.name}</strong>
              {c.connected
                ? <span><StatusChip tone="ok">Connected now</StatusChip></span>
                : <span className="settings-proc-meta">{lastConnected(c, formatDateTime)}</span>}
            </div>
            <Button aria-label={`Remove ${c.name}`} onClick={() => ask(c)}>Remove</Button>
          </li>
        ))}
      </ul>
    </Block>
  );
}

function Host({ status, now }: { status: ShareStatus; now: number }) {
  const { modal } = AntApp.useApp();
  const set = useShareCommand((on: boolean) => shareSet(on));
  const state = STATE[status.state];
  const toggle = (on: boolean) => {
    if (!on) return set.mutate(false);
    void modal.confirm({
      title: "Share this app on your network?",
      icon: <DesktopOutlined />,
      content: BEFORE,
      okText: "Turn on",
      onOk: () => set.mutateAsync(true).catch(() => undefined),
    });
  };
  return (
    <>
      <div className="set-gap">
        <SettingRow
          htmlFor="share-on"
          label="Share this app"
          hint={status.on ? "Turning it off disconnects the other computers." : "Off. Only this computer can open the app."}
        >
          {status.on ? <span role="status"><StatusChip tone={state.tone}>{state.word}</StatusChip></span> : <span className="set-switch-word">Off</span>}
          <Switch id="share-on" checked={status.on} loading={set.isPending} onChange={toggle} />
        </SettingRow>
      </div>
      {status.problem && <StatusBand tone="bad" role="alert" title="Sharing is not working">{status.problem}</StatusBand>}
      {status.on && (
        <>
          <Block title="This computer">
            <PropertyList>
              <Prop label="Name">{status.name}</Prop>
              <Prop label="Address">
                {status.addresses.length ? status.addresses.map((a) => withPort(a, status.port)).join(", ") : "Not on a network"}
              </Prop>
            </PropertyList>
          </Block>
          <Invite status={status} now={now} />
        </>
      )}
      {(status.on || status.computers.length > 0) && <AllowedComputers list={status.computers} />}
    </>
  );
}

/** Settings › Share on my network (desktop app only): let other computers open this app, and open theirs. */
export function ShareCentre() {
  const { data, dataUpdatedAt, error, isPending } = useShareStatus(true);
  return (
    <>
      <SectionHead title="Share on my network" lead="Open this app from another computer on the same network." />
      {data ? (
        <Host status={data} now={dataUpdatedAt} />
      ) : isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : (
        <StatusBand tone="bad" role="alert" title="Could not read the sharing settings">{problemText(error)}</StatusBand>
      )}
      <Block title="Connect to another computer" hint="Only files you download are kept here.">
        <OpenAnotherComputer />
      </Block>
    </>
  );
}
