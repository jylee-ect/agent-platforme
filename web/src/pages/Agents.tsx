import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Form, Input, Popconfirm, Select, Space, Switch, Table, Tag, Tooltip, Typography } from "antd";
import { useState } from "react";
import { McpTag } from "../components/Common";
import { api, errorMessage, type Agent, type DirectoryEntry, type DocCollection, type Me, type ToolInfo } from "../lib/api";

const VISIBILITY: Record<string, string> = { private: "개인", department: "부서", public: "전체" };

export function AgentsPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [mine, setMine] = useState(false);
  const [editing, setEditing] = useState<Agent | "new" | null>(null);
  const canCreate = me.role === "admin" || me.role === "builder";
  const agents = useQuery({ queryKey: ["agents", { mine }], queryFn: () => api.get<Agent[]>(`/agents${mine ? "?mine=true" : ""}`) });

  const refresh = () => client.invalidateQueries({ queryKey: ["agents"] });
  const act = useMutation({
    mutationFn: ({ agent, action }: { agent: Agent; action: "request" | "unpublish" | "delete" }) =>
      action === "delete" ? api.del(`/agents/${agent.id}`) : api.post(`/agents/${agent.id}/mcp/${action}`),
    onSuccess: (_, { action }) => {
      message.success(action === "request" ? "MCP 공개를 요청했습니다. 다른 관리자가 승인하면 MCP 로 나갑니다." : action === "delete" ? "삭제했습니다" : "MCP 공개를 껐습니다");
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          에이전트
        </Typography.Title>
        <Space>
          <span>
            내 것만 <Switch checked={mine} onChange={setMine} size="small" />
          </span>
          {canCreate && (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>
              에이전트 만들기
            </Button>
          )}
        </Space>
      </Space>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="공개 범위와 MCP 공개는 따로입니다"
        description="공개 범위는 플랫폼 안에서 누가 이 에이전트를 볼 수 있는지이고, MCP 공개는 이 에이전트를 외부 AI 클라이언트(Claude 등)로 내보낼지입니다. MCP 공개는 소유자가 요청하고, 요청자가 아닌 관리자가 승인해야 켜집니다."
      />
      <Table<Agent>
        rowKey="id"
        loading={agents.isLoading}
        dataSource={agents.data ?? []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        scroll={{ x: 900 }}
        columns={[
          {
            title: "이름",
            dataIndex: "name",
            render: (name: string, a) => (
              <>
                <b>{name}</b>
                <div style={{ color: "#667", fontSize: 12.5 }}>{a.description}</div>
              </>
            ),
          },
          { title: "소유자", dataIndex: "owner", width: 100 },
          { title: "공개 범위", dataIndex: "visibility", width: 90, render: (v: string) => VISIBILITY[v] ?? v },
          { title: "MCP", width: 110, render: (_, a) => <McpTag agent={a} /> },
          {
            title: "도구",
            dataIndex: "tools",
            width: 220,
            render: (tools: string[]) => (tools.length ? tools.map((t) => <Tag key={t}>{t}</Tag>) : <Typography.Text type="secondary">없음</Typography.Text>),
          },
          {
            title: "",
            width: 250,
            render: (_, a) =>
              a.can_edit ? (
                <Space wrap size={4}>
                  <Button size="small" onClick={() => setEditing(a)}>
                    고치기
                  </Button>
                  {a.mcp_status === "none" || a.mcp_status === "rejected" ? (
                    <Button size="small" type="primary" ghost onClick={() => act.mutate({ agent: a, action: "request" })}>
                      MCP 공개 요청
                    </Button>
                  ) : (
                    <Popconfirm
                      title={a.mcp_status === "pending" ? "요청을 취소할까요?" : "MCP 공개를 끌까요?"}
                      description={a.mcp_status === "approved" ? "끄면 바로 MCP 에서 사라집니다. 다시 켜려면 승인을 새로 받아야 합니다." : undefined}
                      onConfirm={() => act.mutate({ agent: a, action: "unpublish" })}
                    >
                      <Button size="small">{a.mcp_status === "pending" ? "요청 취소" : "MCP 공개 끄기"}</Button>
                    </Popconfirm>
                  )}
                  <Popconfirm title={`'${a.name}' 을(를) 삭제할까요?`} description="이 에이전트의 대화도 함께 지워집니다." onConfirm={() => act.mutate({ agent: a, action: "delete" })}>
                    <Button size="small" danger>
                      삭제
                    </Button>
                  </Popconfirm>
                </Space>
              ) : (
                <Tooltip title="소유자 또는 관리자만 고칠 수 있습니다">
                  <Typography.Text type="secondary">보기만 가능</Typography.Text>
                </Tooltip>
              ),
          },
        ]}
      />
      {editing && <AgentDrawer agent={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={refresh} />}
    </>
  );
}

function AgentDrawer({ agent, onClose, onSaved }: { agent: Agent | null; onClose: () => void; onSaved: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const tools = useQuery({ queryKey: ["tools"], queryFn: () => api.get<ToolInfo[]>("/tools") });
  const people = useQuery({ queryKey: ["directory"], queryFn: () => api.get<DirectoryEntry[]>("/directory") });
  // 문서 범위 목록은 데이터 플랫폼에서 온다. 연결이 안 되어 있으면 비워 두고 안내만 한다
  const collections = useQuery({ queryKey: ["doc-collections"], queryFn: () => api.get<DocCollection[]>("/doc-collections") });
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => (agent ? api.patch<Agent>(`/agents/${agent.id}`, values) : api.post<Agent>("/agents", values)),
    onSuccess: (saved) => {
      message.success(saved.mcp_status === "pending" && agent?.mcp_status === "approved" ? "저장했습니다. 도구·문서 범위가 바뀌어 MCP 공개를 다시 승인받아야 합니다." : "저장했습니다");
      onSaved();
      onClose();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <Drawer
      open
      size="large"
      title={agent ? `에이전트 고치기: ${agent.name}` : "에이전트 만들기"}
      onClose={onClose}
      extra={
        <Button type="primary" loading={save.isPending} onClick={() => form.submit()}>
          저장
        </Button>
      }
    >
      {agent?.mcp_status === "approved" && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="MCP 로 공개된 에이전트입니다" description="도구나 문서 범위를 바꾸면 다시 승인받아야 하고, 그동안 MCP 에서는 보이지 않습니다. 이름·설명·지시문만 바꾸면 승인이 유지됩니다." />
      )}
      <Form
        form={form}
        layout="vertical"
        initialValues={agent ?? { visibility: "private", tools: [], shared_users: [], doc_collections: [] }}
        onFinish={(values) => save.mutate(values)}
      >
        <Form.Item name="name" label="이름" rules={[{ required: true, message: "이름을 입력하세요" }]}>
          <Input maxLength={100} />
        </Form.Item>
        <Form.Item name="description" label="설명" extra="AI 클라이언트가 이 설명을 보고 어떤 에이전트에게 물을지 고릅니다. 무엇을 할 수 있는지 구체적으로 적으세요.">
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 4 }} />
        </Form.Item>
        <Form.Item name="system_prompt" label="지시문">
          <Input.TextArea autoSize={{ minRows: 4, maxRows: 12 }} />
        </Form.Item>
        <Form.Item name="tools" label="도구" extra="붙였다고 다른 사람이 그 도구를 쓸 수 있게 되지는 않습니다. 실행할 때 요청한 사람의 권한으로 다시 판단합니다.">
          <Select
            mode="multiple"
            loading={tools.isLoading}
            optionFilterProp="label"
            options={(tools.data ?? []).map((t) => ({
              value: t.name,
              label: t.name,
              disabled: !t.can_attach && !(agent?.tools ?? []).includes(t.name),
              title: t.can_attach ? t.description : `붙일 수 없음: ${t.denial_reason ?? "권한 없음"}`,
            }))}
          />
        </Form.Item>
        <Form.Item name="doc_collections" label="참고할 문서 범위" extra={collections.isError ? "데이터 플랫폼에 연결할 수 없어 목록을 불러오지 못했습니다." : "비워 두면 제한하지 않습니다. 범위 안에서도 볼 수 있는지는 데이터 플랫폼이 사람마다 판단합니다."}>
          <Select mode="multiple" loading={collections.isLoading} options={(collections.data ?? []).map((c) => ({ value: c.id, label: `${c.name} (${c.id})` }))} />
        </Form.Item>
        <Form.Item name="visibility" label="공개 범위">
          <Select options={Object.entries(VISIBILITY).map(([value, label]) => ({ value, label }))} />
        </Form.Item>
        <Form.Item name="shared_users" label="개별 공유" extra="공개 범위와 별개로 이 사람들도 볼 수 있습니다.">
          <Select mode="multiple" optionFilterProp="label" options={(people.data ?? []).map((p) => ({ value: p.username, label: `${p.display_name || p.username} (${p.username}, ${p.department || "부서 없음"})` }))} />
        </Form.Item>
      </Form>
    </Drawer>
  );
}
