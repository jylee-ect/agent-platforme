import { useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Col, Form, Input, Row, Space, Spin, Tag, Typography } from "antd";
import { useState } from "react";
import { api, errorMessage, type Persona, type Role } from "../lib/api";
import { ROLE_COLOR, ROLE_LABEL, useHealth, useSession } from "../lib/auth";

const ROLE_ORDER: Role[] = ["admin", "security", "builder", "user"];
const ROLE_HELP: Record<Role, string> = {
  admin: "사용자·권한 관리, MCP 공개 승인, 연결 관리, MOCK 데이터 관리",
  security: "모든 에이전트·커넥터·도구를 보고 쓸 수 있고 관리 화면도 봅니다 (바꾸기·승인은 관리자)",
  builder: "에이전트 만들기, MCP 공개 요청, 플레이그라운드 시험",
  user: "MCP 로 에이전트 사용, 내 연결 관리",
};

export function LoginPage() {
  const health = useHealth();
  if (health.isLoading) return <Spin fullscreen />;
  if (health.isError || !health.data) {
    return <Alert type="error" showIcon message="백엔드에 연결할 수 없습니다" description={String(health.error)} style={{ margin: 40 }} />;
  }
  return (
    <div style={{ maxWidth: 980, margin: "0 auto", padding: "48px 16px" }}>
      <Typography.Title level={2} style={{ marginBottom: 4 }}>
        에이전트 플랫폼 포털
      </Typography.Title>
      <Typography.Paragraph type="secondary">
        에이전트를 등록하고, MCP 공개를 관리하고, MCP 로 시험하는 곳입니다.
      </Typography.Paragraph>
      {health.data.auth_mode === "mock" ? <MockLogin /> : <KeyLogin />}
    </div>
  );
}

// 테스트용 로그인: 역할별 사용자 목록에서 골라 들어간다 (SSO 를 붙이기 전까지)
function MockLogin() {
  const { message } = App.useApp();
  const session = useSession();
  const [busy, setBusy] = useState<string | null>(null);
  const personas = useQuery({ queryKey: ["personas"], queryFn: () => api.get<Persona[]>("/auth/personas") });

  const enter = async (username: string) => {
    setBusy(username);
    try {
      await session.login({ username });
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <Alert
        type="warning"
        showIcon
        style={{ marginBottom: 20 }}
        message="테스트용 로그인입니다"
        description="비밀번호 없이 사용자를 골라 들어갑니다. 권한이 다른 사용자로 바꿔 가며 화면과 MCP 동작을 시험할 수 있습니다. 이 PC 안에서만 쓰세요."
      />
      {personas.isLoading && <Spin />}
      {ROLE_ORDER.map((role) => {
        const list = (personas.data ?? []).filter((p) => p.role === role);
        if (!list.length) return null;
        return (
          <div key={role} style={{ marginBottom: 24 }}>
            <Space align="baseline" style={{ marginBottom: 8 }}>
              <Typography.Title level={4} style={{ margin: 0 }}>
                {ROLE_LABEL[role]}
              </Typography.Title>
              <Typography.Text type="secondary">{ROLE_HELP[role]}</Typography.Text>
            </Space>
            <Row gutter={[12, 12]}>
              {list.map((p) => (
                <Col key={p.username} xs={24} sm={12} md={8}>
                  <Card size="small" hoverable onClick={() => enter(p.username)} data-testid={`persona-${p.username}`}>
                    <Space direction="vertical" size={4} style={{ width: "100%" }}>
                      <b>{p.display_name || p.username}</b>
                      <Typography.Text type="secondary">
                        {p.username} · {p.department || "부서 없음"}
                      </Typography.Text>
                      <Space size={4} wrap>
                        <Tag color={ROLE_COLOR[p.role]}>{ROLE_LABEL[p.role]}</Tag>
                        <Tag color={p.mcp_allowed ? "green" : "default"}>MCP {p.mcp_allowed ? "허용" : "꺼짐"}</Tag>
                      </Space>
                      <Button type="primary" size="small" loading={busy === p.username} block>
                        이 사용자로 들어가기
                      </Button>
                    </Space>
                  </Card>
                </Col>
              ))}
            </Row>
          </div>
        );
      })}
    </>
  );
}

function KeyLogin() {
  const { message } = App.useApp();
  const session = useSession();
  const [busy, setBusy] = useState(false);
  return (
    <Card style={{ maxWidth: 420 }}>
      <Form
        layout="vertical"
        onFinish={async ({ api_key }: { api_key: string }) => {
          setBusy(true);
          try {
            await session.login({ api_key });
          } catch (e) {
            message.error(errorMessage(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        <Form.Item name="api_key" label="개인 API 키" rules={[{ required: true, message: "API 키를 입력하세요" }]}>
          <Input.Password autoComplete="off" />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={busy} block>
          로그인
        </Button>
      </Form>
    </Card>
  );
}
