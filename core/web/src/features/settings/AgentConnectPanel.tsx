import { CopyOutlined } from "@caseorg/ui/icons";
import { Alert, App as AntApp, Button, Radio } from "antd";
import { useState } from "react";
import { copyText } from "@caseorg/ui/menus/copy";
import type { McpToken } from "../ai/types";
import {
  CONNECT_AGENTS,
  accessWords,
  addCommand,
  isUnencryptedRemote,
  providerWords,
  removeCommand,
  tokenCommand,
  type ConnectAgentId,
  type ConnectShell,
} from "./agentConnect";
import { isDesktopApp } from "./desktopBridge";

function Command({ label, text }: { label: string; text: string }) {
  const { message } = AntApp.useApp();
  return (
    <div className="set-command">
      <div>{label}</div>
      <div className="set-command-line">
        <code>{text}</code>
        <Button size="small" icon={<CopyOutlined />} onClick={() => copyText(message, text, "Command")}>
          Copy
        </Button>
      </div>
    </div>
  );
}

/** How to add this installation to the user's own agent, for one hosted token. Holds no secret itself. */
export function AgentConnectPanel({ token, onClose }: { token: McpToken; onClose: () => void }) {
  const [agent, setAgent] = useState<ConnectAgentId>("claude");
  const [shell, setShell] = useState<ConnectShell>(
    /Windows/i.test(navigator.userAgent) ? "powershell" : "posix",
  );
  const origin = window.location.origin;
  const agentName = CONNECT_AGENTS.find((a) => a.id === agent)!.name;
  return (
    <section className="settings-backup-controls set-inset" aria-label="Add to my agent">
      <h3>Add “{token.name}” to my agent</h3>
      <div className="set-radios set-radios--column">
        <Radio.Group
          aria-label="Agent"
          value={agent}
          onChange={(e) => setAgent(e.target.value as ConnectAgentId)}
          options={CONNECT_AGENTS.map((a) => ({ value: a.id, label: a.name }))}
        />
        <Radio.Group
          aria-label="Terminal"
          value={shell}
          onChange={(e) => setShell(e.target.value as ConnectShell)}
          options={[
            { value: "posix", label: "Mac or Linux" },
            { value: "powershell", label: "Windows PowerShell" },
          ]}
        />
      </div>
      <p className="settings-note">
        {accessWords(token.proceeding)} <strong>{providerWords(agent)}</strong>
      </p>
      {isUnencryptedRemote(origin) && (
        <Alert
          type="warning"
          showIcon
          title="This address is not encrypted"
          description="Others on the network could read the token and the case material. Open the app at its https address first."
        />
      )}
      <Command label={`1. In a terminal, add the case tools to ${agentName}:`} text={addCommand(agent, origin)} />
      <Command
        label="2. Run this, paste the access token and press Enter. Nothing shows as you paste:"
        text={tokenCommand(shell)}
      />
      <Command label={`3. In the same terminal, start ${agentName}:`} text={agent} />
      <p className="settings-note">
        The token lasts until you close that terminal, so repeat steps 2 and 3 in a new one. If you no longer have the
        token, create a new one and revoke this one.
        {isDesktopApp() &&
          " Keep Cortex Case open while you use the agent. Its address normally stays the same. It changes only if another program has taken it when Cortex Case starts. If the agent cannot connect while Cortex Case is open, remove the old entry and do step 1 again with the command shown here."}
      </p>
      <Command label="To remove it from the agent, or before adding it again:" text={removeCommand(agent)} />
      <div><Button onClick={onClose}>Close</Button></div>
    </section>
  );
}
