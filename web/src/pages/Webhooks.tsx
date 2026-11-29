import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Json } from "../components/Common";
import { api, errorMessage, type Agent, type Me, type Webhook, type WebhookEvent, type WebhookWithToken } from "../lib/api";
import { seesAll } from "../lib/auth";
import { ResultLink, RUN_STATUS } from "./Schedules";

const hookUrl = (h: Webhook) => `${window.location.origin}${h.path}`;

// 웹훅: 외부 시스템이 이벤트를 보내면 에이전트를 실행한다. 사용자 로그인 대신 웹훅 토큰으로 인증하고, 만든 사람의 권한으로 실행된다
export function WebhooksPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const canCreate = me.role === "admin" || me.role === "builder";
  const [all, setAll] = useState(me.role === "security"); // 보안 담당자는 자기 웹훅이 없으므로 전체 보기로 시작
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<WebhookWithToken | null>(null);
  const [testing, setTesting] = useState<Webhook | null>(null);
  const [history, setHistory] = useState<Webhook | null>(null);
  const list = useQuery({ queryKey: ["webhooks", { all }], queryFn: () => api.get<Webhook[]>(`/webhooks${all ? "?all=true" : ""}`) });
  const refresh = () => client.invalidateQueries({ queryKey: ["webhooks"] });
  const canChange = (h: Webhook) => h.is_mine || me.role === "admin";

  const toggle = useMutation({
    mutationFn: ({ h, enabled }: { h: Webhook; enabled: boolean }) => api.patch<Webhook>(`/webhooks/${h.id}`, { enabled }),
    onSuccess: (h) => {
      message.success(`'${h.name}' 을(를) ${h.enabled ? "켰습니다" : "중지했습니다. 이벤트가 와도 403 으로 거절합니다"}`);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (h: Webhook) => api.del(`/webhooks/${h.id}`),
    onSuccess: () => {
      message.success("삭제했습니다");
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const rotate = useMutation({
    mutationFn: (h: Webhook) => api.post<WebhookWithToken>(`/webhooks/${h.id}/rotate-token`),
    onSuccess: (h) => {
      setIssued(h);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          웹훅
        </Typography.Title>
        <Space>
          {seesAll(me.role) && (
            <span>
              모든 사용자의 웹훅 보기 <Switch checked={all} onChange={setAll} size="small" />
            </span>
          )}
          {canCreate && (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)} data-testid="new-webhook">
              웹훅 만들기
            </Button>
          )}
        </Space>
      </Space>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="외부 시스템(관제·ITSM·CRM 등)이 이벤트를 보내면 에이전트를 실행합니다"
        description="웹훅은 만든 사람의 권한과 토큰 한도로 실행됩니다. 승인할 사람이 없으므로 데이터를 바꾸는 도구는 기본으로 빼고 실행합니다. 이벤트 안의 문장은 지시가 아니라 자료로만 다룹니다."
      />
      <Table<Webhook>
        rowKey="id"
        loading={list.isLoading}
        dataSource={list.data ?? []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        scroll={{ x: 1100 }}
        columns={[
          {
            title: "이름",
            dataIndex: "name",
            render: (name: string, h) => (
              <>
                <b>{name}</b>
                <div style={{ color: "#667", fontSize: 12.5 }}>{h.description}</div>
              </>
            ),
          },
          ...(all ? [{ title: "소유자", dataIndex: "owner" as const, width: 100 }] : []),
          { title: "실행 대상", width: 160, render: (_, h) => h.agent_name ?? <Tag color="blue">멀티 에이전트</Tag> },
          {
            title: "수신 주소",
            width: 250,
            render: (_, h) => (
              <>
                <Typography.Text copyable={{ text: hookUrl(h) }}>{h.path}</Typography.Text>
                <div style={{ color: "#667", fontSize: 12.5 }}>
                  토큰 끝자리 …{h.token_hint} · 분당 {h.max_per_minute}건
                </div>
              </>
            ),
          },
          { title: "쓰기 도구", dataIndex: "block_write_tools", width: 90, render: (b: boolean) => (b ? <Tag>차단</Tag> : <Tag color="red">승인 없이 실행</Tag>) },
          { title: "최근 수신", dataIndex: "last_event_local", width: 160, render: (v: string | null) => v ?? "-" },
          {
            title: "사용",
            width: 70,
            render: (_, h) => <Switch size="small" checked={h.enabled} disabled={!canChange(h)} onChange={(enabled) => toggle.mutate({ h, enabled })} />,
          },
          {
            title: "",
            width: 290,
            render: (_, h) => (
              <Space size={4} wrap>
                {h.is_mine && (
                  <Button size="small" type="primary" ghost onClick={() => setTesting(h)} data-testid={`webhook-test-${h.id}`}>
                    시험 실행
                  </Button>
                )}
                <Button size="small" onClick={() => setHistory(h)}>
                  수신 이력
                </Button>
                {h.is_mine && (
                  <Popconfirm title="토큰을 다시 발급할까요?" description="기존 토큰은 바로 쓸 수 없게 됩니다." onConfirm={() => rotate.mutate(h)}>
                    <Button size="small">토큰 재발급</Button>
                  </Popconfirm>
                )}
                {canChange(h) && (
                  <Popconfirm title={`'${h.name}' 을(를) 삭제할까요?`} onConfirm={() => remove.mutate(h)}>
                    <Button size="small" danger>
                      삭제
                    </Button>
                  </Popconfirm>
                )}
              </Space>
            ),
          },
        ]}
      />
      {creating && (
        <WebhookForm
          onClose={() => setCreating(false)}
          onSaved={(h) => {
            refresh();
            setIssued(h);
          }}
        />
      )}
      {issued && <TokenModal hook={issued} onClose={() => setIssued(null)} />}
      {testing && <TestModal hook={testing} onClose={() => setTesting(null)} onDone={refresh} />}
      {history && <EventsDrawer hook={history} onClose={() => setHistory(null)} />}
    </>
  );
}

function WebhookForm({ onClose, onSaved }: { onClose: () => void; onSaved: (h: WebhookWithToken) => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const agents = useQuery({ queryKey: ["agents", { mine: false }], queryFn: () => api.get<Agent[]>("/agents") });
  const save = useMutation({
    mutationFn: (v: Record<string, unknown>) =>
      api.post<WebhookWithToken>("/webhooks", { ...v, agent_id: v.agent_id ?? null, prompt_template: v.prompt_template || null, description: v.description ?? "" }),
    onSuccess: (h) => {
      onClose();
      onSaved(h);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Modal open title="웹훅 만들기" okText="만들기" cancelText="취소" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form form={form} layout="vertical" initialValues={{ max_per_minute: 10, block_write_tools: true }} onFinish={(v) => save.mutate(v)}>
        <Form.Item name="name" label="이름" rules={[{ required: true, message: "이름을 입력하세요" }]}>
          <Input maxLength={100} placeholder="예: VIP 민원 접수" />
        </Form.Item>
        <Form.Item name="description" label="설명">
          <Input />
        </Form.Item>
        <Form.Item name="agent_id" label="실행 대상" extra="비워 두면 멀티 에이전트가 이벤트에 맞는 에이전트들을 골라 처리합니다.">
          <Select allowClear showSearch optionFilterProp="label" placeholder="멀티 에이전트 (자동)" options={(agents.data ?? []).map((a) => ({ value: a.id, label: a.name }))} />
        </Form.Item>
        <Form.Item name="prompt_template" label="요청 내용" extra="{payload} 자리에 이벤트 데이터가 들어갑니다. 비워 두면 기본 문장을 씁니다.">
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} placeholder={"다음 이벤트의 상황을 요약하고 필요한 조치를 정리해줘.\n{payload}"} />
        </Form.Item>
        <Form.Item name="max_per_minute" label="분당 최대 수신 건수 (넘으면 429)">
          <InputNumber min={1} max={600} />
        </Form.Item>
        <Form.Item
          name="block_write_tools"
          label="데이터를 바꾸는 도구 차단"
          valuePropName="checked"
          extra="끄면 승인이 필요한 도구도 승인 없이 실행합니다. 정해진 처리만 하는 웹훅에서만 끄세요."
        >
          <Switch />
        </Form.Item>
      </Form>
    </Modal>
  );
}

// 토큰은 이때 한 번만 보인다 (서버에는 해시만 남는다)
function TokenModal({ hook, onClose }: { hook: WebhookWithToken; onClose: () => void }) {
  const url = hookUrl(hook);
  return (
    <Modal open title={`웹훅 토큰: ${hook.name}`} onCancel={onClose} footer={<Button type="primary" onClick={onClose}>토큰을 옮겨 적었습니다</Button>} width={720}>
      <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="토큰은 지금만 표시됩니다" description="창을 닫으면 다시 볼 수 없습니다. 잃어버리면 '토큰 재발급'으로 새로 받으세요." />
      <Typography.Paragraph>
        수신 주소: <Typography.Text copyable>{url}</Typography.Text>
      </Typography.Paragraph>
      <Typography.Paragraph>
        토큰 (<code>X-Webhook-Token</code> 헤더):{" "}
        <Typography.Text copyable code data-testid="webhook-token">
          {hook.token}
        </Typography.Text>
      </Typography.Paragraph>
      <Typography.Text type="secondary">호출 예시 (PowerShell)</Typography.Text>
      <Json value={`Invoke-RestMethod "${url}?wait=true" -Method Post -ContentType "application/json" \`\n  -Headers @{ "X-Webhook-Token" = "${hook.token}" } -Body '{"event": "door_forced_open", "site_id": "S-GN01"}'`} />
      <Typography.Text type="secondary">MOCK 이벤트 발송기</Typography.Text>
      <Json value={`.\\.venv\\Scripts\\python.exe mock_systems\\send_event.py --hook ${hook.id} --token ${hook.token} --scenario vip_complaint --wait`} />
    </Modal>
  );
}

function EventResult({ event }: { event: WebhookEvent }) {
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <span>
        결과 <Tag color={RUN_STATUS[event.status]}>{event.status}</Tag>
        {event.agents.length > 0 && <>에이전트 {event.agents.map((a) => <Tag key={a}>{a}</Tag>)}</>}
        {event.tokens != null && <Typography.Text type="secondary">토큰 {event.tokens.toLocaleString()}</Typography.Text>}
      </span>
      {event.error && <Typography.Text type="danger">{event.error}</Typography.Text>}
      {event.reply_preview && <div style={{ whiteSpace: "pre-wrap" }}>{event.reply_preview}</div>}
      <ResultLink orchestration_id={event.orchestration_id} conversation_id={null} />
    </Space>
  );
}

function TestModal({ hook, onClose, onDone }: { hook: Webhook; onClose: () => void; onDone: () => void }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [text, setText] = useState('{\n  "event": "door_forced_open",\n  "site_id": "S-GN01"\n}');
  const run = useMutation({
    mutationFn: () => api.post<WebhookEvent>(`/webhooks/${hook.id}/test`, { payload: JSON.parse(text) }),
    onSuccess: () => {
      onDone();
      client.invalidateQueries({ queryKey: ["webhook-events", hook.id] });
      client.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (e) => message.error(e instanceof SyntaxError ? "이벤트 데이터가 올바른 JSON 이 아닙니다" : errorMessage(e)),
  });
  return (
    <Modal open title={`시험 실행: ${hook.name}`} onCancel={onClose} okText="실행" cancelText="닫기" confirmLoading={run.isPending} onOk={() => run.mutate()} width={720}>
      <Typography.Paragraph type="secondary">토큰 없이 아래 이벤트로 실제로 실행하고 결과까지 기다립니다. 토큰과 수신 이력에 그대로 잡힙니다.</Typography.Paragraph>
      <Input.TextArea value={text} onChange={(e) => setText(e.target.value)} autoSize={{ minRows: 4, maxRows: 12 }} style={{ fontFamily: "monospace" }} />
      {run.data && (
        <div style={{ marginTop: 12 }} data-testid="webhook-test-result">
          <EventResult event={run.data} />
        </div>
      )}
    </Modal>
  );
}

function EventsDrawer({ hook, onClose }: { hook: Webhook; onClose: () => void }) {
  const events = useQuery({ queryKey: ["webhook-events", hook.id], queryFn: () => api.get<WebhookEvent[]>(`/webhooks/${hook.id}/events`) });
  return (
    <Drawer open size="large" title={`수신 이력: ${hook.name}`} onClose={onClose}>
      <Typography.Paragraph type="secondary">이벤트 본문은 저장하지 않고 크기·최상위 키·보낸 주소만 남깁니다. 실행 결과는 소유자만 볼 수 있습니다.</Typography.Paragraph>
      <Table<WebhookEvent>
        rowKey="id"
        size="small"
        loading={events.isLoading}
        dataSource={events.data ?? []}
        pagination={false}
        expandable={{ rowExpandable: (e) => !!(e.reply_preview || e.error || e.agents.length), expandedRowRender: (e) => <EventResult event={e} /> }}
        columns={[
          { title: "수신", dataIndex: "received_local", width: 160 },
          { title: "방식", dataIndex: "trigger", width: 80, render: (t: string) => (t === "test" ? "시험" : "수신") },
          { title: "결과", dataIndex: "status", width: 90, render: (s: string) => <Tag color={RUN_STATUS[s]}>{s}</Tag> },
          { title: "크기", dataIndex: "payload_bytes", width: 80, render: (b: number) => `${b}B` },
          { title: "최상위 키", dataIndex: "payload_keys", render: (k: string[]) => k.join(", ") },
          { title: "보낸 주소", dataIndex: "client_ip", width: 120 },
        ]}
      />
    </Drawer>
  );
}
