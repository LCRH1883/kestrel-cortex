/**
 * The AI view remembers, per signed-in user, the AI service last asked and the "More options" choice made for
 * each service (model, effort, fast mode), so they are there again next time. A remembered choice is always shown
 * in words beside "More options" and is checked against what the service offers now (cleanChoice) before use.
 * Pure apart from the storage passed in, so it can be tested without a browser.
 */
import { type AskChoice, NO_CHOICE } from "./askChoice.ts";

interface Remembered {
  profile?: number;
  choices?: Record<string, AskChoice>;
}

type Store = Pick<Storage, "getItem" | "setItem">;

const key = (username: string) => `caseorg:ai:ask:${username}`;

function read(store: Store | undefined, username: string): Remembered {
  if (!store || !username) return {};
  try {
    const v = JSON.parse(store.getItem(key(username)) ?? "{}");
    return v && typeof v === "object" ? (v as Remembered) : {};
  } catch {
    return {};
  }
}

function write(store: Store | undefined, username: string, v: Remembered) {
  if (!store || !username) return;
  try {
    store.setItem(key(username), JSON.stringify(v));
  } catch {
    /* Asking still works when storage is unavailable; nothing is remembered. */
  }
}

const asChoice = (c: unknown): AskChoice => {
  const o = (c ?? {}) as Partial<AskChoice>;
  return {
    modelId: typeof o.modelId === "string" ? o.modelId : "",
    effort: typeof o.effort === "string" ? (o.effort as AskChoice["effort"]) : "",
    fast: o.fast === true,
  };
};

export function rememberedProfile(store: Store | undefined, username: string): number | null {
  const p = read(store, username).profile;
  return typeof p === "number" ? p : null;
}

export function rememberedChoice(store: Store | undefined, username: string, profileId: number | undefined): AskChoice {
  if (profileId == null) return NO_CHOICE;
  const c = read(store, username).choices?.[String(profileId)];
  return c ? asChoice(c) : NO_CHOICE;
}

export function rememberAsk(store: Store | undefined, username: string, profileId: number, choice: AskChoice) {
  const v = read(store, username);
  write(store, username, { profile: profileId, choices: { ...(v.choices ?? {}), [String(profileId)]: asChoice(choice) } });
}

/** The browser's storage, or nothing where it is blocked. */
export function browserStore(): Store | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}
