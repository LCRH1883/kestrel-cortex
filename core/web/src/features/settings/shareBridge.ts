/** "Share on my network": the desktop app's commands, for the owner's own window only. */
import { invokeDesktop, type DesktopHost } from "./desktopBridge.ts";

export interface SharedComputer {
  id: string;
  name: string;
  added_at: string;
  last_seen: string | null;
  connected: boolean;
}

export interface ShareInvite {
  code: string;
  expires_at: string;
}

export interface ShareStatus {
  on: boolean;
  state: "off" | "starting" | "on" | "problem";
  problem: string | null;
  name: string;
  addresses: string[];
  port: number | null;
  computers: SharedComputer[];
  invite: ShareInvite | null;
}

/** Another computer whose app this one may open. */
export interface OtherComputer {
  id: string;
  name: string;
  addresses: string[];
  port: number;
  open: boolean;
}

export const shareStatus = (host?: DesktopHost) => invokeDesktop<ShareStatus>("share_status", undefined, host);
export const shareSet = (on: boolean, host?: DesktopHost) => invokeDesktop<ShareStatus>("share_set", { on }, host);
export const shareInvite = (host?: DesktopHost) => invokeDesktop<ShareStatus>("share_invite", undefined, host);
export const shareCancelInvite = (host?: DesktopHost) => invokeDesktop<ShareStatus>("share_cancel_invite", undefined, host);
export const shareRemove = (id: string, host?: DesktopHost) => invokeDesktop<ShareStatus>("share_remove", { id }, host);

export const connectList = (host?: DesktopHost) => invokeDesktop<OtherComputer[]>("connect_list", undefined, host);
/** An empty name means this computer's own name. */
export const connectAdd = (code: string, name: string, host?: DesktopHost) =>
  invokeDesktop<OtherComputer[]>("connect_add", { code, name }, host);
export const connectOpen = (id: string, host?: DesktopHost) => invokeDesktop<null>("connect_open", { id }, host);
export const connectAddress = (id: string, address: string, host?: DesktopHost) =>
  invokeDesktop<OtherComputer[]>("connect_address", { id, address }, host);
export const connectForget = (id: string, host?: DesktopHost) => invokeDesktop<OtherComputer[]>("connect_forget", { id }, host);
