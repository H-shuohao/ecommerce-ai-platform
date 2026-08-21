import { authStore } from "./auth";
import type { BusinessRole } from "./types";

export function currentRole(): BusinessRole { return authStore.role() as BusinessRole; }
export function isLocalAdminMode(): boolean { return !authStore.accessToken(); }
export function canWriteBusiness(): boolean { return isLocalAdminMode() || ["manager", "operator", "admin"].includes(currentRole()); }
export function canUseContentTools(): boolean { return isLocalAdminMode() || ["manager", "operator", "admin"].includes(currentRole()); }
export function canManageSystem(): boolean { return isLocalAdminMode() || ["system_admin", "admin"].includes(currentRole()); }
