import { CheckCircleFilled, WarningFilled } from "@ant-design/icons";
import { type AgentEnforcementDto, type EnforcementDto, enforcementWords } from "./agentEnforcementWords";

export type { AgentEnforcementDto };

export function EnforcementLines({ e }: { e: AgentEnforcementDto }) {
  const rows: Array<[string, EnforcementDto]> = [["Case tools only", e.case_tools_only]];
  if (e.scratch_file_tools) rows.push(["Scratch file tools", e.scratch_file_tools]);
  return (
    <>
      {rows.map(([label, item]) => (
        <div key={label} title={item.detail}>
          {item.enforced ? <CheckCircleFilled /> : <WarningFilled />} <strong>{label}:</strong>{" "}
          {enforcementWords(item)}.
        </div>
      ))}
    </>
  );
}
