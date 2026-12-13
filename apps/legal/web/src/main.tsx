import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError, isTransient } from "@caseorg/api-client/api";
import { App as AntApp, ConfigProvider } from "antd";
import enUS from "antd/locale/en_US";
import { StrictMode } from "react";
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
import { theme } from "@caseorg/ui/shell/theme";
import { loadZoneRules } from "@caseorg/ui/time/zoneTime";
import "@caseorg/ui/shell/shell.css";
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

// Date-times use the server's time zone rules; load them before the first render (at most ~2 s).
void loadZoneRules().then(() => createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider
      locale={enUS}
      theme={theme}
    >
      <AntApp style={{ height: "100%" }}>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
));
