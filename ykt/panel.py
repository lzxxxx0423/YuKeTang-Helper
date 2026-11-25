"""本地控制台：127.0.0.1 上的应用面板（状态 / 日志 / 答题历史 / 模型设置 / 启停）。

安全：所有 /api/* 与 /events 都要求随机 token（启动时生成，嵌在页面里），
防止本机其他进程或浏览器里的恶意网页借面板操作你的雨课堂账号。
"""

from __future__ import annotations

import json
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .app import App

PORT_TRY = [47821, 47822, 47823, 47824]


def _html(port: int, token: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>雨课堂 · 随堂题助手</title>
<style>
:root{{--bg:#0f1115;--card:#181b22;--line:#262b35;--txt:#e6e8ee;--dim:#8b93a5;
--ok:#3ddc84;--warn:#ffb020;--err:#ff5c5c;--brand:#4c8dff;}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--txt);font:14px/1.5 "Microsoft YaHei",system-ui,sans-serif;}}
header{{display:flex;align-items:center;gap:14px;padding:16px 22px;border-bottom:1px solid var(--line);
background:linear-gradient(180deg,#1a1f2a,#12151b);position:sticky;top:0;z-index:9}}
h1{{font-size:16px;margin:0;font-weight:600;letter-spacing:.5px}}
.badge{{font-size:12px;padding:3px 9px;border-radius:20px;border:1px solid var(--line);color:var(--dim)}}
.badge.on{{color:#04170d;background:var(--ok);border-color:transparent;font-weight:700}}
.badge.off{{color:#2a0d0d;background:var(--err);border-color:transparent;font-weight:700}}
.spacer{{flex:1}}
button{{font:inherit;padding:8px 16px;border-radius:8px;border:1px solid var(--line);
background:#222834;color:var(--txt);cursor:pointer;transition:.15s}}
button:hover{{background:#2b3342;border-color:#3a4456}}
button.primary{{background:var(--brand);border-color:transparent;color:#041024;font-weight:700}}
button.primary:hover{{filter:brightness(1.1)}}
button.danger{{background:#3a1c1c;border-color:#5c2a2a;color:#ffb4b4}}
button:disabled{{opacity:.45;cursor:not-allowed}}
.wrap{{padding:18px 22px;display:grid;grid-template-columns:1fr 380px;gap:16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}}
.card h2{{font-size:13px;margin:0 0 12px;color:var(--dim);font-weight:600;letter-spacing:1px;text-transform:uppercase}}
.stage{{font-size:22px;font-weight:700;margin-bottom:6px}}
.meta{{color:var(--dim);font-size:12px}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:14px}}
.kpi{{background:#12151b;border:1px solid var(--line);border-radius:10px;padding:10px 12px}}
.kpi b{{display:block;font-size:22px;line-height:1.2}}
.kpi span{{color:var(--dim);font-size:11px}}
#log{{height:340px;overflow:auto;background:#0b0d11;border:1px solid var(--line);border-radius:10px;
padding:10px;font:12px/1.6 Consolas,"Cascadia Mono",monospace;white-space:pre-wrap}}
#log div{{border-bottom:1px solid #15181f;padding:1px 0}}
.lv-WARNING{{color:var(--warn)}} .lv-ERROR{{color:var(--err)}} .lv-INFO{{color:#a9b6cc}}
.lv-DEBUG{{color:#5c6579}}
table{{width:100%;border-collapse:collapse;font-size:12px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #1f232c;vertical-align:top}}
th{{color:var(--dim);font-weight:500;font-size:11px}}
td.q{{max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.tag{{font-size:11px;padding:1px 7px;border-radius:6px;background:#1e242f;color:#9fb0cc}}
.tag.submitted{{background:#10301f;color:#5be49b}}
.tag.skipped_low_confidence,.tag.skipped_mismatch{{background:#33260d;color:#ffc45c}}
.tag.submit_failed{{background:#331414;color:#ff8a8a}}
.tag.manual_review{{background:#2a1a33;color:#d9a5ff}}
.answer{{color:var(--ok);font-weight:700}}
.conf{{color:var(--dim)}}
input[type=file]{{color:var(--dim);font-size:12px;width:100%}}
input[type=text],input[type=password],select{{width:100%;font:inherit;font-size:13px;padding:7px 9px;
border-radius:8px;border:1px solid var(--line);background:#0b0d11;color:var(--txt)}}
input:focus,select:focus{{outline:none;border-color:var(--brand)}}
label.f{{display:block;font-size:12px;color:var(--dim);margin:10px 0 4px}}
.radio-row{{display:flex;flex-direction:column;gap:8px;margin-top:6px}}
.radio-row label{{display:flex;align-items:center;gap:6px;font-size:13px;cursor:pointer}}
.setmsg{{font-size:12px;margin-top:8px;min-height:16px;white-space:pre-wrap}}
.setmsg.ok{{color:var(--ok)}} .setmsg.bad{{color:var(--err)}}
pre{{margin:8px 0 0;background:#0b0d11;border:1px solid var(--line);border-radius:8px;padding:10px;
font:12px/1.5 Consolas,monospace;white-space:pre-wrap;max-height:220px;overflow:auto}}
.hint{{color:var(--dim);font-size:12px;margin-top:8px}}
.err{{color:var(--err);font-size:12px;margin-top:8px;white-space:pre-wrap}}
</style></head>
<body>
<header>
  <h1>雨课堂 · 随堂题助手</h1>
  <span id="badge" class="badge">未启动</span>
  <span class="spacer"></span>
  <button id="btnStart" class="primary">开始监听</button>
  <button id="btnStop" class="danger" disabled>停止</button>
  <button id="btnHide">隐身运行</button>
  <button id="btnShow">还原窗口</button>
  <button id="btnCal">校准选择器</button>
  <button id="btnMini">最小化到托盘</button>
</header>

<div class="wrap">
  <div>
    <div class="card">
      <h2>运行状态</h2>
      <div class="stage" id="stage">未启动</div>
      <div class="meta" id="meta">点「开始监听」→ 浏览器窗口扫码登录 → 之后全自动</div>
      <div class="kpis">
        <div class="kpi"><b id="kDetect">0</b><span>检测到题目</span></div>
        <div class="kpi"><b id="kDone">0</b><span>完成处理</span></div>
        <div class="kpi"><b id="kSkip">0</b><span>跳过 · <i id="kSkipWhy" style="font-style:normal">无</i></span></div>
        <div class="kpi"><b id="kTick">0</b><span>轮询次数</span></div>
      </div>
      <div id="lasterr" class="err"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <h2>实时日志</h2>
      <div id="log"></div>
    </div>
  </div>

  <div>
    <div class="card">
      <h2>模型设置</h2>
      <label class="f">厂商（选择后自动填端点，可再改）</label>
      <select id="setProvider"></select>
      <label class="f">API 端点（OpenAI 兼容 /v1）</label>
      <input type="text" id="setBase" placeholder="https://api.deepseek.com/v1">
      <label class="f">模型（必须是多模态，可下拉选也可手填）</label>
      <input type="text" id="setModel" list="modelList" placeholder="如 qwen-vl-max / gpt-4o">
      <datalist id="modelList"></datalist>
      <label class="f">API Key（留空 = 不改动已保存的 key <span id="keyHint"></span>）</label>
      <input type="password" id="setKey" placeholder="sk-...">
      <label class="f">模型答不出来 / 低置信度时</label>
      <div class="radio-row">
        <label><input type="radio" name="fb" value="auto"> 自动处理（原有模式：按配置随机选 / 照交）</label>
        <label><input type="radio" name="fb" value="manual"> 交给我判断（不提交，推送提醒）</label>
      </div>
      <div style="display:flex;gap:10px;margin-top:12px">
        <button id="btnSaveSet" class="primary" style="flex:1">保存设置</button>
        <button id="btnCheckModel" style="flex:1">测试多模态</button>
      </div>
      <div id="setMsg" class="setmsg"></div>
      <div class="hint">保存写入 config.yaml；监听运行中保存需重启监听才生效。</div>
    </div>

    <div class="card" style="margin-top:16px">
      <h2>最近答题</h2>
      <table><thead><tr><th>时间</th><th>答案</th><th>置信</th><th>状态</th><th>题干</th></tr></thead>
      <tbody id="hist"><tr><td colspan="5" class="meta">还没有记录</td></tr></tbody></table>
    </div>

    <div class="card" style="margin-top:16px">
      <h2>离线试识别</h2>
      <input type="file" id="file" accept="image/*">
      <button id="btnTry" style="margin-top:10px;width:100%">识别这张图（不提交）</button>
      <pre id="tryout" style="display:none"></pre>
      <div class="hint">先用这个验证 api_key / 模型名是否正常，别等到上课才发现调不通。</div>
    </div>
  </div>
</div>

<script>
const $ = s => document.querySelector(s);
const TOKEN = {json.dumps(token)};
let lastLogCount = 0;
let es = null;

function setBadge(mode){{
  const b = $('#badge');
  b.className = 'badge';
  const map = {{watching:['监听中','on'], idle:['未启动',''], calibrating:['校准中',''], stopping:['停止中','']}};
  const [t,c] = map[mode] || ['未知',''];
  b.textContent = t; if(c) b.classList.add(c);
  $('#btnStart').disabled = mode !== 'idle';
  $('#btnStop').disabled = mode !== 'watching';
}}

function renderLogs(logs){{
  // 日志文本含模型输出和图片 src 等外部内容：必须用 textContent 渲染，
  // innerHTML 会把 <img onerror=...> 之类注入面板 origin（XSS → 拿到 TOKEN）
  const box = $('#log');
  const near = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
  box.textContent = '';
  logs.forEach(l => {{
    const div = document.createElement('div');
    div.className = 'lv-' + (/^[A-Z]+$/.test(l.level) ? l.level : 'INFO');
    div.textContent = `${{l.ts}} ${{l.msg}}`;
    box.appendChild(div);
  }});
  if(near) box.scrollTop = box.scrollHeight;
}}

function renderSnap(s){{
  setBadge(s.mode);
  $('#stage').textContent = s.stage || '—';
  $('#kDetect').textContent = s.stats.detected;
  $('#kDone').textContent = s.stats.processed;
  $('#kSkip').textContent = s.stats.skipped;
  const why = [];
  if(s.stats.skip_dedupe) why.push('重复' + s.stats.skip_dedupe);
  if(s.stats.skip_cooldown) why.push('冷却' + s.stats.skip_cooldown);
  if(s.stats.skip_no_options) why.push('非题目' + s.stats.skip_no_options);
  $('#kSkipWhy').textContent = why.length ? why.join(' · ') : '无';
  $('#kTick').textContent = s.stats.tick;
  $('#meta').textContent = s.started_at ? `启动于 ${{s.started_at}} · 登录态 ${{s.session_alive ? '正常' : '待确认'}}` : '点「开始监听」→ 浏览器窗口扫码登录 → 之后全自动';
  const err = s.error || '';
  $('#lasterr').textContent = err;
  $('#lasterr').style.display = err ? 'block' : 'none';

  // 历史表：全部用 DOM API + textContent，题干来自 LLM 输出，innerHTML 会被注入 XSS
  const hist = $('#hist');
  hist.textContent = '';
  const histData = s.history || [];
  if(!histData.length){{
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 5; td.className = 'meta'; td.textContent = '还没有记录';
    tr.appendChild(td); hist.appendChild(tr);
  }}
  histData.forEach(h => {{
    const tr = document.createElement('tr');
    const ans = Array.isArray(h.answer) ? h.answer.join(',') : h.answer;
    const cells = [
      ['meta', h.time], ['answer', ans || '-'],
      ['conf', (h.confidence ?? 0).toFixed(2)], [null, h.status], ['q', h.question],
    ];
    cells.forEach(([cls, val], i) => {{
      const td = document.createElement('td');
      if(cls) td.className = cls;
      if(i === 3){{  // 状态列套 tag span
        const sp = document.createElement('span');
        // status 白名单校验：也拼进 className，恶意值不能注入属性
        sp.className = 'tag ' + (/^[a-z_]+$/.test(val) ? val : 'unknown');
        sp.textContent = val;
        td.appendChild(sp);
      }} else {{
        td.textContent = val ?? '';
        if(cls === 'q') td.title = val ?? '';
      }}
      tr.appendChild(td);
    }});
    hist.appendChild(tr);
  }});

  if(s.extra && s.extra.calibration){{
    const c = s.extra.calibration;
    const div = document.createElement('div');
    div.className = 'lv-INFO';
    div.textContent = `[校准] 图片${{c.image_count}}张 / 选项${{c.option_count}}个 · ${{c.verdict}}`;
    $('#log').prepend(div);
  }}
}}

async function api(path, opt) {{
  opt = opt || {{}};
  opt.headers = Object.assign({{'X-Ykt-Token': TOKEN}}, opt.headers || {{}});
  const r = await fetch(path, opt);
  return r.json();
}}

function startSSE(){{
  if(es) es.close();
  es = new EventSource('/events?token=' + encodeURIComponent(TOKEN));
  es.onmessage = ev => {{
    try {{
      const d = JSON.parse(ev.data);
      if(d.snapshot) renderSnap(d.snapshot);
      if(d.logs) renderLogs(d.logs);
      if(d.shutdown) {{ document.body.innerHTML =
        '<div style="padding:60px;text-align:center;color:#8b93a5;font-size:15px">窗口已关闭，监听继续在后台运行。<br>要彻底停止请运行「停止.bat」。</div>'; es.close(); }}
    }} catch(e) {{}}
  }};
}}

$('#btnStart').onclick = async () => {{
  const r = await api('/api/start', {{method:'POST'}});
  if(!r.ok) alert(r.msg);
}};
$('#btnStop').onclick = async () => {{
  const r = await api('/api/stop', {{method:'POST'}});
  if(!r.ok) alert(r.msg);
}};
$('#btnCal').onclick = async () => {{
  if(!confirm('会打开浏览器窗口，请手动点到一节课的随堂题页面，程序自动判断选择器是否可用。继续？')) return;
  const r = await api('/api/calibrate', {{method:'POST'}});
  if(!r.ok) alert(r.msg);
}};
async function winState(state) {{
  const r = await api('/api/browser-window', {{
    method:'POST', headers:{{'Content-Type':'application/json'}},
    body: JSON.stringify({{state}})
  }});
  if(!r.ok) alert(r.msg);
}}
$('#btnHide').onclick = () => winState('minimized');
$('#btnShow').onclick = () => winState('normal');
$('#btnMini').onclick = async () => {{
  await api('/api/minimize', {{method:'POST'}});
}};
$('#btnTry').onclick = async () => {{
  const f = $('#file').files[0];
  if(!f) {{ alert('先选一张题图'); return; }}
  const out = $('#tryout'); out.style.display='block'; out.textContent = '识别中…';
  const fd = new FormData(); fd.append('file', f);
  const r = await api('/api/try', {{method:'POST', body:fd}});
  out.textContent = JSON.stringify(r, null, 2);
}};

// ---------- 模型设置 ----------
let PROVIDERS = [];

async function loadSettings(){{
  const [prov, cur] = await Promise.all([
    api('/api/providers'), api('/api/llm-settings')
  ]);
  PROVIDERS = prov.providers || [];
  const sel = $('#setProvider');
  sel.innerHTML = PROVIDERS.map(p =>
    `<option value="${{p.key}}">${{p.name}}</option>`).join('');
  sel.value = cur.provider || 'custom';
  fillProvider(sel.value);
  $('#setBase').value = cur.base_url || '';
  $('#setModel').value = cur.model || '';
  $('#keyHint').textContent = cur.has_key ? `（当前：${{cur.api_key_masked}}）` : '（还没填过）';
  const fb = cur.fallback_mode === 'manual' ? 'manual' : 'auto';
  document.querySelectorAll('input[name=fb]').forEach(r => {{ r.checked = (r.value === fb); }});
}}

function fillProvider(key){{
  const p = PROVIDERS.find(x => x.key === key);
  if(!p) return;
  if(p.base_url) $('#setBase').value = p.base_url;
  $('#modelList').innerHTML = (p.vision || []).map(m => `<option value="${{m}}">`).join('');
}}

$('#setProvider').onchange = e => fillProvider(e.target.value);

function setMsg(text, ok){{
  const el = $('#setMsg');
  el.textContent = text || '';
  el.className = 'setmsg ' + (ok === true ? 'ok' : ok === false ? 'bad' : '');
}}

$('#btnSaveSet').onclick = async () => {{
  const body = {{
    provider: $('#setProvider').value,
    base_url: $('#setBase').value.trim(),
    model: $('#setModel').value.trim(),
    api_key: $('#setKey').value.trim(),
    fallback_mode: document.querySelector('input[name=fb]:checked')?.value || 'auto',
  }};
  if(!body.base_url || !body.model) {{ setMsg('端点和模型不能为空', false); return; }}
  setMsg('保存中…', null);
  const r = await api('/api/save-llm', {{
    method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(body)
  }});
  setMsg(r.msg, !!r.ok);
  if(r.ok) loadSettings();
}};

$('#btnCheckModel').onclick = async () => {{
  const body = {{
    base_url: $('#setBase').value.trim(),
    model: $('#setModel').value.trim(),
    api_key: $('#setKey').value.trim(),  // 留空则用已保存的 key
  }};
  setMsg('校验中（发一张小测试图）…', null);
  const r = await api('/api/check-model', {{
    method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(body)
  }});
  setMsg((r.classification_msg ? r.classification_msg + '；' : '') + (r.msg || ''), !!r.ok);
}};

loadSettings();
startSSE();
</script></body></html>"""


def parse_multipart_file(body: bytes, boundary: str) -> tuple[str, bytes | None]:
    """从 multipart body 里抽出 name="file" 部分的文件名与内容。"""
    delim = b"--" + boundary.encode()
    for chunk in body.split(delim):
        if b'name="file"' not in chunk:
            continue
        head, _, rest = chunk.partition(b"\r\n\r\n")
        if not rest:
            return "", None
        blob = rest
        if blob.endswith(b"\r\n"):
            blob = blob[:-2]
        elif blob.endswith(b"\r\n--"):
            blob = blob[:-4]
        fname = ""
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if "filename=" in line:
                fname = line.split("filename=")[-1].strip().strip('"')
        return fname, blob
    return "", None


class Handler(BaseHTTPRequestHandler):
    app: App
    port: int = PORT_TRY[0]
    token: str = ""
    shutdown_hook = None

    def log_message(self, *a):  # 别把 access log 灌进控制台
        pass

    # ---------- 工具 ----------
    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj: Any, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _authed(self) -> bool:
        """校验随机 token：header（fetch）或 query（EventSource 不能带 header）。

        用恒定时间比较，避免逐字节短路泄露前缀。
        """
        import hmac

        supplied = self.headers.get("X-Ykt-Token", "")
        if supplied and hmac.compare_digest(supplied, self.token):
            return True
        qs = parse_qs(urlparse(self.path).query)
        q = qs.get("token", [""])[0]
        return bool(q) and hmac.compare_digest(q, self.token)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(length) or b"{}") or {}
        except Exception:
            return {}

    # ---------- 路由 ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, _html(self.port, self.token).encode(), "text/html; charset=utf-8")
        elif path == "/api/status":
            if not self._authed():
                self._json({"ok": False, "msg": "unauthorized"}, 403)
                return
            self._json({"snapshot": self.app.state.snapshot(),
                        "logs": self.app.state.logs(200)})
        elif path == "/api/providers":
            if not self._authed():
                self._json({"ok": False, "msg": "unauthorized"}, 403)
                return
            from .models import provider_summary

            self._json({"providers": provider_summary()})
        elif path == "/api/llm-settings":
            if not self._authed():
                self._json({"ok": False, "msg": "unauthorized"}, 403)
                return
            self._json(self.app.llm_settings_view())
        elif path == "/events":
            if not self._authed():
                self._send(403, b"unauthorized", "text/plain")
                return
            self._sse()
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._authed():
            self._json({"ok": False, "msg": "unauthorized"}, 403)
            return
        try:
            if path == "/api/start":
                self._json(self.app.start_watch())
            elif path == "/api/stop":
                self._json(self.app.stop_watch())
            elif path == "/api/calibrate":
                self._json(self.app.calibrate())
            elif path == "/api/minimize":
                if self.shutdown_hook:
                    threading.Thread(target=self._later_shutdown, daemon=True).start()
                self._json({"ok": True, "msg": "窗口将关闭，监听继续"})
            elif path == "/api/try":
                self._handle_try()
            elif path == "/api/browser-window":
                want = str(self._read_json().get("state", "minimized"))
                self._json(self.app.set_browser_window(want))
            elif path == "/api/inspect":
                self._json(self.app.inspect_page())
            elif path == "/api/eval":
                self._handle_eval()
            elif path == "/api/pages":
                self._json(self.app.list_pages())
            elif path == "/api/switch-page":
                try:
                    idx = int(self._read_json().get("index", 0))
                except Exception:
                    idx = 0
                self._json(self.app.switch_page(idx))
            elif path == "/api/save-llm":
                self._handle_save_llm()
            elif path == "/api/check-model":
                self._handle_check_model()
            else:
                self._send(404, b"not found", "text/plain")
        except Exception as e:
            self._json({"ok": False, "msg": f"服务端异常: {e}"}, 500)

    # ---------- 具体实现 ----------
    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            while True:
                snap = self.app.state.snapshot()
                payload = {"snapshot": snap, "logs": self.app.state.logs(120)}
                self.wfile.write(f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
                time.sleep(1)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _handle_switch_page(self):  # 兼容旧调用，路由已内联处理
        try:
            idx = int(self._read_json().get("index", 0))
        except Exception:
            idx = 0
        self._json(self.app.switch_page(idx))

    def _handle_eval(self):
        # 任意 JS 在已登录的雨课堂会话里执行，默认关闭；
        # 只有 config.yaml 里 dev.enable_remote_eval: true 才开放（dev/ 脚本用）
        if not bool(self.app.cfg.get("dev.enable_remote_eval", False)):
            self._json({"ok": False,
                        "msg": "调试接口已禁用。需要时在 config.yaml 设 dev.enable_remote_eval: true 并重启面板"},
                       403)
            return
        js = str(self._read_json().get("js", ""))
        self._json(self.app.eval_js(js))

    def _window_state(self):  # 兼容旧调用，路由已内联处理
        want = str(self._read_json().get("state", "minimized"))
        return self.app.set_browser_window(want)

    def _handle_save_llm(self):
        body = self._read_json()
        self._json(self.app.save_llm_settings(
            provider=str(body.get("provider", "custom")),
            base_url=str(body.get("base_url", "")).strip(),
            api_key=str(body.get("api_key", "")).strip(),
            model=str(body.get("model", "")).strip(),
            fallback_mode=str(body.get("fallback_mode", "auto")),
        ))

    def _handle_check_model(self):
        body = self._read_json()
        self._json(self.app.check_model(
            base_url=str(body.get("base_url", "")).strip(),
            api_key=str(body.get("api_key", "")).strip(),
            model=str(body.get("model", "")).strip(),
        ))

    def _handle_try(self):
        import tempfile
        from pathlib import Path

        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype:
            self._json({"ok": False, "msg": "需要 multipart/form-data"}, 400)
            return
        boundary = ""
        for part in ctype.split(";"):
            part = part.strip()
            if part.startswith("boundary="):
                boundary = part[len("boundary="):].strip('"')
        if not boundary:
            self._json({"ok": False, "msg": "缺少 boundary"}, 400)
            return
        length = int(self.headers.get("Content-Length") or 0)
        MAX_UPLOAD = 16 * 1024 * 1024  # 题图识别用，16MB 足够，防内存/磁盘 DoS
        if length > MAX_UPLOAD:
            self._json({"ok": False, "msg": "文件太大（上限 16MB）"}, 413)
            return
        body = self.rfile.read(length)
        fname, blob = parse_multipart_file(body, boundary)
        if blob is None:
            self._json({"ok": False, "msg": "没收到文件字段 file"}, 400)
            return
        suffix = Path(fname or "x.png").suffix or ".png"
        # 唯一文件名 + 用完即删：不残留、不互相覆盖
        tmp = Path(tempfile.gettempdir()) / f"ykt-try-{secrets.token_hex(6)}{suffix}"
        try:
            tmp.write_bytes(blob)
            self.app.state.set(stage="试识别中…")
            self._json(self.app.try_image(tmp))
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    def _later_shutdown(self):
        time.sleep(0.6)
        if self.shutdown_hook:
            self.shutdown_hook()


def serve(app: App, open_window: bool = True, port: int | None = None) -> int:
    """启动本地服务；返回绑定的端口。open_window=True 时用 Edge --app 开独立窗口。"""
    chosen = port
    httpd = None
    for p in ([port] if port else PORT_TRY):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            chosen = p
            break
        except OSError:
            continue
    if httpd is None:
        # 预设端口都被占用时退回系统分配的随机端口，而不是直接拒绝启动
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            chosen = httpd.server_address[1]
        except OSError:
            raise SystemExit("端口都被占用，无法启动面板")

    Handler.app = app
    Handler.port = int(chosen)
    Handler.token = secrets.token_hex(16)  # 每次启动随机，页面里内嵌，API 全要
    Handler.shutdown_hook = lambda: threading.Thread(target=httpd.shutdown, daemon=True).start()

    # dev 调试模式：把 token 写到 .panel-token（已 gitignore），dev/ 脚本读取后带 token 调接口
    if bool(app.cfg.get("dev.enable_remote_eval", False)):
        try:
            from pathlib import Path as _P

            (_P(__file__).resolve().parent.parent / ".panel-token").write_text(
                Handler.token, encoding="utf-8"
            )
            app.state.log("WARNING", "调试接口已开启（dev.enable_remote_eval），token 已写入 .panel-token")
        except Exception:
            pass

    url = f"http://127.0.0.1:{chosen}/"
    if open_window:
        _open_app_window(url)

    # 首次进入时把欢迎日志塞进面板
    app.state.log("INFO", f"控制台已启动: {url}")
    if not str(app.cfg.get("llm.api_key", "")).startswith("sk-") or "REPLACE_ME" in str(
            app.cfg.get("llm.api_key", "")):
        app.state.log(
            "WARNING",
            "llm.api_key 还没填 — 在右侧「模型设置」卡片里选厂商、填 key 保存即可",
        )

    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
    return int(chosen)


def _open_app_window(url: str) -> None:
    import os
    import subprocess

    candidates = [
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
    ]
    size = "--window-size=1280,880"
    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", size, "--user-data-dir=" +
                     os.path.expandvars(r"%LOCALAPPDATA%\YktHelper\ui-profile"),
                     "--no-first-run", "--no-default-browser-check"],
                    close_fds=True,
                )
                return
            except Exception:
                continue
    webbrowser.open(url)
