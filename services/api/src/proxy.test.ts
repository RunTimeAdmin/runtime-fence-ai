/** Who shares a rate limit when the API runs behind a proxy. */
import request from 'supertest';

const KILL = '/api/runtime/kill';

async function start(trustProxy?: string) {
  jest.resetModules();
  if (trustProxy === undefined) delete process.env.TRUST_PROXY;
  else process.env.TRUST_PROXY = trustProxy;
  const app = (await import('./index')).default;
  return async (path: string, forwardedFor: string) =>
    (await (path === KILL ? request(app).post(path).send({}) : request(app).get(path)).set('X-Forwarded-For', forwardedFor)).status;
}

afterAll(() => { delete process.env.TRUST_PROXY; });

it.each([[KILL, 401], ['/health', 200]])('%s: one caller behind the proxy cannot use up the limit of another', async (path, usual) => {
  const call = await start('1');
  for (let i = 0; i < 100; i++) await call(path, '203.0.113.1');
  expect(await call(path, '203.0.113.1')).toBe(429);
  expect(await call(path, '203.0.113.2')).toBe(usual);
});

it('a made-up address does not get a caller past the limit', async () => {
  const call = await start('1');
  // The proxy adds the real address at the end
  for (let i = 0; i < 100; i++) await call(KILL, `198.51.100.${i}, 203.0.113.1`);
  expect(await call(KILL, '198.51.100.200, 203.0.113.1')).toBe(429);
});

it('ignores the header unless a proxy is set', async () => {
  const call = await start();
  for (let i = 0; i < 100; i++) await call(KILL, `198.51.100.${i}`);
  expect(await call(KILL, '198.51.100.200')).toBe(429);
});

it.each(['true', '-1', '1.5', '10.0.0.1', '1 '])('refuses to start with TRUST_PROXY=%j', async (value) => {
  await expect(start(value)).rejects.toThrow('TRUST_PROXY');
});
