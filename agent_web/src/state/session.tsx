import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { ActorIdentity } from "../api/client";

export const DEMO_ACTORS: ActorIdentity[] = [
  { operator: "sales_clerk_01", role: "sales_clerk", label: "销售经办（销售专员1）" },
  { operator: "sales_mgr_01", role: "sales_manager", label: "销售经理（销售经理1）" },
  { operator: "purch_clerk_01", role: "purchase_clerk", label: "采购经办（采购专员1）" },
  { operator: "purch_mgr_01", role: "purchase_manager", label: "采购经理（采购经理1）" },
  { operator: "wh_clerk_01", role: "warehouse_clerk", label: "库存经办（仓管专员1）" },
  { operator: "director_01", role: "director", label: "业务负责人（管理员）" },
  {
    operator: "multi_sales_wh_01",
    role: "sales_clerk",
    roles: ["sales_clerk", "warehouse_clerk"],
    label: "复合岗位（销售+仓管）",
  },
  {
    operator: "unmapped_user_01",
    role: "unmapped",
    roles: [],
    label: "未映射账号（无业务权限）",
  },
];

const SESSION_STORAGE_PREFIX = "erp_v21_active_session:";

function storageKeyForOperator(operator: string): string {
  return `${SESSION_STORAGE_PREFIX}${operator || "default"}`;
}

function readStoredSessionId(operator: string): string | null {
  if (typeof window === "undefined") return null;
  try {
    const val = window.localStorage.getItem(storageKeyForOperator(operator));
    return val && val.trim() ? val.trim() : null;
  } catch {
    return null;
  }
}

function writeStoredSessionId(operator: string, sessionId: string | null): void {
  if (typeof window === "undefined") return;
  try {
    const key = storageKeyForOperator(operator);
    if (sessionId && sessionId.trim()) {
      window.localStorage.setItem(key, sessionId.trim());
    } else {
      window.localStorage.removeItem(key);
    }
  } catch {
    // Ignore storage quota or restricted iframe errors
  }
}

interface SessionContextValue {
  actor: ActorIdentity;
  setActorByOperator: (operator: string) => void;
  activeAgentSessionId: string | null;
  setActiveAgentSessionId: (sessionId: string | null, opts?: { broadcast?: boolean; operatorOverride?: string }) => void;
  syncSessionOperatorKey: (operator: string) => void;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export const SessionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [actor, setActor] = useState<ActorIdentity>(DEMO_ACTORS[0]);
  const [sessionOwnerKey, setSessionOwnerKey] = useState<string>(DEMO_ACTORS[0].operator);
  const [activeAgentSessionId, setActiveAgentSessionIdState] = useState<string | null>(() =>
    readStoredSessionId(DEMO_ACTORS[0].operator),
  );

  const setActorByOperator = useCallback((operator: string) => {
    const found = DEMO_ACTORS.find((item) => item.operator === operator);
    if (found) {
      setActor(found);
      setSessionOwnerKey(found.operator);
      setActiveAgentSessionIdState(readStoredSessionId(found.operator));
    }
  }, []);

  const syncSessionOperatorKey = useCallback((operator: string) => {
    const clean = (operator || "").trim();
    if (!clean) return;
    setSessionOwnerKey((prev) => {
      if (prev === clean) return prev;
      setActiveAgentSessionIdState(readStoredSessionId(clean));
      return clean;
    });
  }, []);

  const setActiveAgentSessionId = useCallback(
    (sessionId: string | null, opts?: { broadcast?: boolean; operatorOverride?: string }) => {
      const owner = opts?.operatorOverride || sessionOwnerKey;
      const clean = sessionId && sessionId.trim() ? sessionId.trim() : null;
      setActiveAgentSessionIdState(clean);
      writeStoredSessionId(owner, clean);
      if (opts?.broadcast !== false && typeof window !== "undefined") {
        try {
          if (window.parent && window.parent !== window) {
            window.parent.postMessage(
              { type: "erp:session_sync", operator: owner, sessionId: clean },
              window.location.origin,
            );
          }
        } catch {
          // Ignore cross-origin standalone errors
        }
      }
    },
    [sessionOwnerKey],
  );

  // Sync activeAgentSessionId across tabs and embedded host via localStorage storage events & postMessage
  useEffect(() => {
    if (typeof window === "undefined") return;
    const expectedKey = storageKeyForOperator(sessionOwnerKey);

    const onStorage = (evt: StorageEvent) => {
      if (evt.key !== expectedKey) return;
      const next = evt.newValue && evt.newValue.trim() ? evt.newValue.trim() : null;
      setActiveAgentSessionIdState((prev) => (prev === next ? prev : next));
    };

    const onMessage = (evt: MessageEvent) => {
      if (evt.origin !== window.location.origin) return;
      if (!evt.data || evt.data.type !== "erp:session_sync") return;
      const msgOp = typeof evt.data.operator === "string" ? evt.data.operator : "";
      if (msgOp && msgOp !== sessionOwnerKey) return;
      const rawSid = typeof evt.data.sessionId === "string" ? evt.data.sessionId.trim() : "";
      if (!rawSid && evt.data.clear !== true) return;
      const next = rawSid || null;
      setActiveAgentSessionIdState((prev) => (prev === next ? prev : next));
      writeStoredSessionId(sessionOwnerKey, next);
    };

    window.addEventListener("storage", onStorage);
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("message", onMessage);
    };
  }, [sessionOwnerKey]);

  return (
    <SessionContext.Provider
      value={{
        actor,
        setActorByOperator,
        activeAgentSessionId,
        setActiveAgentSessionId,
        syncSessionOperatorKey,
      }}
    >
      {children}
    </SessionContext.Provider>
  );
};

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside SessionProvider");
  return ctx;
}
