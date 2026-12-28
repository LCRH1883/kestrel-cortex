import { Alert, Button, Input, Select } from "antd";
import { DOCUMENT_CLASSES } from "./addDocumentOptions";
import type { NewDocumentType } from "./useNewDocumentType";

/** Name a document type the catalogue does not have, and use it. */
export function NewDocumentTypeForm({ fid, newType }: { fid: string; newType: NewDocumentType }) {
  const {
    setShowNewTypeForm, newTypeName, setNewTypeName, newTypeClass, setNewTypeClass, newTypeFormNumber,
    setNewTypeFormNumber, newTypeRuleRef, setNewTypeRuleRef, newTypeAliases, setNewTypeAliases, creatingType,
    newTypeError, resetNewTypeForm, handleCreateDocumentType,
  } = newType;
  return (
    <div className="reg-doctype-inline">
      <div className="reg-doctype-inline-head">
        <span>Create custom document type</span>
        <Button
          size="small"
          type="text"
          onClick={() => {
            resetNewTypeForm();
            setShowNewTypeForm(false);
          }}
        >
          Cancel
        </Button>
      </div>
      {newTypeError && <Alert type="error" showIcon title={newTypeError} />}
      <div className="reg-field">
        <label className="reg-field-label" htmlFor={`${fid}-new-type-name`}>Name</label>
        <Input
          id={`${fid}-new-type-name`}
          size="small"
          value={newTypeName}
          onChange={(e) => setNewTypeName(e.target.value)}
          placeholder="Document type name"
        />
      </div>
      <div className="reg-field">
        <label className="reg-field-label" htmlFor={`${fid}-new-type-class`}>Class</label>
        <Select
          id={`${fid}-new-type-class`}
          size="small"
          value={newTypeClass}
          onChange={setNewTypeClass}
          options={DOCUMENT_CLASSES}
        />
      </div>
      <div className="reg-form-row2">
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-new-type-form`}>Form number (optional)</label>
          <Input
            id={`${fid}-new-type-form`}
            size="small"
            value={newTypeFormNumber}
            onChange={(e) => setNewTypeFormNumber(e.target.value)}
            placeholder="e.g. 33.01"
          />
        </div>
        <div className="reg-field">
          <label className="reg-field-label" htmlFor={`${fid}-new-type-rule`}>Rule reference (optional)</label>
          <Input
            id={`${fid}-new-type-rule`}
            size="small"
            value={newTypeRuleRef}
            onChange={(e) => setNewTypeRuleRef(e.target.value)}
            placeholder="e.g. Rule 7-1"
          />
        </div>
      </div>
      <div className="reg-field">
        <label className="reg-field-label" htmlFor={`${fid}-new-type-aliases`}>Aliases (optional, comma-separated)</label>
        <Input
          id={`${fid}-new-type-aliases`}
          size="small"
          value={newTypeAliases}
          onChange={(e) => setNewTypeAliases(e.target.value)}
          placeholder="Alternate names separated by commas"
        />
      </div>
      <div className="reg-doctype-inline-actions">
        <Button
          size="small"
          type="primary"
          loading={creatingType}
          onClick={handleCreateDocumentType}
        >
          Create &amp; select
        </Button>
      </div>
    </div>
  );
}
