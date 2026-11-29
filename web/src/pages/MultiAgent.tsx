import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Collapse, Empty, Popconfirm, Space, Spin, Tag, Typography } from "antd";
import { useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Bubble, Composer, DRAFT_NOTICE, FileLinks, LiveLog, PiiNotice, RunFooter } from "../components/Chat";
import { Md } from "../components/Common";
import { api, ApiError, errorMessage, type OrchDetail, type OrchEvent, type OrchStep, type OrchTurn, type Orchestration } from "../lib/api";
import { postStream } from "../lib/sse";

const STEP: Record<string, { color: string; label: string }> = {
  running: { color: "blue", label: "실행 중" },
  success: { color: "green", label: "완료" },
  error: { color: "red", label: "오류" },
  denied: { color: "red", label: "사용 불가" },
  limit: { color: "orange", label: "한도 초과" },
};
const SOURCE: Record<string, string> = { schedule: "스케줄", webhook: "웹훅", mcp: "MCP" };

// 협업 과정: 어느 에이전트에게 무엇을 맡겼고 무엇을 받았는지
function Steps({ steps, live }: { steps: OrchStep[]; live?: boolean }) {
  if (!steps.length) {
    return live ? null : <Typography.Text type="secondary">에이전트를 호출하지 않고 오케스트레이터가 직접 답했습니다.</Typography.Text>;
  }
  const names = [...new Set(steps.map((s) => s.agent_name ?? "?"))];
  const tokens = steps.reduce((sum, s) => sum + (s.tokens || 0), 0);
  return (
    <Collapse
      size="small"
      style={{ marginBottom: 8 }}
      defaultActiveKey={live ? ["steps"] : []}
      items={[
        {
          key: "steps",
          label: `협업 과정 — 에이전트 ${names.length}개 · 위임 ${steps.length}회 · 토큰 ${tokens.toLocaleString()}`,
          children: steps.map((s, i) => {
            const st = STEP[s.status] ?? { color: "default", label: s.status };
            return (
              <div key={s.id} style={{ padding: "8px 0", borderTop: i ? "1px solid #f0f0f0" : undefined }} data-testid="orch-step">
                <Space wrap size={6}>
                  <b>
                    {i + 1}. {s.agent_name ?? "(사용할 수 없는 에이전트)"}
                  </b>
                  <Tag color={st.color}>{st.label}</Tag>
                  {s.status !== "running" && (
                    <Typography.Text type="secondary">
                      {(s.elapsed_ms / 1000).toFixed(1)}초 · 토큰 {(s.tokens || 0).toLocaleString()}
                    </Typography.Text>
                  )}
                </Space>
                <div style={{ color: "#555" }}>맡긴 작업: {s.task}</div>
                {s.tools_called.length > 0 && <div style={{ color: "#667", fontSize: 12.5 }}>사용한 도구: {s.tools_called.join(", ")}</div>}
                {s.blocked_tools.length > 0 && <div style={{ color: "#667", fontSize: 12.5 }}>내 권한으로 제외된 도구: {s.blocked_tools.join(", ")}</div>}
                {s.error ? <Typography.Text type="danger">{s.error}</Typography.Text> : s.reply ? <Md text={s.reply} /> : null}
              </div>
            );
          }),
        },
      ]}
    />
  );
}

interface Live {
  base: OrchTurn[];
  user: string;
  text: string;
  log: string[];
  steps: OrchStep[];
}

// 멀티 에이전트: 요청만 입력하면 오케스트레이터가 내가 쓸 수 있는 에이전트들에게 일을 나눠 맡기고 결과를 모아 답한다
export function MultiAgentPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const orchId = Number(params.get("o")) || null;
  const [live, setLive] = useState<Live | null>(null);
  const [notice, setNotice] = useState<Record<string, number>>({});
  const abort = useRef<AbortController | null>(null);

  const works = useQuery({ queryKey: ["orchestrations"], queryFn: () => api.get<Orchestration[]>("/orchestrations") });
  const detail = useQuery({
    queryKey: ["orchestration", orchId],
    queryFn: () => api.get<OrchDetail>(`/orchestrations/${orchId}`),
    enabled: orchId !== null,
  });
  const open = (id: number | null) => {
    setNotice({});
    setParams(id ? { o: String(id) } : {});
  };

  const send = async (text: string) => {
    let id = orchId;
    setLive({ base: id ? (detail.data?.turns ?? []) : [], user: text, text: "", log: [], steps: [] });
    setNotice({});
    const controller = new AbortController();
    abort.current = controller;
    const putStep = (step: OrchStep, status?: string) =>
      setLive((l) => l && { ...l, steps: [...l.steps.filter((s) => s.id !== step.id), { ...step, status: status ?? step.status }].sort((a, b) => a.id - b.id) });
    try {
      await postStream<OrchEvent>(
        "/orchestrate",
        { message: text, orchestration_id: id, stream: true },
        (ev) => {
          if (ev.type === "start") id = ev.orchestration_id;
          else if (ev.type === "delta") setLive((l) => l && { ...l, text: l.text + ev.text });
          else if (ev.type === "step_start") putStep(ev.step, "running");
          else if (ev.type === "step_done") putStep(ev.step);
          else if (ev.type === "tool_start") setLive((l) => l && { ...l, log: [...l.log, `도구 ${ev.tool} 실행 중…`] });
          else if (ev.type === "tool_end") setLive((l) => l && { ...l, log: [...l.log.slice(0, -1), `도구 ${ev.tool} — ${ev.outcome}`] });
          else if (ev.type === "done") {
            setNotice(ev.pii_masked ?? {});
            message.info(`토큰 ${ev.usage.total_tokens.toLocaleString()} (오케스트레이터 ${ev.usage.orchestrator_tokens.toLocaleString()} · 에이전트 ${ev.usage.agent_tokens.toLocaleString()})`);
          } else if (ev.type === "error") throw new ApiError(ev.detail, ev.status);
        },
        controller.signal,
      );
    } catch (e) {
      if (controller.signal.aborted) message.info("중단했습니다. 이미 끝난 에이전트 실행은 각 에이전트의 대화 목록에 남습니다.");
      else message.error(errorMessage(e));
    } finally {
      if (id) {
        open(id);
        await client.invalidateQueries({ queryKey: ["orchestration", id] });
      }
      await Promise.all([client.invalidateQueries({ queryKey: ["orchestrations"] }), client.invalidateQueries({ queryKey: ["me"] })]);
      setLive(null);
    }
  };

  const remove = useMutation({
    mutationFn: (id: number) => api.del(`/orchestrations/${id}`),
    onSuccess: (_, id) => {
      if (id === orchId) open(null);
      client.invalidateQueries({ queryKey: ["orchestrations"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  const turns = live ? live.base : orchId ? (detail.data?.turns ?? []) : [];

  return (
    <div style={{ display: "flex", gap: 16, alignItems: "flex-start", flexWrap: "wrap" }}>
      <div style={{ width: 260, flex: "0 0 260px" }}>
        <Button block type="primary" ghost icon={<PlusOutlined />} disabled={!!live} onClick={() => open(null)} data-testid="new-orchestration">
          새 요청
        </Button>
        <div style={{ marginTop: 10, maxHeight: "65vh", overflowY: "auto" }}>
          {(works.data ?? []).map((w) => (
            <div
              key={w.id}
              onClick={() => !live && open(w.id)}
              style={{ display: "flex", alignItems: "center", gap: 4, padding: "6px 8px", borderRadius: 6, cursor: live ? "default" : "pointer", background: w.id === orchId ? "#e8f1fd" : undefined }}
            >
              <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={`${w.title} · ${w.updated_local}`}>
                {SOURCE[w.source] && <Tag>{SOURCE[w.source]}</Tag>}
                {w.title}
              </span>
              <Popconfirm title="이 작업을 지울까요?" description="에이전트별 실행 대화는 각 에이전트의 대화 목록에 남습니다." onConfirm={() => remove.mutate(w.id)}>
                <Button type="text" size="small" icon={<DeleteOutlined />} aria-label="작업 삭제" onClick={(e) => e.stopPropagation()} />
              </Popconfirm>
            </div>
          ))}
          {works.data?.length === 0 && <Typography.Text type="secondary">아직 작업이 없습니다</Typography.Text>}
        </div>
      </div>

      <div style={{ flex: "1 1 480px", minWidth: 0 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          멀티 에이전트
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>
          요청을 입력하면 오케스트레이터가 일을 나눠 내가 쓸 수 있는 에이전트 여러 개에게 맡기고, 결과를 모아 답합니다. 데이터 접근 권한은 데이터 플랫폼이 판단하며, 거부된 내용은 사유와 함께
          알려 드립니다. 이어서 물으면 같은 작업에서 맥락을 유지합니다.
        </Typography.Paragraph>
        <Typography.Paragraph type="secondary" style={{ fontSize: 12.5 }}>
          {DRAFT_NOTICE}
        </Typography.Paragraph>
        <PiiNotice masked={notice} />

        <div style={{ minHeight: 160 }}>
          {detail.isLoading && orchId && !live && <Spin />}
          {detail.isError && !live && <Typography.Text type="danger">{errorMessage(detail.error)}</Typography.Text>}
          {turns.map((t) => (
            <div key={t.turn}>
              <Bubble who="user">{t.request}</Bubble>
              <Bubble who="assistant">
                <Steps steps={t.steps} />
                {t.answer ? <Md text={t.answer} /> : <Typography.Text type="secondary">(답변 없음 — 실행 중 오류가 났거나 중단되었습니다)</Typography.Text>}
                <FileLinks files={t.files ?? []} />
                {t.run_id && <RunFooter runId={t.run_id} rating={t.rating} />}
              </Bubble>
            </div>
          ))}
          {live && (
            <>
              <Bubble who="user">{live.user}</Bubble>
              <Bubble who="assistant">
                <Steps steps={live.steps} live />
                <LiveLog lines={live.log} waiting={!live.text} />
                {live.text && <Md text={live.text} />}
              </Bubble>
            </>
          )}
          {!live && !turns.length && !detail.isLoading && (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="예) 부서A 3분기 영업 실적을 정리하고 관련 전략 문서 요점도 같이 알려줘" />
          )}
        </div>

        <Composer busy={!!live} placeholder="무엇을 도와드릴까요? Enter 로 보내고 Shift+Enter 로 줄을 바꿉니다" onSend={send} onStop={() => abort.current?.abort()} />
      </div>
    </div>
  );
}
