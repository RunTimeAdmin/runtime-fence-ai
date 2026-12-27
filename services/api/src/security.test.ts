import request from 'supertest';
import http from 'http';
import { AddressInfo } from 'net';
import { WebSocket } from 'ws';
import app, { initializeWebSocketServer } from './index';
import { createUser, generateToken, revokeToken, User as SavedUser } from './auth';

type User = SavedUser & { apiKey: string };

let n = 0;
async function makeUser(role: 'user' | 'admin' | 'agent' = 'agent'): Promise<User> {
  return createUser(`sec-${n++}-${Date.now()}@example.com`, 'password123', role);
}
const post = (user: User, path: string, body: object) =>
  request(app).post(path).set('Authorization', `Bearer ${user.apiKey}`).send(body);
const status = async (user: User, id: string) =>
  (await request(app).get(`/api/v1/agents/${id}/status`).set('X-API-Key', user.apiKey)).body.status;

describe('Tenant isolation', () => {
  let alice: User, mallory: User, admin: User;
  let agentId: string;

  beforeEach(async () => {
    [alice, mallory, admin] = await Promise.all([makeUser(), makeUser(), makeUser('admin')]);
    agentId = `alice-${n++}`;
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A' }).expect(200);
  });

  it.each(['/api/v1/killswitch/trigger', '/api/runtime/kill'])('%s: only the owner or an admin can kill', async (path) => {
    await post(mallory, path, { agentId }).expect(403);
    expect(await status(alice, agentId)).toBe('active');
    await post(alice, path, { agentId }).expect(200);
    expect(await status(alice, agentId)).toBe('suspended');
  });

  it.each(['/api/v1/killswitch/trigger', '/api/runtime/kill'])('%s: a user cannot start a global kill', async (path) => {
    await post(mallory, path, {}).expect(403);
    await post(mallory, path, { agentId: null }).expect(403);
    const res = await request(app).get('/api/v1/killswitch/status');
    expect(res.body.globalKillActive).toBe(false);
  });

  it.each(['', 0, false, {}, ['a'], 'a b', '*'])('a malformed agentId %p is refused, not read as a global kill', async (bad) => {
    await post(admin, '/api/v1/killswitch/trigger', { agentId: bad }).expect(400);
    await post(admin, '/api/v1/killswitch/reset', { agentId: bad }).expect(400);
    const res = await request(app).get('/api/v1/killswitch/status');
    expect(res.body.globalKillActive).toBe(false);
  });

  it('an admin can start and reset a global kill', async () => {
    await post(admin, '/api/v1/killswitch/trigger', {}).expect(200);
    const blocked = await post(alice, '/api/v1/validate', { agentId, action: 'read', target: 'x' });
    expect(blocked.body.allowed).toBe(false);
    await post(admin, '/api/v1/killswitch/reset', {}).expect(200);
    const res = await post(alice, '/api/v1/validate', { agentId, action: 'read', target: 'x' });
    expect(res.body.allowed).toBe(true);
  });

  it('only an admin sees every agent', async () => {
    await request(app).get('/api/v1/admin/agents').expect(401);
    await request(app).get('/api/v1/admin/agents').set('X-API-Key', alice.apiKey).expect(403);
    await post(alice, '/api/runtime/kill', { agentId }).expect(200);
    const { body } = await request(app).get('/api/v1/admin/agents').set('X-API-Key', admin.apiKey).expect(200);
    expect(body.globalKillActive).toBe(false);
    expect(body.agents.find((a: { id: string }) => a.id === agentId))
      .toMatchObject({ name: 'A', ownerId: alice.id, status: 'suspended', connections: 0 });
  });

  it("another user cannot take over, read or use someone's agent", async () => {
    await post(mallory, '/api/v1/agents', { id: agentId, name: 'mine now' }).expect(409);
    await request(app).get(`/api/v1/agents/${agentId}/status`).set('X-API-Key', mallory.apiKey).expect(403);
    for (const path of ['/api/v1/validate', '/api/runtime/assess']) {
      const res = await post(mallory, path, { agentId, action: 'read', target: 'x' });
      expect(res.body.allowed).toBe(false);
    }
    const list = await request(app).get('/api/v1/agents').set('X-API-Key', mallory.apiKey);
    expect(list.body.agents).toEqual([]);
  });

  it('registering again does not revive a killed agent', async () => {
    await post(alice, '/api/runtime/kill', { agentId }).expect(200);
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A' }).expect(200);
    expect(await status(alice, agentId)).toBe('suspended');
  });

  it('assess applies the spending limit', async () => {
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A', spendingLimit: 10, allowedTargets: ['shop'] }).expect(200);
    const res = await post(alice, '/api/runtime/assess', { agentId, action: 'buy', context: { target: 'elsewhere', amount: 500 } });
    expect(res.body.reasons).toEqual(expect.arrayContaining(['Exceeds spending limit', 'Target not in allowlist']));
  });

  it.each([
    { spendingLimit: '1,000' }, { spendingLimit: -1 }, { rateLimit: {} }, { allowedTargets: {} }, { allowedTargets: [1] },
  ])('refuses limits it could not enforce: %p', async (limits) => {
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A', ...limits }).expect(400);
  });

  it.each([
    [{ spendingLimit: 100 }, 101], [{ spendingLimit: 0 }, 1], [{ allowedTargets: ['shop'] }, 0],
    [{}, 'NaN'], [{}, -5],
  ])('blocks on %p with amount %p, without killing the agent', async (limits, amount) => {
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A', ...limits }).expect(200);
    const res = await post(alice, '/api/v1/validate', { agentId, action: 'buy', target: 'elsewhere', amount });
    expect(res.body.allowed).toBe(false);
    expect(await status(alice, agentId)).toBe('active');
  });

  it("another user's audit request is not found", async () => {
    const { body } = await post(alice, '/api/audit/submit', { contractAddress: '0x1' }).expect(200);
    await request(app).get(`/api/audit/status/${body.auditId}`).set('X-API-Key', mallory.apiKey).expect(404);
    await request(app).get(`/api/audit/status/${body.auditId}`).set('X-API-Key', alice.apiKey).expect(200);
  });

  it('passwords bcrypt would cut short are refused', async () => {
    for (const password of ['short', 'x'.repeat(73), { $ne: 1 }]) {
      await request(app).post('/api/auth/register').send({ email: `p${n++}@example.com`, password }).expect(400);
    }
  });
});

describe('WebSocket', () => {
  let server: http.Server;
  let url: string;
  const open: WebSocket[] = [];

  beforeAll(async () => {
    server = http.createServer(app);
    initializeWebSocketServer(server);
    await new Promise<void>(done => server.listen(0, '127.0.0.1', done));
    url = `ws://127.0.0.1:${(server.address() as AddressInfo).port}`;
  });
  afterAll(async () => {
    open.forEach(ws => ws.terminate());
    await new Promise(done => server.close(done));
  });

  /** Connect, send the first message and collect everything that comes back. */
  async function join(first: object) {
    const ws = new WebSocket(url);
    open.push(ws);
    const seen: any[] = [];
    let closed = false;
    ws.on('message', d => seen.push(JSON.parse(d.toString())));
    ws.on('close', () => { closed = true; });
    await new Promise(done => ws.once('open', done));
    ws.send(JSON.stringify(first));
    const until = async (ok: () => boolean) => {
      for (let i = 0; i < 200 && !ok(); i++) await new Promise(r => setTimeout(r, 10));
      return ok();
    };
    return { seen, got: (type: string) => until(() => seen.some(m => m.type === type)), closed: () => until(() => closed) };
  }

  it('refuses a missing, wrong or revoked credential', async () => {
    const user = await makeUser();
    const revoked = generateToken(user);
    await revokeToken(revoked, new Date(Date.now() + 60_000));
    for (const token of [undefined, 'ks_nope', 'x.y.z', revoked]) {
      const client = await join({ type: 'dashboard', token });
      expect(await client.closed()).toBe(true);
      expect(client.seen.map(m => m.type)).toEqual(['error']);
    }
  });

  it('shows activity and kills to the owner only', async () => {
    const [alice, mallory] = await Promise.all([makeUser(), makeUser()]);
    const agentId = `ws-${n++}`;
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A' }).expect(200);

    const spy = await join({ type: 'dashboard', token: mallory.apiKey });
    const hijack = await join({ type: 'register', agent_id: agentId, token: mallory.apiKey });
    const dashboard = await join({ type: 'dashboard', token: generateToken(alice) });
    const agent = await join({ type: 'register', agent_id: agentId, token: alice.apiKey });
    expect(await spy.got('dashboard_connected')).toBe(true);
    expect(await dashboard.got('dashboard_connected')).toBe(true);
    expect(await agent.got('registered')).toBe(true);
    expect(await hijack.closed()).toBe(true);

    await post(alice, '/api/v1/validate', { agentId, action: 'read', target: 'secret-file' }).expect(200);
    await post(alice, '/api/runtime/kill', { agentId, reason: 'stop' }).expect(200);
    expect(await agent.got('kill')).toBe(true);
    expect(await dashboard.got('kill')).toBe(true);
    expect(await dashboard.got('activity')).toBe(true);
    expect(spy.seen.map(m => m.type)).toEqual(['dashboard_connected']);
  });

  it('closes dashboards opened with a key that is replaced', async () => {
    const alice = await makeUser();
    const dashboard = await join({ type: 'dashboard', token: alice.apiKey });
    expect(await dashboard.got('dashboard_connected')).toBe(true);
    await post(alice, '/api/auth/refresh-key', {}).expect(200);
    expect(await dashboard.closed()).toBe(true);
  });

  it('tells an agent that reconnects that it was killed', async () => {
    const alice = await makeUser();
    const agentId = `ws-${n++}`;
    await post(alice, '/api/v1/agents', { id: agentId, name: 'A' }).expect(200);
    await post(alice, '/api/runtime/kill', { agentId }).expect(200);
    const agent = await join({ type: 'register', agent_id: agentId, token: alice.apiKey });
    expect(await agent.got('kill')).toBe(true);
  });
});
