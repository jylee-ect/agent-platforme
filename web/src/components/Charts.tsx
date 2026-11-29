import { Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";

// 차트는 모두 한 계열(한 가지 값)만 그린다 → 색은 하나, 범례 없음(제목이 무엇인지 말한다).
// 글자는 계열 색을 쓰지 않고 본문·보조 글자색을 쓴다. 값은 차트 아래 표(대시보드의 '일별 수치')에도 있다.
const SERIES = "#2a78d6";
const GRID = "#ebebe8";
const TEXT = "#1f1f1f";
const MUTED = "#6b6b68";
const SURFACE = "#fff";

export const compact = (n: number) => (n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(1)}M` : n >= 10_000 ? `${+(n / 1000).toFixed(1)}K` : n.toLocaleString());

export interface Point {
  label: string; // x 축 (날짜)
  value: number;
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

// 눈금: 0 부터 깔끔한 수(1·2·5 × 10ⁿ)로 3~4칸
function ticks(max: number): number[] {
  if (max <= 0) return [0, 1];
  const rough = max / 3;
  const pow = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= rough) ?? 10 * pow);
  const out: number[] = [];
  for (let v = 0; v < max + step; v += step) out.push(v);
  return out;
}

const H = 190;
const PAD = { top: 14, right: 16, bottom: 24, left: 44 };

// 일별 추이. kind=line: 2px 선 + 옅은 면 + 끝점, kind=column: 얇은 막대(위쪽만 둥글게).
// 마우스를 올리면 그 날짜의 값을 보여 준다 (선: 세로 안내선, 막대: 그 막대)
export function TimeChart({ data, kind, unit }: { data: Point[]; kind: "line" | "column"; unit: string }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const innerW = Math.max(0, width - PAD.left - PAD.right);
  const innerH = H - PAD.top - PAD.bottom;
  const yTicks = ticks(Math.max(0, ...data.map((d) => d.value)));
  const yMax = yTicks[yTicks.length - 1];
  const n = data.length;
  const band = n ? innerW / n : 0;
  const x = (i: number) => PAD.left + band * (i + 0.5);
  const y = (v: number) => PAD.top + innerH - (v / yMax) * innerH;
  const everyLabel = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(innerW / 56))));
  const short = (label: string) => label.slice(5); // YYYY-MM-DD → MM-DD
  const barW = Math.min(24, Math.max(2, band - 2)); // 막대 사이 2px 틈
  const points = data.map((d, i) => `${x(i)},${y(d.value)}`).join(" ");
  const last = n - 1;

  return (
    <div ref={ref} style={{ position: "relative", width: "100%" }}>
      {width > 0 && n > 0 && (
        <svg
          width={width}
          height={H}
          role="img"
          aria-label={`일별 ${unit} 추이. 최근 값 ${data[last].value.toLocaleString()}`}
          onMouseMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            const i = Math.floor((e.clientX - box.left - PAD.left) / band);
            setHover(i >= 0 && i < n ? i : null);
          }}
          onMouseLeave={() => setHover(null)}
        >
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke={GRID} strokeWidth={1} />
              <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end" fontSize={11} fill={MUTED}>
                {compact(t)}
              </text>
            </g>
          ))}
          {data.map((d, i) =>
            // 마지막 날짜부터 거꾸로 일정 간격으로 적는다 (가장 최근 날짜는 항상 보인다)
            (last - i) % everyLabel === 0 ? (
              <text key={d.label} x={x(i)} y={H - 6} textAnchor="middle" fontSize={11} fill={MUTED}>
                {short(d.label)}
              </text>
            ) : null,
          )}
          {kind === "column" &&
            data.map((d, i) => {
              const top = y(d.value);
              const h = PAD.top + innerH - top;
              if (h <= 0) return null;
              const r = Math.min(4, barW / 2, h);
              const left = x(i) - barW / 2;
              // 위쪽(값 쪽)만 둥글고 바닥선 쪽은 각지게
              const path = `M${left},${top + h} V${top + r} Q${left},${top} ${left + r},${top} H${left + barW - r} Q${left + barW},${top} ${left + barW},${top + r} V${top + h} Z`;
              return <path key={d.label} d={path} fill={SERIES} opacity={hover === null || hover === i ? 1 : 0.55} />;
            })}
          {kind === "line" && (
            <>
              <polygon points={`${x(0)},${y(0)} ${points} ${x(last)},${y(0)}`} fill={SERIES} opacity={0.1} />
              <polyline points={points} fill="none" stroke={SERIES} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + innerH} stroke={MUTED} strokeWidth={1} />}
              <circle cx={x(hover ?? last)} cy={y(data[hover ?? last].value)} r={5} fill={SERIES} stroke={SURFACE} strokeWidth={2} />
            </>
          )}
        </svg>
      )}
      {hover !== null && data[hover] && (
        <div
          style={{
            position: "absolute",
            top: 0,
            left: Math.min(Math.max(x(hover) - 60, 0), Math.max(0, width - 130)),
            pointerEvents: "none",
            background: SURFACE,
            border: `1px solid ${GRID}`,
            borderRadius: 6,
            boxShadow: "0 2px 8px rgba(0,0,0,.08)",
            padding: "4px 8px",
            fontSize: 12,
            color: TEXT,
            whiteSpace: "nowrap",
          }}
        >
          <span style={{ color: MUTED }}>{data[hover].label}</span> <b>{data[hover].value.toLocaleString()}</b> {unit}
        </div>
      )}
    </div>
  );
}

// 항목별 크기 비교 (가로 막대). 값은 막대 끝에 글자로 적는다. 막대는 바닥(왼쪽)은 각지고 끝만 둥글다
export function BarList({ rows, unit, empty }: { rows: { label: string; value: number }[]; unit: string; empty: string }) {
  if (!rows.length) return <div style={{ color: MUTED, padding: "12px 0" }}>{empty}</div>;
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {rows.map((r) => (
        <Tooltip key={r.label} title={`${r.label}: ${r.value.toLocaleString()} ${unit}`} placement="topLeft">
          <div style={{ display: "grid", gridTemplateColumns: "minmax(90px, 34%) 1fr", columnGap: 10, alignItems: "center", padding: "2px 0" }}>
            <div style={{ color: TEXT, fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.label}</div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
              <div style={{ height: 14, width: `calc((100% - 64px) * ${r.value / max})`, minWidth: r.value > 0 ? 2 : 0, background: SERIES, borderRadius: "0 4px 4px 0" }} />
              <span style={{ fontSize: 12.5, color: TEXT, fontVariantNumeric: "tabular-nums" }}>{compact(r.value)}</span>
            </div>
          </div>
        </Tooltip>
      ))}
    </div>
  );
}
