import React from "react";
import type { AuthWhoAmI, DocLinkRef, ErpPageContext } from "../types/api";
import { AgentChatWorkspace } from "./agent/AgentChatWorkspace";

interface UnifiedCommandCenterProps {
  authInfo?: AuthWhoAmI | null;
  erpContext?: ErpPageContext | null;
  onRefreshGlobal: () => Promise<void>;
  onPreviewDoc: (ref: DocLinkRef) => void;
}

export const UnifiedCommandCenter: React.FC<UnifiedCommandCenterProps> = ({
  authInfo,
  erpContext,
  onRefreshGlobal,
  onPreviewDoc,
}) => {
  return (
    <main className="agent-v21-main">
      <AgentChatWorkspace
        authInfo={authInfo}
        erpContext={erpContext}
        onPreviewDoc={onPreviewDoc}
        onRefreshGlobal={onRefreshGlobal}
      />
    </main>
  );
};
