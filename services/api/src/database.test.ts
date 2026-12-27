/** The API against a small stand-in for Supabase, to cover restarts, outages and races. */
import http from 'http';
import { AddressInfo } from 'net';
import request from 'supertest';
import { WebSocket } from 'ws';

type Row = Record<string, any>;
const ROW_CAP = 3; // Supabase caps answers too (1000 rows by default)
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

let tables: Record<string, Row[]> = {};
let failing: (method: string, table: string) => boolean = () => false;
let delay: (method: string, table: string) => number = () => 0;
const rows = (table: string) => (tables[table] ??= []);

const database = http.createServer(async (req, res) => {
  let body = '';
  for await (const chunk of req) body += chunk;
  const url = new URL(req.url!, 'http://db');
  const table = url.pathname.split('/').pop()!;
  const method = req.method!;
  const answer = (code: number, data?: unknown) => {
    res.writeHead(code, { 'content-type': 'application/json' });
    res.end(data === undefined ? '' : JSON.stringify(data));
  };

  await sleep(delay(method, table));
  if (failing(method, table)) return answer(500, { message: 'database down' });
  if (table === 'rate_limits' && method !== 'GET') return answer(204); // no limits in these tests

  const filters = [...url.searchParams].filter(([key]) => !['select', 'limit', 'order', 'columns'].includes(key));
  const matches = (row: Row) => filters.every(([key, filter]) => {
    const [, op, value] = /^(eq|gt)\.(.*)$/.exec(filter)!;
    return op === 'eq' ? String(row[key]) === value : String(row[key]) > value;
  });
  const order = url.searchParams.get('order')?.split('.')[0];

  if (method === 'GET') {
    let found = rows(table).filter(matches);
    if (order) found = [...found].sort((a, b) => (a[order] < b[order] ? -1 : 1));
    if (req.headers.accept?.includes('vnd.pgrst.object')) {
      return found.length === 1 ? answer(200, found[0]) : answer(406, { code: 'PGRST116', message: 'not one row' });
    }
    return answer(200, found.slice(0, Math.min(ROW_CAP, Number(url.searchParams.get('limit') ?? ROW_CAP))));
  }
  if (method === 'POST') {
    const row = JSON.parse(body);
    if (row.id && rows(table).some(r => r.id === row.id)) return answer(409, { code: '23505', message: 'duplicate' });
    rows(table).push(row);
    return answer(201);
  }
  if (method === 'PATCH') {
    rows(table).filter(matches).forEach(r => Object.assign(r, JSON.parse(body)));
    return answer(204);
  }
  answer(405);
});

let api: typeof import('./index');
let auth: typeof import('./auth');
let server: http.Server | undefined;
const sockets: WebSocket[] = [];

/** Start the API with empty memory and the same database. */
async function restart() {
  await stop();
  jest.resetModules();
  api = await import('./index');
  auth = await import('./auth');
  await api.restoreAgents();
  server = http.createServer(api.default);
  api.initializeWebSocketServer(server);
  await new Promise<void>(done => server!.listen(0, '127.0.0.1', done));
}
async function stop() {
  sockets.splice(0).forEach(ws => ws.terminate());
  server?.closeAllConnections();
  await new Promise<void>(done => (server ? server.close(() => done()) : done()));
}

const env = { ...process.env };
beforeAll(async () => {
  jest.spyOn(console, 'log').mockImplementation(() => {});
  jest.spyOn(console, 'error').mockImplementation(() => {});
  await new Promise<void>(done => database.listen(0, '127.0.0.1', done));
  process.env.SUPABASE_URL = `http://127.0.0.1:${(database.address() as AddressInfo).port}`;
  process.env.SUPABASE_SERVICE_KEY = 'test';
});
afterAll(async () => {
  await stop();
  process.env = env;
  database.closeAllConnections();
  await new Promise(done => database.close(done));
});

const post = (key: string, path: string, body: object = {}) =>
  request(server!).post(path).set('X-API-Key', key).send(body);
const kill = (key: string, agentId?: string) => post(key, '/api/runtime/kill', { agentId });
const reset = (key: string, agentId?: string) => post(key, '/api/v1/killswitch/reset', { agentId });
const status = async (key: string, id: string) =>
  (await request(server!).get(`/api/v1/agents/${id}/status`).set('X-API-Key', key)).body.status;
const globalKill = async () => (await request(server!).get('/api/v1/killswitch/status')).body.globalKillActive;
const saved = (id: string) => rows('agents').find(a => a.id === id)!.status;

let alice: string, mallory: string, admin: string;

beforeEach(async () => {
  tables = {};
  failing = () => false;
  delay = () => 0;
  await restart();
  [alice, mallory, admin] = await Promise.all((['agent', 'agent', 'admin'] as const).map(async (role, i) =>
    (await auth.createUser(`u${i}@example.com`, 'password123', role)).apiKey));
  await post(alice, '/api/v1/agents', { id: 'a1', name: 'A', spendingLimit: 10, allowedTargets: ['shop'] }).expect(200);
});

async function connect(first: object) {
  const ws = new WebSocket(`ws://127.0.0.1:${(server!.address() as AddressInfo).port}`);
  sockets.push(ws);
  const seen: string[] = [];
  let closed = false;
  ws.on('message', d => seen.push(JSON.parse(d.toString()).type));
  ws.on('close', () => { closed = true; });
  await new Promise(done => ws.once('open', done));
  ws.send(JSON.stringify(first));
  await sleep(100);
  return { seen, isClosed: () => closed };
}

describe('Restart', () => {
  it('keeps agents, limits and kills, past the row cap', async () => {
    for (let i = 0; i < 2 * ROW_CAP + 1; i++) {
      await post(mallory, '/api/v1/agents', { id: `0-${i}`, name: 'filler' }).expect(200);
      await kill(mallory, `0-${i}`).expect(200);
    }
    await post(alice, '/api/v1/agents', { id: 'a2', name: 'A2' }).expect(200);
    await kill(alice, 'a2').expect(200);
    await restart();

    expect(await status(alice, 'a2')).toBe('suspended');
    expect(await status(alice, 'a1')).toBe('active');
    const over = await post(alice, '/api/v1/validate', { agentId: 'a1', action: 'buy', target: 'shop', amount: 11 });
    expect(over.body).toMatchObject({ allowed: false, reasons: expect.arrayContaining(['Exceeds spending limit']) });
  });

  it('keeps permissions and the rate limit', async () => {
    await post(alice, '/api/v1/agents', { id: 'a1', name: 'A', permissions: ['buy'], rateLimit: 1 }).expect(200);
    await restart();
    const check = async (action: string) =>
      (await post(alice, '/api/runtime/assess', { agentId: 'a1', action, context: { target: 'shop' } })).body;
    expect(await check('sell')).toMatchObject({ allowed: false, reasons: expect.arrayContaining(['Action not permitted']) });
    expect(await check('buy')).toMatchObject({ allowed: false, reasons: expect.arrayContaining(['Exceeds rate limit']) });
  });

  it('keeps a global kill until it is reset, and keeps its history', async () => {
    await kill(admin).expect(200);
    await restart();
    expect(await globalKill()).toBe(true);
    await reset(admin).expect(200);
    await restart();
    expect(await globalKill()).toBe(false);
    expect(rows('kill_signals')).toHaveLength(1);
  });

  it('saves and announces a kill the engine made itself', async () => {
    const agent = await connect({ type: 'register', agent_id: 'a1', token: alice });
    const { body } = await post(alice, '/api/runtime/assess', { agentId: 'a1', action: 'buy', context: { target: 'evil', amount: 500 } });
    expect(body.allowed).toBe(false);
    await sleep(100);
    expect(agent.seen).toEqual(['registered', 'kill']);
    await restart();
    expect(await status(alice, 'a1')).toBe('suspended');
  });

  it('an admin can still use their own agents', async () => {
    await post(admin, '/api/v1/agents', { id: 'adm', name: 'mine' }).expect(200);
    await restart();
    expect((await post(admin, '/api/v1/validate', { agentId: 'adm', action: 'read', target: 'x' })).body.allowed).toBe(true);
  });

  it('refuses to start when the kills cannot be read', async () => {
    failing = (_, table) => table === 'agents';
    await expect(restart()).rejects.toThrow('Agents not restored');
  });
});

describe('Database outage', () => {
  it('still kills, for a user seen recently, and says the kill is not saved', async () => {
    failing = () => true;
    const { body } = await kill(alice, 'a1').expect(200);
    expect(body).toMatchObject({ success: true, saved: false });
    failing = () => false;
    expect(await status(alice, 'a1')).toBe('suspended');
  });

  it('gives nobody else, and nothing but a kill, that exception', async () => {
    failing = () => true;
    await kill(mallory, 'a1').expect(503); // mallory has not logged in
    await kill('ks_unknown', 'a1').expect(503);
    await post(alice, '/api/v1/validate', { agentId: 'a1', action: 'read', target: 'shop' }).expect(503);
    await reset(alice, 'a1').expect(503);
  });

  it('does not take a replaced API key', async () => {
    await post(alice, '/api/auth/refresh-key').expect(200);
    failing = () => true;
    await kill(alice, 'a1').expect(503);
  });

  it('does not take a replaced API key that was used during the replacement', async () => {
    let isWriting = () => {};
    const writing = new Promise<void>(done => { isWriting = done; });
    delay = (method, table) => {
      if (method !== 'PATCH' || table !== 'users') return 0;
      isWriting();
      return 300;
    };
    const pending = post(alice, '/api/auth/refresh-key').then(r => r.status);
    await writing;
    expect(await status(alice, 'a1')).toBe('active');
    expect(await pending).toBe(200);
    failing = () => true;
    await kill(alice, 'a1').expect(503);
  });
});

describe('API keys', () => {
  const me = (key: string) => request(server!).get('/api/auth/me').set('Authorization', `Bearer ${key}`);
  const row = () => rows('users').find(u => u.email === 'u0@example.com')!;

  it('are not in the database', async () => {
    expect(JSON.stringify(tables)).not.toContain('ks_');
    const { body } = await post(alice, '/api/auth/refresh-key').expect(200);
    expect(JSON.stringify(tables)).not.toContain('ks_');

    await restart();
    await me(body.apiKey).expect(200);
    await me(alice).expect(401);
    await me(row().api_key).expect(401); // what a stolen copy of the database holds
  });

  it('saved by an older version still work, and can be replaced', async () => {
    row().api_key = alice;
    await restart();
    await me(alice).expect(200);
    const dashboard = await connect({ type: 'dashboard', token: alice });
    expect(dashboard.seen).toContain('dashboard_connected');

    await post(alice, '/api/auth/refresh-key').expect(200);
    await sleep(50);
    expect(dashboard.isClosed()).toBe(true);
    await me(alice).expect(401);
    expect(JSON.stringify(tables)).not.toContain('ks_');
  });
});

describe('Reset', () => {
  it.each([['one agent', 'a1'], ['everything', undefined]])('of %s loses to a kill that arrives meanwhile', async (_, id) => {
    await kill(admin, id).expect(200);
    let resetIsWriting = () => {};
    const writing = new Promise<void>(done => { resetIsWriting = done; });
    delay = (method, table) => {
      if (method !== 'PATCH' || table === 'rate_limits') return 0;
      resetIsWriting();
      return 300;
    };
    const pending = reset(admin, id).then(r => r.status);
    await writing;
    delay = () => 0;
    await kill(admin, id).expect(200);
    expect(await pending).toBe(409);
    await restart();
    expect(id ? await status(alice, id) : await globalKill()).toBe(id ? 'suspended' : true);
  });

  it('that cannot be saved leaves the agent killed', async () => {
    await kill(alice, 'a1').expect(200);
    failing = (method, table) => method === 'PATCH' && table === 'agents';
    await reset(admin, 'a1').expect(500);
    failing = () => false;
    expect(await status(alice, 'a1')).toBe('suspended');
    expect(saved('a1')).toBe('killed');
  });
});

describe('Kill requests', () => {
  it('an unknown agent is a 404 for an admin, not a success', async () => {
    await kill(admin, 'typo').expect(404);
  });

  it.each(['/api/runtime/kill', '/api/v1/killswitch/trigger', '/api/v1/killswitch/reset'])(
    '%s does not read an unparsed or odd body as "everything"', async path => {
      await kill(admin, 'a1').expect(200);
      await request(server!).post(path).set('X-API-Key', admin).type('form').send('{"agentId":"a1"}').expect(415);
      await post(admin, path, [{ agentId: 'a1' }]).expect(400);
      expect(await globalKill()).toBe(false);
      expect(await status(alice, 'a1')).toBe('suspended');
    });
});

describe('Revoked tokens', () => {
  let bearer: string;
  const me = () => request(server!).get('/api/auth/me').set('Authorization', bearer);

  beforeEach(async () => {
    const { body } = await request(server!).post('/api/auth/login').send({ email: 'u0@example.com', password: 'password123' });
    bearer = `Bearer ${body.token}`;
    await me().expect(200);
  });

  it('stay revoked when someone revokes them again', async () => {
    await request(server!).post('/api/auth/revoke').set('Authorization', bearer).expect(200);
    await request(server!).post('/api/auth/revoke').set('X-API-Key', mallory).set('Authorization', bearer).expect(200);
    expect(rows('token_blacklist')).toHaveLength(2);
    await me().expect(401);
  });

  it('are not accepted while the list of revoked tokens cannot be read', async () => {
    await request(server!).post('/api/auth/revoke').set('Authorization', bearer).expect(200);
    failing = (_, table) => table === 'token_blacklist';
    await me().expect(503);
  });

  it('a revoke that is not saved is reported as a failure', async () => {
    failing = (method, table) => method === 'POST' && table === 'token_blacklist';
    await request(server!).post('/api/auth/revoke').set('Authorization', bearer).expect(500);
  });

  it('close the dashboard they opened', async () => {
    const dashboard = await connect({ type: 'dashboard', token: bearer.slice(7) });
    expect(dashboard.isClosed()).toBe(false);
    await request(server!).post('/api/auth/revoke').set('Authorization', bearer).expect(200);
    await sleep(100);
    expect(dashboard.isClosed()).toBe(true);
  });
});
