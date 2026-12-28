import { ReloadOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useState } from "react";
import { api, type Health, type Proceeding } from "@caseorg/api-client/api";
import { rememberedProceeding } from "@caseorg/ui/AppHeader";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ServiceDetail, ServicesTable } from "./HealthServices";
import { SourceDetail, SourcesView, sourceKey } from "./HealthSources";
import { serviceState } from "./healthWords";
import "./health.css";

type Tab = "attention" | "all" | "files";

/*
 * System health: /health. Not a case's screen.
 * Tabs: the services that need attention, all services, and the files of a case that could not be fully read.
 * Right: the selected service or file.
 */
export function HealthPage() {
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const [tab, setTab] = useState<Tab>("all");
  const [picked, setPicked] = useState<string | undefined>();
  const [service, setService] = useState<string | undefined>();
  const [file, setFile] = useState<string | undefined>();
  const remembered = rememberedProceeding();
  const code = picked ?? proceedings.data?.find((p) => p.code === remembered)?.code ?? proceedings.data?.[0]?.code;

  const health = useQuery({
    queryKey: ["health", code],
    queryFn: () => api<Health>(code ? `health?proceeding=${encodeURIComponent(code)}` : "health"),
    staleTime: 0,
    enabled: !proceedings.isPending,
  });
  const coverage = health.data?.coverage;
  const scoped = coverage?.proceeding;
  const checks = Object.entries(health.data?.checks ?? {});
  const failing = checks.filter(([, c]) => serviceState(c) === "attention").length;
  const source = scoped?.sources.find((s) => sourceKey(s) === file);
  const check = service ? health.data?.checks[service] : undefined;

  const details =
    tab === "files" ? (
      source ? (
        <SourceDetail source={source} code={scoped!.proceeding} />
      ) : (
        <p className="hl-note">
          {file
            ? "That file has been read since. Check again to refresh the list."
            : "Select a file to see what happened and try it again."}
        </p>
      )
    ) : check ? (
      <ServiceDetail name={service!} check={check} onCheckAgain={() => void health.refetch()} />
    ) : (
      <p className="hl-note">Select a service to see what it does and how to fix it.</p>
    );

  return (
    <>
      <PageHeader
        title="System health"
        sub={health.data ? (failing ? `${failing} need${failing === 1 ? "s" : ""} attention` : "Everything is running") : undefined}
        actions={
          <Button icon={<ReloadOutlined />} onClick={() => health.refetch()} loading={health.isFetching}>Check again</Button>
        }
      />
      <PageTabs>
        <ViewTabs
          label="Health views"
          active={tab}
          onSelect={(key) => setTab(key as Tab)}
          tabs={[
            { key: "attention", label: "Needs attention", count: health.data ? failing : undefined },
            { key: "all", label: "All", count: health.data ? checks.length : undefined },
            { key: "files", label: "Files not fully read", count: scoped ? scoped.sources.length : undefined },
          ]}
        />
      </PageTabs>
      <Workspace
        id="health"
        reveal={{ right: tab === "files" ? file : service }}
        right={{ title: "Details", label: "Details", content: details }}
        defaultCollapsed={{ right: true }}
      >
        <div className="hl-scroll">
          {health.isError ? (
            <div className="hl-pad">
              <Alert type="error" showIcon title="Could not reach the server" description={health.error.message} />
            </div>
          ) : !health.data ? (
            <div className="hl-pad"><Skeleton active /></div>
          ) : tab === "files" ? (
            coverage ? (
              <SourcesView
                coverage={coverage}
                cases={proceedings.data ?? []}
                casesLoading={proceedings.isPending}
                code={code}
                onCase={(next) => {
                  setPicked(next);
                  setFile(undefined);
                }}
                selected={file}
                onSelect={setFile}
              />
            ) : (
              <p className="hl-note">The server did not say how far reading files has come.</p>
            )
          ) : (
            <ServicesTable
              checks={checks}
              only={tab === "attention" ? "attention" : undefined}
              selected={service}
              onSelect={setService}
            />
          )}
        </div>
      </Workspace>
    </>
  );
}
