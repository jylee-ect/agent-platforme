import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Descriptions, Empty, Popconfirm, Switch, Table, Typography } from "antd";
import { useState } from "react";
import { api, errorMessage, type McpConnection, type Me } from "../lib/api";
import { seesAll, useHealth } from "../lib/auth";

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("ko-KR") : "-");

// MCP 연결 관리: AI 클라이언트(Claude 등)가 내 권한으로 연결한 목록을 보고 개별로 끊는다
export function ConnectionsPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const health = useHealth();
  const isAdmin = me.role === "admin";
  const viewer = seesAll(me.role); // 보안 담당자도 모든 연결을 본다 (남의 연결을 끊는 것은 관리자만)
  const [all, setAll] = useState(false);
  const list = useQuery({
    queryKey: ["mcp-connections", { all }],
    queryFn: () => api.get<McpConnection[]>(`/mcp-connections${all ? "?all=true" : ""}`),
  });
  const cut = useMutation({
    mutationFn: (id: string) => api.del(`/mcp-connections/${id}`),
    onSuccess: () => {
      message.success("연결을 끊었습니다. 그 클라이언트는 다시 로그인해야 합니다.");
      client.invalidateQueries({ queryKey: ["mcp-connections"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        MCP 연결
      </Typography.Title>
      <Descriptions
        size="small"
        bordered
        column={1}
        style={{ marginBottom: 12, background: "#fff" }}
        items={[
          { key: "url", label: "MCP 주소", children: <Typography.Text copyable>{health.data?.mcp.url ?? "-"}</Typography.Text> },
          { key: "me", label: "내 MCP 사용", children: me.mcp_allowed ? "허용됨" : "꺼져 있음 (관리자가 켜야 연결할 수 있습니다)" },
        ]}
      />
      {health.data?.auth_mode === "mock" && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="테스트용 로그인에서는 실제 AI 클라이언트(Claude 등)를 연결할 수 없습니다"
          description="외부에서 접속되는 주소에서는 '사용자를 골라 들어가는 로그인'을 막아 두었기 때문입니다. 지금은 플레이그라운드로 시험하세요. 플레이그라운드 호출은 연결로 세지 않습니다."
        />
      )}
      {viewer && (
        <div style={{ marginBottom: 8 }}>
          모든 사용자의 연결 보기 <Switch checked={all} onChange={setAll} size="small" />
        </div>
      )}
      <Table<McpConnection>
        rowKey="id"
        loading={list.isLoading}
        dataSource={list.data ?? []}
        pagination={false}
        scroll={{ x: 800 }}
        locale={{ emptyText: <Empty description="연결된 AI 클라이언트가 없습니다" /> }}
        columns={[
          ...(all ? [{ title: "사용자", dataIndex: "username" as const, width: 120 }] : []),
          {
            title: "클라이언트",
            render: (_, c) => (
              <>
                <b>{c.client_name || "(이름 없음)"}</b>
                <div style={{ color: "#667", fontSize: 12.5 }}>클라이언트가 스스로 밝힌 이름입니다 · {c.client_id}</div>
              </>
            ),
          },
          { title: "연결한 때", dataIndex: "connected_at", width: 190, render: when },
          { title: "다시 로그인이 필요한 때", dataIndex: "expires_at", width: 190, render: when },
          {
            title: "",
            width: 90,
            render: (_, c) =>
              (isAdmin || c.user_id === me.id) && (
              <Popconfirm title="이 연결을 끊을까요?" description="이 클라이언트의 토큰이 바로 무효가 됩니다." onConfirm={() => cut.mutate(c.id)}>
                <Button size="small" danger>
                  끊기
                </Button>
              </Popconfirm>
            ),
          },
        ]}
      />
    </>
  );
}
