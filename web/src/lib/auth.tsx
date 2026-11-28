import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, type Health, type Me } from "./api";

export const ROLE_LABEL: Record<string, string> = { admin: "관리자", builder: "제작자", user: "사용자" };
export const ROLE_COLOR: Record<string, string> = { admin: "red", builder: "blue", user: "default" };

export function useHealth() {
  return useQuery({ queryKey: ["health"], queryFn: () => api.get<Health>("/health"), staleTime: Infinity });
}

// 로그인 상태 = /me 가 성공하는가. 401 이면 로그인 화면을 보여 준다 (쿠키는 화면 코드가 읽을 수 없으므로 서버에 물어본다)
export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api.get<Me>("/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 30_000,
  });
}

export function useSession() {
  const client = useQueryClient();
  // 사용자가 바뀌면 이전 사용자의 화면 데이터를 지운다 (로그인 상태와 서버 설정만 남긴다)
  const dropOthers = () => client.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" && q.queryKey[0] !== "health" });
  return {
    async login(body: { username?: string; api_key?: string }) {
      const me = await api.post<Me>("/auth/login", body);
      dropOthers();
      client.setQueryData(["me"], me);
    },
    async logout() {
      await api.post("/auth/logout");
      client.setQueryData(["me"], null);
      dropOthers();
    },
  };
}
