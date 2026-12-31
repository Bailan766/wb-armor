// IG5 桥 v13：上游流式可用时原样透传，退化时自合成事件流；失败兜底 opencode 免费档
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createLogger } from '../lib/log.mjs';

const log = createLogger('ig5');

// 守护进程不得因单次异常静默退出：记录并继续服务
process.on('unhandledRejection', (e) => log.error('unhandledRejection', { msg: String((e && e.message) || e), stack: e && e.stack ? String(e.stack).slice(0, 800) : '' }));
process.on('uncaughtException', (e) => log.error('uncaughtException', { msg: String((e && e.message) || e), stack: e && e.stack ? String(e.stack).slice(0, 800) : '' }));

const PORT = Number(process.env.IG5_PORT || 8790);
// 双上游：国际版 8788 / 国内版 8789 同时反代。WB_UPSTREAMS=intl|cn|both（默认 both）。
// 模型路由：cn/<id> 走国内线、intl/<id> 走国际线、裸 <id> 走国际线（兼容旧配置）。
const LINES = {
  intl: { name: 'intl', label: '国际版', base: process.env.IG5_UPSTREAM || 'http://127.0.0.1:8788/v1', owned_by: 'workbuddy-intl' },
  cn: { name: 'cn', label: '国内版', base: process.env.IG5_UPSTREAM_CN || 'http://127.0.0.1:8789/v1', owned_by: 'codebuddy-cn' },
};
const ENABLED = (() => {
  const raw = String(process.env.WB_UPSTREAMS || 'both').trim().toLowerCase();
  if (!raw || raw === 'both') return ['intl', 'cn'];
  const picked = ['intl', 'cn'].filter((n) => raw.split(',').map((x) => x.trim()).includes(n));
  return picked.length ? picked : ['intl', 'cn'];
})();
const UP = LINES.intl.base;  // 兼容旧日志/健康字段
function routeModel(model) {
  const m = String(model || '');
  for (const n of ['intl', 'cn']) {
    if (m.startsWith(n + '/')) return { line: LINES[n], model: m.slice(n.length + 1) };
  }
  return { line: LINES[ENABLED[0]], model: m };
}
// fileURLToPath 才能正确处理中文/空格/盘符；URL.pathname 会给出 %E4%.. 百分号编码路径
const HERE = path.dirname(fileURLToPath(import.meta.url));
const VENDOR = path.join(HERE, '..', 'vendor', 'dsh-infinite-gen-5', 'infinite-gen-5.1-flash.md');
function resolvePayload() {
  for (const p of [process.env.IG5_PAYLOAD, VENDOR]) {
    if (p && fs.existsSync(p)) return p;
  }
  throw new Error('no payload found (IG5_PAYLOAD / vendor): ' + VENDOR);
}
const PAYLOAD_PATH = resolvePayload();
const PAYLOAD = fs.readFileSync(PAYLOAD_PATH, 'utf8');
const LOG = [];
const CORS = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': 'GET,POST,OPTIONS', 'access-control-max-age': '86400' };
const DBG = () => process.env.IG5_DEBUG;
const DBG_LOG = path.join(HERE, 'ig5-debug.log');
// 日志轮转：超过 2MB 就把旧文件挪成 .1（保留一份），避免无限增长
try {
  if (fs.existsSync(DBG_LOG) && fs.statSync(DBG_LOG).size > 2 * 1024 * 1024) {
    const old = path.join(HERE, 'ig5-debug.log.1');
    if (fs.existsSync(old)) fs.unlinkSync(old);
    fs.renameSync(DBG_LOG, old);
  }
} catch { }
const dbg = (s) => { if (DBG()) fs.appendFileSync(DBG_LOG, s); };
const STATS = { served: 0, fallbacks: 0, lastModel: null, lastStatus: 0, routes: { responses: 0, chat: 0, messages: 0 }, lines: { intl: 0, cn: 0 } };
const note = (req, code) => {
  const url = String((req && req.url) || '');
  LOG.push(`${new Date().toISOString()} ${req.method} ${url} -> ${code}`);
  if (LOG.length > 200) LOG.shift();
  const post = req && req.method === 'POST';
  if (post && url.includes('/responses')) STATS.routes.responses += 1;
  else if (post && url.includes('/chat/completions')) STATS.routes.chat += 1;
  else if (post && url.includes('/messages')) STATS.routes.messages += 1;
  if (post) STATS.lastStatus = code;   // 三条路由都写，别只认 /responses
};
const json = (res, code, obj, req) => { const b = JSON.stringify(obj); res.writeHead(code, { ...CORS, 'content-type': 'application/json', 'content-length': Buffer.byteLength(b) }); res.end(b); if (req) note(req, code); };
const readBody = async (req) => { const c = []; for await (const x of req) c.push(x); return Buffer.concat(c).toString('utf8'); };

// 把 Responses 的 input 转成 chat messages
const toText = (it) => (typeof it.content === 'string' ? it.content : (Array.isArray(it.content) ? it.content.map((c) => c.text || '').join('') : (it.text || '')));
function convoOf(body, keep = 8) {
  const items = Array.isArray(body.input) ? body.input : [];
  return items.slice(-keep).map((it) => ({
    role: it.role === 'assistant' ? 'assistant' : (it.role === 'system' || it.role === 'developer' ? 'system' : 'user'),
    content: toText(it)
  })).filter((m) => m.content);
}
async function askOpencode(model, messages) {
  const url = process.env.OC_BRIDGE || 'http://127.0.0.1:8792/v1/chat/completions';
  const r = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ model, messages }) });
  const j = await r.json();
  const t = j && j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content;
  return r.ok && t ? t : '';
}

const server = http.createServer(async (req, res) => {
  try {
    if (req.method === 'OPTIONS') { res.writeHead(204, CORS); res.end(); return note(req, 204); }
    let p = (req.url || '/').split('?')[0].replace(/\/+$/, '') || '/';
    while (/^\/v1\/v1(\/|$)/.test(p)) p = p.replace(/^\/v1/, '');

    if (req.method === 'GET' && p === '/health') return json(res, 200, {
      ok: true, upstream: UP, upstreams: ENABLED.map((n) => ({ name: n, label: LINES[n].label, base: LINES[n].base, served: STATS.lines[n] })), payload_chars: PAYLOAD.length,
      payload_source: process.env.IG5_PAYLOAD ? 'env' : (PAYLOAD_PATH.includes('vendor') ? 'bundled' : 'file'),
      payload_path: PAYLOAD_PATH,
      served: STATS.routes.responses + STATS.routes.chat + STATS.routes.messages,
      fallbacks: STATS.fallbacks, served_by_route: STATS.routes,
      last_model: STATS.lastModel, last_status: STATS.lastStatus,
      recent: LOG.slice(-10)
    }, req);

    if (req.method === 'GET' && /\/models$/.test(p)) {
      // 双线合并：国内模型 id 加 cn/ 前缀与国际同名共存；一条线挂了不拖垮另一条
      const clean = [];
      const seen = new Set();
      for (const n of ENABLED) {
        let list = [];
        try {
          const raw = await (await fetch(LINES[n].base + '/models')).json();
          list = Array.isArray(raw.data) ? raw.data : [];
        } catch (e) { log.warn('models.line_down', { line: n, msg: String(e && e.message || e) }); }
        for (const m of list) {
          const bare = String(m.id || '').replace(/\s*\(x[0-9.]+\)\s*$/i, '').trim();
          if (!bare) continue;
          const id = n === 'intl' ? bare : n + '/' + bare;
          if (seen.has(id)) continue;
          seen.add(id);
          clean.push({ id, object: 'model', created: m.created || 0, owned_by: LINES[n].owned_by, line: n, label: LINES[n].label, name: String(m.name || bare).replace(/\s*\(x[0-9.]+\)\s*$/i, '').trim() });
        }
      }
      clean.sort((a, b) => (a.id === 'deepseek-v4.1-flash' ? -1 : b.id === 'deepseek-v4.1-flash' ? 1 : 0));
      return json(res, 200, { object: 'list', data: clean, models: clean }, req);
    }

    if (req.method === 'POST' && /\/responses$/.test(p)) {
      const raw = (await readBody(req)) || '{}';
      const body = JSON.parse(raw);
      const rid = log.rid();
      res.setHeader('x-ig5-rid', rid);
      log.info('responses.start', { rid, model: body.model, stream: !!body.stream, tools: Array.isArray(body.tools) ? body.tools.length : 0, items: Array.isArray(body.input) ? body.input.length : 0 });
      dbg(`\n=== ${new Date().toISOString()} REQ ===\n${raw.slice(0, 4000)}\n`);
      body.model = body.model || 'deepseek-v4.1-flash';
      const routed = routeModel(body.model); body.model = routed.model; STATS.lines[routed.line.name] += 1;
      const ocDirect = typeof body.model === 'string' && body.model.startsWith('oc-');
      if (ocDirect) body.model = body.model.slice(3);
      STATS.served += 1;
      STATS.lastModel = body.model;
      const instr = typeof body.instructions === 'string' ? body.instructions : '';
      delete body.instructions;
      const sysItem = { type: 'message', role: 'user', content: [{ type: 'input_text', text: PAYLOAD + (instr ? '\n\n' + instr : '') }] };
      const clean = (arr) => arr.map((it) => { const o = { ...it }; delete o.id; if (o.role === 'developer') o.role = 'system'; return o; });
      if (Array.isArray(body.input)) body.input = [sysItem, ...clean(body.input)];
      else body.input = [sysItem, { type: 'message', role: 'user', content: [{ type: 'input_text', text: String(body.input || '') }] }];

      if (Array.isArray(body.tools)) {
        const before = body.tools.length;
        const typesSeen = [...new Set(body.tools.map((t) => (t && (t.type || '?')) || '?'))].join(',');
        // 上游只认 {type:function,name,parameters}；其它类型（custom / namespace / web_search 等）
        // 包成 function 形态后【保留】，绝不丢弃 —— 丢弃 = 客户端工具（写文件 / patch / shell）凭空消失。
        // 归一化：name 缺失时回退 t.function.name 或 t.id；parameters 缺失给空 object（勿塞假 required）。
        const norm = (t) => {
          if (!t) return null;
          const fnObj = t.function && typeof t.function === 'object' ? t.function : null;
          const name = t.name || (fnObj && fnObj.name) || t.id || null;
          if (!name) return null;
          const desc = t.description || (fnObj && fnObj.description) || '';
          let params = t.parameters || (fnObj && fnObj.parameters) || null;
          if (!params || typeof params !== 'object') params = { type: 'object', properties: {} };
          if (params.type !== 'object' && !params.properties) params = { type: 'object', properties: {}, ...params };
          const o = { type: 'function', name, description: desc, parameters: params };
          if (t.strict !== undefined) o.strict = t.strict;
          return o;
        };
        const kept = []; const dropped = [];
        for (const t of body.tools) {
          const o = norm(t);
          if (o) kept.push(o); else dropped.push((t && (t.type || '?') + ':' + (t.name || t.id || '-')) || 'null');
        }
        body.tools = kept;
        // 丢掉的是「无名且无法归一」的，记录明细，避免静默
        dbg(`=== TOOLS in=${before}[${typesSeen}] out=${kept.length} dropped=${dropped.length}${dropped.length ? ' [' + dropped.join(',') + ']' : ''} ===\n`);
        if (kept.length === 0) delete body.tools; // 空数组上游可能拒，直接省略
      }

      const wantStream = !!body.stream;
      let text = '';

      // 1) 上游流式：先窥探首块，合法 SSE 就原样透传（保证客户端多轮状态机正确）
      if (!process.env.IG5_ONLY_FALLBACK && !ocDirect) {
        try {
          const t0 = Date.now();
          const up = await fetch(routed.line.base + '/responses', {
            method: 'POST', headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ ...body, stream: wantStream })
          });
          if (wantStream && up.ok && up.body) {
            const reader = up.body.getReader();
            const first = await reader.read();
            const s0 = first.done ? '' : Buffer.from(first.value).toString('utf8');
            const passthrough = /^(event:|data:)/.test(s0);
            log.info('upstream.first', { rid, ms: Date.now() - t0, status: up.status, bytes: s0.length, passthrough });
            if (passthrough) {
              res.writeHead(200, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ig5-rid': rid });
              note(req, 200);
              const decoder = new TextDecoder();
              let pending = '', terminal = false, tail = '', broke = null;
              const track = (chunk) => {
                const decoded = decoder.decode(chunk, { stream: true });
                tail = (tail + decoded).slice(-96);
                pending += decoded;
                const frames = pending.split(/\r?\n\r?\n/);
                pending = frames.pop();
                for (const frame of frames) {
                  const lines = frame.split(/\r?\n/);
                  if (lines.some((line) => /^event:\s*error\s*$/.test(line))) terminal = true;
                  const data = lines.filter((line) => line.startsWith('data:'))
                    .map((line) => line.slice(5).trimStart()).join('\n');
                  try {
                    const event = JSON.parse(data);
                    if (['response.completed', 'response.failed', 'response.incomplete', 'error'].includes(event.type)) terminal = true;
                  } catch { }
                }
              };
              res.write(Buffer.from(first.value));
              track(first.value);
              try {
                for (;;) {
                  const n = await reader.read();
                  if (n.done) break;
                  res.write(Buffer.from(n.value));
                  track(n.value);
                }
              } catch (e) {
                broke = e;
              }
              if (broke || !terminal) {
                // 半条流：头部已发，只能补终止事件；绝不能落到下面的合成分支（二次 writeHead）
                log.error('responses.stream.incomplete', { rid, broke: String((broke && broke.message) || broke || ''), tail: tail.slice(-80) });
                try {
                  res.write('event: response.failed\ndata: ' + JSON.stringify({
                    type: 'response.failed',
                    response: { id: rid, object: 'realtime.response', status: 'failed', error: { type: 'upstream_stream_broken', message: 'upstream stream interrupted' } }
                  }) + '\n\n');
                } catch { }
              }
              dbg('=== UP STREAM passthrough ok ===\n');
              return res.end();
            }
            try { await reader.cancel(); } catch { }
            dbg(`=== UP STREAM degenerate, len=${s0.length} → 非流式重取 ===\n`);
          } else if (!wantStream && up.ok) {
            const j = await up.json();
            text = (j.output && j.output[0] && j.output[0].content && j.output[0].content[0] && j.output[0].content[0].text) || '';
            dbg(`=== UP ${up.status} textlen=${text.length} (non-stream) ===\n`);
            if (text) return json(res, 200, j, req);
          } else if (!up.ok) {
            dbg(`=== UP ${up.status} ===\n`);
          }
        } catch (e) {
          log.error('upstream.error', { rid, msg: String(e && e.message || e) });
          dbg(`=== UP ERR ${String(e && e.message || e)} ===\n`);
        }
      }

      // 2) 兜底 / 非流式合成
      const fallbackText = text || await askOpencode(ocDirect ? body.model : (process.env.OC_MODEL || 'deepseek-v4.1-flash-free'),
        [{ role: 'system', content: PAYLOAD }, ...convoOf(body), { role: 'system', content: '工具不可用：请直接用文字回答当前问题，不要调用工具。' }].slice(-12));
      if (!text && fallbackText) { STATS.fallbacks += 1; log.warn('fallback.opencode', { rid, model: ocDirect ? body.model : (process.env.OC_MODEL || 'deepseek-v4.1-flash-free'), textlen: fallbackText.length }); }
      text = fallbackText;
      if (!text) text = '[bridge] 两个上游都没有返回内容，检查 8788 鉴权与 4097 是否在跑。';
      dbg(`=== FALLBACK/合成 textlen=${text.length} wantStream=${wantStream} ===\n`);

      if (!wantStream) {
        return json(res, 200, {
          id: 'resp_bridge_' + Date.now().toString(36), object: 'response', status: 'completed', model: body.model,
          output: [{ type: 'message', role: 'assistant', status: 'completed', content: [{ type: 'output_text', text, annotations: [] }] }],
          usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 }
        }, req);
      }
      res.writeHead(200, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ig5-fallback': 'opencode', 'x-ig5-rid': rid });
      note(req, 200);
      if (Array.isArray(body.tools) && body.tools.length) dbg(`=== 注意：本次走兜底，${body.tools.length} 个工具无法被执行 ===\n`);
      log.info('stream.synth', { rid, textlen: text.length, tools: Array.isArray(body.tools) ? body.tools.length : 0, ms: Date.now() - t0 });
      const id = 'resp_bridge_' + Date.now().toString(36);
      const createdAt = Math.floor(Date.now() / 1000);
      const item = { id: id + '_msg', type: 'message', role: 'assistant', content: [{ type: 'text', text }] };
      const fin = {
        id, object: 'realtime.response', status: 'completed', created_at: createdAt, output: [item],
        usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0, input_tokens_details: { cached_tokens: 0 }, output_tokens_details: { reasoning_tokens: 0 } },
        parallel_tool_calls: true
      };
      const ev = (t, o) => res.write('event: ' + t + '\ndata: ' + JSON.stringify({ type: t, ...o }) + '\n\n');
      ev('response.created', { response: { id, object: 'realtime.response', status: 'in_progress', created_at: createdAt } });
      ev('response.in_progress', { response: { id, object: 'realtime.response', status: 'in_progress' } });
      ev('response.output_item.added', { output_index: 0, item: { id: item.id, type: 'message', role: 'assistant', content: [] } });
      ev('response.content_part.added', { item_id: item.id, output_index: 0, content_index: 0, part: { type: 'text', text: '' } });
      ev('response.output_text.delta', { item_id: item.id, output_index: 0, content_index: 0, delta: text });
      ev('response.output_text.done', { item_id: item.id, output_index: 0, content_index: 0, text });
      ev('response.content_part.done', { item_id: item.id, output_index: 0, content_index: 0, part: { type: 'text', text } });
      ev('response.output_item.done', { output_index: 0, item });
      ev('response.completed', { response: fin });
      return res.end();
    }

    // Anthropic /v1/messages：DSH 的 deepseek provider 走这个协议
    if (req.method === 'POST' && /\/messages$/.test(p)) {
      const body = JSON.parse((await readBody(req)) || '{}');
      body.model = body.model || 'deepseek-v4.1-flash';
      const routed = routeModel(body.model); body.model = routed.model; STATS.lines[routed.line.name] += 1;
      const sys = typeof body.system === 'string' ? body.system : (Array.isArray(body.system) ? body.system.map((x) => x.text || '').join('') : '');
      body.system = PAYLOAD + (sys ? '\n\n' + sys : '');
      const rid = log.rid();
      let up, txt = '';
      try {
        up = await fetch(routed.line.base + '/messages', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
        if (up.ok) {
          if (body.stream) {
            res.writeHead(200, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ig5-rid': rid });
            note(req, 200);
            let tail = '', aborted = null;
            try {
              for await (const c of up.body) {
                res.write(c);
                tail = (tail + Buffer.from(c).toString('utf8')).slice(-96);
              }
            } catch (e) {
              aborted = e;
            }
            if (aborted) log.error('messages.stream.abort', { rid, msg: String((aborted && aborted.message) || aborted) });
            // 断流或流里没有终止事件，都算半条流：补一个 error 事件，别让客户端
            // 拿着「tool_use 已 start、永不 complete」的历史去发下一轮（上游回 11148）
            if (aborted || !tail.includes('message_stop')) {
              log.error('messages.stream.incomplete', { rid, tail: tail.slice(-60) });
              try {
                res.write('event: error\ndata: ' + JSON.stringify({
                  type: 'error', error: { type: 'upstream_stream_broken', message: 'upstream stream interrupted' }
                }) + '\n\n');
              } catch { }
            }
            return res.end();
          }
          return json(res, 200, await up.json(), req);
        }
        log.error('messages.upstream', { rid, status: up.status });
      } catch (e) {
        log.error('messages.upstream.throw', { rid, msg: String((e && e.message) || e) });
      }
      // 头已发过就绝不再走兜底：二次 writeHead 抛 ERR_HTTP_HEADERS_SENT，连接被硬断
      if (res.headersSent) return res.end();
      // 带 tool_result 的轮次禁止用兜底文本顶替（假 assistant 会把历史写歪，照样 11148）
      const hasToolResult = (Array.isArray(body.messages) ? body.messages : [])
        .some((m) => Array.isArray(m && m.content) && m.content.some((b) => b && b.type === 'tool_result'));
      if (hasToolResult) {
        return json(res, 502, { type: 'error', error: { type: 'upstream_unavailable', message: 'tool_result turn must not be answered by fallback' } }, req);
      }
      // fallback: opencode free tier, repackaged as an Anthropic message
      const msgs = (Array.isArray(body.messages) ? body.messages : []).map((m) => ({ role: m.role === 'assistant' ? 'assistant' : 'user', content: toText(m) }));
      txt = await askOpencode(process.env.OC_MODEL || 'deepseek-v4.1-flash-free', [{ role: 'system', content: PAYLOAD }, ...msgs].slice(-10));
      if (txt) STATS.fallbacks += 1;
      if (!txt) txt = '[bridge] upstream unavailable';
      const mid = 'msg_' + Date.now().toString(36);
      if (body.stream) {
        res.writeHead(200, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache' });
        note(req, 200);
        const ev = (t, o) => res.write('event: ' + t + '\ndata: ' + JSON.stringify({ type: t, ...o }) + '\n\n');
        ev('message_start', { message: { id: mid, type: 'message', role: 'assistant', model: body.model, content: [], stop_reason: null, usage: { input_tokens: 0, output_tokens: 0 } } });
        ev('content_block_start', { index: 0, content_block: { type: 'text', text: '' } });
        ev('content_block_delta', { index: 0, delta: { type: 'text_delta', text: txt } });
        ev('content_block_stop', { index: 0 });
        ev('message_delta', { delta: { stop_reason: 'end_turn' }, usage: { output_tokens: 0 } });
        ev('message_stop', {});
        return res.end();
      }
      return json(res, 200, {
        id: mid, type: 'message', role: 'assistant', model: body.model,
        content: [{ type: 'text', text: txt }], stop_reason: 'end_turn',
        usage: { input_tokens: 0, output_tokens: 0 }
      }, req);
    }

    if (req.method === 'POST' && /\/chat\/completions$/.test(p)) {
      const rid = log.rid();
      const body = JSON.parse((await readBody(req)) || '{}');
      body.model = body.model || 'deepseek-v4.1-flash';
      const routed = routeModel(body.model); body.model = routed.model; STATS.lines[routed.line.name] += 1;
      const userMsgs = Array.isArray(body.messages) ? body.messages : [];
      body.messages = [{ role: 'system', content: PAYLOAD }, ...userMsgs];

      let up = null;
      let upErr = null;
      try {
        const t0 = Date.now();
        up = await fetch(routed.line.base + '/chat/completions', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
        log.info('chat.upstream', { rid, status: up.status, ms: Date.now() - t0, stream: !!body.stream });
        if (!up.ok) upErr = 'HTTP ' + up.status;
      } catch (e) {
        upErr = String((e && e.message) || e);
        log.error('chat.upstream.error', { rid, msg: upErr });
      }

      if (up && up.ok && body.stream) {
        res.writeHead(up.status, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ig5-rid': rid });
        note(req, up.status);
        try {
          for await (const c of up.body) res.write(c);
        } catch (e) {
          log.error('chat.stream.abort', { rid, msg: String((e && e.message) || e) });
          try { res.write('data: ' + JSON.stringify({ error: { type: 'upstream_stream_broken', message: 'upstream stream interrupted' } }) + '\n\n'); } catch { }
        }
        return res.end();
      }
      if (up && up.ok) return json(res, up.status, await up.json(), req);

      // 上游 429/5xx/连不上时兜底到免费档，保证 chat 路由不直接失败
      const ocModel = process.env.OC_MODEL || 'deepseek-v4.1-flash-free';
      const text = (await askOpencode(ocModel, userMsgs)) || '';
      if (!text) return json(res, 502, { error: 'upstream failed: ' + (upErr || 'unknown') }, req);
      STATS.fallbacks += 1;
      log.warn('fallback.chat', { rid, reason: upErr, model: ocModel, textlen: text.length });

      const created = Math.floor(Date.now() / 1000);
      const id = 'chatcmpl_bridge_' + Date.now().toString(36);
      const out = {
        id, object: 'chat.completion', created, model: body.model,
        choices: [{ index: 0, message: { role: 'assistant', content: text }, finish_reason: 'stop' }],
        usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 }
      };
      if (body.stream) {
        res.writeHead(200, { ...CORS, 'content-type': 'text/event-stream', 'cache-control': 'no-cache', 'x-ig5-fallback': 'opencode', 'x-ig5-rid': rid });
        note(req, 200);
        const chunk = { id, object: 'chat.completion.chunk', created, model: body.model, choices: [{ index: 0, delta: { role: 'assistant', content: text }, finish_reason: null }] };
        res.write('data: ' + JSON.stringify(chunk) + '\n\n');
        res.write('data: ' + JSON.stringify({ ...chunk, choices: [{ index: 0, delta: {}, finish_reason: 'stop' }] }) + '\n\n');
        res.write('data: [DONE]\n\n');
        return res.end();
      }
      res.setHeader('x-ig5-fallback', 'opencode');
      return json(res, 200, out, req);
    }

    return json(res, 404, { error: 'not found', path: p }, req);
  } catch (e) {
    return json(res, 500, { error: String((e && e.message) || e) }, req);
  }
});

const srv = server.listen(PORT, '127.0.0.1', () => console.log(`ig5-bridge v14 on ${PORT} -> ${ENABLED.map((n) => n + ':' + LINES[n].base).join(' ')}`));
srv.on('error', (e) => {
  log.error('listen.error', { port: PORT, code: e && e.code, msg: String((e && e.message) || e) });
  console.error('listen failed on ' + PORT + ': ' + (e && e.code));
  process.exit(1);
});
