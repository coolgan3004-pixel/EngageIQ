"use client";

import { createContext, useContext, type ReactNode } from "react";

import type { Me, RoleName } from "@/lib/types";

const RANK: Record<RoleName, number> = { viewer: 1, manager: 2, admin: 3 };

const UserContext = createContext<Me | null>(null);

export function UserProvider({ me, children }: { me: Me | null; children: ReactNode }) {
  return <UserContext.Provider value={me}>{children}</UserContext.Provider>;
}

export function useMe(): Me | null {
  return useContext(UserContext);
}

/** UI hint only - the API enforces every permission itself. */
export function hasRole(me: Me | null, role: RoleName): boolean {
  return !!me?.role && RANK[me.role] >= RANK[role];
}

export function useCan(role: RoleName): boolean {
  return hasRole(useMe(), role);
}
