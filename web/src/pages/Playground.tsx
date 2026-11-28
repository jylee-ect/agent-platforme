import { SendOutlined, StopOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Collapse, Empty, Form, Input, InputNumber, Select, Space, Spin, Tabs, Tag, Timeline, Typography, type GetRef } from "antd";
import { useRef, useState } from "react";
import { Json, Md, TraceView } from "../components/Common";
import { api, errorMessage, type Agent, type CallResult, type McpTool, type Me } from "../lib/api";
import { useHealth } from "../lib/auth";
import { postStream } from "../lib/sse";
import { EXAMPLE_GROUPS, TEST_USERS } from "./playgroundExamples";

export function PlaygroundPage({ me }: { me: Me }) {
  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        플레이그라운드
      </Typography.Title>
      {!me.mcp_allowed && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="내 MCP 사용이 꺼져 있습니다"
          description="호출하면 거부됩니다. 외부 AI 클라이언트로 연결을 시도해도 같은 결과를 받습니다. 관리자가 '사용자 (MCP 허용)'에서 켜야 합니다."
        />
      )}
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="플랫폼의 MCP 서버를 실제 경로 그대로 호출합니다"
        description={
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            <li>권한 판단, 호출 제한, 감사 기록이 외부 AI 클라이언트(Claude 등)가 연결했을 때와 같습니다.</li>
            <li>다른 점 하나: 승인 전인 내 에이전트도 보입니다. 시험해 보고 MCP 공개를 요청하세요.</li>
            <li>데이터를 바꾸는 도구(실행 전 승인 필요)는 MCP 에서 실행되지 않습니다.</li>
          </ul>
        }
      />
      <Tabs
        items={[
          { key: "chat", label: "대화형 (AI 가 도구를 고름)", children: <ChatMode me={me} /> },
          { key: "direct", label: "직접 호출 (내가 도구를 고름)", children: <DirectMode /> },
        ]}
      />
    </>
  );
}

// ---------- 대화형: 모델이 AI 클라이언트 역할을 해 MCP 도구를 스스로 고른다 ----------

type Step =
  | { type: "reasoning"; round: number; source: "summary" | "stated"; text: string }
  | { type: "tool_call"; round: number; tool: string; arguments: Record<string, unknown> }
  | ({ type: "tool_result"; round: number } & CallResult);
type ChatEvent =
  | Step
  | { type: "start"; model: string; reasoning_effort: string; tools: string[] }
  | { type: "answer"; text: string }
  | { type: "done"; tokens: number }
  | { type: "error"; status: number; detail: unknown };

interface Turn {
  question: string;
  steps: Step[];
  model?: string;
  answer?: string;
  error?: string;
  tokens?: number;
  running: boolean;
}

function ChatMode({ me }: { me: Me }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [showExamples, setShowExamples] = useState(true);
  const input = useRef<GetRef<typeof Input.TextArea>>(null);
  // 예시 질문은 MOCK 데이터와 데모 에이전트 기준이라 테스트용 로그인에서만 보여 준다
  const mock = useHealth().data?.auth_mode === "mock";
  const abort = useRef<AbortController | null>(null);
  const running = turns.some((t) => t.running);

  const patchLast = (fn: (t: Turn) => Turn) => setTurns((all) => all.map((t, i) => (i === all.length - 1 ? fn(t) : t)));

  const send = async () => {
    const question = text.trim();
    if (!question || running) return;
    // 앞선 대화는 질문과 최종 답변만 넘긴다 (도구 결과 원문은 다시 보내지 않는다)
    const history = turns.flatMap((t) => (t.answer ? [{ role: "user", content: t.question }, { role: "assistant", content: t.answer }] : []));
    setText("");
    setShowExamples(false);
    setTurns((all) => [...all, { question, steps: [], running: true }]);
    abort.current = new AbortController();
    try {
      await postStream<ChatEvent>(
        "/playground/chat",
        { message: question, history },
        (e) => {
          if (e.type === "start") patchLast((t) => ({ ...t, model: `${e.model} (추론 강도 ${e.reasoning_effort})` }));
          else if (e.type === "answer") patchLast((t) => ({ ...t, answer: e.text }));
          else if (e.type === "done") patchLast((t) => ({ ...t, tokens: e.tokens }));
          else if (e.type === "error") patchLast((t) => ({ ...t, error: typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail) }));
          else patchLast((t) => ({ ...t, steps: [...t.steps, e] }));
        },
        abort.current.signal,
      );
    } catch (e) {
      const stopped = e instanceof DOMException && e.name === "AbortError";
      patchLast((t) => ({ ...t, error: stopped ? "중단했습니다. 이미 시작된 에이전트 실행은 끝까지 돌 수 있습니다." : errorMessage(e) }));
    } finally {
      patchLast((t) => ({ ...t, running: false }));
    }
  };

  return (
    <>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>
        여기서 AI 클라이언트 역할은 플랫폼의 GPT 모델이 합니다. Claude 는 같은 도구 설명을 보고도 다르게 고를 수 있습니다. 추론은 모델이 직접 밝힌 이유와
        API 가 주는 요약(없을 때도 있음)을 보여 줍니다.
      </Typography.Paragraph>
      {!turns.length && !mock && <Empty description="예: 우리 회사 비밀번호 규정이 어떻게 되는지 알려줘" style={{ margin: "24px 0" }} />}
      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        {turns.map((t, i) => (
          <Card key={i} size="small" data-testid="chat-turn">
            <div style={{ marginBottom: 10 }}>
              <Tag color="blue">나</Tag> <b>{t.question}</b>
            </div>
            <Collapse
              size="small"
              defaultActiveKey={["steps"]}
              items={[
                {
                  key: "steps",
                  label: (
                    <span>
                      AI 클라이언트의 진행 단계 ({t.steps.filter((s) => s.type === "tool_call").length}회 도구 호출)
                      {t.model && <Typography.Text type="secondary"> · {t.model}</Typography.Text>}
                    </span>
                  ),
                  children: t.steps.length ? (
                    <Timeline items={t.steps.map((s, k) => ({ key: k, color: stepColor(s), children: <StepView step={s} /> }))} />
                  ) : (
                    <Typography.Text type="secondary">{t.running ? "모델이 판단하는 중..." : "도구를 부르지 않았습니다"}</Typography.Text>
                  ),
                },
              ]}
            />
            {t.running && (
              <div style={{ marginTop: 10 }}>
                <Spin size="small" /> <Typography.Text type="secondary">진행 중 (에이전트 실행은 30초~2분 걸릴 수 있습니다)</Typography.Text>
              </div>
            )}
            {t.answer !== undefined && (
              <div style={{ marginTop: 12 }} data-testid="chat-answer">
                <Tag color="green">AI 클라이언트의 답</Tag>
                {t.tokens !== undefined && <Typography.Text type="secondary">AI 클라이언트가 쓴 토큰 {t.tokens.toLocaleString()}</Typography.Text>}
                <Md text={t.answer || "(답변 없음)"} />
              </div>
            )}
            {t.error && <Alert type="error" showIcon message={t.error} style={{ marginTop: 10 }} />}
          </Card>
        ))}
      </Space>
      {mock && (
        <Collapse
          size="small"
          style={{ marginTop: 12 }}
          activeKey={showExamples ? ["examples"] : []}
          onChange={(keys) => setShowExamples(([] as string[]).concat(keys).includes("examples"))}
          items={[
            {
              key: "examples",
              label: "예시 질문 (MOCK 데이터 기준) · 누르면 입력칸에 들어갑니다",
              children: (
                <Examples
                  username={me.username}
                  onPick={(q) => {
                    setText(q);
                    input.current?.focus();
                  }}
                />
              ),
            },
          ]}
        />
      )}
      <Space.Compact style={{ width: "100%", marginTop: 12 }}>
        <Input.TextArea
          ref={input}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onPressEnter={(e) => {
            if (!e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
          placeholder="AI 클라이언트에게 할 말 (Enter 로 보내기, Shift+Enter 로 줄바꿈)"
          autoSize={{ minRows: 2, maxRows: 6 }}
          disabled={running}
          data-testid="chat-input"
        />
        {running ? (
          <Button danger icon={<StopOutlined />} style={{ height: "auto" }} onClick={() => abort.current?.abort()}>
            중단
          </Button>
        ) : (
          <Button type="primary" icon={<SendOutlined />} style={{ height: "auto" }} onClick={() => void send()} disabled={!text.trim()}>
            보내기
          </Button>
        )}
      </Space.Compact>
    </>
  );
}

// 예시 질문 목록. 같은 질문이라도 누구로 들어왔는지에 따라 결과가 달라지는 것은 사용자별 결과를 함께 적는다
function Examples({ username, onPick }: { username: string; onPick: (question: string) => void }) {
  return (
    <div data-testid="chat-examples">
      {EXAMPLE_GROUPS.map((g) => (
        <div key={g.title} style={{ marginBottom: 14 }}>
          <Typography.Text strong>{g.title}</Typography.Text>
          <Typography.Text type="secondary"> · {g.hint}</Typography.Text>
          {g.items.map((x) => (
            <div key={x.q} style={{ margin: "8px 0 0 4px" }}>
              <Button size="small" onClick={() => onPick(x.q)} style={{ height: "auto", whiteSpace: "normal", textAlign: "left" }} data-testid="chat-example">
                {x.q}
              </Button>
              <div style={{ margin: "3px 0 0 4px", fontSize: 13 }}>
                <Typography.Text type="secondary">{x.watch}</Typography.Text>
                {x.byUser &&
                  Object.entries(x.byUser).map(([user, result]) => (
                    <div key={user}>
                      <Tag color={user === username ? "blue" : undefined} style={{ marginInlineEnd: 6 }}>
                        {TEST_USERS[user] ?? user}
                        {user === username && " (지금)"}
                      </Tag>
                      <Typography.Text type={user === username ? undefined : "secondary"}>{result}</Typography.Text>
                    </div>
                  ))}
              </div>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

function stepColor(s: Step) {
  return s.type === "reasoning" ? "gray" : s.type === "tool_call" ? "blue" : s.is_error ? "red" : "green";
}

function StepView({ step }: { step: Step }) {
  if (step.type === "reasoning") {
    return (
      <div>
        <Tag>{step.source === "summary" ? "추론 요약 (API 제공)" : "모델이 밝힌 이유"}</Tag>
        <div style={{ whiteSpace: "pre-wrap", color: "#445" }}>{step.text}</div>
      </div>
    );
  }
  if (step.type === "tool_call") {
    return (
      <div data-testid="step-tool-call">
        <Tag color="blue">도구를 고름</Tag> <b>{step.tool}</b>
        <Json value={step.arguments} />
      </div>
    );
  }
  return (
    <Space direction="vertical" size={6} style={{ width: "100%" }}>
      <span>
        <Tag color={step.is_error ? "red" : "green"}>{step.is_error ? "MCP 가 거부·오류" : "MCP 결과"}</Tag>
        <b>{step.tool}</b> <Typography.Text type="secondary">{step.elapsed_ms.toLocaleString()}ms</Typography.Text>
      </span>
      <Collapse size="small" items={[{ key: "r", label: "AI 클라이언트가 받은 결과", children: <Json value={step.text} /> }]} />
      {step.traces.length > 0 && (
        <div>
          <Typography.Text type="secondary">에이전트가 안에서 한 일</Typography.Text>
          <TraceView traces={step.traces} />
        </div>
      )}
    </Space>
  );
}

// ---------- 직접 호출: 도구를 골라 값을 넣고 부른다 ----------

function fieldType(schema: { type?: string; anyOf?: { type?: string }[] }): string {
  return schema.type ?? schema.anyOf?.find((a) => a.type && a.type !== "null")?.type ?? "string";
}

function DirectMode() {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [toolName, setToolName] = useState<string>();
  const tools = useQuery({ queryKey: ["playground-tools"], queryFn: () => api.get<McpTool[]>("/playground/tools") });
  const agents = useQuery({ queryKey: ["agents", { mine: false }], queryFn: () => api.get<Agent[]>("/agents") });
  const call = useMutation({
    mutationFn: (body: { tool: string; arguments: Record<string, unknown> }) => api.post<CallResult>("/playground/call", body),
    onError: (e) => message.error(errorMessage(e)),
  });
  const tool = tools.data?.find((t) => t.name === toolName);
  const props = Object.entries(tool?.input_schema.properties ?? {});

  if (tools.isError) return <Alert type="error" showIcon message="MCP 도구 목록을 불러오지 못했습니다" description={errorMessage(tools.error)} />;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(280px, 380px) 1fr", gap: 16, alignItems: "start" }}>
      <Card size="small" title="호출">
        <Form
          form={form}
          layout="vertical"
          onFinish={(values: Record<string, unknown>) => {
            if (!tool) return;
            // 비운 칸은 보내지 않는다 (선택 항목)
            const args = Object.fromEntries(Object.entries(values).filter(([, v]) => v !== undefined && v !== null && v !== ""));
            call.mutate({ tool: tool.name, arguments: args });
          }}
        >
          <Form.Item label="MCP 도구" required>
            <Select
              loading={tools.isLoading}
              value={toolName}
              placeholder="도구를 고르세요"
              onChange={(v) => {
                setToolName(v);
                form.resetFields();
                call.reset();
              }}
              options={(tools.data ?? []).map((t) => ({ value: t.name, label: `${t.title ?? t.name} (${t.name})` }))}
              data-testid="tool-select"
            />
          </Form.Item>
          {tool && <Typography.Paragraph type="secondary">{tool.description}</Typography.Paragraph>}
          {props.map(([name, schema]) => {
            const required = tool?.input_schema.required?.includes(name);
            const type = fieldType(schema);
            return (
              <Form.Item key={name} name={name} label={name} rules={required ? [{ required: true, message: "필수 값입니다" }] : []}>
                {name === "agent_id" ? (
                  <Select
                    showSearch
                    optionFilterProp="label"
                    placeholder="에이전트"
                    options={(agents.data ?? []).map((a) => ({
                      value: a.id,
                      label: `${a.id} · ${a.name}${a.mcp_published ? "" : " (MCP 공개 전)"}`,
                    }))}
                  />
                ) : type === "integer" || type === "number" ? (
                  <InputNumber style={{ width: "100%" }} />
                ) : (
                  <Input.TextArea autoSize={{ minRows: name === "message" ? 3 : 1, maxRows: 8 }} />
                )}
              </Form.Item>
            );
          })}
          <Button type="primary" htmlType="submit" disabled={!tool} loading={call.isPending} block data-testid="call-button">
            호출
          </Button>
        </Form>
      </Card>
      <Card size="small" title="결과" data-testid="call-result">
        {call.isPending && (
          <>
            <Spin size="small" /> <Typography.Text type="secondary">호출 중 (에이전트 실행은 30초~2분 걸릴 수 있습니다)</Typography.Text>
          </>
        )}
        {!call.isPending && !call.data && <Empty description="도구를 골라 호출하세요" />}
        {call.data && (
          <Space direction="vertical" size="middle" style={{ width: "100%" }}>
            <span>
              <Tag color={call.data.is_error ? "red" : "green"}>{call.data.is_error ? "거부·오류" : "성공"}</Tag>
              <b>{call.data.tool}</b> <Typography.Text type="secondary">{call.data.elapsed_ms.toLocaleString()}ms</Typography.Text>
            </span>
            <Json value={call.data.text} />
            {call.data.traces.length > 0 && (
              <div>
                <Typography.Text type="secondary">에이전트가 안에서 한 일</Typography.Text>
                <TraceView traces={call.data.traces} />
              </div>
            )}
            <Collapse size="small" items={[{ key: "raw", label: "주고받은 원문 (MCP 응답)", children: <Json value={{ request: { tool: call.data.tool, arguments: call.data.arguments }, response: call.data.raw }} /> }]} />
          </Space>
        )}
      </Card>
    </div>
  );
}
