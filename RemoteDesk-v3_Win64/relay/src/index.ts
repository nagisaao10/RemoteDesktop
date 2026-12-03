import { DurableObject } from "cloudflare:workers";
export interface Env { ROOM: DurableObjectNamespace }
const nameOk = (name: string) => /^[a-z0-9-]{3,24}$/.test(name) && !new Set(['api', 'agent', 'pc', 'admin', 'login']).has(name);
async function sha256hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}
export default {
  async fetch(request: Request, env: Env) {
    const url = new URL(request.url); const parts = url.pathname.split('/').filter(Boolean);
    if (url.pathname === '/') return new Response(PORTAL, { headers: { 'content-type': 'text/html; charset=utf-8', 'content-security-policy': "default-src 'self'; script-src 'unsafe-inline'; connect-src 'self' wss:; style-src 'unsafe-inline'" } });
    if ((parts[0] === 'agent' || parts[0] === 'pc') && nameOk(parts[1] || '')) {
      if (parts[0] === 'pc' && url.pathname === '/pc/' + parts[1] && request.headers.get('Upgrade') !== 'websocket') return Response.redirect(url.origin + '/pc/' + parts[1] + '/', 308);
      return env.ROOM.getByName(parts[1]).fetch(request);
    }
    return new Response('Not found', { status: 404 });
  }
};
type Meta = { role: string; authenticated: boolean; sid?: string };
export class RemoteDeskRoom extends DurableObject {
  pending = new Map<string, { resolve: (v: any) => void, reject: (e: any) => void, timer: ReturnType<typeof setTimeout> }>();
  constructor(ctx: DurableObjectState, env: Env) { super(ctx, env); }
  agentSocket(): WebSocket | null {
    for (const ws of this.ctx.getWebSockets()) {
      const m = ws.deserializeAttachment() as Meta;
      if (m.role === 'agent' && m.authenticated) return ws;
    }
    return null;
  }
  browserSocket(sid: string): WebSocket | null {
    for (const ws of this.ctx.getWebSockets()) {
      const m = ws.deserializeAttachment() as Meta;
      if (m.role === 'browser' && m.sid === sid) return ws;
    }
    return null;
  }
  b64ToBuffer(b64: string): ArrayBuffer {
    const bin = atob(b64); const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }
  async fetch(request: Request) {
    const url = new URL(request.url);
    const kind = url.pathname.split('/')[1];
    if (request.headers.get('Upgrade') === 'websocket') {
      const role = kind === 'agent' ? 'agent' : 'browser';
      if (role === 'browser') {
        const agent = this.agentSocket();
        if (!agent) return new Response('PC is offline', { status: 503 });
        const pair = new WebSocketPair(); const [client, server] = Object.values(pair);
        const sid = Math.random().toString(36).slice(2) + Date.now().toString(36);
        this.ctx.acceptWebSocket(server); server.serializeAttachment({ role, authenticated: false, sid });
        const path = url.pathname.replace(/^\/pc\/[^/]+/, '') || '/';
        agent.send(JSON.stringify({ t: 'ws-open', id: sid, p: path, cookie: request.headers.get('cookie') || '' }));
        return new Response(null, { status: 101, webSocket: client });
      }
      const pair = new WebSocketPair(); const [client, server] = Object.values(pair);
      this.ctx.acceptWebSocket(server); server.serializeAttachment({ role, authenticated: false });
      return new Response(null, { status: 101, webSocket: client });
    }
    if (kind === 'agent') return new Response('WebSocket required', { status: 426 });
    const agent = this.agentSocket();
    if (!agent) return new Response('PC is offline', { status: 503 });
    const path = (url.pathname.replace(/^\/pc\/[^/]+/, '') || '/') + url.search;
    const id = Math.random().toString(36).slice(2) + Date.now().toString(36);
    const body = request.method === 'GET' || request.method === 'HEAD' ? '' : await request.text();
    const result = new Promise<any>((resolve, reject) => {
      const timer = setTimeout(() => { this.pending.delete(id); reject(new Error('timeout')); }, 15000);
      this.pending.set(id, { resolve, reject, timer });
    });
    agent.send(JSON.stringify({ t: 'req', id, m: request.method, p: path, b: body, ct: request.headers.get('content-type') || '', cookie: request.headers.get('cookie') || '' }));
    try {
      const res = await result;
      const headers = new Headers();
      if (res.ct) headers.set('content-type', res.ct);
      if (res.sc) headers.set('set-cookie', res.sc);
      return new Response(res.b ?? '', { status: res.s || 502, headers });
    } catch { return new Response('Relay timeout', { status: 504 }); }
  }
  async webSocketMessage(ws: WebSocket, message: string | ArrayBuffer) {
    const meta = ws.deserializeAttachment() as Meta;
    if (meta.role === 'agent' && !meta.authenticated) {
      if (typeof message !== 'string') return ws.close(4003, 'authentication required');
      const hello = JSON.parse(message); const stored = await this.ctx.storage.get<string>('secret');
      if (!hello.secret) return ws.close(4003, 'invalid host secret');
      const hash = await sha256hex(hello.secret);
      if (!stored) await this.ctx.storage.put('secret', hash);
      else if (stored === hash) { }
      else if (stored === hello.secret) await this.ctx.storage.put('secret', hash);
      else return ws.close(4003, 'invalid host secret');
      ws.serializeAttachment({ role: 'agent', authenticated: true }); return ws.send(JSON.stringify({ type: 'ready' }));
    }
    if (typeof message !== 'string') return;
    let frame: any;
    try { frame = JSON.parse(message); } catch { return; }
    if (meta.role === 'agent') {
      if (frame.t === 'res' && this.pending.has(frame.id)) {
        const p = this.pending.get(frame.id)!;
        this.pending.delete(frame.id); clearTimeout(p.timer); p.resolve(frame);
        return;
      }
      if (frame.t === 'ws' || frame.t === 'wsb') {
        const target = this.browserSocket(frame.id);
        if (target) target.send(frame.t === 'ws' ? frame.d : this.b64ToBuffer(frame.d));
        return;
      }
      if (frame.t === 'ws-close') {
        const target = this.browserSocket(frame.id);
        if (target) target.close(1000, 'pc closed');
        return;
      }
      return;
    }
    const agent = this.agentSocket();
    if (agent && meta.sid) agent.send(JSON.stringify({ t: 'ws', id: meta.sid, d: message }));
  }
  webSocketClose(ws: WebSocket, code: number, reason: string) {
    const meta = ws.deserializeAttachment() as Meta | null;
    if (meta && meta.role === 'browser' && meta.sid) {
      const agent = this.agentSocket();
      if (agent) agent.send(JSON.stringify({ t: 'ws-close', id: meta.sid }));
    }
    if (meta && meta.role === 'agent' && meta.authenticated) {
      for (const [, p] of this.pending) { clearTimeout(p.timer); p.reject(new Error('agent disconnected')); }
      this.pending.clear();
      for (const peer of this.ctx.getWebSockets()) {
        const m = peer.deserializeAttachment() as Meta;
        if (m.role === 'browser') peer.close(1011, 'agent disconnected');
      }
    }
    ws.close(code, reason);
  }
}
const PORTAL = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>RemoteDesk</title><main><h1>RemoteDesk</h1><form id=f><label>PC 名 <input id=n pattern="[a-z0-9-]{3,24}" required autofocus></label><button>接続</button></form><p id=s></p></main><script>const f=document.querySelector('#f'),n=document.querySelector('#n'),s=document.querySelector('#s');n.value=localStorage.rdName||'';f.onsubmit=e=>{e.preventDefault();if(!/^[a-z0-9-]{3,24}$/.test(n.value))return s.textContent='3〜24文字の英小文字・数字・ハイフンで入力してください';localStorage.rdName=n.value;location.href='/pc/'+encodeURIComponent(n.value)}</script>`;