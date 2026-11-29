import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Empty, Input, Modal, Space, Table, Tag, Tooltip, Typography } from "antd";
import { useState } from "react";
import { api, errorMessage, type Agent, type Me } from "../lib/api";

// MCP 공개 승인: 제작자·관리자가 요청한 것을 요청자가 아닌 관리자가 승인하거나 반려한다
export function ApprovalsPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [rejecting, setRejecting] = useState<Agent | null>(null);
  const [note, setNote] = useState("");
  const canDecide = me.role === "admin"; // 보안 담당자는 요청 목록을 보기만 한다
  const pending = useQuery({ queryKey: ["agents", "pending"], queryFn: () => api.get<Agent[]>("/agents?mcp_status=pending") });
  const decide = useMutation({
    mutationFn: ({ agent, action, note }: { agent: Agent; action: "approve" | "reject"; note?: string }) =>
      api.post<Agent>(`/agents/${agent.id}/mcp/${action}`, { note: note || null }),
    onSuccess: (_, { action }) => {
      message.success(action === "approve" ? "승인했습니다. 이제 MCP 로 나갑니다." : "반려했습니다");
      setRejecting(null);
      setNote("");
      client.invalidateQueries({ queryKey: ["agents"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        MCP 공개 승인
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="승인하면 이 에이전트의 답변이 외부 AI 클라이언트로 전달됩니다"
        description="에이전트에 붙은 도구와 문서 범위를 보고, 그 결과가 외부 AI 서비스로 나가도 되는지 판단하세요. 자기가 요청한 건은 승인할 수 없습니다. 승인 뒤 도구나 문서 범위가 바뀌면 다시 승인 대기로 돌아옵니다."
      />
      <Table<Agent>
        rowKey="id"
        loading={pending.isLoading}
        dataSource={pending.data ?? []}
        pagination={false}
        scroll={{ x: 900 }}
        locale={{ emptyText: <Empty description="승인을 기다리는 요청이 없습니다" /> }}
        columns={[
          {
            title: "에이전트",
            render: (_, a) => (
              <>
                <b>{a.name}</b>
                <div style={{ color: "#667", fontSize: 12.5 }}>{a.description}</div>
              </>
            ),
          },
          { title: "소유자", dataIndex: "owner", width: 100 },
          { title: "요청자", dataIndex: "mcp_requested_by", width: 100 },
          { title: "도구", dataIndex: "tools", render: (t: string[]) => (t.length ? t.map((x) => <Tag key={x}>{x}</Tag>) : "없음") },
          { title: "문서 범위", dataIndex: "doc_collections", render: (c: string[]) => (c.length ? c.map((x) => <Tag key={x}>{x}</Tag>) : "제한 없음") },
          { title: "메모", dataIndex: "mcp_note", width: 180 },
          {
            title: "",
            width: 150,
            render: (_, a) => {
              const own = a.mcp_requested_by === me.username;
              if (!canDecide) return <Typography.Text type="secondary">관리자가 승인합니다</Typography.Text>;
              return (
                <Space>
                  <Tooltip title={own ? "자기가 요청한 건은 다른 관리자가 승인해야 합니다" : ""}>
                    <Button type="primary" size="small" disabled={own} loading={decide.isPending} onClick={() => decide.mutate({ agent: a, action: "approve" })}>
                      승인
                    </Button>
                  </Tooltip>
                  <Button size="small" danger onClick={() => setRejecting(a)}>
                    반려
                  </Button>
                </Space>
              );
            },
          },
        ]}
      />
      <Modal
        open={!!rejecting}
        title={`반려: ${rejecting?.name ?? ""}`}
        okText="반려"
        okButtonProps={{ danger: true, disabled: !note.trim(), loading: decide.isPending }}
        cancelText="닫기"
        onCancel={() => setRejecting(null)}
        onOk={() => rejecting && decide.mutate({ agent: rejecting, action: "reject", note })}
      >
        <Typography.Paragraph type="secondary">요청한 사람이 볼 수 있게 사유를 적어 주세요.</Typography.Paragraph>
        <Input.TextArea value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} autoSize={{ minRows: 3 }} />
      </Modal>
    </>
  );
}
