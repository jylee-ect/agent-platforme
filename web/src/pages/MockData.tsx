import { PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Form, Input, InputNumber, Modal, Popconfirm, Space, Table, Tabs, Tag, Typography } from "antd";
import { useState } from "react";
import { errorFrom, errorMessage } from "../lib/api";
import { useHealth } from "../lib/auth";

interface Column {
  name: string;
  type: "text" | "number";
}
interface Dataset {
  label: string;
  key: string;
  columns: Column[];
  rows: Record<string, string | number>[];
}
interface DataResponse {
  edited: boolean;
  datasets: Record<string, Dataset>;
}

// MOCK 데이터 플랫폼을 브라우저에서 직접 부른다 (플랫폼 백엔드는 데이터 접근에 관여하지 않으므로 중계하지 않는다).
// 그 서버는 이 PC 에서만 열려 있어서, 이 화면도 이 PC 의 브라우저에서만 동작한다.
async function dp<T>(base: string, method: string, path: string, body?: unknown): Promise<T> {
  const resp = await fetch(base + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!resp.ok) throw await errorFrom(resp);
  return (await resp.json()) as T;
}

export function MockDataPage() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const health = useHealth();
  const base = health.data?.mock_data_platform_url ?? "";
  const [editing, setEditing] = useState<{ dataset: string; row: Record<string, string | number> | null } | null>(null);
  const data = useQuery({ queryKey: ["mock-data", base], queryFn: () => dp<DataResponse>(base, "GET", "/console/data"), enabled: !!base });
  const refresh = () => client.invalidateQueries({ queryKey: ["mock-data"] });
  const change = useMutation({
    mutationFn: ({ method, path, body }: { method: string; path: string; body?: unknown }) => dp(base, method, path, body),
    onSuccess: () => {
      message.success("반영했습니다. 에이전트의 다음 조회부터 바뀐 데이터가 나옵니다.");
      setEditing(null);
      refresh();
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  if (data.isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="MOCK 데이터 플랫폼에 연결할 수 없습니다"
        description={`${base} 가 떠 있는지 확인하세요 (mock_systems\\run_mock_systems.py). 이 화면은 그 서버가 떠 있는 PC 의 브라우저에서만 동작합니다. (${errorMessage(data.error)})`}
      />
    );
  }
  const datasets = data.data?.datasets ?? {};

  return (
    <>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 12 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          MOCK 데이터 관리 {data.data?.edited && <Tag color="orange">고친 데이터 사용 중</Tag>}
        </Typography.Title>
        <Popconfirm title="모든 데이터를 처음 상태로 되돌릴까요?" onConfirm={() => change.mutate({ method: "POST", path: "/console/data-reset" })}>
          <Button icon={<ReloadOutlined />}>처음 상태로 되돌리기</Button>
        </Popconfirm>
      </Space>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="실제 데이터 플랫폼이 생기기 전까지 쓰는 시험용 화면입니다"
        description="여기서 바꾼 데이터는 MOCK 데이터 플랫폼에 저장되고, 에이전트는 지금처럼 요청한 사람의 권한으로 그 데이터를 조회합니다. 모든 데이터는 가짜입니다. 누가 무엇을 볼 수 있는지(권한)는 기존 화면의 '데이터 플랫폼 (MOCK)' 메뉴에서 바꿉니다."
      />
      <Tabs
        items={Object.entries(datasets).map(([name, d]) => ({
          key: name,
          label: `${d.label} (${d.rows.length})`,
          children: (
            <>
              <Button icon={<PlusOutlined />} style={{ marginBottom: 8 }} onClick={() => setEditing({ dataset: name, row: null })}>
                행 추가
              </Button>
              <Table
                rowKey={d.key}
                size="small"
                loading={data.isLoading}
                dataSource={d.rows}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                scroll={{ x: "max-content" }}
                columns={[
                  ...d.columns.map((c) => ({
                    title: c.name,
                    dataIndex: c.name,
                    render: (v: string | number) => (c.type === "number" ? Number(v).toLocaleString() : v),
                  })),
                  {
                    title: "",
                    fixed: "right" as const,
                    width: 130,
                    render: (_: unknown, row: Record<string, string | number>) => (
                      <Space size={4}>
                        <Button size="small" onClick={() => setEditing({ dataset: name, row })}>
                          고치기
                        </Button>
                        <Popconfirm
                          title={`${row[d.key]} 을(를) 삭제할까요?`}
                          onConfirm={() => change.mutate({ method: "DELETE", path: `/console/data/${name}/${encodeURIComponent(String(row[d.key]))}` })}
                        >
                          <Button size="small" danger>
                            삭제
                          </Button>
                        </Popconfirm>
                      </Space>
                    ),
                  },
                ]}
              />
            </>
          ),
        }))}
      />
      {editing && (
        <RowModal
          dataset={datasets[editing.dataset]}
          row={editing.row}
          saving={change.isPending}
          onCancel={() => setEditing(null)}
          onSave={(values) => {
            const d = datasets[editing.dataset];
            if (editing.row) {
              change.mutate({ method: "PUT", path: `/console/data/${editing.dataset}/${encodeURIComponent(String(editing.row[d.key]))}`, body: values });
            } else {
              change.mutate({ method: "POST", path: `/console/data/${editing.dataset}`, body: values });
            }
          }}
        />
      )}
    </>
  );
}

function RowModal({
  dataset,
  row,
  saving,
  onCancel,
  onSave,
}: {
  dataset: Dataset;
  row: Record<string, string | number> | null;
  saving: boolean;
  onCancel: () => void;
  onSave: (values: Record<string, string | number>) => void;
}) {
  const [form] = Form.useForm();
  return (
    <Modal open title={row ? `고치기: ${row[dataset.key]}` : `${dataset.label}에 행 추가`} okText="저장" cancelText="닫기" confirmLoading={saving} onCancel={onCancel} onOk={() => form.submit()}>
      <Form form={form} layout="vertical" initialValues={row ?? {}} onFinish={onSave}>
        {dataset.columns.map((c) => (
          <Form.Item key={c.name} name={c.name} label={c.name + (c.name === dataset.key ? " (키)" : "")} rules={c.name === dataset.key ? [{ required: true, message: "키는 비울 수 없습니다" }] : []} style={{ marginBottom: 10 }}>
            {c.type === "number" ? <InputNumber style={{ width: "100%" }} /> : <Input disabled={!!row && c.name === dataset.key} />}
          </Form.Item>
        ))}
      </Form>
    </Modal>
  );
}
