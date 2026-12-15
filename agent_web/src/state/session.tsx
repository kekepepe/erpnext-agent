import React, { createContext, useContext, useState } from "react";
import type { ActorIdentity } from "../api/client";

export const DEMO_ACTORS: ActorIdentity[] = [
  { operator: "sales_clerk_01", role: "sales_clerk", label: "销售经办 (sales_clerk_01)" },
  { operator: "sales_mgr_01", role: "sales_manager", label: "销售经理 (sales_mgr_01)" },
  { operator: "purch_clerk_01", role: "purchase_clerk", label: "采购经办 (purch_clerk_01)" },
  { operator: "purch_mgr_01", role: "purchase_manager", label: "采购经理 (purch_mgr_01)" },
  { operator: "wh_clerk_01", role: "warehouse_clerk", label: "库存经办 (wh_clerk_01)" },
];

interface SessionContextValue {
  actor: ActorIdentity;
  setActorByOperator: (operator: string) => void;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export const SessionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [actor, setActor] = useState<ActorIdentity>(DEMO_ACTORS[0]);

  const setActorByOperator = (operator: string) => {
    const found = DEMO_ACTORS.find((item) => item.operator === operator);
    if (found) setActor(found);
  };

  return <SessionContext.Provider value={{ actor, setActorByOperator }}>{children}</SessionContext.Provider>;
};

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside SessionProvider");
  return ctx;
}
