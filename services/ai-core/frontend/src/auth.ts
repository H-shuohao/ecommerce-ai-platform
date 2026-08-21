const ACCESS_KEY = "xiaolan_access_token";
const REFRESH_KEY = "xiaolan_refresh_token";
const ROLE_KEY = "xiaolan_role";

export const authStore = {
  accessToken: () => sessionStorage.getItem(ACCESS_KEY),
  refreshToken: () => sessionStorage.getItem(REFRESH_KEY),
  role: () => sessionStorage.getItem(ROLE_KEY) || "system_admin",
  save(tokens: { access_token: string; refresh_token: string; role: string }) {
    sessionStorage.setItem(ACCESS_KEY, tokens.access_token);
    sessionStorage.setItem(REFRESH_KEY, tokens.refresh_token);
    sessionStorage.setItem(ROLE_KEY, tokens.role);
  },
  clear() {
    sessionStorage.removeItem(ACCESS_KEY);
    sessionStorage.removeItem(REFRESH_KEY);
    sessionStorage.removeItem(ROLE_KEY);
  },
};

export async function refreshAccessToken(): Promise<boolean> {
  const refreshToken = authStore.refreshToken();
  if (!refreshToken) return false;
  const response = await fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  if (!response.ok) {
    authStore.clear();
    return false;
  }
  authStore.save(await response.json());
  return true;
}
