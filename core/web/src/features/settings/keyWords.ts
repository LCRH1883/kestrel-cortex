/** Words for Settings › API key. Pure functions, so they can be tested with node --test. */

/** Whether there is a key and where it is. The key itself never reaches the screen. */
export interface AiKeyState {
  source: "environment" | "saved" | null;
  saved: boolean;
  env_name: string;
  can_save: boolean;
  /** Why a key cannot be saved on this installation; empty when it can. */
  why_not: string;
  problem: string;
  /** Where this computer keeps saved keys: "this Mac's keychain". Missing from older servers. */
  place?: string;
  /** macOS ties a saved key to one build of the app. */
  save_again_after_update?: boolean;
}

export const keyPlace = (key: AiKeyState) => key.place || "this computer's password store";

export function keyStatus(key: AiKeyState): string {
  if (key.source === "environment")
    return key.saved
      ? `In use: the environment variable ${key.env_name}. A saved key is kept but not used.`
      : `In use: the environment variable ${key.env_name}.`;
  if (key.source === "saved") return `A key is saved in ${keyPlace(key)}.`;
  return key.problem || "No key yet.";
}

export function keyOrder(key: AiKeyState): string {
  if (!key.env_name) return "Fill in the key name in this provider's settings first.";
  return key.can_save
    ? `Order of use: the environment variable ${key.env_name} if it is set, then the key saved here.${
        key.save_again_after_update ? " Save it again after each app update." : ""
      }`
    : `Set the environment variable ${key.env_name}. ${key.why_not}`;
}

/** The short label in a list row. */
export function keyLabel(key: AiKeyState): string {
  if (key.source === "environment") return `API key set (${key.env_name})`;
  if (key.source === "saved") return "API key saved on this computer";
  return key.problem ? "API key could not be checked" : "API key missing";
}
