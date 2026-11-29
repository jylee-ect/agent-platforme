import { DislikeOutlined, DownloadOutlined, LikeOutlined, SendOutlined, StopOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { App, Button, Input, Space, Spin, Switch, Tag, Typography } from "antd";
import { useState, type ReactNode } from "react";
import { api, errorMessage, type FileRef, type RunTrace } from "../lib/api";
import { TraceView } from "./Common";

export const DRAFT_NOTICE =
  "AI 답변은 초안입니다. 중요한 내용은 원문이나 담당자 확인 후 사용하세요. 주민등록번호·카드번호·휴대폰번호는 자동으로 가린 뒤 보냅니다. \"…을 워드 파일로 만들어줘\", \"…을 엑셀로 정리해줘\"처럼 요청하면 내려받을 수 있는 파일을 만들어 드립니다.";

// 대화 한 줄. 내 말은 오른쪽, 에이전트 답은 왼쪽
export function Bubble({ who, children }: { who: "user" | "assistant"; children: ReactNode }) {
  const mine = who === "user";
  return (
    <div style={{ display: "flex", justifyContent: mine ? "flex-end" : "flex-start", marginBottom: 12 }}>
      <div
        data-testid={`bubble-${who}`}
        style={{
          maxWidth: mine ? "75%" : "100%",
          width: mine ? undefined : "100%",
          background: mine ? "#e8f1fd" : "#fff",
          border: mine ? "none" : "1px solid #ececec",
          borderRadius: 10,
          padding: "10px 14px",
          whiteSpace: mine ? "pre-wrap" : undefined,
          overflowWrap: "anywhere",
        }}
      >
        {children}
      </div>
    </div>
  );
}

// 답변에서 만든 Word·Excel 파일. 같은 출처라 세션 쿠키로 바로 내려받는다 (만든 본인만)
export function FileLinks({ files }: { files: FileRef[] }) {
  if (!files.length) return null;
  return (
    <Space wrap style={{ margin: "6px 0" }}>
      {files.map((f) => (
        <Button key={f.id} icon={<DownloadOutlined />} href={`/files/${f.id}`} download={f.filename} data-testid={`file-${f.id}`}>
          {f.filename}
        </Button>
      ))}
    </Space>
  );
}

// 답변 아래: 👍/👎(👎 는 이유를 적을 수 있다)와 실행 추적 보기
export function RunFooter({ runId, rating }: { runId: number; rating?: number | null }) {
  const { message } = App.useApp();
  const [sent, setSent] = useState<number | null>(rating ?? null);
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");
  const [showTrace, setShowTrace] = useState(false);
  const trace = useQuery({ queryKey: ["run", runId], queryFn: () => api.get<RunTrace>(`/runs/${runId}`), enabled: showTrace });
  const feedback = useMutation({
    mutationFn: (body: { rating: 1 | -1; comment?: string }) => api.post(`/runs/${runId}/feedback`, body),
    onSuccess: (_, body) => {
      setSent(body.rating);
      setAsking(false);
      message.success(body.rating > 0 ? "의견 감사합니다" : "의견 감사합니다. 개선에 반영하겠습니다.");
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <div style={{ marginTop: 6 }}>
      <Space size={4} wrap>
        <Button
          size="small"
          type={sent === 1 ? "primary" : "text"}
          icon={<LikeOutlined />}
          aria-label="도움이 됐어요"
          onClick={() => feedback.mutate({ rating: 1 })}
          data-testid={`up-${runId}`}
        />
        <Button
          size="small"
          type={sent === -1 ? "primary" : "text"}
          danger={sent === -1}
          icon={<DislikeOutlined />}
          aria-label="아쉬워요"
          onClick={() => setAsking(true)}
          data-testid={`down-${runId}`}
        />
        <Typography.Text type="secondary" style={{ fontSize: 12.5, marginLeft: 8 }}>
          실행 추적 <Switch size="small" checked={showTrace} onChange={setShowTrace} data-testid={`trace-${runId}`} />
        </Typography.Text>
      </Space>
      {asking && (
        <Space.Compact style={{ width: "100%", marginTop: 6 }}>
          <Input
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            maxLength={1000}
            placeholder="무엇이 아쉬웠나요? (관리자에게 공개되며 개선에 쓰입니다)"
            onPressEnter={() => feedback.mutate({ rating: -1, comment: comment || undefined })}
          />
          <Button danger loading={feedback.isPending} onClick={() => feedback.mutate({ rating: -1, comment: comment || undefined })}>
            보내기
          </Button>
          <Button onClick={() => setAsking(false)}>취소</Button>
        </Space.Compact>
      )}
      {showTrace && (
        <div style={{ marginTop: 8 }}>
          {trace.isLoading && <Spin size="small" />}
          {trace.isError && <Typography.Text type="danger">{errorMessage(trace.error)}</Typography.Text>}
          {trace.data && <TraceView traces={[trace.data]} />}
        </div>
      )}
    </div>
  );
}

// 실행 중 진행 상황 (도구 실행·에이전트 위임). 글자는 답변 자리에 바로바로 나온다
export function LiveLog({ lines, waiting }: { lines: string[]; waiting: boolean }) {
  return (
    <div style={{ color: "#667", fontSize: 12.5, marginBottom: 6 }} data-testid="live-log">
      {lines.map((l, i) => (
        <div key={i}>{l}</div>
      ))}
      {waiting && (
        <Space size={6}>
          <Spin size="small" /> 작업 중입니다…
        </Space>
      )}
    </div>
  );
}

export function PiiNotice({ masked }: { masked: Record<string, number> }) {
  const found = Object.entries(masked);
  if (!found.length) return null;
  return (
    <div style={{ marginBottom: 8 }}>
      <Tag color="gold">개인정보 마스킹</Tag>
      <Typography.Text type="secondary">
        개인정보가 감지되어 가린 뒤 보냈습니다: {found.map(([k, v]) => `${k} ${v}건`).join(", ")}
      </Typography.Text>
    </div>
  );
}

// 입력칸. Enter = 보내기, Shift+Enter = 줄바꿈. 실행 중에는 '중단' 버튼이 된다
export function Composer(props: { busy: boolean; disabled?: boolean; placeholder: string; onSend: (text: string) => void; onStop: () => void }) {
  const [text, setText] = useState("");
  const submit = () => {
    const t = text.trim();
    if (!t || props.busy || props.disabled) return;
    setText("");
    props.onSend(t);
  };
  return (
    <div style={{ display: "flex", gap: 8, alignItems: "flex-end" }}>
      <Input.TextArea
        value={text}
        onChange={(e) => setText(e.target.value)}
        autoSize={{ minRows: 1, maxRows: 6 }}
        placeholder={props.placeholder}
        disabled={props.disabled}
        data-testid="composer"
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
      />
      {props.busy ? (
        <Button danger icon={<StopOutlined />} onClick={props.onStop} data-testid="stop">
          중단
        </Button>
      ) : (
        <Button type="primary" icon={<SendOutlined />} onClick={submit} disabled={props.disabled || !text.trim()} data-testid="send">
          보내기
        </Button>
      )}
    </div>
  );
}
