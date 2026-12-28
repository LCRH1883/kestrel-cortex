import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import { setCsrfCookieName } from "@caseorg/api-client/http";
import { receiveHandoff } from "@caseorg/osint-web/captureHandoff";
import { App } from "./App";
import "@caseorg/ui/tokens/tokens.css";
import "./workspace.css";
import "./evidence.css";
import "./graph.css";

if (window.location.pathname === "/capture-import") void receiveHandoff();
setCsrfCookieName("osint_csrftoken");
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
);
