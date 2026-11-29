import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Switch, Table, Tag, Typography } from "antd";
import { api, errorMessage, type Me, type UserRow } from "../lib/api";
import { ROLE_COLOR, ROLE_LABEL } from "../lib/auth";

// 사용자별 MCP 사용 허용 (관리자). 그 밖의 사용자 관리(추가·역할·한도)는 '관리자' 화면(Admin.tsx)에서 한다
export function UsersPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const canChange = me.role === "admin"; // 보안 담당자는 보기만 한다
  const client = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api.get<UserRow[]>("/users") });
  const toggle = useMutation({
    mutationFn: ({ user, allowed }: { user: UserRow; allowed: boolean }) => api.patch<UserRow>(`/users/${user.id}`, { mcp_allowed: allowed }),
    onSuccess: (u) => {
      message.success(`${u.username}: MCP 사용을 ${u.mcp_allowed ? "허용했습니다" : "껐습니다. 이 사람의 MCP 연결이 모두 끊겼습니다"}`);
      client.invalidateQueries({ queryKey: ["users"] });
      client.invalidateQueries({ queryKey: ["me"] });
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        사용자 (MCP 허용)
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="MCP 사용은 기본으로 꺼져 있습니다"
        description="켜진 사람만 AI 클라이언트에 커넥터를 연결하고 플레이그라운드를 쓸 수 있습니다. 끄면 그 사람의 MCP 연결이 바로 끊깁니다. 사용자 추가, 역할, 토큰 한도는 '관리자' 메뉴에서 바꿉니다."
      />
      <Table<UserRow>
        rowKey="id"
        loading={users.isLoading}
        dataSource={users.data ?? []}
        pagination={{ pageSize: 30, hideOnSinglePage: true }}
        scroll={{ x: 700 }}
        columns={[
          { title: "아이디", dataIndex: "username" },
          { title: "이름", dataIndex: "display_name" },
          { title: "부서", dataIndex: "department" },
          { title: "역할", dataIndex: "role", render: (r: string) => <Tag color={ROLE_COLOR[r]}>{ROLE_LABEL[r] ?? r}</Tag> },
          { title: "상태", dataIndex: "is_active", render: (a: boolean) => (a ? "활성" : <Tag>비활성</Tag>) },
          {
            title: "MCP 사용",
            dataIndex: "mcp_allowed",
            render: (allowed: boolean, user) => (
              <Switch
                checked={allowed}
                checkedChildren="허용"
                unCheckedChildren="꺼짐"
                disabled={!user.is_active || !canChange}
                loading={toggle.isPending && toggle.variables?.user.id === user.id}
                onChange={(next) => toggle.mutate({ user, allowed: next })}
                data-testid={`mcp-switch-${user.username}`}
              />
            ),
          },
        ]}
      />
    </>
  );
}
