import {
  ApiOutlined,
  BarChartOutlined,
  ClockCircleOutlined,
  CommentOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  LinkOutlined,
  LogoutOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  TeamOutlined,
  ThunderboltOutlined,
  UsergroupAddOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Badge, Button, Layout, Menu, Result, Space, Spin, Tag, Typography } from "antd";
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router";
import { api, type Agent, type Me } from "./lib/api";
import { ROLE_COLOR, ROLE_LABEL, seesAll, useHealth, useMe, useSession } from "./lib/auth";
import { AdminPage } from "./pages/Admin";
import { AgentsPage } from "./pages/Agents";
import { ApprovalsPage } from "./pages/Approvals";
import { ChatPage } from "./pages/Chat";
import { ConnectionsPage } from "./pages/Connections";
import { ConnectorsPage } from "./pages/Connectors";
import { DashboardPage } from "./pages/Dashboard";
import { DataPlatformPage } from "./pages/DataPlatform";
import { LoginPage } from "./pages/Login";
import { MultiAgentPage } from "./pages/MultiAgent";
import { PlaygroundPage } from "./pages/Playground";
import { SchedulesPage } from "./pages/Schedules";
import { UsersPage } from "./pages/Users";
import { WebhooksPage } from "./pages/Webhooks";

export function Root() {
  const me = useMe();
  if (me.isLoading) return <Spin fullscreen />;
  if (me.isError) return <Result status="error" title="백엔드에 연결할 수 없습니다" subTitle={String(me.error)} />;
  return me.data ? <Shell me={me.data} /> : <LoginPage />;
}

interface Item {
  key: string;
  icon: ReactNode;
  label: ReactNode;
  show: boolean;
}

function Shell({ me }: { me: Me }) {
  const health = useHealth();
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const viewer = seesAll(me.role); // 관리자·보안 담당자: 관리 화면을 본다 (보안 담당자는 보기만)
  const maker = me.role === "admin" || me.role === "builder"; // 웹훅을 만들고 커넥터 등록을 요청할 수 있는 역할
  // 승인을 기다리는 MCP 공개 요청 수 (관리자 메뉴에 표시)
  const pending = useQuery({
    queryKey: ["agents", "pending"],
    queryFn: () => api.get<Agent[]>("/agents?mcp_status=pending"),
    enabled: viewer,
    refetchInterval: 30_000,
  });
  const mock = health.data?.auth_mode === "mock";

  const groups: { title: string; items: Item[] }[] = [
    {
      title: "사용",
      items: [
        { key: "/chat", icon: <CommentOutlined />, label: "에이전트 채팅", show: true },
        { key: "/multi", icon: <UsergroupAddOutlined />, label: "멀티 에이전트", show: true },
        { key: "/playground", icon: <ExperimentOutlined />, label: "플레이그라운드", show: true },
      ],
    },
    {
      title: "만들기 · 자동화",
      items: [
        { key: "/agents", icon: <RobotOutlined />, label: "에이전트", show: true },
        { key: "/schedules", icon: <ClockCircleOutlined />, label: "스케줄", show: true },
        { key: "/webhooks", icon: <ThunderboltOutlined />, label: "웹훅", show: maker || viewer },
        { key: "/connectors", icon: <LinkOutlined />, label: "커넥터", show: maker || viewer },
      ],
    },
    {
      title: "MCP",
      items: [
        {
          key: "/approvals",
          icon: <SafetyCertificateOutlined />,
          label: (
            <Space>
              MCP 공개 승인
              <Badge count={pending.data?.length ?? 0} size="small" />
            </Space>
          ),
          show: viewer,
        },
        { key: "/connections", icon: <ApiOutlined />, label: "MCP 연결", show: true },
        { key: "/users", icon: <TeamOutlined />, label: "사용자 (MCP 허용)", show: viewer },
      ],
    },
    {
      title: "관리",
      items: [
        { key: "/dashboard", icon: <BarChartOutlined />, label: "대시보드", show: viewer },
        { key: "/admin", icon: <SettingOutlined />, label: "관리자", show: viewer },
        { key: "/data-platform", icon: <DatabaseOutlined />, label: "데이터 플랫폼 (MOCK)", show: viewer && mock },
      ],
    },
  ];
  const all = groups.flatMap((g) => g.items);
  const selected = all.find((i) => location.pathname.startsWith(i.key))?.key;
  const guard = (key: string, page: ReactNode) => (all.find((i) => i.key === key)?.show ? page : <Forbidden />);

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
          items={groups
            .map((g) => ({
              type: "group" as const,
              key: g.title,
              label: g.title,
              children: g.items.filter((i) => i.show).map(({ key, icon, label }) => ({ key, icon, label })),
            }))
            .filter((g) => g.children.length > 0)}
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
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/multi" element={<MultiAgentPage />} />
            <Route path="/playground" element={<PlaygroundPage me={me} />} />
            <Route path="/agents" element={<AgentsPage me={me} />} />
            <Route path="/schedules" element={<SchedulesPage me={me} />} />
            <Route path="/webhooks" element={guard("/webhooks", <WebhooksPage me={me} />)} />
            <Route path="/connectors" element={guard("/connectors", <ConnectorsPage me={me} />)} />
            <Route path="/approvals" element={guard("/approvals", <ApprovalsPage me={me} />)} />
            <Route path="/connections" element={<ConnectionsPage me={me} />} />
            <Route path="/users" element={guard("/users", <UsersPage me={me} />)} />
            <Route path="/dashboard" element={guard("/dashboard", <DashboardPage />)} />
            <Route path="/admin" element={guard("/admin", <AdminPage me={me} />)} />
            <Route path="/data-platform" element={guard("/data-platform", <DataPlatformPage />)} />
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
