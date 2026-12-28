import { PlusOutlined } from "@caseorg/ui/icons";
import { Button, Select } from "antd";
import { NewDocumentTypeForm } from "./NewDocumentTypeForm";
import type { DocumentTypeOption } from "./types";
import type { useDocumentTypeOptions } from "./useDocumentTypeOptions";
import type { NewDocumentType } from "./useNewDocumentType";

interface Props {
  fid: string;
  docTypeCode: string;
  selectedType: DocumentTypeOption | undefined;
  types: ReturnType<typeof useDocumentTypeOptions>;
  newType: NewDocumentType;
  onChoose: (code: string) => void;
}

/** Choose the document type from the catalogue, or add one. */
export function DocumentTypeField({ fid, docTypeCode, selectedType, types, newType, onChoose }: Props) {
  const { typeSearch, setTypeSearch, typeOptions, searchedTypeOptions } = types;
  const { showNewTypeForm, setShowNewTypeForm, setNewTypeError } = newType;
  return (
    <div className="reg-field">
      <label className="reg-field-label" htmlFor={`${fid}-type`}>Document type (BC Supreme Court 8-class catalogue)</label>
      <div className="reg-doctype-row">
        <Select<string, { value?: string; label: string; options?: { value: string; label: string }[] }>
          id={`${fid}-type`}
          style={{ flex: 1, minWidth: 0 }}
          showSearch
          // While searching, drop the selected value: antd keeps the active option on the
          // selected one, so Enter would re-pick it instead of the best-ranked match.
          value={typeSearch ? undefined : docTypeCode}
          onChange={onChoose}
          options={searchedTypeOptions ?? typeOptions}
          searchValue={typeSearch}
          classNames={{ popup: { root: "reg-doctype-popup" } }}
          onSearch={(text) => {
            setTypeSearch(text);
            // The list keeps the scroll offset of the grouped catalogue; show the best match.
            requestAnimationFrame(() =>
              document.querySelector(".reg-doctype-popup .ant-select-dropdown-list-holder")?.scrollTo(0, 0),
            );
          }}
          onBlur={() => setTypeSearch("")}
          filterOption={false}
        />
        <Button
          size="small"
          icon={<PlusOutlined />}
          onClick={() => {
            setNewTypeError(null);
            setShowNewTypeForm((v) => !v);
          }}
        >
          New document type
        </Button>
      </div>
      {selectedType && (
        <span className="muted" style={{ fontSize: 12 }}>
          Class {selectedType.home_class}: {selectedType.home_class_label}
          {selectedType.form_number ? ` · Form ${selectedType.form_number}` : ""}
          {selectedType.is_custom ? " · Custom" : ""}
        </span>
      )}
      {showNewTypeForm && (
        <NewDocumentTypeForm fid={fid} newType={newType} />
      )}
    </div>
  );
}
