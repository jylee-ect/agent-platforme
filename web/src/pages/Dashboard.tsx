import { useQuery } from "@tanstack/react-query";
import { Alert, Card, Col, Collapse, Row, Segmented, Space, Spin, Statistic, Table, Tag, Typography } from "antd";
import { useState, type ReactNode } from "react";
import { BarList, TimeChart } from "../components/Charts";
import { api, errorMessage, type Dashboard, type Feedback } from "../lib/api";

function Tile({ label, value, note, warn }: { label: string; value: number; note?: ReactNode; warn?: boolean }) {
  return (
    <Card size="small" style={{ height: "100%" }}>
      <Statistic title={label} value={value} valueStyle={{ fontSize: 24, fontWeight: 600 }} />
      <div style={{ minHeight: 20, fontSize: 12.5, color: "#6b6b68" }}>
        {warn && value > 0 && <Tag color="orange">확인 필요</Tag>}
        {note}
      </div>
    </Card>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card size="small" title={title} style={{ height: "100%" }}>
      {children}
    </Card>
  );
}

// 관리자 대시보드: 오늘 지표, 일별 추이, 부서·에이전트 분포, 권한 거부, 한도 근접 사용자, 최근 오류, 답변 품질
export function DashboardPage() {
  const [days, setDays] = useState(14);
  const dash = useQuery({ queryKey: ["dashboard", days], queryFn: () => api.get<Dashboard>(`/dashboard?days=${days}`) });
  const dislikes = useQuery({ queryKey: ["feedback", days], queryFn: () => api.get<Feedback[]>(`/feedback?rating=-1&days=${days}&limit=20`) });

  if (dash.isLoading) return <Spin />;
  if (dash.isError || !dash.data) return <Alert type="error" showIcon message="대시보드를 불러오지 못했습니다" description={errorMessage(dash.error)} />;
  const d = dash.data;
  const k = d.kpis;

  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          대시보드
        </Typography.Title>
        <Segmented
          value={days}
          onChange={(v) => setDays(v as number)}
          options={[
            { value: 7, label: "최근 7일" },
            { value: 14, label: "14일" },
            { value: 30, label: "30일" },
          ]}
        />
      </Space>

      <Row gutter={[12, 12]} data-testid="kpis">
        <Col xs={12} md={6}><Tile label="오늘 채팅" value={k.chats_today} note={`멀티 에이전트·라우팅 ${k.routes_today}건`} /></Col>
        <Col xs={12} md={6}><Tile label="오늘 토큰" value={k.tokens_today} /></Col>
        <Col xs={12} md={6}><Tile label="오늘 쓴 사용자" value={k.active_users_today} note={`활성 계정 ${k.active_users} / 전체 ${k.users}`} /></Col>
        <Col xs={12} md={6}><Tile label="에이전트" value={k.agents} note={`전체 공개 ${k.public_agents}개`} /></Col>
        <Col xs={12} md={6}><Tile label="오늘 권한 거부" value={k.denied_today} warn /></Col>
        <Col xs={12} md={6}><Tile label="오늘 오류" value={k.errors_today} warn /></Col>
        <Col xs={12} md={6}><Tile label="한도 80% 이상 사용자" value={k.users_near_limit} warn /></Col>
        <Col xs={12} md={6}><Tile label="승인 대기 중인 도구 실행" value={k.approvals_pending} /></Col>
        <Col xs={12} md={6}><Tile label="오늘 스케줄 실행" value={k.schedule_runs_today} note={`실패·건너뜀 ${k.schedule_failed_today}건 · 켜진 스케줄 ${k.schedules_enabled}개`} /></Col>
        <Col xs={12} md={6}><Tile label="맞는 에이전트 없음 (오늘)" value={k.routes_no_agent_today} /></Col>
        <Col xs={12} md={6}><Tile label={`👍 (최근 ${d.days}일)`} value={k.feedback_up} /></Col>
        <Col xs={12} md={6}><Tile label={`👎 (최근 ${d.days}일)`} value={k.feedback_down} warn /></Col>
      </Row>

      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={24} lg={12}>
          <Panel title="일별 토큰 사용량">
            <TimeChart kind="line" unit="토큰" data={d.daily.map((r) => ({ label: r.date, value: r.tokens }))} />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="일별 채팅 수">
            <TimeChart kind="column" unit="건" data={d.daily.map((r) => ({ label: r.date, value: r.chats }))} />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="부서별 토큰">
            <BarList unit="토큰" empty="기간 안에 사용 기록이 없습니다" rows={d.by_department.map((r) => ({ label: r.department, value: r.tokens }))} />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="에이전트별 채팅 수 (상위 10)">
            <BarList unit="건" empty="기간 안에 채팅이 없습니다" rows={d.top_agents.map((r) => ({ label: r.name, value: r.chats }))} />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="멀티 에이전트·라우팅이 고른 에이전트">
            <BarList unit="회" empty="기간 안에 멀티 에이전트·라우팅 실행이 없습니다" rows={d.routing.map((r) => ({ label: r.agent, value: r.count }))} />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="권한 거부 유형">
            <BarList unit="건" empty="기간 안에 거부된 요청이 없습니다" rows={d.denied_by_action.map((r) => ({ label: r.action, value: r.count }))} />
          </Panel>
        </Col>
      </Row>

      <Collapse
        style={{ marginTop: 12 }}
        items={[
          {
            key: "daily",
            label: "일별 수치 (표)",
            children: (
              <Table
                rowKey="date"
                size="small"
                pagination={false}
                dataSource={[...d.daily].reverse()}
                columns={[
                  { title: "날짜", dataIndex: "date" },
                  { title: "채팅", dataIndex: "chats" },
                  { title: "토큰", dataIndex: "tokens", render: (v: number) => v.toLocaleString() },
                  { title: "멀티 에이전트·라우팅", dataIndex: "routes" },
                  { title: "권한 거부", dataIndex: "denied" },
                  { title: "오류", dataIndex: "errors" },
                ]}
              />
            ),
          },
        ]}
      />

      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={24} lg={12}>
          <Panel title="토큰을 많이 쓴 사용자 (상위 10)">
            <Table
              rowKey="username"
              size="small"
              pagination={false}
              dataSource={d.top_users}
              columns={[
                { title: "사용자", dataIndex: "username" },
                { title: "부서", dataIndex: "department" },
                { title: "채팅", dataIndex: "chats" },
                { title: "토큰", dataIndex: "tokens", render: (v: number) => v.toLocaleString() },
              ]}
            />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="오늘 한도의 80% 이상을 쓴 사용자">
            <Table
              rowKey="username"
              size="small"
              pagination={false}
              locale={{ emptyText: "없습니다" }}
              dataSource={d.near_limit}
              columns={[
                { title: "사용자", dataIndex: "username" },
                { title: "부서", dataIndex: "department" },
                { title: "오늘 토큰", dataIndex: "tokens_today", render: (v: number) => v.toLocaleString() },
                { title: "한도", dataIndex: "limit", render: (v: number) => v.toLocaleString() },
                { title: "사용률", render: (_, r) => `${Math.round((r.tokens_today / r.limit) * 100)}%` },
              ]}
            />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title={`답변 품질 (최근 ${d.days}일)`}>
            <Table
              rowKey="agent"
              size="small"
              pagination={false}
              locale={{ emptyText: "아직 피드백이 없습니다" }}
              dataSource={d.feedback_by_agent}
              columns={[
                { title: "에이전트", dataIndex: "agent" },
                { title: "👍", dataIndex: "up", width: 70 },
                { title: "👎", dataIndex: "down", width: 70 },
                { title: "만족도", width: 90, render: (_, r) => `${Math.round((r.up / (r.up + r.down)) * 100)}%` },
              ]}
            />
            <Typography.Title level={5} style={{ marginTop: 16 }}>
              최근 👎 의견
            </Typography.Title>
            <Table
              rowKey="run_id"
              size="small"
              pagination={false}
              loading={dislikes.isLoading}
              locale={{ emptyText: "없습니다" }}
              dataSource={dislikes.data ?? []}
              columns={[
                { title: "때", dataIndex: "feedback_local", width: 150 },
                { title: "에이전트", render: (_, f) => (f.kind === "orchestrate" ? "멀티 에이전트" : (f.agent_name ?? "-")) },
                { title: "사용자", dataIndex: "user", width: 90 },
                { title: "의견", dataIndex: "comment", render: (c: string | null) => c ?? <Typography.Text type="secondary">(의견 없음)</Typography.Text> },
              ]}
            />
          </Panel>
        </Col>
        <Col xs={24} lg={12}>
          <Panel title="최근 오류">
            <Table
              rowKey={(r) => `${r.time}-${r.action}-${r.username}-${r.error}`}
              size="small"
              pagination={false}
              locale={{ emptyText: "없습니다" }}
              dataSource={d.recent_errors}
              columns={[
                { title: "때", dataIndex: "time", width: 140 },
                { title: "사용자", dataIndex: "username", width: 90 },
                { title: "동작", dataIndex: "action", width: 110 },
                { title: "내용", dataIndex: "error" },
              ]}
            />
          </Panel>
        </Col>
      </Row>
    </>
  );
}
