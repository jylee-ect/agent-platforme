import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Card, Collapse, Empty, Popconfirm, Select, Space, Spin, Tag, Typography } from "antd";
import { useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Bubble, Composer, DRAFT_NOTICE, FileLinks, LiveLog, PiiNotice, RunFooter } from "../components/Chat";
import { Json, Md } from "../components/Common";
import {
  api,
  ApiError,
  errorMessage,
  type Agent,
  type Approval,
  type ApprovalResult,
  type ChatEvent,
  type Conversation,
  type FileRef,
  type Message,
  type ToolInfo,
} from "../lib/api";
import { postStream } from "../lib/sse";

const FILE_TOOLS = ["create_word_document", "create_excel_file"];

function parseJson(text: string | null | undefined): unknown {
  try {
    return JSON.parse(text || "{}");
  } catch {
    return text;
  }
}

// 파일 도구의 결과({file_id, filename, kind})에서 내려받기 링크를 만든다
function fileFrom(result: string | undefined): FileRef | null {
  const r = parseJson(result) as { file_id?: number; filename?: string; kind?: string } | null;
  return r && typeof r === "object" && r.file_id && r.filename ? { id: r.file_id, filename: r.filename, kind: r.kind ?? "" } : null;
}

function Messages({ messages }: { messages: Message[] }) {
  const results = new Map(messages.filter((m) => m.role === "tool").map((m) => [m.tool_call_id, m.content ?? ""]));
  return (
    <>
      {messages.map((m) => {
        if (m.role === "user") return <Bubble key={m.id} who="user">{m.content}</Bubble>;
        if (m.role !== "assistant") return null;
        const calls = m.tool_calls ?? [];
        const files = calls
          .filter((c) => FILE_TOOLS.includes(c.function.name))
          .map((c) => fileFrom(results.get(c.id)))
          .filter((f): f is FileRef => f !== null);
        return (
          <Bubble key={m.id} who="assistant">
            {calls.length > 0 && (
              <Collapse
                size="small"
                style={{ marginBottom: m.content ? 8 : 0 }}
                items={calls.map((c) => ({
                  key: c.id,
                  label: (
                    <span>
                      도구 호출 <Tag>{c.function.name}</Tag>
                      {!results.has(c.id) && <Tag color="gold">승인 대기</Tag>}
                    </span>
                  ),
                  children: (
                    <Space direction="vertical" style={{ width: "100%" }}>
                      <Json value={parseJson(c.function.arguments)} />
                      <Json value={results.get(c.id) ?? "(승인 대기 중)"} />
                    </Space>
                  ),
                }))}
              />
            )}
            <FileLinks files={files} />
            {m.content && <Md text={m.content} />}
            {m.run_id && <RunFooter runId={m.run_id} />}
          </Bubble>
        );
      })}
    </>
  );
}

interface Live {
  base: Message[]; // 보내기 직전의 대화 (실행 중에는 이것 + 아래 진행 상황을 보여 준다)
  user: string | null; // 방금 보낸 말 (승인 뒤 이어서 실행할 때는 없음)
  text: string;
  log: string[];
}

// 에이전트 채팅: 에이전트를 직접 골라 대화한다. 답변은 바로바로 나오고, 데이터를 바꾸는 도구는 실행 전에 승인을 받는다
export function ChatPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const agentParam = Number(params.get("agent")) || null;
  const convId = Number(params.get("c")) || null;
  const [live, setLive] = useState<Live | null>(null);
  const [notice, setNotice] = useState<Record<string, number>>({});
  const abort = useRef<AbortController | null>(null);

  const agents = useQuery({ queryKey: ["agents", { mine: false }], queryFn: () => api.get<Agent[]>("/agents") });
  const tools = useQuery({ queryKey: ["tools"], queryFn: () => api.get<ToolInfo[]>("/tools") });
  const agent = agents.data?.find((a) => a.id === agentParam) ?? agents.data?.[0] ?? null;
  const agentId = agent?.id ?? null;
  const convs = useQuery({
    queryKey: ["conversations", agentId],
    queryFn: () => api.get<Conversation[]>(`/conversations?agent_id=${agentId}`),
    enabled: agentId !== null,
  });
  const messages = useQuery({
    queryKey: ["messages", convId],
    queryFn: () => api.get<Message[]>(`/conversations/${convId}/messages`),
    enabled: convId !== null,
  });
  const approvals = useQuery({
    queryKey: ["approvals", convId],
    queryFn: () => api.get<Approval[]>(`/conversations/${convId}/approvals`),
    enabled: convId !== null,
  });

  const open = (agentIdNext: number, conv: number | null) => {
    setNotice({});
    setParams(conv ? { agent: String(agentIdNext), c: String(conv) } : { agent: String(agentIdNext) });
  };
  const refreshAfterRun = async (conv: number) => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["messages", conv] }),
      client.invalidateQueries({ queryKey: ["approvals", conv] }),
      client.invalidateQueries({ queryKey: ["conversations"] }),
      client.invalidateQueries({ queryKey: ["me"] }),
    ]);
  };

  const send = async (text: string) => {
    if (!agentId) return;
    let conv = convId;
    const base = conv ? (messages.data ?? []) : [];
    setLive({ base, user: text, text: "", log: [] });
    setNotice({});
    const controller = new AbortController();
    abort.current = controller;
    try {
      if (!conv) {
        conv = (await api.post<Conversation>("/conversations", { agent_id: agentId })).id;
        open(agentId, conv);
      }
      await postStream<ChatEvent>(
        `/conversations/${conv}/chat`,
        { message: text, stream: true },
        (ev) => {
          if (ev.type === "delta") setLive((l) => l && { ...l, text: l.text + ev.text });
          else if (ev.type === "tool_start") setLive((l) => l && { ...l, log: [...l.log, `도구 ${ev.tool} 실행 중…`] });
          else if (ev.type === "tool_end")
            setLive((l) => l && { ...l, log: [...l.log.slice(0, -1), `도구 ${ev.tool} — ${ev.outcome} (${(ev.elapsed_ms / 1000).toFixed(1)}초)`] });
          else if (ev.type === "approval_required") setLive((l) => l && { ...l, log: [...l.log, "실행 전 승인이 필요한 도구 호출이 있습니다"] });
          else if (ev.type === "done") setNotice(ev.pii_masked ?? {});
          else if (ev.type === "error") throw new ApiError(ev.detail, ev.status);
        },
        controller.signal,
      );
    } catch (e) {
      if (controller.signal.aborted) message.info("중단했습니다. 이미 실행한 도구의 결과는 대화에 남습니다.");
      else message.error(errorMessage(e));
    } finally {
      if (conv) await refreshAfterRun(conv);
      setLive(null);
    }
  };

  const decide = useMutation({
    mutationFn: ({ approval, approve }: { approval: Approval; approve: boolean }) =>
      api.post<ApprovalResult>(`/conversations/${approval.conversation_id}/approvals/${approval.id}`, { decision: approve ? "approve" : "reject" }),
    onSuccess: async (r, { approve }) => {
      message.success(approve ? "승인했습니다. 도구를 실행했습니다." : "거부했습니다. 도구를 실행하지 않았습니다.");
      if (r.chat) setNotice(r.chat.pii_masked ?? {});
      await refreshAfterRun(r.approval.conversation_id);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.del(`/conversations/${id}`),
    onSuccess: (_, id) => {
      if (id === convId && agentId) open(agentId, null);
      client.invalidateQueries({ queryKey: ["conversations"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  if (agents.isLoading) return <Spin />;
  if (!agent) return <Empty description="사용할 수 있는 에이전트가 없습니다. '에이전트' 메뉴에서 만들거나 공유를 요청하세요." />;

  const toolMap = new Map((tools.data ?? []).map((t) => [t.name, t]));
  // 내 권한으로 못 쓰는 도구와, 지금 등록되어 있지 않은 도구(커넥터 중지·삭제 등). 실행할 때 이 도구들은 빼고 답한다
  const blocked = tools.data ? agent.tools.filter((n) => !toolMap.get(n)?.can_use) : [];
  const blockedReason = (n: string) => (toolMap.has(n) ? (toolMap.get(n)!.denial_reason ?? "권한 없음") : "지금 사용할 수 없는 도구 (커넥터 중지·삭제 등)");
  const pending = live ? [] : (approvals.data ?? []);
  const shown = live ? live.base : convId ? (messages.data ?? []) : [];

  return (
    <div style={{ display: "flex", gap: 16, alignItems: "flex-start", flexWrap: "wrap" }}>
      <div style={{ width: 260, flex: "0 0 260px" }}>
        <Typography.Text type="secondary">에이전트</Typography.Text>
        <Select
          style={{ width: "100%", margin: "4px 0 10px" }}
          value={agent.id}
          showSearch
          optionFilterProp="label"
          disabled={!!live}
          options={(agents.data ?? []).map((a) => ({ value: a.id, label: a.name }))}
          onChange={(id) => open(id, null)}
          data-testid="chat-agent"
        />
        <Button block icon={<PlusOutlined />} disabled={!!live} onClick={() => open(agent.id, null)} data-testid="new-conversation">
          새 대화
        </Button>
        <div style={{ marginTop: 10, maxHeight: "60vh", overflowY: "auto" }}>
          {(convs.data ?? []).map((c) => (
            <div
              key={c.id}
              onClick={() => !live && open(agent.id, c.id)}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 4,
                padding: "6px 8px",
                borderRadius: 6,
                cursor: live ? "default" : "pointer",
                background: c.id === convId ? "#e8f1fd" : undefined,
              }}
            >
              <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={c.title}>
                {c.title}
              </span>
              <Popconfirm title="이 대화를 지울까요?" description="대화에서 만든 파일도 함께 지워집니다." onConfirm={() => remove.mutate(c.id)}>
                <Button type="text" size="small" icon={<DeleteOutlined />} aria-label="대화 삭제" onClick={(e) => e.stopPropagation()} />
              </Popconfirm>
            </div>
          ))}
          {convs.data?.length === 0 && <Typography.Text type="secondary">아직 대화가 없습니다</Typography.Text>}
        </div>
      </div>

      <div style={{ flex: "1 1 480px", minWidth: 0 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {agent.name}
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>
          {[agent.description, `모델 ${agent.model}`, `도구 ${agent.tools.join(", ") || "없음"}`].filter(Boolean).join(" · ")}
        </Typography.Paragraph>
        {blocked.length > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 8 }}
            message="쓸 수 없어 제외되는 도구가 있습니다"
            description={blocked.map((n) => `${n} (${blockedReason(n)})`).join(", ")}
            data-testid="blocked-tools"
          />
        )}
        <Typography.Paragraph type="secondary" style={{ fontSize: 12.5 }}>
          {DRAFT_NOTICE}
        </Typography.Paragraph>
        <PiiNotice masked={notice} />

        <div style={{ minHeight: 160 }}>
          {messages.isLoading && convId && !live ? <Spin /> : <Messages messages={shown} />}
          {live && (
            <>
              {live.user !== null && <Bubble who="user">{live.user}</Bubble>}
              <Bubble who="assistant">
                <LiveLog lines={live.log} waiting={!live.text} />
                {live.text && <Md text={live.text} />}
              </Bubble>
            </>
          )}
          {!live && !shown.length && !messages.isLoading && <Empty description="메시지를 보내 대화를 시작하세요" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
        </div>

        {pending.length > 0 && (
          <div style={{ marginBottom: 12 }} data-testid="approvals">
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 8 }}
              message="실행 전 승인이 필요한 도구 호출이 있습니다"
              description="내용을 확인하고 승인하거나 거부하세요. 결정하기 전에는 새 메시지를 보낼 수 없습니다."
            />
            {pending.map((a) => (
              <Card key={a.id} size="small" style={{ marginBottom: 8 }} title={<span>도구 <Tag color="orange">{a.tool}</Tag></span>}>
                <Typography.Paragraph type="secondary">{toolMap.get(a.tool)?.description}</Typography.Paragraph>
                <Json value={a.arguments} />
                <Space style={{ marginTop: 10 }}>
                  <Button
                    type="primary"
                    loading={decide.isPending && decide.variables?.approval.id === a.id && decide.variables.approve}
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ approval: a, approve: true })}
                    data-testid={`approve-${a.id}`}
                  >
                    승인하고 실행
                  </Button>
                  <Button
                    danger
                    loading={decide.isPending && decide.variables?.approval.id === a.id && !decide.variables.approve}
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ approval: a, approve: false })}
                    data-testid={`reject-${a.id}`}
                  >
                    거부
                  </Button>
                </Space>
              </Card>
            ))}
          </div>
        )}

        <Composer
          busy={!!live}
          disabled={pending.length > 0}
          placeholder="메시지를 입력하세요. Enter 로 보내고 Shift+Enter 로 줄을 바꿉니다"
          onSend={send}
          onStop={() => abort.current?.abort()}
        />
      </div>
    </div>
  );
}
