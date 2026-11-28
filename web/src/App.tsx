import {
  ApiOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  LogoutOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Badge, Button, Layout, Menu, Result, Space, Spin, Tag, Typography } from "antd";
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router";
import { api, type Agent, type Me } from "./lib/api";
import { ROLE_COLOR, ROLE_LABEL, useHealth, useMe, useSession } from "./lib/auth";
import { AgentsPage } from "./pages/Agents";
import { ApprovalsPage } from "./pages/Approvals";
import { ConnectionsPage } from "./pages/Connections";
import { DataPlatformPage } from "./pages/DataPlatform";
import { LoginPage } from "./pages/Login";
import { PlaygroundPage } from "./pages/Playground";
import { UsersPage } from "./pages/Users";

export function Root() {
  const me = useMe();
  if (me.isLoading) return <Spin fullscreen />;
  if (me.isError) return <Result status="error" title="백엔드에 연결할 수 없습니다" subTitle={String(me.error)} />;
  return me.data ? <Shell me={me.data} /> : <LoginPage />;
}

function Shell({ me }: { me: Me }) {
  const health = useHealth();
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const isAdmin = me.role === "admin";
  // 승인을 기다리는 MCP 공개 요청 수 (관리자 메뉴에 표시)
  const pending = useQuery({
    queryKey: ["agents", "pending"],
    queryFn: () => api.get<Agent[]>("/agents?mcp_status=pending"),
    enabled: isAdmin,
    refetchInterval: 30_000,
  });
  const mock = health.data?.auth_mode === "mock";

  const items: { key: string; icon: ReactNode; label: ReactNode; show: boolean }[] = [
    { key: "/playground", icon: <ExperimentOutlined />, label: "플레이그라운드", show: true },
    { key: "/agents", icon: <RobotOutlined />, label: "에이전트", show: true },
    {
      key: "/approvals",
      icon: <SafetyCertificateOutlined />,
      label: (
        <Space>
          MCP 공개 승인
          <Badge count={pending.data?.length ?? 0} size="small" />
        </Space>
      ),
      show: isAdmin,
    },
    { key: "/connections", icon: <ApiOutlined />, label: "MCP 연결", show: true },
    { key: "/users", icon: <TeamOutlined />, label: "사용자 (MCP 허용)", show: isAdmin },
    { key: "/data-platform", icon: <DatabaseOutlined />, label: "데이터 플랫폼 (MOCK)", show: isAdmin && mock },
  ];
  const selected = items.find((i) => location.pathname.startsWith(i.key))?.key;

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={230} theme="light" breakpoint="lg" collapsedWidth={0}>
        <div style={{ padding: "18px 20px 10px" }}>
          <Typography.Title level={5} style={{ margin: 0 }}>
            에이전트 플랫폼
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            포털 {mock && <Tag color="orange">MOCK 로그인</Tag>}
          </Typography.Text>
        </div>
        <Menu
          mode="inline"
          selectedKeys={selected ? [selected] : []}
          onClick={(e) => navigate(e.key)}
          items={items.filter((i) => i.show).map(({ key, icon, label }) => ({ key, icon, label }))}
          style={{ borderInlineEnd: 0 }}
        />
      </Layout.Sider>
      <Layout>
        <Layout.Header
          style={{ background: "#fff", padding: "0 20px", display: "flex", justifyContent: "flex-end", alignItems: "center" }}
        >
          <Space size="middle" wrap>
            <span>
              <b>{me.display_name || me.username}</b>{" "}
              <Typography.Text type="secondary">
                {me.username} · {me.department || "부서 없음"}
              </Typography.Text>
            </span>
            <Tag color={ROLE_COLOR[me.role]}>{ROLE_LABEL[me.role]}</Tag>
            <Tag color={me.mcp_allowed ? "green" : "default"}>MCP {me.mcp_allowed ? "허용" : "꺼짐"}</Tag>
            <Typography.Text type="secondary">
              오늘 토큰 {me.tokens_today.toLocaleString()}
              {me.effective_token_limit ? ` / ${me.effective_token_limit.toLocaleString()}` : ""}
            </Typography.Text>
            <Button icon={<LogoutOutlined />} onClick={() => session.logout()}>
              {mock ? "사용자 바꾸기" : "로그아웃"}
            </Button>
          </Space>
        </Layout.Header>
        <Layout.Content style={{ padding: 20 }}>
          <Routes>
            <Route path="/playground" element={<PlaygroundPage me={me} />} />
            <Route path="/agents" element={<AgentsPage me={me} />} />
            <Route path="/approvals" element={isAdmin ? <ApprovalsPage me={me} /> : <Forbidden />} />
            <Route path="/connections" element={<ConnectionsPage me={me} />} />
            <Route path="/users" element={isAdmin ? <UsersPage /> : <Forbidden />} />
            <Route path="/data-platform" element={isAdmin && mock ? <DataPlatformPage /> : <Forbidden />} />
            <Route path="/mock-data" element={<Navigate to="/data-platform" replace />} />
            <Route path="*" element={<Navigate to="/playground" replace />} />
          </Routes>
        </Layout.Content>
      </Layout>
    </Layout>
  );
}

function Forbidden() {
  return <Result status="403" title="이 화면을 볼 권한이 없습니다" />;
}
