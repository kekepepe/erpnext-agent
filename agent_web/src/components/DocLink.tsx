import React from "react";
import type { DocLinkRef } from "../types/api";

const DOC_ID_SPLIT_RE = /(\b(?:SAL-QTN|SAL-ORD|PUR-ORD|TB|SHP|CU)-[A-Za-z0-9-]+\b)/gi;

export function inferDocTypeFromId(docId: string): string {
  const up = docId.toUpperCase();
  if (up.startsWith("SAL-QTN-")) return "quotation";
  if (up.startsWith("SAL-ORD-")) return "sales_order";
  if (up.startsWith("PUR-ORD-")) return "purchase_order";
  if (up.startsWith("TB-")) return "screenshot_purchase";
  if (up.startsWith("SHP-")) return "shipment";
  if (up.startsWith("CU-")) return "computer_use_artifact";
  return "sales_order";
}

interface DocLinkProps {
  docId: string;
  docType?: string;
  label?: string;
  onPreview: (ref: DocLinkRef) => void;
}

export const DocLink: React.FC<DocLinkProps> = ({ docId, docType, label, onPreview }) => {
  const effType = docType || inferDocTypeFromId(docId);
  return (
    <button
      type="button"
      className="doc-link-btn"
      title={`点击弹窗在线预览单据 ${docId} 的 PDF / Excel / Word / 原件`}
      onClick={(e) => {
        e.stopPropagation();
        onPreview({ docType: effType, docId, label: label || docId });
      }}
    >
      <span aria-hidden="true">📄</span>
      <span>{label || docId}</span>
    </button>
  );
};

interface RichTextWithDocLinksProps {
  text: string;
  onPreview: (ref: DocLinkRef) => void;
}

export const RichTextWithDocLinks: React.FC<RichTextWithDocLinksProps> = ({ text, onPreview }) => {
  const parts = text.split(DOC_ID_SPLIT_RE);
  return (
    <>
      {parts.map((part, idx) => {
        if (/^(?:SAL-QTN|SAL-ORD|PUR-ORD|TB|SHP|CU)-[A-Za-z0-9-]+$/i.test(part)) {
          const cleanId = part.toUpperCase();
          return <DocLink key={`${cleanId}-${idx}`} docId={cleanId} onPreview={onPreview} />;
        }
        return <React.Fragment key={idx}>{part}</React.Fragment>;
      })}
    </>
  );
};
