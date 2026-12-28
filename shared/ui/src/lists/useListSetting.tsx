import { createContext, useCallback, useContext, useMemo, useState, useSyncExternalStore, type Dispatch, type SetStateAction } from "react";
import { preferenceStore, readSetting } from "./preferences";

type Store = ReturnType<typeof preferenceStore>;
export const ListStore = createContext<Store | null>(null);
export const ListScope = createContext("");

/** Read synchronously when the case or screen changes. Only explicit edits write settings. */
export function useListSetting<T>(name: string, initial: T): [T, Dispatch<SetStateAction<T>>] {
  const shared = useContext(ListStore);
  const scope = useContext(ListScope);
  const [local] = useState(() => preferenceStore({}, async () => {}, () => {}));
  const store = shared ?? local;
  const key = `list:${JSON.stringify([scope, name])}`;
  const raw = useSyncExternalStore(store.subscribe, () => store.get(key));
  const defaults = JSON.stringify(initial);
  const value = useMemo(() => readSetting<T>(raw, JSON.parse(defaults)), [raw, defaults]);
  const setValue = useCallback<Dispatch<SetStateAction<T>>>(change => {
    const next = typeof change === "function"
      ? (change as (prev: T) => T)(readSetting<T>(store.get(key), JSON.parse(defaults)))
      : change;
    const encoded = JSON.stringify(next);
    store.set(key, encoded === defaults ? null : encoded);
  }, [store, key, defaults]);
  return [value, setValue];
}
