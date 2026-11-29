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

export type Role = "admin" | "security" | "builder" | "user";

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

// ---------- 에이전트 채팅 · 멀티 에이전트 ----------

export interface Conversation {
  id: number;
  agent_id: number;
  title: string;
  source: string | null;
  created_at: string;
}

export interface ToolCall {
  id: string;
  function: { name: string; arguments: string };
}

export interface Message {
  id: number;
  role: "user" | "assistant" | "tool" | "system";
  content: string | null;
  tool_calls: ToolCall[] | null;
  tool_call_id: string | null;
  run_id: number | null;
}

export interface FileRef {
  id: number;
  filename: string;
  kind: string;
}

export interface Approval {
  id: number;
  conversation_id: number;
  tool: string;
  arguments: Record<string, unknown>;
  status: string;
  result_preview: string | null;
}

export interface ChatResult {
  reply: string;
  usage: { prompt_tokens?: number; completion_tokens?: number };
  pii_masked: Record<string, number>;
  blocked_tools: { tool: string; reason: string }[];
  run_id: number | null;
  status: "success" | "awaiting_approval" | string;
  pending_approvals: Approval[];
  files: FileRef[];
}

export interface ApprovalResult {
  approval: Approval;
  remaining: Approval[];
  chat: ChatResult | null;
}

// 스트림(SSE) 이벤트. 시작 뒤의 오류는 type=error 로 온다
export type ChatEvent =
  | { type: "start"; run_id: number; conversation_id: number }
  | { type: "delta"; text: string }
  | { type: "tool_start"; tool: string }
  | { type: "tool_end"; tool: string; outcome: string; elapsed_ms: number }
  | { type: "approval_required"; approvals: Approval[] }
  | ({ type: "done" } & ChatResult)
  | { type: "error"; status: number; detail: string };

export interface RunTrace extends Trace {
  user: string | null;
  model: string | null;
  started_local: string;
  rating: number | null;
  feedback_comment: string | null;
  is_mine: boolean;
}

export interface OrchStep {
  id: number;
  turn: number;
  agent_id: number | null;
  agent_name: string | null;
  task: string;
  status: string;
  conversation_id: number | null;
  run_id: number | null;
  reply: string | null;
  tools_called: string[];
  blocked_tools: string[];
  tokens: number;
  elapsed_ms: number;
  error: string | null;
}

export interface OrchResult {
  orchestration_id: number;
  turn: number;
  run_id: number | null;
  files: FileRef[];
  answer: string;
  steps: OrchStep[];
  usage: { orchestrator_tokens: number; agent_tokens: number; total_tokens: number };
  pii_masked: Record<string, number>;
}

export type OrchEvent =
  | { type: "start"; orchestration_id: number; turn: number; run_id: number }
  | { type: "delta"; text: string }
  | { type: "tool_start"; tool: string }
  | { type: "tool_end"; tool: string; outcome: string; elapsed_ms: number }
  | { type: "step_start"; step: OrchStep }
  | { type: "step_done"; step: OrchStep }
  | ({ type: "done" } & OrchResult)
  | { type: "error"; status: number; detail: string };

export interface Orchestration {
  id: number;
  title: string;
  source: string;
  status: string;
  tokens: number;
  created_local: string;
  updated_local: string;
}

export interface OrchTurn {
  turn: number;
  run_id: number | null;
  rating: number | null;
  files: FileRef[];
  request: string;
  answer: string | null;
  steps: OrchStep[];
}

export interface OrchDetail extends Orchestration {
  turns: OrchTurn[];
}

// ---------- 스케줄 · 웹훅 ----------

export interface Schedule {
  id: number;
  owner: string;
  is_mine: boolean;
  name: string;
  prompt: string | null;
  agent_id: number | null;
  agent_name: string | null;
  schedule_type: "once" | "interval" | "daily";
  rule: string;
  enabled: boolean;
  next_run_local: string | null;
  last_run_local: string | null;
  last_status: string | null;
}

export interface ScheduleRun {
  id: number;
  trigger: string;
  started_local: string;
  finished_local: string | null;
  status: string;
  agent_id: number | null;
  agent_name: string | null;
  tokens: number | null;
  error: string | null;
  conversation_id: number | null;
  orchestration_id: number | null;
  reply_preview: string | null;
}

export interface Webhook {
  id: number;
  owner: string;
  is_mine: boolean;
  name: string;
  description: string;
  agent_id: number | null;
  agent_name: string | null;
  prompt_template: string | null;
  path: string;
  token_hint: string;
  max_per_minute: number;
  enabled: boolean;
  block_write_tools: boolean;
  last_event_local: string | null;
  created_local: string;
}

export interface WebhookWithToken extends Webhook {
  token: string;
}

export interface WebhookEvent {
  id: number;
  trigger: string;
  received_local: string;
  finished_local: string | null;
  status: string;
  payload_bytes: number;
  payload_keys: string[];
  client_ip: string | null;
  agents: string[];
  tokens: number | null;
  error: string | null;
  orchestration_id: number | null;
  conversation_id: number | null;
  reply_preview: string | null;
}

// ---------- 커넥터 ----------

export interface ConnectorTool {
  name: string;
  original_name: string;
  description: string;
  method: string | null;
  path: string | null;
  read_only: boolean;
  registered: boolean;
  review: "approved" | "pending" | "rejected" | string;
}

export interface Connector {
  id: number;
  name: string;
  display_name: string;
  description: string;
  type: "mcp" | "openapi";
  url: string;
  base_url: string | null;
  auth_header: string | null;
  auth_prefix: string | null;
  secret_env: string | null;
  forward_user: boolean;
  identity_secret_env: string | null;
  allow_write: boolean;
  default_risk: string;
  default_roles: Role[] | null;
  default_departments: string[] | null;
  enabled: boolean;
  approval_status: "pending" | "approved" | "rejected" | string;
  requested_by: string | null;
  approved_by: string | null;
  approved_local: string | null;
  review_note: string | null;
  tools_pending_review: number;
  resolved_base_url: string | null;
  secret_configured: boolean | null;
  identity_configured: boolean | null;
  status: string;
  status_message: string | null;
  last_synced_local: string | null;
  tools: ConnectorTool[];
  created_by: string | null;
}

// ---------- 관리 (사용자 · 권한 · 한도 · 감사 · 대시보드) ----------

export interface UserFull extends UserRow {
  clearance: string;
  daily_token_limit: number | null;
  created_at: string;
}

export interface UserWithKey extends UserFull {
  api_key: string;
}

export interface ToolPolicy {
  name: string;
  description: string;
  source: string;
  risk: string;
  allowed_roles: Role[] | null;
  allowed_departments: string[] | null;
  enabled: boolean;
  requires_approval: boolean;
}

export interface Usage {
  user_id: number | null;
  username: string | null;
  department: string | null;
  requests: number;
  tokens: number;
  effective_token_limit: number | null;
}

export interface AuditLog {
  id: number;
  created_at: string;
  username: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  outcome: string;
  tokens: number | null;
  detail: Record<string, unknown> | null;
  client_ip: string | null;
}

export interface UserToolPermission {
  name: string;
  description: string;
  policy_scope: { allowed_roles: string[] | null; allowed_departments: string[] | null; enabled: boolean };
  override: "allow" | "deny" | null;
  can_use: boolean;
  denial_reason: string | null;
}

export interface UserPermissions {
  user: UserFull;
  tokens_today: number;
  effective_token_limit: number;
  token_limit_source: string;
  tools: UserToolPermission[];
  agents: { id: number; name: string; visibility: string; via: string }[];
}

export interface Feedback {
  run_id: number;
  kind: string;
  user: string | null;
  agent_name: string | null;
  rating: number;
  comment: string | null;
  feedback_local: string;
}

export interface Dashboard {
  days: number;
  kpis: Record<string, number>;
  feedback_by_agent: { agent: string; up: number; down: number }[];
  daily: { date: string; chats: number; tokens: number; routes: number; denied: number; errors: number }[];
  by_department: { department: string; tokens: number; chats: number }[];
  top_agents: { agent_id: number | null; name: string; tokens: number; chats: number }[];
  top_users: { username: string; department: string; tokens: number; chats: number; tokens_today: number }[];
  denied_by_action: { action: string; count: number }[];
  routing: { agent: string; count: number }[];
  near_limit: { username: string; department: string; tokens_today: number; limit: number }[];
  recent_errors: { time: string; username: string | null; action: string; error: string }[];
}
