import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Descriptions, Drawer, Form, Input, Popconfirm, Select, Space, Switch, Table, Tag, Tooltip, Typography } from "antd";
import { useState } from "react";
import { api, errorMessage, type Connector, type ConnectorTool, type Me } from "../lib/api";
import { ROLE_LABEL } from "../lib/auth";

const APPROVAL: Record<string, { color: string; label: string }> = {
  pending: { color: "gold", label: "승인 대기" },
  approved: { color: "green", label: "승인됨" },
  rejected: { color: "red", label: "반려됨" },
};
const REVIEW: Record<string, { color: string; label: string }> = {
  approved: { color: "green", label: "검토 완료" },
  pending: { color: "gold", label: "검토 대기" },
  rejected: { color: "red", label: "반려" },
};
const TYPE: Record<string, string> = { openapi: "REST API (OpenAPI)", mcp: "MCP 서버" };
const ROLE_OPTIONS = Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label }));
const scope = (c: Connector) => `${c.default_roles?.map((r) => ROLE_LABEL[r] ?? r).join("·") || "모든 역할"} / ${c.default_departments?.join("·") || "모든 부서"}`;

// 커넥터: 사내 시스템(MCP 서버, REST API)을 등록하면 그 기능을 읽어 플랫폼 도구로 만든다.
// 제작자·관리자가 등록을 요청하고, 요청자가 아닌 관리자가 도구 설명을 확인해 승인해야 도구로 등록된다
export function ConnectorsPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const isAdmin = me.role === "admin";
  const canRequest = isAdmin || me.role === "builder";
  const [creating, setCreating] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const list = useQuery({ queryKey: ["connectors"], queryFn: () => api.get<Connector[]>("/connectors") });
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["connectors"] });
    client.invalidateQueries({ queryKey: ["tools"] });
  };
  const toggle = useMutation({
    mutationFn: ({ c, enabled }: { c: Connector; enabled: boolean }) => api.patch<Connector>(`/connectors/${c.id}`, { enabled }),
    onSuccess: (c) => {
      message.success(`${c.display_name}: ${c.enabled ? "사용으로 바꿨습니다" : "중지했습니다. 이 커넥터의 도구가 모든 에이전트에서 빠집니다"}`);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const opened = list.data?.find((c) => c.id === openId) ?? null;

  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          커넥터
        </Typography.Title>
        {canRequest && (
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)} data-testid="new-connector">
            커넥터 등록 요청
          </Button>
        )}
      </Space>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="등록은 두 사람이 합니다"
        description="제작자나 관리자가 등록을 요청하면 플랫폼이 기능 목록을 미리 읽어 둡니다. 요청자가 아닌 관리자가 도구 이름과 설명을 확인하고 승인해야 도구로 등록됩니다. 비밀값(토큰)은 저장하지 않고, 서버 환경변수 이름만 적습니다."
      />
      <AllowedHosts editable={isAdmin} onSaved={refresh} />
      <Table<Connector>
        rowKey="id"
        loading={list.isLoading}
        dataSource={list.data ?? []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        scroll={{ x: 1000 }}
        columns={[
          {
            title: "이름",
            render: (_, c) => (
              <>
                <b>{c.display_name}</b> <Typography.Text type="secondary">{c.name}</Typography.Text>
                <div style={{ color: "#667", fontSize: 12.5 }}>{c.description}</div>
              </>
            ),
          },
          { title: "유형", dataIndex: "type", width: 150, render: (t: string) => TYPE[t] ?? t },
          {
            title: "승인",
            width: 140,
            render: (_, c) => {
              const a = APPROVAL[c.approval_status] ?? { color: "default", label: c.approval_status };
              return (
                <>
                  <Tag color={a.color} data-testid={`connector-approval-${c.name}`}>
                    {a.label}
                  </Tag>
                  <div style={{ color: "#667", fontSize: 12.5 }}>요청 {c.requested_by ?? "-"}</div>
                </>
              );
            },
          },
          {
            title: "연결",
            width: 110,
            render: (_, c) => (
              <Tooltip title={c.status_message ?? `마지막으로 읽은 때 ${c.last_synced_local ?? "-"}`}>
                <Tag color={c.status === "ok" ? "green" : c.status === "error" ? "red" : "default"}>{c.status}</Tag>
              </Tooltip>
            ),
          },
          {
            title: "도구",
            width: 150,
            render: (_, c) => (
              <>
                {c.tools.filter((t) => t.registered).length} / {c.tools.length} 등록
                {c.tools_pending_review > 0 && <Tag color="gold" style={{ marginLeft: 6 }}>검토 대기 {c.tools_pending_review}</Tag>}
              </>
            ),
          },
          { title: "기본 권한", width: 170, render: (_, c) => scope(c) },
          {
            title: "사용",
            width: 70,
            render: (_, c) => <Switch size="small" checked={c.enabled} disabled={!isAdmin} onChange={(enabled) => toggle.mutate({ c, enabled })} />,
          },
          {
            title: "",
            width: 80,
            render: (_, c) => (
              <Button size="small" onClick={() => setOpenId(c.id)} data-testid={`connector-open-${c.name}`}>
                자세히
              </Button>
            ),
          },
        ]}
      />
      {creating && <ConnectorForm onClose={() => setCreating(false)} onSaved={refresh} />}
      {opened && <ConnectorDrawer connector={opened} me={me} onClose={() => setOpenId(null)} onChanged={refresh} />}
    </>
  );
}

// 커넥터가 연결·호출할 수 있는 주소. 목록에서 빼면 이미 등록된 커넥터도 바로 호출이 막힌다
function AllowedHosts({ editable, onSaved }: { editable: boolean; onSaved: () => void }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const hosts = useQuery({ queryKey: ["allowed-hosts"], queryFn: () => api.get<{ hosts: string[] }>("/connectors/allowed-hosts") });
  const [draft, setDraft] = useState<string[] | null>(null);
  const save = useMutation({
    mutationFn: (next: string[]) => api.put<{ hosts: string[] }>("/connectors/allowed-hosts", { hosts: next }),
    onSuccess: () => {
      message.success("허용 주소를 저장했습니다");
      setDraft(null);
      client.invalidateQueries({ queryKey: ["allowed-hosts"] });
      onSaved();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Card size="small" style={{ marginBottom: 12 }} title="허용 주소 목록">
      <Space.Compact style={{ width: "100%" }}>
        <Select
          mode="tags"
          style={{ width: "100%" }}
          disabled={!editable}
          loading={hosts.isLoading}
          value={draft ?? hosts.data?.hosts ?? []}
          onChange={setDraft}
          placeholder="예: 127.0.0.1, *.example.com"
          open={false}
          suffixIcon={null}
        />
        {editable && (
          <Button type="primary" disabled={draft === null} loading={save.isPending} onClick={() => draft && save.mutate(draft)}>
            저장
          </Button>
        )}
      </Space.Compact>
      <Typography.Text type="secondary" style={{ fontSize: 12.5 }}>
        이 호스트로만 커넥터를 등록·호출합니다. <code>*.example.com</code> 은 하위 도메인 전체입니다. {editable ? "입력하고 Enter 로 추가합니다." : "바꾸는 것은 관리자만 할 수 있습니다."}
      </Typography.Text>
    </Card>
  );
}

function ConnectorForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const type = Form.useWatch("type", form);
  const departments = useQuery({ queryKey: ["departments"], queryFn: () => api.get<string[]>("/departments") });
  const save = useMutation({
    mutationFn: (v: Record<string, unknown>) => {
      // 빈 칸은 보내지 않는다 (서버 기본값 사용). 빈 목록 = 제한 없음
      const body = Object.fromEntries(Object.entries(v).filter(([, value]) => value !== "" && value !== undefined && value !== null));
      for (const key of ["default_roles", "default_departments"]) if (Array.isArray(body[key]) && !(body[key] as unknown[]).length) delete body[key];
      return api.post<Connector>("/connectors", body);
    },
    onSuccess: (c) => {
      message.success(`'${c.display_name}' 등록을 요청했습니다. 요청자가 아닌 관리자가 승인하면 도구로 등록됩니다.`);
      onSaved();
      onClose();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Drawer
      open
      size="large"
      title="커넥터 등록 요청"
      onClose={onClose}
      extra={
        <Button type="primary" loading={save.isPending} onClick={() => form.submit()}>
          등록 요청
        </Button>
      }
    >
      <Form form={form} layout="vertical" initialValues={{ type: "openapi", forward_user: true, allow_write: false, default_risk: "medium" }} onFinish={(v) => save.mutate(v)}>
        <Form.Item name="type" label="유형">
          <Select options={Object.entries(TYPE).map(([value, label]) => ({ value, label }))} />
        </Form.Item>
        <Form.Item
          name="name"
          label="이름 (도구 이름 앞에 붙습니다)"
          rules={[{ required: true, pattern: /^[a-z][a-z0-9_]{1,29}$/, message: "영문 소문자로 시작하는 소문자·숫자·_ 2~30자" }]}
          extra="예: access → 도구 이름이 access__list_sites 처럼 됩니다."
        >
          <Input placeholder="access" />
        </Form.Item>
        <Form.Item name="display_name" label="표시 이름" rules={[{ required: true, message: "표시 이름을 입력하세요" }]}>
          <Input maxLength={100} placeholder="출입관리" />
        </Form.Item>
        <Form.Item name="description" label="설명">
          <Input />
        </Form.Item>
        <Form.Item
          name="url"
          label={type === "mcp" ? "MCP 서버 주소 (Streamable HTTP)" : "OpenAPI 명세(JSON) 주소"}
          rules={[{ required: true, pattern: /^https?:\/\/\S+$/, message: "http:// 또는 https:// 로 시작하는 주소" }]}
        >
          <Input placeholder={type === "mcp" ? "http://시스템/mcp" : "http://시스템/openapi.json"} />
        </Form.Item>
        {type === "openapi" && (
          <>
            <Form.Item name="base_url" label="실제 호출 주소" extra="비워 두면 명세에 적힌 주소를 씁니다.">
              <Input />
            </Form.Item>
            <Form.Item name="allow_write" label="쓰기 API(POST·PUT·PATCH·DELETE)도 가져오기" valuePropName="checked" extra="가져온 쓰기 도구는 위험 '높음', 관리자만, 실행 전 사람 승인으로 등록됩니다.">
              <Switch />
            </Form.Item>
          </>
        )}
        <Form.Item name="auth_header" label="인증 헤더 이름" extra="예: Authorization, X-API-Token. 인증이 없으면 비웁니다.">
          <Input />
        </Form.Item>
        <Form.Item name="auth_prefix" label="인증 값 앞에 붙일 글자" extra='예: "Bearer " (끝의 빈칸 포함)'>
          <Input />
        </Form.Item>
        <Form.Item name="secret_env" label="비밀값이 든 서버 환경변수 이름" extra="비밀값 자체는 저장하지 않습니다. 백엔드를 실행하는 서버의 환경변수에 넣어 두세요.">
          <Input placeholder="MOCK_ACCESS_TOKEN" />
        </Form.Item>
        <Form.Item name="forward_user" label="요청자 아이디·부서를 헤더로 전달" valuePropName="checked" extra="X-Forwarded-User / -Department. 누구나 꾸며 보낼 수 있으므로 참고용입니다.">
          <Switch />
        </Form.Item>
        <Form.Item name="identity_secret_env" label="요청자 신원 서명 비밀값의 환경변수 이름" extra="데이터 플랫폼처럼 하위 시스템이 요청자를 확인해 데이터 권한을 판단해야 할 때 적습니다.">
          <Input placeholder="MOCK_DP_IDENTITY_SECRET" />
        </Form.Item>
        <Form.Item name="default_risk" label="새 도구의 기본 위험 등급">
          <Select
            options={[
              { value: "low", label: "낮음" },
              { value: "medium", label: "보통" },
              { value: "high", label: "높음" },
            ]}
          />
        </Form.Item>
        <Form.Item name="default_roles" label="새 도구의 기본 허용 역할" extra="비워 두면 모든 역할. 데이터 플랫폼 커넥터는 비워 둡니다(데이터 권한은 데이터 플랫폼이 판단).">
          <Select mode="multiple" options={ROLE_OPTIONS} />
        </Form.Item>
        <Form.Item name="default_departments" label="새 도구의 기본 허용 부서" extra="비워 두면 모든 부서.">
          <Select mode="tags" options={(departments.data ?? []).map((d) => ({ value: d, label: d }))} />
        </Form.Item>
      </Form>
    </Drawer>
  );
}

function ConnectorDrawer({ connector: c, me, onClose, onChanged }: { connector: Connector; me: Me; onClose: () => void; onChanged: () => void }) {
  const { message } = App.useApp();
  const isAdmin = me.role === "admin";
  const [note, setNote] = useState("");
  const done = (text: string) => () => {
    message.success(text);
    onChanged();
  };
  const fail = (e: unknown) => message.error(errorMessage(e));
  const decide = useMutation({
    mutationFn: (action: "approve" | "reject") => api.post<Connector>(`/connectors/${c.id}/${action}`, { note: note || null }),
    onSuccess: (r) => done(r.approval_status === "approved" ? "승인했습니다. 도구로 등록했습니다." : "반려했습니다.")(),
    onError: fail,
  });
  const sync = useMutation({ mutationFn: () => api.post<Connector>(`/connectors/${c.id}/sync`), onSuccess: (r) => done(`기능 목록을 다시 읽었습니다 (${r.status})`)(), onError: fail });
  const defaults = useMutation({ mutationFn: () => api.post<Connector>(`/connectors/${c.id}/apply-defaults`), onSuccess: done("모든 도구 권한을 커넥터 기본값으로 맞췄습니다"), onError: fail });
  const review = useMutation({
    mutationFn: (body: { approve?: string[]; reject?: string[] }) => api.post<Connector>(`/connectors/${c.id}/tools/review`, body),
    onSuccess: done("도구 검토를 반영했습니다"),
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => api.del(`/connectors/${c.id}`),
    onSuccess: () => {
      done("삭제했습니다. 이 커넥터의 도구와 도구 권한도 지웠습니다.")();
      onClose();
    },
    onError: fail,
  });
  const a = APPROVAL[c.approval_status] ?? { color: "default", label: c.approval_status };
  const pendingTools = c.tools.filter((t) => t.review === "pending").map((t) => t.original_name);
  const mine = c.requested_by === me.username;
  const canDelete = isAdmin || (me.role === "builder" && mine && c.approval_status !== "approved");

  return (
    <Drawer open size="large" title={`${c.display_name} (${c.name})`} onClose={onClose}>
      <Descriptions
        size="small"
        bordered
        column={1}
        style={{ marginBottom: 12 }}
        items={[
          { key: "type", label: "유형", children: TYPE[c.type] ?? c.type },
          { key: "url", label: "주소", children: c.url },
          ...(c.resolved_base_url ? [{ key: "base", label: "호출 주소", children: c.resolved_base_url }] : []),
          {
            key: "auth",
            label: "인증",
            children: c.auth_header ? (
              <>
                헤더 {c.auth_header}, 환경변수 {c.secret_env ?? "-"}{" "}
                {c.secret_configured === false ? <Tag color="red">서버에 환경변수 없음</Tag> : c.secret_configured ? <Tag color="green">설정됨</Tag> : null}
              </>
            ) : (
              "없음"
            ),
          },
          {
            key: "identity",
            label: "요청자 신원",
            children: (
              <>
                {c.forward_user ? "아이디·부서 헤더 전달" : "헤더 전달 안 함"}
                {c.identity_secret_env && (
                  <>
                    {" "}
                    · 서명 토큰({c.identity_secret_env}) {c.identity_configured ? <Tag color="green">설정됨</Tag> : <Tag color="red">서버에 환경변수 없음</Tag>}
                  </>
                )}
              </>
            ),
          },
          { key: "write", label: "쓰기 API", children: c.allow_write ? "가져옴 (관리자만, 실행 전 승인)" : "가져오지 않음 (조회만)" },
          { key: "scope", label: "기본 권한", children: scope(c) },
          {
            key: "approval",
            label: "등록 승인",
            children: (
              <>
                <Tag color={a.color}>{a.label}</Tag> 요청 {c.requested_by ?? "-"}
                {c.approved_by && ` · 결정 ${c.approved_by} (${c.approved_local ?? ""})`}
                {c.review_note && ` · ${c.review_note}`}
              </>
            ),
          },
          { key: "status", label: "연결 상태", children: `${c.status}${c.status_message ? ` — ${c.status_message}` : ""} (마지막으로 읽은 때 ${c.last_synced_local ?? "-"})` },
        ]}
      />

      {isAdmin && c.approval_status === "pending" && (
        <Card size="small" style={{ marginBottom: 12 }} title="등록 승인">
          {mine ? (
            <Alert type="warning" showIcon message="직접 요청한 커넥터는 스스로 승인할 수 없습니다" description="다른 관리자에게 승인을 요청하세요. 반려는 할 수 있습니다." style={{ marginBottom: 8 }} />
          ) : (
            <Typography.Paragraph type="secondary">아래 도구 이름과 설명을 확인하세요. 설명은 AI 에게 그대로 전달됩니다. 승인하면 지금 보이는 도구가 등록됩니다.</Typography.Paragraph>
          )}
          <Space.Compact style={{ width: "100%" }}>
            <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="사유 (선택)" maxLength={500} />
            <Button type="primary" disabled={mine} loading={decide.isPending && decide.variables === "approve"} onClick={() => decide.mutate("approve")} data-testid="connector-approve">
              승인
            </Button>
            <Button danger loading={decide.isPending && decide.variables === "reject"} onClick={() => decide.mutate("reject")}>
              반려
            </Button>
          </Space.Compact>
        </Card>
      )}

      {(isAdmin || canDelete) && (
        <Space wrap style={{ marginBottom: 12 }}>
          {isAdmin && (
            <>
              <Button loading={sync.isPending} onClick={() => sync.mutate()}>
                다시 불러오기 (연결 시험)
              </Button>
              <Popconfirm title="모든 도구 권한을 커넥터 기본값으로 덮어쓸까요?" description="도구별로 따로 바꾼 역할·부서가 사라집니다. 쓰기 도구는 관리자만으로 유지됩니다." onConfirm={() => defaults.mutate()}>
                <Button loading={defaults.isPending}>기본 권한 일괄 적용</Button>
              </Popconfirm>
              {pendingTools.length > 0 && (
                <Button type="primary" ghost loading={review.isPending} onClick={() => review.mutate({ approve: pendingTools })}>
                  검토 대기 도구 {pendingTools.length}개 모두 승인
                </Button>
              )}
            </>
          )}
          {canDelete && (
            <Popconfirm title={`'${c.display_name}' 을(를) 삭제할까요?`} description="이 커넥터의 도구가 모든 에이전트에서 빠지고 도구 권한도 지워집니다." onConfirm={() => remove.mutate()}>
              <Button danger loading={remove.isPending}>
                삭제
              </Button>
            </Popconfirm>
          )}
        </Space>
      )}

      <Table<ConnectorTool>
        rowKey="original_name"
        size="small"
        dataSource={c.tools}
        pagination={false}
        locale={{ emptyText: "읽어 온 기능이 없습니다. 주소가 허용 목록에 있는지, 시스템이 떠 있는지 확인하세요." }}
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
          { title: "API", width: 190, render: (_, t) => (t.method ? `${t.method} ${t.path ?? ""}` : t.original_name) },
          { title: "종류", width: 70, render: (_, t) => (t.read_only ? "조회" : <Tag color="red">변경</Tag>) },
          { title: "등록", width: 70, render: (_, t) => (t.registered ? <Tag color="green">등록</Tag> : <Tag>미등록</Tag>) },
          {
            title: "설명 검토",
            width: 190,
            render: (_, t) => {
              const r = REVIEW[t.review] ?? { color: "default", label: t.review };
              return (
                <Space size={4} wrap>
                  <Tag color={r.color}>{r.label}</Tag>
                  {isAdmin && t.review !== "approved" && (
                    <Button size="small" onClick={() => review.mutate({ approve: [t.original_name] })}>
                      승인
                    </Button>
                  )}
                  {isAdmin && t.review === "pending" && (
                    <Button size="small" danger onClick={() => review.mutate({ reject: [t.original_name] })}>
                      반려
                    </Button>
                  )}
                </Space>
              );
            },
          },
        ]}
      />
    </Drawer>
  );
}
