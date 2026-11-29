import { Collapse, Space, Tag, Timeline, Tooltip, Typography } from "antd";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Agent, Trace, TraceEvent } from "../lib/api";
import "./markdown.css";

const MCP_TAG: Record<string, { color: string; label: string }> = {
  none: { color: "default", label: "공개 안 함" },
  pending: { color: "gold", label: "승인 대기" },
  approved: { color: "green", label: "MCP 공개" },
  rejected: { color: "red", label: "반려됨" },
};

export function McpTag({ agent }: { agent: Agent }) {
  const t = MCP_TAG[agent.mcp_status] ?? MCP_TAG.none;
  const tip =
    agent.mcp_status === "pending"
      ? `${agent.mcp_requested_by ?? "?"} 님이 요청. 요청자가 아닌 관리자가 승인해야 합니다.${agent.mcp_note ? ` (${agent.mcp_note})` : ""}`
      : agent.mcp_status === "approved"
        ? `${agent.mcp_decided_by ?? "?"} 님이 승인`
        : agent.mcp_status === "rejected"
          ? `${agent.mcp_decided_by ?? "?"} 님이 반려: ${agent.mcp_note ?? ""}`
          : "MCP 로 나가지 않습니다";
  return (
    <Tooltip title={tip}>
      <Tag color={t.color} data-testid={`mcp-tag-${agent.id}`}>
        {t.label}
      </Tag>
    </Tooltip>
  );
}

// 모델이 쓴 글을 마크다운으로 그린다 (제목·목록·굵게·코드 + GFM: 표·취소선·할 일 목록·주소 자동 링크). 모양은 markdown.css.
// 마크다운 안의 HTML 은 실행하지 않고(기본 동작), 외부 이미지는 불러오지 않는다
// (이미지 주소는 대화 내용을 밖으로 빼내는 통로가 될 수 있다).
export function Md({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={["img"]}
        components={{
          a: ({ children, href }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
          // 넓은 표는 말풍선을 밀어내지 않고 그 안에서 가로로 민다
          table: ({ children }) => (
            <div className="md-table">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

export function Json({ value }: { value: unknown }) {
  return (
    <pre style={{ margin: 0, padding: 10, background: "#f6f7f9", borderRadius: 6, fontSize: 12.5, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

function eventLine(e: TraceEvent) {
  if (e.kind === "llm") {
    return (
      <span>
        <b>모델 호출</b> {e.round ? `${e.round}회차` : ""}{" "}
        {e.tool_calls?.length ? (
          <>
            → 도구를 고름: {e.tool_calls.map((t) => <Tag key={t}>{t}</Tag>)}
          </>
        ) : (
          "→ 답변 작성"
        )}
        <Typography.Text type="secondary">
          {" "}
          {e.elapsed_ms ?? 0}ms · 토큰 {(e.prompt_tokens ?? 0) + (e.completion_tokens ?? 0)}
        </Typography.Text>
      </span>
    );
  }
  if (e.kind === "tool") {
    return (
      <Space direction="vertical" size={4} style={{ width: "100%" }}>
        <span>
          <b>도구 실행</b> <Tag color={e.outcome === "success" ? "green" : "red"}>{e.tool}</Tag>
          <Typography.Text type="secondary">
            {e.outcome} · {e.elapsed_ms ?? 0}ms
          </Typography.Text>
        </span>
        <Collapse
          size="small"
          items={[
            {
              key: "d",
              label: "넘긴 값과 결과",
              children: (
                <Space direction="vertical" style={{ width: "100%" }}>
                  <Json value={e.arguments ?? {}} />
                  <Json value={e.result_preview ?? ""} />
                </Space>
              ),
            },
          ]}
        />
      </Space>
    );
  }
  if (e.kind === "delegate") {
    return (
      <span>
        <b>에이전트에게 맡김</b> <Tag color={e.status === "success" ? "blue" : "red"}>{e.agent_name}</Tag>
        <Typography.Text type="secondary">
          {e.status} · {e.elapsed_ms ?? 0}ms · 토큰 {e.tokens ?? 0}
        </Typography.Text>
        {e.task && <div style={{ color: "#555" }}>맡긴 일: {e.task}</div>}
      </span>
    );
  }
  return <span>{e.kind}</span>;
}

// 에이전트가 안에서 한 일 (플랫폼 실행 기록). 멀티 에이전트는 총괄 1건 + 맡긴 에이전트별 1건
export function TraceView({ traces }: { traces: Trace[] }) {
  if (!traces.length) return null;
  return (
    <Collapse
      size="small"
      defaultActiveKey={traces.length === 1 ? [String(traces[0].id)] : []}
      items={traces.map((t) => ({
        key: String(t.id),
        label: (
          <Space wrap size={6}>
            <b>{t.kind === "orchestrate" ? "멀티 에이전트 총괄" : (t.agent_name ?? "에이전트")}</b>
            <Tag color={t.status === "success" ? "green" : "red"}>{t.status}</Tag>
            <Typography.Text type="secondary">
              실행 #{t.id} · {t.elapsed_ms ?? 0}ms · 토큰 {t.prompt_tokens + t.completion_tokens}
            </Typography.Text>
          </Space>
        ),
        children: (
          <>
            <Timeline items={t.events.map((e, i) => ({ key: i, children: eventLine(e) }))} style={{ marginTop: 8 }} />
            {t.error && <Typography.Text type="danger">{t.error}</Typography.Text>}
          </>
        ),
      }))}
    />
  );
}
