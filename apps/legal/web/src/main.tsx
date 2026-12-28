import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError, isTransient } from "@caseorg/api-client/api";
import { App as AntApp, ConfigProvider } from "antd";
import enUS from "antd/locale/en_US";
import { StrictMode, useMemo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
// Self-hosted fonts (no font CDN). Inter (with optical sizes) for the UI, Pretendard for Hangul,
// Source Serif 4 for quoted passages, JetBrains Mono for hashes and code.
import "@fontsource-variable/inter/opsz.css";
import "@fontsource-variable/inter/opsz-italic.css";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "@fontsource-variable/source-serif-4/opsz.css";
import "@fontsource-variable/source-serif-4/opsz-italic.css";
import "@fontsource-variable/noto-serif-kr/index.css";
import "@fontsource-variable/jetbrains-mono/index.css";
import { installReturnFocus } from "@caseorg/ui/shell/returnFocus";
import { themeFor } from "@caseorg/ui/shell/theme";
import { applyAppearance, motionReduced, themeMode, useAppearance } from "@caseorg/ui/tokens/appearance";
import { loadZoneRules } from "@caseorg/ui/time/zoneTime";
import "@caseorg/ui/shell/shell.css";
import "@caseorg/ui/shell/parts.css";
import "./styles.css";

// While the server is restarting (no answer, or 503 "reconnecting") queries keep trying by themselves for about two
// minutes and the screen keeps what it shows; any other error is tried once more, then shown in plain words.
const transient = (err: unknown) => err instanceof ApiError && isTransient(err.status, err.data);
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (count, err) => (transient(err) ? count < 40 : count < 1),
      retryDelay: (count, err) => (transient(err) ? Math.min(1000 * 2 ** count, 3000) : 1000),
      refetchOnWindowFocus: false,
      staleTime: 30_000,
    },
  },
});

installReturnFocus();
applyAppearance();

/** Ant Design in the theme chosen in Settings. */
function Themed({ children }: { children: ReactNode }) {
  const look = useAppearance();
  const mode = themeMode(look);
  const reducedMotion = motionReduced(look);
  const theme = useMemo(() => themeFor(mode, { reducedMotion }), [mode, reducedMotion]);
  return <ConfigProvider locale={enUS} theme={theme}>{children}</ConfigProvider>;
}

// Date-times use the server's time zone rules; load them before the first render (at most ~2 s).
void loadZoneRules().then(() => createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Themed>
      <BrowserRouter>
        <QueryClientProvider client={queryClient}>
          <AntApp style={{ height: "100%" }}>
            <App />
          </AntApp>
        </QueryClientProvider>
      </BrowserRouter>
    </Themed>
  </StrictMode>,
));
