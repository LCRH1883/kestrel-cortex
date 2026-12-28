import { ArrowLeftOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useNavigate } from "react-router-dom";

/** ← All: back to the list with its tabs and filters. */
export function BackToList({ code }: { code: string }) {
  const navigate = useNavigate();
  return (
    <Button type="text" size="small" icon={<ArrowLeftOutlined aria-hidden />} aria-label="All correspondence"
      title="All correspondence: tabs and filters" onClick={() => navigate(`/c/${code}/correspondence`)}>All</Button>
  );
}
