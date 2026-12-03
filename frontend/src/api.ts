import type { RunRequest } from "./types";

const BASE = import.meta.env.VITE_API_BASE ?? "";

/** Turn an error response into a readable message (FastAPI puts it in `detail`). */
async function fail(r: Response): Promise<never> {
  const text = await r.text();
  let msg = text;
  try {
    const d = JSON.parse(text).detail;
    msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((e) => e.msg).join("; ") : text;
  } catch {
    /* not JSON */
  }
  const err = new Error(r.status === 413 || r.status === 422 ? `Input too large or invalid: ${msg}` : msg || `HTTP ${r.status}`);
  (err as Error & { status?: number }).status = r.status;
  throw err;
}

export async function getJSON<T>(path: string): Promise<T> {
  const r = await fetch(BASE + path);
  if (!r.ok) await fail(r);
  return r.json();
}

export async function postJSON<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  if (!r.ok) await fail(r);
  return r.json();
}

/** POST + Server-Sent Events reader (EventSource only supports GET). */
export async function streamRoute(
  req: RunRequest,
  onEvent: (ev: any) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch(BASE + "/api/route", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
  if (!r.ok || !r.body) return fail(r);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data: ")) {
          try {
            onEvent(JSON.parse(line.slice(6)));
          } catch {
            /* ignore malformed */
          }
        }
      }
    }
  }
}

export function fileToDataURL(f: Blob): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result as string);
    r.onerror = rej;
    r.readAsDataURL(f);
  });
}

/** Downscale large images client-side to keep payloads and vision-token costs small. */
export async function compressImage(file: File, maxSide = 1024): Promise<string> {
  const url = await fileToDataURL(file);
  const img = new Image();
  await new Promise((res, rej) => {
    img.onload = res;
    img.onerror = rej;
    img.src = url;
  });
  const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
  if (scale === 1 && file.size < 600_000) return url;
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * scale);
  c.height = Math.round(img.height * scale);
  c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85);
}
