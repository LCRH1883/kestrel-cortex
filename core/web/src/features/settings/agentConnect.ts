/**
 * Commands that add this installation's case tools to the user's own Claude Code, Codex or Gemini.
 *
 * The access token is never part of a command: it would stay in the shell history and the agent's settings file. The
 * commands name an environment variable, and the user pastes the token into a prompt that does not show it.
 * Syntax checked 2026-12-22 against each CLI's documentation:
 * https://code.claude.com/docs/en/mcp, https://learn.chatgpt.com/docs/extend/mcp (flag names from openai/codex
 * mcp_cmd.rs), https://geminicli.com/docs/tools/mcp-server/
 */
export type ConnectAgentId = "claude" | "codex" | "gemini";
export type ConnectShell = "posix" | "powershell";

export const TOKEN_VAR = "CASEORG_MCP_TOKEN";
const SERVER = "cortex-case";

export const CONNECT_AGENTS: { id: ConnectAgentId; name: string; provider: string }[] = [
  { id: "claude", name: "Claude Code", provider: "Anthropic" },
  { id: "codex", name: "Codex", provider: "OpenAI" },
  { id: "gemini", name: "Gemini CLI", provider: "Google" },
];

/** Asks for the token without showing it, for this terminal window only. */
export function tokenCommand(shell: ConnectShell): string {
  return shell === "powershell"
    ? `$env:${TOKEN_VAR} = [Net.NetworkCredential]::new('', (Read-Host 'Access token' -AsSecureString)).Password`
    : `read -rs ${TOKEN_VAR} && export ${TOKEN_VAR}`;
}

/** Single quotes keep both shells from replacing the variable: the agent reads it each time it connects. */
export function addCommand(agent: ConnectAgentId, origin: string): string {
  const url = `'${origin}/mcp'`;
  const header = `'Authorization: Bearer \${${TOKEN_VAR}}'`;
  switch (agent) {
    case "claude":
      return `claude mcp add --transport http --scope user ${SERVER} ${url} --header ${header}`;
    case "codex":
      return `codex mcp add ${SERVER} --url ${url} --bearer-token-env-var ${TOKEN_VAR}`;
    case "gemini":
      return `gemini mcp add --transport http --scope user --header ${header} ${SERVER} ${url}`;
  }
}

export function removeCommand(agent: ConnectAgentId): string {
  return agent === "codex" ? `codex mcp remove ${SERVER}` : `${agent} mcp remove --scope user ${SERVER}`;
}

/** Which cases and rights the connection has. */
export function accessWords(proceeding: string | null): string {
  const cases = proceeding ? `case ${proceeding} only` : "every case in this installation, including cases added later";
  return `This connection covers ${cases}. The agent can search and read that material and suggest changes. Nothing it suggests is saved until you accept it. It cannot read items marked not for court, restricted or sealed.`;
}

export function providerWords(agent: ConnectAgentId): string {
  const { name, provider } = CONNECT_AGENTS.find((a) => a.id === agent)!;
  return `${name} sends what it reads to its provider, normally ${provider}.`;
}

export function isUnencryptedRemote(origin: string): boolean {
  const { protocol, hostname } = new URL(origin);
  return protocol === "http:" && !["127.0.0.1", "localhost", "[::1]"].includes(hostname);
}
