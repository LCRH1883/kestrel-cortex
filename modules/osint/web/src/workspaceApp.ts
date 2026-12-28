/** Ask the Mac app to run a local maintenance task. Undefined in an ordinary browser. */
export type WorkspaceTask = "import" | `export:${number}` | "backup" | "restore" | "password";

interface WorkspaceWindow extends Window {
  webkit?: { messageHandlers?: { workspace?: { postMessage: (task: WorkspaceTask) => void } } };
}

const handler = (window as WorkspaceWindow).webkit?.messageHandlers?.workspace;

export const workspaceApp = handler ? (task: WorkspaceTask) => handler.postMessage(task) : undefined;
