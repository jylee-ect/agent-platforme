import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Form, Input, InputNumber, Modal, Popconfirm, Progress, Select, Space, Switch, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { Json } from "../components/Common";
import {
  api,
  errorMessage,
  type AuditLog,
  type Me,
  type ToolPolicy,
  type Usage,
  type UserFull,
  type UserPermissions,
  type UserToolPermission,
  type UserWithKey,
} from "../lib/api";
import { ROLE_COLOR, ROLE_LABEL } from "../lib/auth";

const ROLE_OPTIONS = Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label }));
const RISK: Record<string, { color: string; label: string }> = { low: { color: "default", label: "낮음" }, medium: { color: "gold", label: "보통" }, high: { color: "red", label: "높음" } };
const limitText = (n: number | null | undefined) => (n == null ? "기본값" : n === 0 ? "무제한" : n.toLocaleString());
const scopeText = (roles: string[] | null, departments: string[] | null) =>
  `${roles?.length ? roles.map((r) => ROLE_LABEL[r] ?? r).join("·") : "모든 역할"} / ${departments?.length ? departments.join("·") : "모든 부서"}`;

// 관리자 화면. 보안 담당자는 같은 화면을 보기만 한다 (바꾸는 버튼과 입력란이 없다. 서버도 403 으로 막는다)
export function AdminPage({ me }: { me: Me }) {
  const canChange = me.role === "admin";
  const [params, setParams] = useSearchParams();
  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        관리자 {!canChange && <Tag color="purple">조회 전용</Tag>}
      </Typography.Title>
      <Tabs
        activeKey={params.get("tab") ?? "users"}
        onChange={(tab) => setParams({ tab })}
        destroyOnHidden
        items={[
          { key: "users", label: "사용자", children: <UsersTab canChange={canChange} /> },
          { key: "permissions", label: "개인별 권한", children: <PermissionsTab canChange={canChange} /> },
          { key: "tools", label: "도구 권한", children: <ToolPoliciesTab canChange={canChange} /> },
          { key: "limits", label: "토큰 한도", children: <LimitsTab canChange={canChange} /> },
          { key: "usage", label: "사용량", children: <UsageTab /> },
          { key: "audit", label: "감사 로그", children: <AuditTab /> },
        ]}
      />
    </>
  );
}

function useUsers() {
  return useQuery({ queryKey: ["users"], queryFn: () => api.get<UserFull[]>("/users") });
}

// API 키는 발급한 때 한 번만 보인다 (서버에는 해시만 남는다)
function KeyModal({ user, onClose }: { user: UserWithKey; onClose: () => void }) {
  return (
    <Modal open title={`${user.username} 의 API 키`} onCancel={onClose} footer={<Button type="primary" onClick={onClose}>키를 옮겨 적었습니다</Button>}>
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="키는 지금만 표시됩니다" description="안전한 방법으로 본인에게 전달하세요. 외부 연동은 X-API-Key 헤더로 보냅니다." />
      <Typography.Text copyable code data-testid="api-key">
        {user.api_key}
      </Typography.Text>
    </Modal>
  );
}

function UsersTab({ canChange }: { canChange: boolean }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const users = useUsers();
  const [editing, setEditing] = useState<UserFull | "new" | null>(null);
  const [issued, setIssued] = useState<UserWithKey | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: ["users"] });
  const rotate = useMutation({
    mutationFn: (u: UserFull) => api.post<UserWithKey>(`/users/${u.id}/rotate-key`),
    onSuccess: setIssued,
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Text type="secondary">
          개별 도구 권한과 토큰 한도는 '개인별 권한' 탭, MCP 사용 허용은 '사용자 (MCP 허용)' 메뉴에서 바꿉니다. 데이터·문서 열람 권한은 데이터 플랫폼에서 관리합니다.
        </Typography.Text>
        {canChange && (
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")} data-testid="new-user">
            사용자 추가
          </Button>
        )}
      </Space>
      <Table<UserFull>
        rowKey="id"
        loading={users.isLoading}
        dataSource={users.data ?? []}
        pagination={{ pageSize: 30, hideOnSinglePage: true }}
        scroll={{ x: 800 }}
        columns={[
          { title: "아이디", dataIndex: "username" },
          { title: "이름", dataIndex: "display_name" },
          { title: "부서", dataIndex: "department" },
          { title: "역할", dataIndex: "role", render: (r: string) => <Tag color={ROLE_COLOR[r]}>{ROLE_LABEL[r] ?? r}</Tag> },
          { title: "일일 토큰 한도", dataIndex: "daily_token_limit", render: (n: number | null) => limitText(n) },
          { title: "상태", dataIndex: "is_active", render: (a: boolean) => (a ? "활성" : <Tag>비활성</Tag>) },
          ...(canChange
            ? [
                {
                  title: "",
                  width: 230,
                  render: (_: unknown, u: UserFull) => (
                    <Space size={4}>
                      <Button size="small" onClick={() => setEditing(u)} data-testid={`edit-user-${u.username}`}>
                        고치기
                      </Button>
                      <Popconfirm title="외부 연동용 API 키를 발급할까요?" description="이 사람의 기존 키와 그 키로 연결한 MCP 연결은 바로 쓸 수 없게 됩니다." onConfirm={() => rotate.mutate(u)}>
                        <Button size="small">API 키 발급·재발급</Button>
                      </Popconfirm>
                    </Space>
                  ),
                },
              ]
            : []),
        ]}
      />
      {editing && (
        <UserForm
          user={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={(created) => {
            refresh();
            if (created) setIssued(created);
          }}
        />
      )}
      {issued && <KeyModal user={issued} onClose={() => setIssued(null)} />}
    </>
  );
}

function UserForm({ user, onClose, onSaved }: { user: UserFull | null; onClose: () => void; onSaved: (created: UserWithKey | null) => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (v: Record<string, unknown>) => (user ? api.patch<UserFull>(`/users/${user.id}`, v) : api.post<UserWithKey>("/users", v)),
    onSuccess: (saved) => {
      message.success(user ? "저장했습니다" : `${saved.username} 을(를) 추가했습니다`);
      onSaved(user ? null : (saved as UserWithKey));
      onClose();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Modal open title={user ? `사용자 고치기: ${user.username}` : "사용자 추가"} okText="저장" cancelText="취소" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form form={form} layout="vertical" initialValues={user ?? { role: "user", display_name: "", department: "" }} onFinish={(v) => save.mutate(v)}>
        {!user && (
          <Form.Item name="username" label="아이디" rules={[{ required: true, pattern: /^[A-Za-z0-9._-]{2,50}$/, message: "영문·숫자·._- 2~50자" }]}>
            <Input />
          </Form.Item>
        )}
        <Form.Item name="display_name" label="이름">
          <Input />
        </Form.Item>
        <Form.Item name="department" label="부서" extra="부서는 도구 권한(허용 부서)과 에이전트 부서 공개에 쓰입니다.">
          <Input />
        </Form.Item>
        <Form.Item name="role" label="역할">
          <Select options={ROLE_OPTIONS} />
        </Form.Item>
        {user && (
          <Form.Item name="is_active" label="활성" valuePropName="checked" extra="퇴사·휴직 때 끄면 바로 사용이 막히고 로그인·MCP 연결도 끊깁니다.">
            <Switch />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

function PermissionsTab({ canChange }: { canChange: boolean }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const users = useUsers();
  const [userId, setUserId] = useState<number | null>(null);
  const [limit, setLimit] = useState<number | null>(null);
  const perms = useQuery({
    queryKey: ["permissions", userId],
    queryFn: () => api.get<UserPermissions>(`/users/${userId}/permissions`),
    enabled: userId !== null,
  });
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["permissions", userId] });
    client.invalidateQueries({ queryKey: ["users"] });
  };
  const override = useMutation({
    mutationFn: ({ tool, effect }: { tool: string; effect: "allow" | "deny" | null }) => api.put<UserToolPermission>(`/users/${userId}/tool-overrides/${encodeURIComponent(tool)}`, { effect }),
    onSuccess: (t) => {
      message.success(`${t.name}: ${t.override === "allow" ? "이 사람에게 허용" : t.override === "deny" ? "이 사람에게 차단" : "규칙대로"}`);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const saveLimit = useMutation({
    mutationFn: (value: number | null) => api.patch<UserFull>(`/users/${userId}`, { daily_token_limit: value }),
    onSuccess: () => {
      message.success("개별 토큰 한도를 저장했습니다");
      setLimit(null);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const p = perms.data;
  return (
    <>
      <Select
        style={{ width: 320, marginBottom: 12 }}
        placeholder="사용자를 고르세요"
        showSearch
        optionFilterProp="label"
        loading={users.isLoading}
        value={userId}
        onChange={(id) => {
          setUserId(id);
          setLimit(null);
        }}
        options={(users.data ?? []).map((u) => ({ value: u.id, label: `${u.username} (${u.display_name || "-"}, ${u.department || "부서 없음"})` }))}
        data-testid="permission-user"
      />
      {perms.isError && <Alert type="error" showIcon message={errorMessage(perms.error)} />}
      {p && (
        <>
          <Card size="small" style={{ marginBottom: 12 }} title="토큰 한도">
            <Space wrap align="center">
              <span>
                오늘 {p.tokens_today.toLocaleString()} / {p.effective_token_limit ? p.effective_token_limit.toLocaleString() : "무제한"}{" "}
                <Tag>{p.token_limit_source === "user" ? "개별 한도" : "전체 기본값"}</Tag>
              </span>
              {canChange && (
                <>
                  <InputNumber min={0} step={10000} style={{ width: 160 }} placeholder="개별 한도" value={limit ?? p.user.daily_token_limit} onChange={setLimit} />
                  <Button type="primary" disabled={limit === null} loading={saveLimit.isPending} onClick={() => saveLimit.mutate(limit)}>
                    저장
                  </Button>
                  <Button disabled={p.user.daily_token_limit === null} onClick={() => saveLimit.mutate(null)}>
                    전체 기본값으로
                  </Button>
                  <Typography.Text type="secondary">0 = 무제한</Typography.Text>
                </>
              )}
            </Space>
          </Card>
          <Typography.Title level={5}>도구</Typography.Title>
          <Typography.Paragraph type="secondary">
            개인 설정(허용·차단)은 역할·부서 규칙보다 먼저 적용됩니다. 도구가 사용 중지면 누구도 쓸 수 없습니다.
          </Typography.Paragraph>
          <Table<UserToolPermission>
            rowKey="name"
            size="small"
            pagination={{ pageSize: 50, hideOnSinglePage: true }}
            dataSource={p.tools}
            scroll={{ x: 800 }}
            columns={[
              {
                title: "도구",
                render: (_, t) => (
                  <>
                    <b>{t.name}</b>
                    <div style={{ color: "#667", fontSize: 12.5 }}>{t.description}</div>
                  </>
                ),
              },
              {
                title: "기본 규칙",
                width: 200,
                render: (_, t) => (t.policy_scope.enabled ? scopeText(t.policy_scope.allowed_roles, t.policy_scope.allowed_departments) : <Tag color="red">사용 중지</Tag>),
              },
              {
                title: "개인 설정",
                width: 150,
                render: (_, t) =>
                  canChange ? (
                    <Select
                      size="small"
                      style={{ width: 130 }}
                      value={t.override ?? "rule"}
                      onChange={(v) => override.mutate({ tool: t.name, effect: v === "rule" ? null : (v as "allow" | "deny") })}
                      options={[
                        { value: "rule", label: "규칙대로" },
                        { value: "allow", label: "허용" },
                        { value: "deny", label: "차단" },
                      ]}
                      data-testid={`override-${t.name}`}
                    />
                  ) : (
                    (t.override && <Tag color={t.override === "allow" ? "green" : "red"}>{t.override === "allow" ? "허용" : "차단"}</Tag>) || "규칙대로"
                  ),
              },
              {
                title: "결과",
                width: 240,
                render: (_, t) => (t.can_use ? <Tag color="green">사용 가능</Tag> : <><Tag color="red">사용 불가</Tag><span style={{ color: "#667", fontSize: 12.5 }}>{t.denial_reason}</span></>),
              },
            ]}
          />
          <Typography.Title level={5} style={{ marginTop: 16 }}>
            볼 수 있는 에이전트 ({p.agents.length}개)
          </Typography.Title>
          <Table
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={p.agents}
            columns={[
              { title: "에이전트", dataIndex: "name" },
              { title: "공개 범위", dataIndex: "visibility", width: 110, render: (v: string) => ({ private: "개인", department: "부서", public: "전체" })[v] ?? v },
              { title: "볼 수 있는 이유", dataIndex: "via", width: 160 },
            ]}
          />
        </>
      )}
    </>
  );
}

function ToolPoliciesTab({ canChange }: { canChange: boolean }) {
  const [editing, setEditing] = useState<ToolPolicy | null>(null);
  const policies = useQuery({ queryKey: ["tool-policies"], queryFn: () => api.get<ToolPolicy[]>("/tool-policies") });
  return (
    <>
      <Typography.Paragraph type="secondary">
        도구는 대화하는 사람의 권한으로 실행됩니다. 권한이 없으면 그 도구를 빼고 답변합니다. 역할·부서를 비우면 제한이 없습니다. '사용 중지'는 모든 사용자를 막습니다(긴급 차단). '실행 전
        승인'이 켜진 도구는 사용자가 내용을 확인하고 승인해야 실행됩니다.
      </Typography.Paragraph>
      <Table<ToolPolicy>
        rowKey="name"
        size="small"
        loading={policies.isLoading}
        dataSource={policies.data ?? []}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        scroll={{ x: 900 }}
        columns={[
          {
            title: "도구",
            render: (_, p) => (
              <>
                <b>{p.name}</b>
                <div style={{ color: "#667", fontSize: 12.5 }}>{p.description}</div>
              </>
            ),
          },
          { title: "출처", dataIndex: "source", width: 110, render: (s: string) => (s === "builtin" ? "내장" : <Tag color="blue">{s}</Tag>) },
          { title: "사용 권한", width: 200, render: (_, p) => scopeText(p.allowed_roles, p.allowed_departments) },
          { title: "상태", dataIndex: "enabled", width: 80, render: (e: boolean) => (e ? "사용" : <Tag color="red">중지</Tag>) },
          { title: "실행 전 승인", dataIndex: "requires_approval", width: 100, render: (r: boolean) => (r ? <Tag color="orange">필요</Tag> : "") },
          { title: "위험", dataIndex: "risk", width: 70, render: (r: string) => <Tag color={RISK[r]?.color}>{RISK[r]?.label ?? r}</Tag> },
          ...(canChange
            ? [
                {
                  title: "",
                  width: 80,
                  render: (_: unknown, p: ToolPolicy) => (
                    <Button size="small" onClick={() => setEditing(p)} data-testid={`edit-tool-${p.name}`}>
                      고치기
                    </Button>
                  ),
                },
              ]
            : []),
        ]}
      />
      {editing && <ToolPolicyForm policy={editing} onClose={() => setEditing(null)} />}
    </>
  );
}

function ToolPolicyForm({ policy, onClose }: { policy: ToolPolicy; onClose: () => void }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [form] = Form.useForm();
  const departments = useQuery({ queryKey: ["departments"], queryFn: () => api.get<string[]>("/departments") });
  const save = useMutation({
    // 빈 목록은 null(제한 없음)로 보낸다
    mutationFn: (v: { enabled: boolean; requires_approval: boolean; allowed_roles: string[]; allowed_departments: string[] }) =>
      api.patch<ToolPolicy>(`/tool-policies/${encodeURIComponent(policy.name)}`, {
        enabled: v.enabled,
        requires_approval: v.requires_approval,
        allowed_roles: v.allowed_roles?.length ? v.allowed_roles : null,
        allowed_departments: v.allowed_departments?.length ? v.allowed_departments : null,
      }),
    onSuccess: () => {
      message.success(`${policy.name} 의 권한을 저장했습니다`);
      client.invalidateQueries({ queryKey: ["tool-policies"] });
      client.invalidateQueries({ queryKey: ["tools"] });
      client.invalidateQueries({ queryKey: ["permissions"] });
      onClose();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Modal open title={`도구 권한: ${policy.name}`} okText="저장" cancelText="취소" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ ...policy, allowed_roles: policy.allowed_roles ?? [], allowed_departments: policy.allowed_departments ?? [] }}
        onFinish={(v) => save.mutate(v)}
      >
        <Form.Item name="enabled" label="사용" valuePropName="checked" extra="끄면 모든 사용자가 이 도구를 쓸 수 없습니다.">
          <Switch />
        </Form.Item>
        <Form.Item
          name="requires_approval"
          label="실행 전 사람 승인 필요"
          valuePropName="checked"
          extra="채팅에서는 사용자가 승인해야 실행됩니다. 스케줄·멀티 에이전트 위임·쓰기 차단 웹훅·MCP 처럼 승인할 사람이 없는 실행에서는 이 도구를 빼고 실행합니다."
        >
          <Switch />
        </Form.Item>
        <Form.Item name="allowed_roles" label="허용 역할 (비우면 모든 역할)">
          <Select mode="multiple" options={ROLE_OPTIONS} />
        </Form.Item>
        <Form.Item name="allowed_departments" label="허용 부서 (비우면 모든 부서)">
          <Select mode="tags" options={(departments.data ?? []).map((d) => ({ value: d, label: d }))} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function UsageTable({ rows, loading, showLimit }: { rows: Usage[]; loading: boolean; showLimit: boolean }) {
  return (
    <Table<Usage>
      rowKey={(r) => String(r.user_id)}
      size="small"
      loading={loading}
      dataSource={rows}
      pagination={{ pageSize: 50, hideOnSinglePage: true }}
      columns={[
        { title: "사용자", dataIndex: "username" },
        { title: "부서", dataIndex: "department" },
        { title: "채팅 요청 수", dataIndex: "requests", width: 120 },
        { title: "토큰", dataIndex: "tokens", width: 120, render: (v: number) => v.toLocaleString() },
        ...(showLimit
          ? [
              { title: "한도", dataIndex: "effective_token_limit" as const, width: 120, render: (v: number | null) => (v ? v.toLocaleString() : "무제한") },
              {
                title: "사용률",
                width: 180,
                render: (_: unknown, r: Usage) =>
                  r.effective_token_limit ? (
                    <Progress percent={Math.min(100, Math.round((r.tokens / r.effective_token_limit) * 100))} size="small" status={r.tokens >= r.effective_token_limit ? "exception" : "normal"} />
                  ) : (
                    "-"
                  ),
              },
            ]
          : []),
      ]}
    />
  );
}

function LimitsTab({ canChange }: { canChange: boolean }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api.get<{ daily_token_limit: number }>("/settings") });
  const today = useQuery({ queryKey: ["usage", 1], queryFn: () => api.get<Usage[]>("/usage?days=1") });
  const [draft, setDraft] = useState<number | null>(null);
  const save = useMutation({
    mutationFn: (value: number) => api.patch("/settings", { daily_token_limit: value }),
    onSuccess: () => {
      message.success("전체 기본 한도를 저장했습니다");
      setDraft(null);
      client.invalidateQueries({ queryKey: ["settings"] });
      client.invalidateQueries({ queryKey: ["usage"] });
      client.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <>
      <Card size="small" style={{ marginBottom: 12 }} title="전체 기본 일일 토큰 한도 (사용자 1명 기준)">
        <Space wrap>
          <InputNumber
            min={0}
            step={10000}
            style={{ width: 180 }}
            disabled={!canChange}
            value={draft ?? settings.data?.daily_token_limit}
            onChange={setDraft}
            formatter={(v) => (v == null ? "" : Number(v).toLocaleString())}
            parser={(v) => Number((v ?? "").replace(/[^\d]/g, ""))}
            data-testid="default-limit"
          />
          {canChange && (
            <Button type="primary" disabled={draft === null} loading={save.isPending} onClick={() => draft !== null && save.mutate(draft)}>
              저장
            </Button>
          )}
          <Typography.Text type="secondary">0 = 무제한</Typography.Text>
        </Space>
        <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>
          사용자별 개별 한도는 '개인별 권한' 탭에서 정합니다. 한도를 넘으면 그날은 채팅과 멀티 에이전트가 막힙니다(429). 토큰에는 채팅과 에이전트 선택 판단이 모두 포함됩니다.
        </Typography.Paragraph>
      </Card>
      <Typography.Title level={5}>오늘 사용 현황</Typography.Title>
      <UsageTable rows={today.data ?? []} loading={today.isLoading} showLimit />
    </>
  );
}

function UsageTab() {
  const [days, setDays] = useState(7);
  const usage = useQuery({ queryKey: ["usage", days], queryFn: () => api.get<Usage[]>(`/usage?days=${days}`) });
  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        기간: 최근 <InputNumber min={1} max={90} value={days} onChange={(v) => setDays(v ?? 1)} /> 일 (1 = 오늘)
      </Space>
      <UsageTable rows={usage.data ?? []} loading={usage.isLoading} showLimit={false} />
    </>
  );
}

const AUDIT_ACTIONS = [
  "chat", "orchestrate", "route", "mcp.call", "schedule.run", "webhook.receive", "webhook.run", "webhook.rejected", "connector.call",
  "tool.blocked", "tool.denied", "tool.approval", "feedback", "file.create", "agent.create", "agent.update", "agent.delete", "agent.tool_denied",
  "tool_policy.update", "tool_override.update", "setting.update", "schedule.create", "schedule.update", "schedule.delete",
  "webhook.create", "webhook.update", "webhook.delete", "webhook.rotate_token", "connector.request", "connector.approve", "connector.reject",
  "connector.tool_review", "connector.allowed_hosts", "connector.update", "connector.delete", "user.create", "user.update", "user.rotate_key",
  "auth.login", "auth.logout", "auth.failed", "authz.denied", "conversation.delete", "system.bootstrap",
];
const OUTCOME: Record<string, string> = { success: "green", denied: "orange", error: "red" };

function AuditTab() {
  const [action, setAction] = useState<string | undefined>();
  const [outcome, setOutcome] = useState<string | undefined>();
  const [limit, setLimit] = useState(100);
  const query = new URLSearchParams({ limit: String(limit), ...(action ? { action } : {}), ...(outcome ? { outcome } : {}) });
  const logs = useQuery({ queryKey: ["audit-logs", action, outcome, limit], queryFn: () => api.get<AuditLog[]>(`/audit-logs?${query}`) });
  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select
          style={{ width: 240 }}
          allowClear
          showSearch
          placeholder="동작 (전체)"
          value={action}
          onChange={setAction}
          options={AUDIT_ACTIONS.map((a) => ({ value: a, label: a }))}
          data-testid="audit-action"
        />
        <Select
          style={{ width: 140 }}
          allowClear
          placeholder="결과 (전체)"
          value={outcome}
          onChange={setOutcome}
          options={Object.keys(OUTCOME).map((o) => ({ value: o, label: o }))}
        />
        <span>
          건수 <InputNumber min={10} max={1000} step={50} value={limit} onChange={(v) => setLimit(v ?? 100)} />
        </span>
        <Button onClick={() => logs.refetch()} loading={logs.isFetching}>
          새로 고침
        </Button>
      </Space>
      <Typography.Paragraph type="secondary">감사 로그에는 대화 본문과 원본 개인정보를 남기지 않습니다. 줄을 펼치면 상세 기록이 나옵니다.</Typography.Paragraph>
      <Table<AuditLog>
        rowKey="id"
        size="small"
        loading={logs.isLoading}
        dataSource={logs.data ?? []}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        scroll={{ x: 900 }}
        expandable={{ rowExpandable: (l) => !!l.detail, expandedRowRender: (l) => <Json value={l.detail} /> }}
        columns={[
          { title: "때", dataIndex: "created_at", width: 170, render: (t: string) => new Date(t.endsWith("Z") || t.includes("+") ? t : `${t}Z`).toLocaleString("ko-KR") },
          { title: "사용자", dataIndex: "username", width: 110 },
          { title: "동작", dataIndex: "action", width: 170 },
          { title: "결과", dataIndex: "outcome", width: 90, render: (o: string) => <Tag color={OUTCOME[o]}>{o}</Tag> },
          { title: "대상", render: (_, l) => [l.target_type, l.target_id].filter(Boolean).join(":") },
          { title: "토큰", dataIndex: "tokens", width: 90, render: (t: number | null) => t?.toLocaleString() ?? "" },
          { title: "IP", dataIndex: "client_ip", width: 120 },
        ]}
      />
    </>
  );
}
