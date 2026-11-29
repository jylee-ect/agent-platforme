import { PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Drawer, Form, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { useState } from "react";
import { Link } from "react-router";
import { Md } from "../components/Common";
import { api, errorMessage, type Agent, type Me, type Schedule, type ScheduleRun } from "../lib/api";
import { seesAll } from "../lib/auth";

export const RUN_STATUS: Record<string, string> = {
  success: "green",
  running: "blue",
  accepted: "blue",
  failed: "red",
  skipped: "orange",
  no_agent: "orange",
};

// 실행 결과를 연 화면으로 가는 링크 (소유자에게만 번호가 온다)
export function ResultLink(r: { orchestration_id: number | null; conversation_id: number | null; agent_id?: number | null }) {
  if (r.orchestration_id) return <Link to={`/multi?o=${r.orchestration_id}`}>멀티 에이전트 작업 보기</Link>;
  if (r.conversation_id && r.agent_id) return <Link to={`/chat?agent=${r.agent_id}&c=${r.conversation_id}`}>대화 보기</Link>;
  return null;
}

// 스케줄: 정해진 시각(매일·주기·한 번)에 요청을 실행한다. 만든 사람의 권한과 토큰 한도로 실행된다
export function SchedulesPage({ me }: { me: Me }) {
  const { message } = App.useApp();
  const client = useQueryClient();
  const [all, setAll] = useState(false);
  const [creating, setCreating] = useState(false);
  const [history, setHistory] = useState<Schedule | null>(null);
  const list = useQuery({ queryKey: ["schedules", { all }], queryFn: () => api.get<Schedule[]>(`/schedules${all ? "?all=true" : ""}`) });
  const refresh = () => client.invalidateQueries({ queryKey: ["schedules"] });
  const canChange = (s: Schedule) => s.is_mine || me.role === "admin"; // 관리자는 남의 것을 중지·삭제만

  const toggle = useMutation({
    mutationFn: ({ s, enabled }: { s: Schedule; enabled: boolean }) => api.patch<Schedule>(`/schedules/${s.id}`, { enabled }),
    onSuccess: (s) => {
      message.success(`'${s.name}' 을(를) ${s.enabled ? "켰습니다" : "중지했습니다"}`);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (s: Schedule) => api.del(`/schedules/${s.id}`),
    onSuccess: () => {
      message.success("삭제했습니다");
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const runNow = useMutation({
    mutationFn: (s: Schedule) => api.post<ScheduleRun>(`/schedules/${s.id}/run`),
    onSuccess: (r, s) => {
      (r.status === "success" ? message.success : message.warning)(`'${s.name}' 실행 결과: ${r.status}${r.error ? ` — ${r.error}` : ""}`);
      refresh();
      client.invalidateQueries({ queryKey: ["schedule-runs", s.id] });
      client.invalidateQueries({ queryKey: ["me"] });
      setHistory(s);
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  return (
    <>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          스케줄
        </Typography.Title>
        <Space>
          {seesAll(me.role) && (
            <span>
              모든 사용자의 스케줄 보기 <Switch checked={all} onChange={setAll} size="small" />
            </span>
          )}
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)} data-testid="new-schedule">
            스케줄 만들기
          </Button>
        </Space>
      </Space>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="스케줄은 만든 사람의 권한과 토큰 한도로 실행됩니다"
        description="지켜보는 사람이 없으므로 실행 전 승인이 필요한 도구(데이터를 바꾸는 도구)는 빼고 실행합니다. 에이전트를 정하지 않으면 실행할 때마다 멀티 에이전트가 알맞은 에이전트를 골라 처리합니다."
      />
      <Table<Schedule>
        rowKey="id"
        loading={list.isLoading}
        dataSource={list.data ?? []}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        scroll={{ x: 1000 }}
        columns={[
          {
            title: "이름",
            dataIndex: "name",
            render: (name: string, s) => (
              <>
                <b>{name}</b>
                {s.prompt && <div style={{ color: "#667", fontSize: 12.5 }}>{s.prompt}</div>}
              </>
            ),
          },
          ...(all ? [{ title: "소유자", dataIndex: "owner" as const, width: 100 }] : []),
          { title: "실행 대상", width: 170, render: (_, s) => s.agent_name ?? <Tag color="blue">멀티 에이전트</Tag> },
          { title: "주기", dataIndex: "rule", width: 150 },
          { title: "다음 실행", dataIndex: "next_run_local", width: 140, render: (v: string | null) => v ?? "-" },
          {
            title: "최근 실행",
            width: 170,
            render: (_, s) =>
              s.last_run_local ? (
                <>
                  {s.last_run_local} <Tag color={RUN_STATUS[s.last_status ?? ""]}>{s.last_status}</Tag>
                </>
              ) : (
                "-"
              ),
          },
          {
            title: "사용",
            width: 70,
            render: (_, s) => (
              <Switch size="small" checked={s.enabled} disabled={!canChange(s)} onChange={(enabled) => toggle.mutate({ s, enabled })} data-testid={`schedule-switch-${s.id}`} />
            ),
          },
          {
            title: "",
            width: 230,
            render: (_, s) => (
              <Space size={4} wrap>
                {s.is_mine && (
                  <Button size="small" type="primary" ghost loading={runNow.isPending && runNow.variables?.id === s.id} onClick={() => runNow.mutate(s)} data-testid={`schedule-run-${s.id}`}>
                    지금 실행
                  </Button>
                )}
                <Button size="small" onClick={() => setHistory(s)}>
                  실행 이력
                </Button>
                {canChange(s) && (
                  <Popconfirm title={`'${s.name}' 을(를) 삭제할까요?`} onConfirm={() => remove.mutate(s)}>
                    <Button size="small" danger>
                      삭제
                    </Button>
                  </Popconfirm>
                )}
              </Space>
            ),
          },
        ]}
      />
      {creating && <ScheduleForm onClose={() => setCreating(false)} onSaved={refresh} />}
      {history && <RunsDrawer schedule={history} onClose={() => setHistory(null)} />}
    </>
  );
}

function ScheduleForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const type = Form.useWatch("schedule_type", form);
  const agents = useQuery({ queryKey: ["agents", { mine: false }], queryFn: () => api.get<Agent[]>("/agents") });
  const save = useMutation({
    mutationFn: (v: Record<string, unknown>) =>
      api.post<Schedule>("/schedules", {
        name: v.name,
        prompt: v.prompt,
        agent_id: v.agent_id ?? null,
        schedule_type: v.schedule_type,
        daily_time: v.schedule_type === "daily" ? v.daily_time : null,
        interval_minutes: v.schedule_type === "interval" ? v.interval_minutes : null,
        run_at: v.schedule_type === "once" ? v.run_at : null, // 시간대 없는 값 = 서버 현지 시각
      }),
    onSuccess: (s) => {
      message.success(`'${s.name}' 을(를) 만들었습니다. 다음 실행: ${s.next_run_local ?? "-"}`);
      onSaved();
      onClose();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Modal open title="스케줄 만들기" okText="만들기" cancelText="취소" confirmLoading={save.isPending} onOk={() => form.submit()} onCancel={onClose}>
      <Form form={form} layout="vertical" initialValues={{ schedule_type: "daily", daily_time: "09:00", interval_minutes: 60 }} onFinish={(v) => save.mutate(v)}>
        <Form.Item name="name" label="이름" rules={[{ required: true, message: "이름을 입력하세요" }]}>
          <Input maxLength={100} placeholder="예: 아침 관제 요약" />
        </Form.Item>
        <Form.Item name="prompt" label="요청 내용" rules={[{ required: true, message: "요청 내용을 입력하세요" }]}>
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} placeholder="예: 강남 사옥(S-GN01) 오늘 출입 기록과 열린 ITSM 티켓을 요약해줘" />
        </Form.Item>
        <Form.Item name="agent_id" label="실행 대상" extra="비워 두면 실행할 때마다 멀티 에이전트가 알맞은 에이전트를 고릅니다.">
          <Select allowClear showSearch optionFilterProp="label" placeholder="멀티 에이전트 (자동)" options={(agents.data ?? []).map((a) => ({ value: a.id, label: a.name }))} />
        </Form.Item>
        <Form.Item name="schedule_type" label="주기">
          <Radio.Group
            options={[
              { value: "daily", label: "매일" },
              { value: "interval", label: "일정 간격" },
              { value: "once", label: "한 번" },
            ]}
          />
        </Form.Item>
        {type === "daily" && (
          <Form.Item name="daily_time" label="시각 (서버 현지 시각, HH:MM)" rules={[{ required: true, pattern: /^([01]\d|2[0-3]):[0-5]\d$/, message: "09:00 처럼 입력하세요" }]}>
            <Input style={{ width: 120 }} placeholder="09:00" />
          </Form.Item>
        )}
        {type === "interval" && (
          <Form.Item name="interval_minutes" label="간격 (분)" rules={[{ required: true, message: "간격을 입력하세요" }]}>
            <InputNumber min={1} max={10080} />
          </Form.Item>
        )}
        {type === "once" && (
          <Form.Item name="run_at" label="실행 시각 (서버 현지 시각)" rules={[{ required: true, message: "실행 시각을 고르세요" }]}>
            <Input type="datetime-local" style={{ width: 240 }} />
          </Form.Item>
        )}
      </Form>
    </Modal>
  );
}

function RunsDrawer({ schedule, onClose }: { schedule: Schedule; onClose: () => void }) {
  const runs = useQuery({ queryKey: ["schedule-runs", schedule.id], queryFn: () => api.get<ScheduleRun[]>(`/schedules/${schedule.id}/runs`) });
  return (
    <Drawer open size="large" title={`실행 이력: ${schedule.name}`} onClose={onClose}>
      {!schedule.is_mine && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="남의 스케줄은 실행 여부만 보이고, 답변 내용은 소유자만 볼 수 있습니다." />}
      <Table<ScheduleRun>
        rowKey="id"
        size="small"
        loading={runs.isLoading}
        dataSource={runs.data ?? []}
        pagination={false}
        expandable={{
          rowExpandable: (r) => !!(r.reply_preview || r.error),
          expandedRowRender: (r) => (
            <Space direction="vertical" style={{ width: "100%" }}>
              {r.error && <Typography.Text type="danger">{r.error}</Typography.Text>}
              {r.reply_preview && <Md text={r.reply_preview} />}
              <ResultLink {...r} />
            </Space>
          ),
        }}
        columns={[
          { title: "시작", dataIndex: "started_local", width: 150 },
          { title: "방식", dataIndex: "trigger", width: 90, render: (t: string) => (t === "manual" ? "지금 실행" : "예약") },
          { title: "결과", dataIndex: "status", width: 90, render: (s: string) => <Tag color={RUN_STATUS[s]}>{s}</Tag> },
          { title: "에이전트", dataIndex: "agent_name", render: (n: string | null) => n ?? "멀티 에이전트" },
          { title: "토큰", dataIndex: "tokens", width: 90, render: (t: number | null) => t?.toLocaleString() ?? "-" },
        ]}
      />
    </Drawer>
  );
}
