import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { createDocumentType } from "./api";
import type { DocumentTypeItem, DocumentTypeOption } from "./types";

/** The "New document type" form: what is typed in it, and creating the type. */
export function useNewDocumentType(
  queryClient: ReturnType<typeof useQueryClient>,
  setDocTypeCode: (code: string) => void,
  onDocumentTypeCreated?: (docType: DocumentTypeItem) => void,
) {
  const [addedTypes, setAddedTypes] = useState<DocumentTypeItem[]>([]);
  const [showNewTypeForm, setShowNewTypeForm] = useState(false);
  const [newTypeName, setNewTypeName] = useState("");
  const [newTypeClass, setNewTypeClass] = useState("pleadings");
  const [newTypeFormNumber, setNewTypeFormNumber] = useState("");
  const [newTypeRuleRef, setNewTypeRuleRef] = useState("");
  const [newTypeAliases, setNewTypeAliases] = useState("");
  const [creatingType, setCreatingType] = useState(false);
  const [newTypeError, setNewTypeError] = useState<string | null>(null);

  function resetNewTypeForm() {
    setNewTypeName("");
    setNewTypeClass("pleadings");
    setNewTypeFormNumber("");
    setNewTypeRuleRef("");
    setNewTypeAliases("");
    setNewTypeError(null);
  }

  async function handleCreateDocumentType() {
    const trimmedName = newTypeName.trim();
    if (!trimmedName) {
      setNewTypeError("Enter a document type name.");
      return;
    }
    setNewTypeError(null);
    setCreatingType(true);
    try {
      const aliases = newTypeAliases
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
      const created = await createDocumentType({
        name: trimmedName,
        doc_class: newTypeClass,
        form_number: newTypeFormNumber.trim() || undefined,
        rule_reference: newTypeRuleRef.trim() || undefined,
        aliases: aliases.length ? aliases : undefined,
      });
      setAddedTypes((prev) => [...prev.filter((item) => item.code !== created.code), created]);
      queryClient.setQueryData<DocumentTypeOption[]>(["document-types"], (prev) => {
        if (!prev) return [created];
        return prev.some((item) => item.code === created.code)
          ? prev.map((item) => (item.code === created.code ? created : item))
          : [...prev, created];
      });
      onDocumentTypeCreated?.(created);
      setDocTypeCode(created.code);
      resetNewTypeForm();
      setShowNewTypeForm(false);
    } catch (e) {
      setNewTypeError((e as Error).message);
    } finally {
      setCreatingType(false);
    }
  }

  return {
    addedTypes, showNewTypeForm, setShowNewTypeForm, newTypeName, setNewTypeName, newTypeClass, setNewTypeClass,
    newTypeFormNumber, setNewTypeFormNumber, newTypeRuleRef, setNewTypeRuleRef, newTypeAliases, setNewTypeAliases,
    creatingType, newTypeError, setNewTypeError, resetNewTypeForm, handleCreateDocumentType,
  };
}

export type NewDocumentType = ReturnType<typeof useNewDocumentType>;
