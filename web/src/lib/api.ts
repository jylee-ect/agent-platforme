// 백엔드 호출. 화면과 API 가 같은 출처라서 브라우저가 세션 쿠키를 자동으로 붙인다 (화면 코드는 쿠키 값을 읽을 수 없다).

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

// 백엔드 오류의 detail 은 문자열이거나(일반) 배열이다(입력 검증 422)
function detailText(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d))).join(", ");
  }
  return fallback;
}

export async function errorFrom(resp: Response): Promise<ApiError> {
  let detail: unknown;
  try {
    detail = (await resp.json()).detail;
  } catch {
    detail = undefined;
  }
  return new ApiError(detailText(detail, `요청이 실패했습니다 (${resp.status})`), resp.status);
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const resp = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!resp.ok) throw await errorFrom(resp);
  return resp.status === 204 ? (undefined as T) : ((await resp.json()) as T);
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T = void>(path: string) => request<T>("DELETE", path),
};

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// ---------- 응답 형식 (백엔드 schemas.py 와 맞춘다) ----------

export type Role = "admin" | "builder" | "user";

export interface Health {
  auth_mode: "mock" | "api_key";
  mcp: { enabled: boolean; url: string };
  mock_data_platform_url: string | null;
}

export interface Persona {
  username: string;
  display_name: string;
  department: string;
  role: Role;
  mcp_allowed: boolean;
}

export interface Me {
  id: number;
  username: string;
  display_name: string;
  department: string;
  role: Role;
  mcp_allowed: boolean;
  tokens_today: number;
  effective_token_limit: number;
}

export interface UserRow {
  id: number;
  username: string;
  display_name: string;
  department: string;
  role: Role;
  is_active: boolean;
  mcp_allowed: boolean;
}

export type McpStatus = "none" | "pending" | "approved" | "rejected";

export interface Agent {
  id: number;
  name: string;
  description: string;
  system_prompt: string;
  model: string;
  tools: string[];
  visibility: "private" | "department" | "public";
  shared_users: string[];
  doc_collections: string[];
  owner: string | null;
  can_edit: boolean;
  mcp_status: McpStatus;
  mcp_published: boolean;
  mcp_requested_by: string | null;
  mcp_decided_by: string | null;
  mcp_decided_at: string | null;
  mcp_note: string | null;
}

export interface ToolInfo {
  name: string;
  description: string;
  source: string;
  risk: string;
  requires_approval: boolean;
  can_use: boolean;
  can_attach: boolean;
  denial_reason: string | null;
}

export interface DocCollection {
  id: string;
  name: string;
  description: string;
}

export interface DirectoryEntry {
  username: string;
  display_name: string;
  department: string;
}

export interface McpConnection {
  id: string;
  user_id: number;
  username: string | null;
  client_id: string;
  client_name: string | null;
  connected_at: string | null;
  expires_at: string;
}

export interface McpTool {
  name: string;
  title: string | null;
  description: string | null;
  input_schema: { properties?: Record<string, { type?: string; anyOf?: { type?: string }[]; title?: string }>; required?: string[] };
}

export interface TraceEvent {
  kind: "llm" | "tool" | "delegate" | "approval" | string;
  round?: number;
  elapsed_ms?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  tool_calls?: string[];
  tool?: string;
  arguments?: unknown;
  outcome?: string;
  result_preview?: string;
  agent_name?: string;
  task?: string;
  status?: string;
  tokens?: number;
}

export interface Trace {
  id: number;
  kind: "chat" | "orchestrate";
  source: string | null;
  agent_name: string | null;
  status: string;
  elapsed_ms: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  error: string | null;
  events: TraceEvent[];
}

export interface CallResult {
  tool: string;
  arguments: Record<string, unknown>;
  is_error: boolean;
  text: string;
  raw: unknown;
  elapsed_ms: number;
  traces: Trace[];
}
