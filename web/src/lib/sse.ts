import { errorFrom } from "./api";

// POST 로 받는 스트림(SSE)을 읽는다. 브라우저 기본 EventSource 는 GET 만 되므로 fetch 로 직접 읽는다.
// 이벤트는 "data: {JSON}\n\n" 한 줄씩 온다. 시작 전 오류는 HTTP 오류, 시작 후 오류는 type=error 이벤트로 온다.
// 자동 재시도는 하지 않는다 (같은 요청을 다시 보내면 실행이 두 번 된다).
export async function postStream<E extends { type: string }>(
  path: string,
  body: unknown,
  onEvent: (event: E) => void,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) throw await errorFrom(resp);
  if (!resp.body) throw new Error("스트림을 받을 수 없습니다");
  const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      for (const line of block.split("\n")) {
        if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)) as E);
      }
    }
  }
}
