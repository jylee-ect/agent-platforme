import { DeleteOutlined, DownloadOutlined, InboxOutlined, PlayCircleOutlined, PlusOutlined, ReloadOutlined, UploadOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Empty, Form, Input, InputNumber, Menu, Modal, Popconfirm, Radio, Select, Space, Table, Tabs, Tag, Typography, Upload } from "antd";
import type { TableColumnsType } from "antd";
import { useState } from "react";
import { errorFrom, errorMessage } from "../lib/api";
import { useHealth } from "../lib/auth";
import { MockDataPage } from "./MockData";

// ---------- MOCK 데이터 플랫폼의 범용 테이블 (mock_systems/dp_tables.py 와 맞춘다) ----------

type Cell = string | number | null;
type Row = Record<string, Cell> & { _rid: number };
type ColumnMode = "visible" | "mask" | "hide";
type RowFilterMode = "none" | "department" | "owner";

interface Column {
  name: string;
  type: "text" | "number";
  description: string;
}
interface Scope {
  users: string[];
  departments: string[];
  roles: string[];
}
interface Policy {
  access: "all" | "restricted";
  allow: Scope;
  row_filter: { mode: RowFilterMode; column: string | null };
  columns: Record<string, "mask" | "hide">;
  full_access: Scope;
}
interface TableMeta {
  name: string;
  label: string;
  description: string;
  columns: Column[];
  policy: Policy;
  source: string;
  updated_at: string;
  row_count: number;
}
interface Principal {
  username: string;
  name: string | null;
  department: string | null;
  roles: string[];
  status: string;
}
interface Principals {
  users: Principal[];
  departments: string[];
  roles: string[];
}
interface Catalog {
  tables: TableMeta[];
  principals: Principals;
}
interface RowsPage {
  total: number;
  rows: Row[];
}
interface ImportResult {
  table: TableMeta;
  mode: string;
  created: boolean;
  rows_imported: number;
  renamed_columns: Record<string, string>;
  dropped_columns: string[];
}
interface CallResult {
  status: number;
  elapsed_ms: number;
  body: unknown;
}
interface QueryBody {
  columns: string[];
  rows: Record<string, Cell>[];
  row_count: number;
  truncated: boolean;
  _access?: { decision: string; policy: string; reason: string };
}

const PAGE_SIZE = 50;
const MODE_LABEL: Record<ColumnMode, string> = { visible: "보임", mask: "마스킹", hide: "숨김" };

// 브라우저가 MOCK 데이터 플랫폼을 직접 부른다 (플랫폼 백엔드는 데이터를 저장하지도 중계하지도 않는다)
async function dp<T>(base: string, method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const resp = await fetch(base + path, {
    method,
    headers: body === undefined || form ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  if (!resp.ok) throw await errorFrom(resp);
  return (await resp.json()) as T;
}

/** 숫자 표시: 만 이상만 자릿수 쉼표를 넣는다 (연도 2026 이 2,026 으로 보이지 않게). */
function showNumber(n: number) {
  return Math.abs(n) >= 10000 ? n.toLocaleString() : String(n);
}

function restrictionTags(t: TableMeta) {
  const p = t.policy;
  const masked = Object.values(p.columns).filter((m) => m === "mask").length;
  const hidden = Object.values(p.columns).filter((m) => m === "hide").length;
  return (
    <>
      <Tag color={p.access === "all" ? "green" : "gold"}>{p.access === "all" ? "모든 등록 사용자" : "지정한 대상만"}</Tag>
      {p.row_filter.mode !== "none" && <Tag color="blue">행 필터: {p.row_filter.column} = {p.row_filter.mode === "department" ? "내 부서" : "본인"}</Tag>}
      {masked > 0 && <Tag color="purple">마스킹 {masked}</Tag>}
      {hidden > 0 && <Tag color="red">숨김 {hidden}</Tag>}
    </>
  );
}

export function DataPlatformPage() {
  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        데이터 플랫폼 (MOCK)
      </Typography.Title>
      <Tabs
        items={[
          { key: "tables", label: "테이블", children: <TablesPanel /> },
          { key: "services", label: "고정 서비스 데이터", children: <MockDataPage /> },
        ]}
      />
    </>
  );
}

function TablesPanel() {
  const { message } = App.useApp();
  const client = useQueryClient();
  const health = useHealth();
  const base = health.data?.mock_data_platform_url ?? "";
  const [picked, setPicked] = useState<string | null>(null);
  const [uploading, setUploading] = useState<{ table: string | null } | null>(null);
  const [creating, setCreating] = useState(false);
  const catalog = useQuery({ queryKey: ["dp-tables", base], queryFn: () => dp<Catalog>(base, "GET", "/console/tables"), enabled: !!base });
  const [epoch, setEpoch] = useState(0); // 처음 상태로 되돌리면 올려서 상세 화면을 새로 그린다
  const refresh = () => client.invalidateQueries({ queryKey: ["dp-tables"] });
  // 테이블이 없어질 때는 목록을 먼저 고친다. 전체를 다시 불러오면 없어진 테이블의 행까지 다시 물어 404 가 난다
  const dropped = (next: (old: Catalog) => Catalog) => {
    client.setQueryData<Catalog>(["dp-tables", base], (old) => old && next(old));
    client.removeQueries({ queryKey: ["dp-tables", base, "rows"] });
    setPicked(null);
  };
  const reset = useMutation({
    mutationFn: () => dp<Catalog>(base, "POST", "/console/tables-reset"),
    onSuccess: (fresh) => {
      message.success("기본 테이블만 남기고 처음 상태로 되돌렸습니다");
      dropped(() => fresh);
      setEpoch((n) => n + 1);
    },
    onError: (e) => message.error(errorMessage(e)),
  });

  if (catalog.isError) {
    return (
      <Alert
        type="error"
        showIcon
        message="MOCK 데이터 플랫폼에 연결할 수 없습니다"
        description={`${base} 가 떠 있는지 확인하세요 (run_all.cmd 또는 mock_systems\\run_mock_systems.py). 테이블 기능은 데이터 플랫폼을 다시 띄워야 생깁니다. (${errorMessage(catalog.error)})`}
      />
    );
  }
  const tables = catalog.data?.tables ?? [];
  const principals = catalog.data?.principals ?? { users: [], departments: [], roles: [] };
  const current = tables.find((t) => t.name === picked) ?? tables[0];

  return (
    <>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="에이전트가 SQL 로 조회하는 시험용 테이블입니다"
        description="여기서 만든 테이블은 MOCK 데이터 플랫폼에 저장되고, 에이전트는 데이터 플랫폼 커넥터(dp_tables)의 읽기 전용 SQL 도구로 조회합니다. 누가 어떤 행·컬럼을 보는지는 테이블마다 '컬럼·권한'에서 정하고, 데이터 플랫폼이 요청한 사람 기준으로 적용합니다. 모든 데이터는 가짜여야 합니다."
      />
      <Space style={{ marginBottom: 12 }} wrap>
        <Button type="primary" icon={<UploadOutlined />} onClick={() => setUploading({ table: null })} data-testid="csv-upload">
          CSV 올리기
        </Button>
        <Button icon={<PlusOutlined />} onClick={() => setCreating(true)}>
          빈 테이블 만들기
        </Button>
        <Popconfirm title="모든 테이블을 지우고 기본 테이블만 다시 만들까요?" description="직접 만들거나 올린 테이블과 고친 내용이 모두 사라집니다." onConfirm={() => reset.mutate()}>
          <Button icon={<ReloadOutlined />}>처음 상태로 되돌리기</Button>
        </Popconfirm>
      </Space>
      <div style={{ display: "flex", gap: 16, alignItems: "flex-start", flexWrap: "wrap" }}>
        <div style={{ width: 250, flex: "0 0 250px", background: "#fff", borderRadius: 8, border: "1px solid #eee" }}>
          {tables.length ? (
            <Menu
              mode="inline"
              style={{ borderInlineEnd: 0, borderRadius: 8 }}
              selectedKeys={current ? [current.name] : []}
              onClick={(e) => setPicked(e.key)}
              items={tables.map((t) => ({
                key: t.name,
                style: { height: "auto", lineHeight: 1.4, padding: "8px 14px" },
                label: (
                  <div data-testid={`table-${t.name}`}>
                    <div style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis" }}>{t.label}</div>
                    <div style={{ fontSize: 12, color: "#778" }}>
                      {t.name} · {t.row_count.toLocaleString()}행
                    </div>
                  </div>
                ),
              }))}
            />
          ) : (
            <Empty style={{ padding: 20 }} description={catalog.isLoading ? "불러오는 중" : "테이블이 없습니다. CSV 를 올려 보세요"} />
          )}
        </div>
        <div style={{ flex: "1 1 520px", minWidth: 0 }}>
          {current && (
            <TableDetail
              key={`${current.name}:${epoch}`}
              base={base}
              table={current}
              principals={principals}
              onChanged={refresh}
              onUpload={() => setUploading({ table: current.name })}
              onDeleted={() => dropped((old) => ({ ...old, tables: old.tables.filter((t) => t.name !== current.name) }))}
            />
          )}
        </div>
      </div>
      {uploading && (
        <UploadModal
          base={base}
          tables={tables}
          table={uploading.table}
          onClose={() => setUploading(null)}
          onDone={(name) => {
            setUploading(null);
            setPicked(name);
            refresh();
          }}
        />
      )}
      {creating && (
        <CreateModal
          base={base}
          onClose={() => setCreating(false)}
          onDone={(name) => {
            setCreating(false);
            setPicked(name);
            refresh();
          }}
        />
      )}
    </>
  );
}

function TableDetail({
  base,
  table,
  principals,
  onChanged,
  onUpload,
  onDeleted,
}: {
  base: string;
  table: TableMeta;
  principals: Principals;
  onChanged: () => void;
  onUpload: () => void;
  onDeleted: () => void;
}) {
  const { message } = App.useApp();
  const remove = useMutation({
    mutationFn: () => dp(base, "DELETE", `/console/tables/${encodeURIComponent(table.name)}`),
    onSuccess: () => {
      message.success(`${table.name} 테이블을 삭제했습니다`);
      onDeleted();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <>
      <Space style={{ width: "100%", justifyContent: "space-between" }} align="start" wrap>
        <div>
          <Typography.Title level={5} style={{ margin: 0 }}>
            {table.label} <Typography.Text code>{table.name}</Typography.Text>
          </Typography.Title>
          <div style={{ color: "#667", margin: "4px 0 6px" }}>{table.description || "설명 없음"}</div>
          <div>{restrictionTags(table)}</div>
        </div>
        <Popconfirm title={`${table.name} 테이블을 삭제할까요?`} description="행과 권한 설정이 모두 사라집니다." onConfirm={() => remove.mutate()}>
          <Button danger icon={<DeleteOutlined />}>
            테이블 삭제
          </Button>
        </Popconfirm>
      </Space>
      <Tabs
        style={{ marginTop: 4 }}
        items={[
          { key: "data", label: `데이터 (${table.row_count.toLocaleString()})`, children: <DataTab base={base} table={table} onChanged={onChanged} onUpload={onUpload} /> },
          {
            key: "policy",
            label: "컬럼·권한",
            // 저장하거나 컬럼이 바뀌면 서버 값으로 다시 채운다
            children: <PolicyTab key={table.updated_at} base={base} table={table} principals={principals} onChanged={onChanged} />,
          },
          { key: "query", label: "조회 시험", children: <QueryTab base={base} table={table} principals={principals} /> },
        ]}
      />
    </>
  );
}

// ---------- 데이터: 행 보기·추가·수정·삭제, CSV ----------

function DataTab({ base, table, onChanged, onUpload }: { base: string; table: TableMeta; onChanged: () => void; onUpload: () => void }) {
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<{ row: Row | null } | null>(null);
  const path = `/console/tables/${encodeURIComponent(table.name)}`;
  const rows = useQuery({
    queryKey: ["dp-tables", base, "rows", table.name, page, q],
    queryFn: () => dp<RowsPage>(base, "GET", `${path}/rows?offset=${(page - 1) * PAGE_SIZE}&limit=${PAGE_SIZE}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
  });
  const change = useMutation({
    mutationFn: ({ method, sub, body }: { method: string; sub: string; body?: unknown }) => dp(base, method, path + sub, body),
    onSuccess: () => {
      message.success("반영했습니다. 에이전트의 다음 조회부터 바뀐 데이터가 나옵니다.");
      setEditing(null);
      onChanged();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const columns: TableColumnsType<Row> = [
    ...table.columns.map((c) => {
      const mode = table.policy.columns[c.name];
      return {
        title: (
          <span title={c.description || undefined}>
            {c.name} {mode && <Tag color={mode === "mask" ? "purple" : "red"}>{MODE_LABEL[mode]}</Tag>}
            {table.policy.row_filter.column === c.name && <Tag color="blue">행 필터</Tag>}
          </span>
        ),
        dataIndex: c.name,
        render: (v: Cell) => (v === null || v === undefined ? <Typography.Text type="secondary">∅</Typography.Text> : c.type === "number" ? showNumber(Number(v)) : String(v)),
      };
    }),
    {
      title: "",
      key: "_actions",
      fixed: "right" as const,
      width: 130,
      render: (_: unknown, row: Row) => (
        <Space size={4}>
          <Button size="small" onClick={() => setEditing({ row })}>
            고치기
          </Button>
          <Popconfirm title="이 행을 삭제할까요?" onConfirm={() => change.mutate({ method: "DELETE", sub: `/rows/${row._rid}` })}>
            <Button size="small" danger>
              삭제
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <>
      <Space style={{ marginBottom: 8 }} wrap>
        <Input.Search
          allowClear
          placeholder="값으로 찾기"
          style={{ width: 220 }}
          onSearch={(value) => {
            setQ(value.trim());
            setPage(1);
          }}
        />
        <Button icon={<PlusOutlined />} onClick={() => setEditing({ row: null })}>
          행 추가
        </Button>
        <Button icon={<UploadOutlined />} onClick={onUpload}>
          CSV 로 추가·교체
        </Button>
        <Button icon={<DownloadOutlined />} href={`${base}${path}/export`}>
          CSV 내려받기
        </Button>
      </Space>
      <div style={{ color: "#778", fontSize: 12.5, marginBottom: 6 }}>
        권한을 적용하기 전의 원본입니다. 사용자별로 실제 보이는 모습은 '조회 시험'에서 확인합니다. ∅ 는 빈 값(NULL)입니다.
      </div>
      <Table<Row>
        rowKey="_rid"
        size="small"
        loading={rows.isLoading}
        dataSource={rows.data?.rows ?? []}
        columns={columns}
        scroll={{ x: "max-content" }}
        pagination={{ current: page, pageSize: PAGE_SIZE, total: rows.data?.total ?? 0, showSizeChanger: false, onChange: setPage, hideOnSinglePage: true }}
      />
      {editing && (
        <RowModal
          table={table}
          row={editing.row}
          saving={change.isPending}
          onCancel={() => setEditing(null)}
          onSave={(values) => (editing.row ? change.mutate({ method: "PUT", sub: `/rows/${editing.row._rid}`, body: values }) : change.mutate({ method: "POST", sub: "/rows", body: values }))}
        />
      )}
    </>
  );
}

function RowModal({ table, row, saving, onCancel, onSave }: { table: TableMeta; row: Row | null; saving: boolean; onCancel: () => void; onSave: (values: Record<string, Cell>) => void }) {
  const [form] = Form.useForm();
  return (
    <Modal open title={row ? "행 고치기" : `${table.label}에 행 추가`} okText="저장" cancelText="닫기" confirmLoading={saving} onCancel={onCancel} onOk={() => form.submit()}>
      <Form
        form={form}
        layout="vertical"
        initialValues={row ?? {}}
        // 지운 칸은 빈 값(NULL)으로 보낸다
        onFinish={(values: Record<string, Cell | undefined>) => onSave(Object.fromEntries(table.columns.map((c) => [c.name, values[c.name] ?? null])))}
      >
        {table.columns.map((c) => (
          <Form.Item key={c.name} name={c.name} label={c.name} extra={c.description || undefined} style={{ marginBottom: 10 }}>
            {c.type === "number" ? <InputNumber style={{ width: "100%" }} /> : <Input />}
          </Form.Item>
        ))}
      </Form>
    </Modal>
  );
}

// ---------- 컬럼·권한 ----------

function ScopeEditor({ value, principals, onChange }: { value: Scope; principals: Principals; onChange: (next: Scope) => void }) {
  return (
    <Space direction="vertical" style={{ width: "100%" }} size={6}>
      <Select
        mode="multiple"
        allowClear
        placeholder="사용자"
        style={{ width: "100%" }}
        value={value.users}
        onChange={(users: string[]) => onChange({ ...value, users })}
        options={principals.users.map((u) => ({ value: u.username, label: `${u.username} (${u.name ?? "-"} · ${u.department ?? "-"})` }))}
      />
      <Select
        mode="tags"
        allowClear
        placeholder="부서"
        style={{ width: "100%" }}
        value={value.departments}
        onChange={(departments: string[]) => onChange({ ...value, departments })}
        options={principals.departments.map((d) => ({ value: d, label: d }))}
      />
      <Select
        mode="tags"
        allowClear
        placeholder="역할 (데이터 플랫폼의 역할)"
        style={{ width: "100%" }}
        value={value.roles}
        onChange={(roles: string[]) => onChange({ ...value, roles })}
        options={principals.roles.map((r) => ({ value: r, label: r }))}
      />
    </Space>
  );
}

function PolicyTab({ base, table, principals, onChanged }: { base: string; table: TableMeta; principals: Principals; onChanged: () => void }) {
  const { message } = App.useApp();
  const [label, setLabel] = useState(table.label);
  const [description, setDescription] = useState(table.description);
  const [policy, setPolicy] = useState<Policy>(table.policy);
  const [notes, setNotes] = useState<Record<string, string>>(Object.fromEntries(table.columns.map((c) => [c.name, c.description])));
  const [adding, setAdding] = useState<{ name: string; type: "text" | "number" }>({ name: "", type: "text" });
  const path = `/console/tables/${encodeURIComponent(table.name)}`;
  const run = useMutation({
    mutationFn: ({ method, sub, body }: { method: string; sub: string; body?: unknown; done: string }) => dp(base, method, path + sub, body),
    onSuccess: (_, { done }) => {
      message.success(done);
      onChanged();
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const setMode = (column: string, mode: ColumnMode) => {
    const columns = { ...policy.columns };
    if (mode === "visible") delete columns[column];
    else columns[column] = mode;
    setPolicy({ ...policy, columns });
  };
  const save = () => {
    if (policy.row_filter.mode !== "none" && !policy.row_filter.column) {
      message.error("행 필터의 기준 컬럼을 고르세요");
      return;
    }
    run.mutate({
      method: "PATCH",
      sub: "",
      body: { label, description, columns: table.columns.map((c) => ({ name: c.name, description: notes[c.name] ?? "" })), policy },
      done: "저장했습니다. 다음 조회부터 바로 적용됩니다.",
    });
  };

  return (
    <Form layout="vertical" style={{ maxWidth: 860 }}>
      <Form.Item label="이름표" style={{ marginBottom: 10 }}>
        <Input value={label} onChange={(e) => setLabel(e.target.value)} />
      </Form.Item>
      <Form.Item label="설명" extra="에이전트가 테이블 목록을 볼 때 함께 읽습니다. 무엇이 들어 있는지 적어 두면 SQL 을 더 잘 씁니다." style={{ marginBottom: 14 }}>
        <Input.TextArea autoSize={{ minRows: 1, maxRows: 4 }} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Form.Item>

      <Form.Item label="① 누가 조회할 수 있나" style={{ marginBottom: 14 }}>
        <Radio.Group
          value={policy.access}
          onChange={(e) => setPolicy({ ...policy, access: e.target.value })}
          options={[
            { value: "all", label: "데이터 플랫폼에 등록된 모든 사용자" },
            { value: "restricted", label: "지정한 사용자·부서·역할만" },
          ]}
        />
        {policy.access === "restricted" && (
          <div style={{ marginTop: 8 }}>
            <ScopeEditor value={policy.allow} principals={principals} onChange={(allow) => setPolicy({ ...policy, allow })} />
          </div>
        )}
      </Form.Item>

      <Form.Item label="② 어떤 행을 보나" style={{ marginBottom: 14 }}>
        <Space wrap>
          <Select<RowFilterMode>
            style={{ width: 260 }}
            value={policy.row_filter.mode}
            onChange={(mode) => setPolicy({ ...policy, row_filter: { mode, column: mode === "none" ? null : policy.row_filter.column } })}
            options={[
              { value: "none", label: "모든 행" },
              { value: "department", label: "기준 컬럼이 내 부서인 행만" },
              { value: "owner", label: "기준 컬럼이 본인(아이디·사번·이름)인 행만" },
            ]}
          />
          {policy.row_filter.mode !== "none" && (
            <Select
              style={{ width: 200 }}
              placeholder="기준 컬럼"
              value={policy.row_filter.column}
              onChange={(column: string) => setPolicy({ ...policy, row_filter: { ...policy.row_filter, column } })}
              options={table.columns.map((c) => ({ value: c.name, label: c.name }))}
            />
          )}
        </Space>
      </Form.Item>

      <Form.Item label="③ 컬럼" extra="마스킹: 글자는 첫 글자만, 숫자는 빈 값으로 보입니다. 숨김: 컬럼이 아예 없는 것처럼 보이고 조건에도 쓸 수 없습니다." style={{ marginBottom: 14 }}>
        <Table<Column>
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={table.columns}
          columns={[
            { title: "컬럼", dataIndex: "name", width: 180, render: (name: string, c) => (<><b>{name}</b> <Typography.Text type="secondary">{c.type === "number" ? "숫자" : "글자"}</Typography.Text></>) },
            { title: "설명", render: (_, c) => <Input size="small" value={notes[c.name] ?? ""} onChange={(e) => setNotes({ ...notes, [c.name]: e.target.value })} /> },
            {
              title: "표시",
              width: 120,
              render: (_, c) => (
                <Select<ColumnMode>
                  size="small"
                  style={{ width: 100 }}
                  value={policy.columns[c.name] ?? "visible"}
                  onChange={(mode) => setMode(c.name, mode)}
                  options={(Object.keys(MODE_LABEL) as ColumnMode[]).map((m) => ({ value: m, label: MODE_LABEL[m] }))}
                />
              ),
            },
            {
              title: "",
              width: 70,
              render: (_, c) => (
                <Popconfirm title={`${c.name} 컬럼을 삭제할까요?`} description="모든 행에서 이 컬럼 값이 사라집니다." onConfirm={() => run.mutate({ method: "DELETE", sub: `/columns/${encodeURIComponent(c.name)}`, done: "컬럼을 삭제했습니다" })}>
                  <Button size="small" danger disabled={table.columns.length <= 1}>
                    삭제
                  </Button>
                </Popconfirm>
              ),
            },
          ]}
        />
        <Space style={{ marginTop: 8 }} wrap>
          <Input placeholder="새 컬럼 이름" style={{ width: 180 }} value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} />
          <Select
            style={{ width: 90 }}
            value={adding.type}
            onChange={(type: "text" | "number") => setAdding({ ...adding, type })}
            options={[
              { value: "text", label: "글자" },
              { value: "number", label: "숫자" },
            ]}
          />
          <Button icon={<PlusOutlined />} disabled={!adding.name.trim()} onClick={() => run.mutate({ method: "POST", sub: "/columns", body: adding, done: "컬럼을 추가했습니다 (기존 행은 빈 값)" })}>
            컬럼 추가
          </Button>
        </Space>
      </Form.Item>

      <Form.Item label="④ 전체 열람 (예외)" extra="여기에 든 사용자·부서·역할은 행 필터와 컬럼 마스킹·숨김 없이 전부 봅니다 (①에 없어도 조회할 수 있습니다)." style={{ marginBottom: 16 }}>
        <ScopeEditor value={policy.full_access} principals={principals} onChange={(full_access) => setPolicy({ ...policy, full_access })} />
      </Form.Item>

      <Button type="primary" loading={run.isPending} onClick={save} data-testid="policy-save">
        저장
      </Button>
    </Form>
  );
}

// ---------- 조회 시험: 고른 사용자로 SQL 을 실제 실행 (에이전트가 그 사용자로 조회할 때와 같은 결과) ----------

function QueryTab({ base, table, principals }: { base: string; table: TableMeta; principals: Principals }) {
  const [user, setUser] = useState<string | undefined>(principals.users.find((u) => u.status === "active")?.username);
  const [sql, setSql] = useState(`SELECT * FROM ${table.name} LIMIT 20`);
  const run = useMutation({
    mutationFn: () => dp<CallResult>(base, "POST", "/console/call", { user: user ?? "", service: "tables", path: "/query", params: { sql, max_rows: 100 } }),
  });
  const result = run.data;
  const ok = result?.status === 200 ? (result.body as QueryBody) : null;
  const detail = result && !ok ? (result.body as { detail?: unknown }).detail : null;
  const denied = detail && typeof detail === "object" ? (detail as { policy?: string; reason?: string }) : null;

  return (
    <>
      <div style={{ color: "#778", fontSize: 12.5, marginBottom: 8 }}>
        고른 사용자의 신원으로 데이터 플랫폼에 실제로 조회합니다. 에이전트가 그 사용자의 요청으로 같은 SQL 을 실행할 때와 결과가 같고, 데이터 플랫폼의 판단 기록에도 남습니다.
      </div>
      <Space direction="vertical" style={{ width: "100%" }} size={8}>
        <Select
          style={{ width: 380, maxWidth: "100%" }}
          placeholder="조회할 사용자"
          value={user}
          onChange={setUser}
          data-testid="query-user"
          options={principals.users.map((u) => ({
            value: u.username,
            label: `${u.username} · ${u.name ?? "-"} · ${u.department ?? "-"}${u.roles.length ? ` · ${u.roles.join(", ")}` : ""}${u.status !== "active" ? " · 권한 정지" : ""}`,
          }))}
        />
        <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} value={sql} onChange={(e) => setSql(e.target.value)} style={{ fontFamily: "Consolas, monospace" }} aria-label="SQL" />
        <Button type="primary" icon={<PlayCircleOutlined />} loading={run.isPending} disabled={!sql.trim()} onClick={() => run.mutate()} data-testid="query-run">
          실행
        </Button>
      </Space>
      {run.isError && <Alert style={{ marginTop: 12 }} type="error" showIcon message={errorMessage(run.error)} />}
      {result && (
        <div style={{ marginTop: 12 }} data-testid="query-result">
          {ok ? (
            <>
              <Space wrap style={{ marginBottom: 8 }}>
                <Tag color={ok._access?.decision === "filter" ? "blue" : "green"}>{ok._access?.decision === "filter" ? "허용 (권한에 따라 걸러짐)" : "허용"}</Tag>
                <span>
                  {ok.row_count.toLocaleString()}행{ok.truncated ? " (더 있음)" : ""} · {result.elapsed_ms}ms
                </span>
                <Typography.Text type="secondary">{ok._access?.reason}</Typography.Text>
              </Space>
              <Table<Record<string, Cell>>
                rowKey={(_, i) => String(i)}
                size="small"
                dataSource={ok.rows}
                scroll={{ x: "max-content" }}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                columns={ok.columns.map((name) => ({
                  title: name,
                  dataIndex: name,
                  render: (v: Cell) => (v === null || v === undefined ? <Typography.Text type="secondary">∅</Typography.Text> : String(v)),
                }))}
              />
            </>
          ) : (
            <Alert
              type={result.status === 403 || result.status === 401 ? "warning" : "error"}
              showIcon
              message={result.status === 403 ? "거부 (403)" : result.status === 401 ? "신원 확인 실패 (401)" : `오류 (${result.status})`}
              description={denied ? `${denied.policy ?? ""} ${denied.reason ?? ""}` : String(detail ?? "")}
            />
          )}
        </div>
      )}
    </>
  );
}

// ---------- CSV 올리기 · 빈 테이블 만들기 ----------

function guessName(filename: string): string {
  const base = filename.replace(/\.[^.]+$/, "").replace(/[^\p{L}\p{N}_]+/gu, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return /^\p{L}/u.test(base) ? base : base ? `t_${base}`.slice(0, 40) : "";
}

function UploadModal({ base, tables, table, onClose, onDone }: { base: string; tables: TableMeta[]; table: string | null; onClose: () => void; onDone: (name: string) => void }) {
  const { message, modal } = App.useApp();
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<"create" | "append" | "replace">(table ? "append" : "create");
  const [name, setName] = useState(table ?? "");
  const send = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("name", name.trim());
      form.append("mode", mode);
      form.append("file", file as File);
      return dp<ImportResult>(base, "POST", "/console/tables/import", form);
    },
    onSuccess: (r) => {
      const renamed = Object.entries(r.renamed_columns);
      if (renamed.length || r.dropped_columns.length) {
        modal.info({
          title: `${r.table.name}: ${r.rows_imported.toLocaleString()}행을 올렸습니다`,
          content: (
            <>
              {renamed.length > 0 && <div>컬럼 이름으로 바꾼 머리글: {renamed.map(([to, from]) => `${from || "(빈 머리글)"} → ${to}`).join(", ")}</div>}
              {r.dropped_columns.length > 0 && <div>없어진 컬럼(권한 설정도 함께 정리): {r.dropped_columns.join(", ")}</div>}
            </>
          ),
        });
      } else {
        message.success(`${r.table.name}: ${r.rows_imported.toLocaleString()}행을 올렸습니다`);
      }
      onDone(r.table.name);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  const existing = mode !== "create";

  return (
    <Modal
      open
      title="CSV 올리기"
      okText="올리기"
      cancelText="닫기"
      okButtonProps={{ disabled: !file || !name.trim() }}
      confirmLoading={send.isPending}
      onCancel={onClose}
      onOk={() => send.mutate()}
    >
      <Upload.Dragger
        accept=".csv,.txt,text/csv"
        maxCount={1}
        fileList={file ? [{ uid: "csv", name: file.name, status: "done" }] : []}
        beforeUpload={(f) => {
          setFile(f);
          if (mode === "create" && !name.trim()) setName(guessName(f.name));
          return false; // 고르기만 하고, 올리기 버튼을 누를 때 보낸다
        }}
        onRemove={() => setFile(null)}
      >
        <p className="ant-upload-drag-icon">
          <InboxOutlined />
        </p>
        <p className="ant-upload-text">CSV 파일을 끌어다 놓거나 눌러서 고르세요</p>
        <p className="ant-upload-hint">첫 줄은 컬럼 이름. UTF-8 또는 엑셀 한글(CP949), 10MB·5만 행까지</p>
      </Upload.Dragger>
      <Form layout="vertical" style={{ marginTop: 14 }}>
        <Form.Item label="어떻게 올릴까요" style={{ marginBottom: 10 }}>
          <Radio.Group
            value={mode}
            onChange={(e) => {
              setMode(e.target.value);
              if (e.target.value !== "create" && !tables.some((t) => t.name === name)) setName(table ?? "");
            }}
            options={[
              { value: "create", label: "새 테이블 만들기" },
              { value: "append", label: "있는 테이블에 행 추가" },
              { value: "replace", label: "있는 테이블 전체 교체" },
            ]}
          />
        </Form.Item>
        <Form.Item
          label="테이블 이름"
          style={{ marginBottom: 0 }}
          extra={
            mode === "create"
              ? "SQL 에서 쓸 이름입니다. 글자로 시작하고 글자·숫자·_ 만 (한글 가능). 컬럼 형식(글자·숫자)은 값을 보고 정합니다."
              : mode === "append"
                ? "CSV 의 컬럼은 테이블에 있는 컬럼이어야 합니다 (순서는 달라도 되고, 빠진 컬럼은 빈 값)."
                : "행을 모두 지우고 CSV 내용으로 바꿉니다. 컬럼도 CSV 대로 바뀌며, 이름이 같은 컬럼의 설명·권한은 유지됩니다."
          }
        >
          {existing ? (
            <Select placeholder="테이블 고르기" value={name || undefined} onChange={setName} options={tables.map((t) => ({ value: t.name, label: `${t.label} (${t.name})` }))} />
          ) : (
            <Input placeholder="예: voc_2026" value={name} onChange={(e) => setName(e.target.value)} aria-label="테이블 이름" />
          )}
        </Form.Item>
      </Form>
    </Modal>
  );
}

function CreateModal({ base, onClose, onDone }: { base: string; onClose: () => void; onDone: (name: string) => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const create = useMutation({
    mutationFn: (values: { name: string; label?: string; description?: string; columns: { name: string; type: string }[] }) => dp<TableMeta>(base, "POST", "/console/tables", values),
    onSuccess: (t) => {
      message.success(`${t.name} 테이블을 만들었습니다`);
      onDone(t.name);
    },
    onError: (e) => message.error(errorMessage(e)),
  });
  return (
    <Modal open title="빈 테이블 만들기" okText="만들기" cancelText="닫기" confirmLoading={create.isPending} onCancel={onClose} onOk={() => form.submit()}>
      <Form form={form} layout="vertical" initialValues={{ columns: [{ name: "", type: "text" }] }} onFinish={(values) => create.mutate(values)}>
        <Form.Item name="name" label="테이블 이름" rules={[{ required: true, message: "이름을 적어 주세요" }]} extra="SQL 에서 쓸 이름. 글자로 시작, 글자·숫자·_ 만 (한글 가능)" style={{ marginBottom: 10 }}>
          <Input placeholder="예: dispatch_log" />
        </Form.Item>
        <Form.Item name="label" label="이름표" style={{ marginBottom: 10 }}>
          <Input placeholder="화면에 보일 이름 (비우면 테이블 이름)" />
        </Form.Item>
        <Form.Item name="description" label="설명" style={{ marginBottom: 10 }}>
          <Input placeholder="무엇이 들어 있는 테이블인지" />
        </Form.Item>
        <Form.List name="columns">
          {(fields, { add, remove }) => (
            <>
              <div style={{ marginBottom: 6 }}>컬럼</div>
              {fields.map((field) => (
                <Space key={field.key} align="baseline" style={{ display: "flex", marginBottom: 4 }}>
                  <Form.Item name={[field.name, "name"]} rules={[{ required: true, message: "컬럼 이름" }]} style={{ marginBottom: 0 }}>
                    <Input placeholder="컬럼 이름" style={{ width: 220 }} />
                  </Form.Item>
                  <Form.Item name={[field.name, "type"]} style={{ marginBottom: 0 }}>
                    <Select
                      style={{ width: 90 }}
                      options={[
                        { value: "text", label: "글자" },
                        { value: "number", label: "숫자" },
                      ]}
                    />
                  </Form.Item>
                  <Button size="small" danger disabled={fields.length <= 1} onClick={() => remove(field.name)}>
                    빼기
                  </Button>
                </Space>
              ))}
              <Button icon={<PlusOutlined />} onClick={() => add({ name: "", type: "text" })} style={{ marginTop: 4 }}>
                컬럼 더하기
              </Button>
            </>
          )}
        </Form.List>
      </Form>
    </Modal>
  );
}
