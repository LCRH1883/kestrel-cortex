import { useQuery } from "@tanstack/react-query";
import { App, Spin } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Navigate, useLocation, useNavigationType } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { preferenceStore } from "@caseorg/ui/lists/preferences";
import { ListScope, ListStore, useListSetting } from "@caseorg/ui/lists/useListSetting";
import { listRoute } from "./listRoutes";

const endpoint = "settings/list-preferences";
type Props = { username: string; children: ReactNode };

export function ListPreferences({ username, children }: Props) {
  const prefs = useQuery({
    queryKey: ["list-preferences", username],
    queryFn: () => api<Record<string, string>>(endpoint),
    staleTime: Infinity, gcTime: 0, retry: 1,
  });
  if (prefs.isPending) return <Spin fullscreen />;
  return <Loaded username={username} initial={prefs.data}>{children}</Loaded>;
}

function Loaded({ username, children, initial }: Props & { initial?: Record<string, string> }) {
  const { message } = App.useApp();
  const { pathname } = useLocation();
  const route = listRoute(pathname);
  const [store] = useState(() => preferenceStore(initial ?? {}, async changes => {
    await api(endpoint, { method: "PATCH", body: JSON.stringify({ username, changes }), keepalive: true });
  }, () => void message.warning({ key: "list-save", content: "List settings could not be saved. Changes are still available in this session." })));
  useEffect(() => {
    if (!initial) void message.warning({ key: "list-load", content: "Saved list settings could not be loaded." });
    const retry = () => void store.flush();
    window.addEventListener("online", retry);
    window.addEventListener("pagehide", retry);
    return () => {
      window.removeEventListener("online", retry);
      window.removeEventListener("pagehide", retry);
    };
  }, [initial, store, message]);
  return (
    <ListStore.Provider value={store}>
      <ListScope.Provider value={route.scope}>
        <RouteFilters route={route}>{children}</RouteFilters>
      </ListScope.Provider>
    </ListStore.Provider>
  );
}

function RouteFilters({ route, children }: { route: ReturnType<typeof listRoute>; children: ReactNode }) {
  const [saved, save] = useListSetting("url-filters", "");
  const location = useLocation();
  const navigation = useNavigationType();
  const previous = useRef<{ scope: string; pathname: string; filters: string } | null>(null);
  const filters = route.pick(location.search);
  const entering = previous.current?.scope !== route.scope;
  const restore = entering && route.base && !location.search && !location.hash &&
    (!previous.current || navigation !== "POP") ? route.pick(saved) : "";

  useEffect(() => {
    if (restore) return;
    const last = previous.current;
    previous.current = { scope: route.scope, pathname: location.pathname, filters };
    // Clearing the final filter can leave a selected row or a tab in the URL.
    if (filters || (last?.scope === route.scope && last.filters && (route.base || last.pathname === location.pathname))) save(filters);
  }, [filters, location.pathname, location.search, restore, route.scope, route.base, save]);

  return restore ? <Navigate replace to={{ pathname: location.pathname, search: restore }} /> : children;
}
