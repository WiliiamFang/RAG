#!/usr/bin/env node
/**
 * verify.mjs - doctor and drive for the 高级企业知识库平台.
 *
 * No npm dependencies: talks to headless Chrome over the DevTools Protocol
 * with Node's built-in fetch + WebSocket (Node >= 22).
 *
 *   node .claude/skills/verify/scripts/verify.mjs doctor
 *   node .claude/skills/verify/scripts/verify.mjs drive login
 */

import { spawn, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..', '..', '..');
const VERIFY_DIR = path.join(ROOT, '.verify');
const EVIDENCE_DIR = path.join(VERIFY_DIR, 'evidence');
const STATE_FILE = path.join(VERIFY_DIR, 'state.json');
const API = 'http://localhost:9090';
const WEB = 'http://localhost:5173';

const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  'C:\\Users\\Administrator\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
].filter(Boolean);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class StepError extends Error {
  constructor(step, message, detail) {
    super(message);
    this.step = step;
    this.detail = detail;
  }
}

function findChrome() {
  const hit = CHROME_CANDIDATES.find((candidate) => fs.existsSync(candidate));
  if (!hit) throw new Error('Chrome not found; set CHROME_PATH to chrome.exe');
  return hit;
}

async function fetchOk(url, needle) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
    if (res.status !== 200) return false;
    if (!needle) return true;
    return (await res.text()).includes(needle);
  } catch {
    return false;
  }
}

function tcpOpen(port) {
  return new Promise((resolve) => {
    const socket = net.connect({ host: '127.0.0.1', port });
    const done = (ok) => { socket.destroy(); resolve(ok); };
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
    socket.setTimeout(2000, () => done(false));
  });
}

function pidAlive(pid) {
  if (!pid) return false;
  try { process.kill(pid, 0); return true; } catch { return false; }
}

async function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

/* ------------------------------- CDP ---------------------------------- */

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.waiters = new Map();
    ws.addEventListener('message', (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
        else resolve(msg.result);
        return;
      }
      if (msg.method) {
        const queue = this.waiters.get(msg.method);
        if (queue && queue.length) queue.shift()(msg.params);
      }
    });
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  waitEvent(method, timeoutMs = 30000) {
    return new Promise((resolve, reject) => {
      const queue = this.waiters.get(method) || [];
      const timer = setTimeout(() => reject(new Error(`timeout waiting for ${method}`)), timeoutMs);
      queue.push((params) => { clearTimeout(timer); resolve(params); });
      this.waiters.set(method, queue);
    });
  }

  close() {
    try { this.ws.close(); } catch { /* already gone */ }
  }
}

async function launchChrome() {
  const exe = findChrome();
  const port = await freePort();
  const profile = path.join(VERIFY_DIR, 'chrome-profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  const chrome = spawn(exe, [
    '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    '--window-size=1440,900',
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profile}`,
    'about:blank',
  ], { stdio: 'ignore', detached: false });

  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`, { signal: AbortSignal.timeout(1000) });
      if (res.ok) return { chrome, port, profile };
    } catch { /* not up yet */ }
    await sleep(300);
  }
  killTree(chrome.pid);
  throw new Error(`Chrome did not expose CDP on ${port} within 20s`);
}

function killTree(pid) {
  if (!pid) return;
  try {
    if (process.platform === 'win32') {
      execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore' });
    } else {
      process.kill(pid, 'SIGKILL');
    }
  } catch { /* already gone */ }
}

async function openPage(port) {
  const res = await fetch(`http://127.0.0.1:${port}/json/new?url=about:blank`, { method: 'PUT' });
  if (!res.ok) throw new Error(`cannot create target: HTTP ${res.status}`);
  const target = await res.json();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', () => reject(new Error('CDP websocket failed')), { once: true });
  });
  const cdp = new CDP(ws);
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
  });
  return cdp;
}

async function evaluate(cdp, expression) {
  const out = await cdp.send('Runtime.evaluate', {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (out.exceptionDetails) {
    throw new Error(out.exceptionDetails.exception?.description || 'evaluate failed');
  }
  return out.result.value;
}

async function navigate(cdp, url) {
  const loaded = cdp.waitEvent('Page.loadEventFired', 30000);
  await cdp.send('Page.navigate', { url });
  await loaded.catch(() => null);
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    const ready = await evaluate(cdp, 'document.readyState').catch(() => '');
    const href = await evaluate(cdp, 'location.href').catch(() => 'about:blank');
    if (ready === 'complete' && href !== 'about:blank') return href;
    await sleep(200);
  }
  throw new Error(`page did not finish loading: ${url}`);
}

async function waitFor(cdp, expression, label, timeoutMs = 25000) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    try {
      const value = await evaluate(cdp, expression);
      if (value) return value;
      last = value;
    } catch (error) {
      last = error.message;
    }
    await sleep(250);
  }
  throw new StepError(label, `timed out waiting for ${label}`, last);
}

async function shot(cdp, file) {
  const { data } = await cdp.send('Page.captureScreenshot', { format: 'png', fromSurface: true });
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, Buffer.from(data, 'base64'));
  return file;
}

/* ----------------------------- scenarios ------------------------------- */

async function login(cdp, evidence, steps) {
  steps.push('open /login');
  await navigate(cdp, `${WEB}/login`);
  await waitFor(cdp, "!!document.querySelector('.login-btn')", 'login button');

  steps.push('fill admin/admin and click 登录');
  const filled = await evaluate(cdp, `(() => {
    const set = (el, v) => {
      const desc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
      desc.set.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const inputs = document.querySelectorAll('.login-panel input');
    set(inputs[0], 'admin');
    set(inputs[1], 'admin');
    document.querySelector('.login-btn').click();
    return inputs.length;
  })()`);
  if (filled < 2) throw new StepError('fill login form', 'expected 2 inputs in login panel', filled);

  steps.push('wait for /manager route');
  await waitFor(cdp, "location.pathname.startsWith('/manager')", 'route to /manager after login');
  const user = await evaluate(cdp, "JSON.parse(localStorage.getItem('xm-user') || '{}')");
  if (!user.token) throw new StepError('auth state', 'localStorage xm-user has no token', user);
  steps.push(`token issued for ${user.username}`);
  return user;
}

async function api(cdp, token, pathAndQuery) {
  const res = await fetch(`${API}${pathAndQuery}`, {
    headers: { token },
    signal: AbortSignal.timeout(15000),
  });
  const body = await res.json();
  if (body.code !== '200') throw new Error(`API ${pathAndQuery} -> code ${body.code}: ${body.msg}`);
  return body.data;
}

const scenarios = {
  async login({ cdp, evidence, steps }) {
    const user = await login(cdp, evidence, steps);
    steps.push('GET /currentUser with token');
    const me = await api(cdp, user.token, '/currentUser');
    if (me.username !== 'admin') throw new StepError('currentUser', 'unexpected user', me);
    steps.push(`currentUser=${me.username}`);
    const file = path.join(evidence, 'login-after.png');
    await shot(cdp, file);
    return { screenshot: file, asserted: ['route /manager', 'token stored', 'currentUser=admin'] };
  },

  async 'knowledge-base'({ cdp, evidence, steps }) {
    const user = await login(cdp, evidence, steps);
    steps.push('open /manager/knowledgeBase');
    await navigate(cdp, `${WEB}/manager/knowledgeBase`);
    const rows = await waitFor(cdp, "document.querySelectorAll('.el-table__body tr').length", 'knowledge base table rows');
    if (rows < 1) throw new StepError('table', 'no rows rendered', rows);
    const first = await evaluate(cdp, "document.querySelector('.el-table__body tr').innerText");
    steps.push(`rows=${rows}, first="${first.replace(/\\s+/g, ' ').slice(0, 40)}"`);
    const page = await api(cdp, user.token, '/knowledgeBase/selectPage?page_num=1&page_size=5');
    if (page.total < 6) throw new StepError('api', `expected >= 6 knowledge bases, got ${page.total}`, page.total);
    steps.push(`api total=${page.total}`);
    const file = path.join(evidence, 'knowledge-base.png');
    await shot(cdp, file);
    return { screenshot: file, asserted: ['table rows >= 1', `api total=${page.total}`] };
  },

  async 'retrieval-test'({ cdp, evidence, steps }) {
    await login(cdp, evidence, steps);
    steps.push('open /manager/retrievalTest');
    await navigate(cdp, `${WEB}/manager/retrievalTest`);
    const text = await waitFor(cdp, "document.body.innerText.includes('检索') && document.querySelectorAll('.el-select').length > 0", 'retrieval test controls');
    if (!text) throw new StepError('render', 'retrieval controls missing', null);
    const selects = await evaluate(cdp, "document.querySelectorAll('.el-select').length");
    steps.push(`selects=${selects}`);
    const file = path.join(evidence, 'retrieval-test.png');
    await shot(cdp, file);
    return { screenshot: file, asserted: ['KB selector rendered'] };
  },

  async wiki({ cdp, evidence, steps }) {
    const user = await login(cdp, evidence, steps);
    steps.push('open /manager/wiki');
    await navigate(cdp, `${WEB}/manager/wiki`);
    await waitFor(cdp, "!!document.querySelector('.wiki-space-select')", 'wiki space selector');
    const rendered = await waitFor(
      cdp,
      "document.querySelectorAll('.page-item').length > 0 || !!document.querySelector('.el-empty')",
      'wiki page list',
    );
    if (!rendered) throw new StepError('list', 'wiki page list neither rendered items nor empty state', null);
    const pages = await evaluate(cdp, "document.querySelectorAll('.page-item').length");
    if (pages < 1) throw new StepError('list', 'first wiki space rendered no pages', pages);
    const spaces = await api(cdp, user.token, '/wiki/space/list');
    const count = Array.isArray(spaces) ? spaces.length : (spaces.list ? spaces.list.length : 0);
    if (count < 1) throw new StepError('api', 'wiki space list is empty', spaces);
    steps.push(`page items=${pages}, api spaces=${count}`);
    const file = path.join(evidence, 'wiki.png');
    await shot(cdp, file);
    return { screenshot: file, asserted: ['space selector', `page items=${pages}`, `api spaces=${count}`] };
  },
  // Wiki 问答：只用 wiki 小节回答，引用可点回 Wiki 页面并定位小节
  async 'wiki-ask'({ cdp, evidence, steps }) {
    const user = await login(cdp, evidence, steps);
    steps.push('open /manager/wikiAsk');
    await navigate(cdp, `${WEB}/manager/wikiAsk`);
    await waitFor(cdp, "!!document.querySelector('.ask-input textarea')", 'wiki ask textarea');

    steps.push('type question and submit');
    await evaluate(cdp, `(() => {
      const el = document.querySelector('.ask-input textarea');
      const desc = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
      desc.set.call(el, '出差住宿报销标准是多少');
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    // v-model 更新后按钮的 disabled 要等一帧才撤掉，同一个 evaluate 里立刻 click 会点在禁用按钮上
    const ready = await waitFor(cdp, "!document.querySelector('.ask-btn').disabled", 'ask button enabled', 5000);
    if (!ready) throw new StepError('submit', 'ask button stayed disabled', null);
    await evaluate(cdp, "document.querySelector('.ask-btn').click()");

    // citations 在正文之前到达：先看到引用，再等答案流完
    const cites = await waitFor(cdp, "document.querySelectorAll('.cite-item').length", 'wiki citations');
    if (cites < 1) throw new StepError('citations', 'no wiki sections cited', cites);
    const headings = await evaluate(
      cdp,
      "[...document.querySelectorAll('.cite-item')].map(el => el.innerText.replace(/\\s+/g, ' ').slice(0, 40))",
    );
    steps.push(`citations=${cites}: ${headings.join(' || ')}`);

    // 先取到“已经冒字”的时刻，再隔 1 秒取第二次：两次长度都在涨，才叫流式
    const streamed = await waitFor(
      cdp,
      "(document.querySelector('.answer-body .md-body')?.innerText || '').length > 30",
      'answer starts streaming',
      60000,
    );
    if (!streamed) throw new StepError('stream', 'answer never started', null);
    const grow1 = await evaluate(cdp, "(document.querySelector('.answer-body .md-body')?.innerText || '').length");
    await sleep(1000);
    const grow2 = await evaluate(cdp, "(document.querySelector('.answer-body .md-body')?.innerText || '').length");
    if (grow2 <= grow1) throw new StepError('stream', `answer did not grow while streaming (${grow1} -> ${grow2})`, grow1);
    steps.push(`stream growth ${grow1} -> ${grow2} chars/1s`);

    const answered = await waitFor(
      cdp,
      "!document.querySelector('.typing') && (document.querySelector('.answer-body .md-body')?.innerText || '').trim().length > 40",
      'wiki answer text',
      90000,
    );
    if (!answered) throw new StepError('answer', 'answer did not stream in', null);
    const length = await evaluate(cdp, "(document.querySelector('.answer-body .md-body')?.innerText || '').trim().length");
    steps.push(`answer chars=${length}`);
    // 每条回答都带成本：¥ 本次 + tokens，缺一个都说明计价链路断了
    const costMeta = await evaluate(
      cdp,
      "([...document.querySelectorAll('.answer-meta')].map(e => e.innerText.replace(/\\s+/g, ' ')).find(t => t.includes('¥') && t.includes('tokens')) || '')",
    );
    if (!costMeta) throw new StepError('cost', 'answer cost meta missing', null);
    steps.push(`cost meta: ${costMeta.slice(0, 60)}`);
    // 每条回答都能回到链路：问答页必须有“查看链路”入口
    const hasRunLink = await evaluate(
      cdp,
      "[...document.querySelectorAll('.answer-actions button')].some(b => b.innerText.includes('查看链路'))",
    );
    if (!hasRunLink) throw new StepError('run-link', 'no 查看链路 button on answer', null);
    steps.push('answer has 查看链路 entry');
    const file = path.join(evidence, 'wiki-ask.png');
    await shot(cdp, file);

    steps.push('click first citation');
    const first = await evaluate(cdp, `(() => {
      const el = document.querySelector('.cite-item');
      const text = el.innerText;
      el.click();
      return text.replace(/\\s+/g, ' ').slice(0, 30);
    })()`);
    // 来源卡片先开抽屉预览（小节摘录），再从抽屉跳原文——和真实阅读路径一致
    const drawer = await waitFor(cdp, "!!document.querySelector('.source-drawer .drawer-body')", 'citation drawer');
    if (!drawer) throw new StepError('drawer', 'citation drawer did not open', null);
    const excerpt = await evaluate(cdp, "(document.querySelector('.drawer-body')?.innerText || '').trim().length");
    if (excerpt < 40) throw new StepError('drawer', 'drawer excerpt too short', excerpt);
    steps.push(`drawer excerpt chars=${excerpt} (${first})`);
    const drawerFile = path.join(evidence, 'wiki-ask-drawer.png');
    await shot(cdp, drawerFile);
    await evaluate(cdp, "document.querySelector('.source-drawer .drawer-foot .el-button').click()");

    const jumped = await waitFor(cdp, "location.pathname === '/manager/wiki' && !!new URLSearchParams(location.search).get('sec')", 'jump to wiki section');
    if (!jumped) throw new StepError('jump', 'citation did not navigate to wiki page', null);
    const secId = await evaluate(cdp, "new URLSearchParams(location.search).get('sec')");
    // 页面详情是异步加载的，直接等目标小节的 id 出现，别只等“有任意小节”
    const exists = await waitFor(cdp, `!!document.getElementById('sec-' + ${JSON.stringify(secId)})`, `section sec-${secId}`, 30000);
    if (!exists) throw new StepError('anchor', `section #sec-${secId} missing in page`, secId);
    steps.push(`jumped to sec-${secId} (${first})`);

    const jumpFile = path.join(evidence, 'wiki-ask-jump.png');
    await shot(cdp, jumpFile);

    // 链路页：列表有记录，点“链路”能看到这次问答的步骤时间线
    steps.push('open /manager/wikiRun');
    await navigate(cdp, `${WEB}/manager/wikiRun`);
    const rows = await waitFor(cdp, "document.querySelectorAll('.el-table__row').length", 'wiki run rows', 20000);
    if (rows < 1) throw new StepError('wiki-run', 'no wiki ask runs listed', rows);
    await evaluate(cdp, "document.querySelector('.el-table__row .el-button').click()");
    const runSteps = await waitFor(cdp, "document.querySelectorAll('.el-drawer .el-timeline-item').length", 'run timeline', 20000);
    if (runSteps < 4) throw new StepError('wiki-run', `timeline too short (${runSteps})`, runSteps);
    steps.push(`wiki run rows=${rows} timeline steps=${runSteps}`);
    const runOverflow = await evaluate(cdp, "document.documentElement.scrollWidth - window.innerWidth");
    if (runOverflow > 2) throw new StepError('wiki-run', `horizontal overflow ${runOverflow}px`, runOverflow);
    const runFile = path.join(evidence, 'wiki-run.png');
    await shot(cdp, runFile);
    const spaces = await api(cdp, user.token, '/wiki/space/list');
    const count = Array.isArray(spaces) ? spaces.length : (spaces.list ? spaces.list.length : 0);
    return {
      screenshots: [file, drawerFile, jumpFile, runFile],
      asserted: [
        `stream ${grow1}->${grow2}/s`,
        `citations=${cites}`,
        `answer chars=${length}`,
        `drawer chars=${excerpt}`,
        `api spaces=${count}`,
        `anchored sec-${secId}`,
        `wiki runs timeline=${runSteps}`,
      ],
    };
  },
};

async function doctor() {
  const report = { root: ROOT, checks: {}, problems: [] };
  let state = null;
  try { state = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')); } catch { /* not launched */ }

  report.checks.launched = Boolean(state);
  report.checks.backendPidAlive = pidAlive(state?.backendPid);
  report.checks.frontendPidAlive = pidAlive(state?.frontendPid);
  report.checks.api = await fetchOk(`${API}/docs`, 'openapi');
  report.checks.web = await fetchOk(`${WEB}/`, 'id="app"');
  report.checks.mysql = await tcpOpen(3306);
  report.checks.postgres = await tcpOpen(5432);
  const chrome = CHROME_CANDIDATES.find((candidate) => fs.existsSync(candidate)) || null;
  report.checks.chrome = chrome;
  report.checks.venvPython = fs.existsSync(path.join(ROOT, 'ai_rag', 'fastapi-app', '.venv', 'Scripts', 'python.exe'));
  report.checks.node = process.version;

  if (!report.checks.api) report.problems.push('backend not answering on :9090 (run app.ps1 start)');
  if (!report.checks.web) report.problems.push('frontend not answering on :5173 (run app.ps1 start)');
  if (!report.checks.mysql) report.problems.push('MySQL :3306 unreachable — lists will 500');
  if (!report.checks.postgres) report.problems.push('PostgreSQL :5432 unreachable — vectors fail');
  if (!chrome) report.problems.push('Chrome not found — drives cannot run');
  report.ok = report.problems.length === 0;
  console.log(JSON.stringify(report, null, 2));
  return report.ok;
}

async function drive(name) {
  const scenario = scenarios[name];
  if (!scenario) {
    throw new Error(`unknown scenario "${name}" (have: ${Object.keys(scenarios).join(', ')})`);
  }
  if (!(await fetchOk(`${API}/docs`, 'openapi')) || !(await fetchOk(`${WEB}/`, 'id="app"'))) {
    throw new Error('instance not ready — run: pwsh -NoProfile -File .claude/skills/verify/scripts/app.ps1 start');
  }

  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const evidence = path.join(EVIDENCE_DIR, `${name}-${stamp}`);
  fs.mkdirSync(evidence, { recursive: true });
  const steps = [];
  let browser = null;
  let cdp = null;
  try {
    browser = await launchChrome();
    cdp = await openPage(browser.port);
    const result = await scenario({ cdp, evidence, steps });
    const title = await evaluate(cdp, 'document.title');
    const href = await evaluate(cdp, 'location.href');
    const record = { ok: true, scenario: name, url: href, title, steps, ...result, at: new Date().toISOString() };
    fs.writeFileSync(path.join(evidence, 'result.json'), JSON.stringify(record, null, 2));
    console.log(JSON.stringify(record, null, 2));
    return true;
  } catch (error) {
    const record = {
      ok: false,
      scenario: name,
      step: error.step || null,
      error: error.message,
      detail: error.detail ?? null,
      steps,
      at: new Date().toISOString(),
    };
    fs.mkdirSync(evidence, { recursive: true });
    fs.writeFileSync(path.join(evidence, 'result.json'), JSON.stringify(record, null, 2));
    if (cdp) await shot(cdp, path.join(evidence, 'failure.png')).catch(() => null);
    console.error(JSON.stringify(record, null, 2));
    return false;
  } finally {
    if (cdp) cdp.close();
    if (browser) {
      killTree(browser.chrome.pid);
      await sleep(300);
      fs.rmSync(browser.profile, { recursive: true, force: true });
    }
  }
}

const [command, arg] = process.argv.slice(2);

if (command === 'doctor') {
  const ok = await doctor();
  process.exit(ok ? 0 : 1);
} else if (command === 'drive') {
  const ok = await drive(arg);
  process.exit(ok ? 0 : 1);
} else {
  console.error('usage: verify.mjs doctor | drive <login|knowledge-base|retrieval-test|wiki|wiki-ask>');
  process.exit(2);
}
