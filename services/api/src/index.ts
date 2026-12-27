import express, { Request, Response, NextFunction } from 'express';
import cors from 'cors';
import helmet from 'helmet';
import { randomUUID } from 'crypto';
import type { Server } from 'http';
import { WebSocketServer, WebSocket } from 'ws';
import { KillSwitch, AgentConfig, TransactionRequest } from '@killswitch/core';
import {
  User,
  authMiddleware,
  killAuth,
  bearerToken,
  verifyToken,
  authenticateCredential,
  optionalAuth,
  adminOnly,
  agentAuth,
  rateLimit,
  createUser,
  getUserByEmail,
  verifyPassword,
  generateToken,
  generateApiKey,
  credentialKey,
  updateUserApiKey,
  revokeToken
} from './auth';
import { supabase, isSupabaseConfigured } from './db';
import { verifyAuditChain } from './audit-logging';

const app = express();
const killSwitch = new KillSwitch();

// ============================================
// Agent ownership
// ============================================

interface AgentRecord {
  id: string;
  userId: string;
  name: string;
  createdAt: number;
}

// Every agent, loaded at startup. The database is the saved copy, so kills don't depend on it.
// shortcut: one API process, all agents in memory; share kills and agents between processes before running two
const agentRecords = new Map<string, AgentRecord>();
const MAX_AGENTS_PER_USER = 100;

// No '*' allowed: GLOBAL_KILL_ID marks a global kill in kill_signals
const AGENT_ID = /^[A-Za-z0-9._:-]{1,128}$/;
const GLOBAL_KILL_ID = '*';
const CLEARED_GLOBAL_KILL_ID = '*cleared'; // keeps the history of who killed everything, and why

function isAgentId(value: unknown): value is string {
  return typeof value === 'string' && AGENT_ID.test(value);
}

/** An agent the user may control. Anyone else's agent looks the same as a missing one. */
function canControl(user: User, agentId: string): boolean {
  const agent = agentRecords.get(agentId);
  return !!agent && (user.role === 'admin' || agent.userId === user.id);
}

/** Express 4 drops rejected promises, so pass them to the error handler. */
function route(handler: (req: Request, res: Response) => Promise<unknown>) {
  return (req: Request, res: Response, next: NextFunction) => {
    handler(req, res).catch(next);
  };
}

/** On kill and reset a missing agentId means "everything", so never guess at a body we couldn't read. */
function jsonObjectOnly(req: Request, res: Response, next: NextFunction) {
  if (req.is('application/json') === false) {
    return res.status(415).json({ error: 'Send the body as application/json' });
  }
  if (Array.isArray(req.body)) return res.status(400).json({ error: 'Body must be a JSON object' });
  next();
}

// ============================================
// WebSocket Server for Distributed Kill Propagation
// ============================================

// Track connected SDK clients by agent_id
const agentConnections = new Map<string, Set<WebSocket>>();

// Activity event broadcasting
interface ActivityEvent {
  type: 'activity';
  agent_id: string;
  action: string;
  target: string;
  risk_score: number;
  risk_level: string;
  allowed: boolean;
  timestamp: number;
}

// Track dashboard viewers (separate from SDK clients), who is watching and with what credential
const dashboardClients = new Map<WebSocket, { user: User; credentialHash: string }>();
const MAX_DASHBOARDS_PER_USER = 20;

/** Agents stay connected after a revoke: they only receive kills, and losing those is worse. */
function closeDashboards(credentialHash: string) {
  dashboardClients.forEach((client, ws) => {
    if (client.credentialHash === credentialHash) ws.close(1008, 'Logged out');
  });
}

/** Send to the dashboards of the agent's owner and of admins. No agent means everyone. */
function sendToDashboards(message: string, ownerId: string | null) {
  dashboardClients.forEach(({ user }, ws) => {
    if (ownerId !== null && user.role !== 'admin' && user.id !== ownerId) return;
    if (ws.readyState === WebSocket.OPEN) ws.send(message);
  });
}

/**
 * Broadcast activity event to the dashboards allowed to see it.
 * @param event - The activity event to broadcast
 * @param ownerId - User who owns the agent
 */
function broadcastActivity(event: ActivityEvent, ownerId: string) {
  sendToDashboards(JSON.stringify(event), ownerId);
}

function killMessage(agentId: string | null, reason: string, triggeredBy: string): string {
  return JSON.stringify({
    type: 'kill',
    agent_id: agentId,
    reason,
    triggered_by: triggeredBy,
    timestamp: Date.now(),
    global: agentId === null,
    risk_score: 100,
    risk_level: 'CRITICAL',
    allowed: false,
    action: 'KILL',
    target: reason,
  });
}

/**
 * Propagate kill command to all connected SDK instances.
 * @param agentId - Target agent ID, or null for global kill
 * @param reason - Kill reason for audit trail
 * @param triggeredBy - User/system that triggered the kill
 */
function propagateKill(agentId: string | null, reason: string, triggeredBy: string) {
  const message = killMessage(agentId, reason, triggeredBy);
  const targets = agentId === null
    ? [...agentConnections.values()].flatMap(set => [...set])
    : [...(agentConnections.get(agentId) ?? [])];

  targets.forEach(ws => {
    if (ws.readyState === WebSocket.OPEN) ws.send(message);
  });
  console.log(`WebSocket: Kill for ${agentId ?? 'all agents'} propagated to ${targets.length} instances`);

  sendToDashboards(message, agentId === null ? null : agentRecords.get(agentId)?.userId ?? '');
}

// Counts kills per agent (and GLOBAL_KILL_ID), so a reset can tell that one arrived while it ran
const killCounts = new Map<string, number>();

function killCount(agentId: string | null): number {
  return killCounts.get(agentId ?? GLOBAL_KILL_ID) ?? 0;
}

function announceKill(agentId: string | null, reason: string, triggeredBy: string) {
  killCounts.set(agentId ?? GLOBAL_KILL_ID, killCount(agentId) + 1);
  propagateKill(agentId, reason, triggeredBy);
}

/** Save a kill that is already active in memory. Returns false if it won't survive a restart. */
async function saveKill(agentId: string | null, reason: string, triggeredBy: string): Promise<boolean> {
  if (!isSupabaseConfigured()) return true;
  const [status, signal] = await Promise.all([
    agentId === null ? { error: null }
      : supabase.from('agents').update({ status: 'killed', updated_at: Date.now() }).eq('id', agentId),
    supabase.from('kill_signals').insert({
      id: 'kill_' + randomUUID(),
      agent_id: agentId ?? GLOBAL_KILL_ID,
      reason,
      triggered_by: triggeredBy,
      created_at: Date.now()
    })
  ]);
  const error = status.error ?? signal.error;
  if (error) console.error(`Kill of ${agentId ?? 'all agents'} is active, but not saved: ${error.message}`);
  // restoreAgents reads an agent's status and the signals of global kills
  return !(agentId === null ? signal.error : status.error);
}

/**
 * Check a kill request and run it. Sends the error response itself.
 * @returns what to add to the answer, or undefined when no kill ran
 */
async function handleKill(req: Request, res: Response, trigger: 'manual' | 'emergency', defaultReason: string): Promise<{ saved: boolean; warning?: string } | undefined> {
  const user = req.user!;
  const { agentId, reason } = req.body;

  // Only a missing agentId means "everything". An empty or malformed one is a mistake.
  if (agentId === undefined || agentId === null) {
    if (user.role !== 'admin') {
      res.status(403).json({ error: 'Only admins can trigger global kill' });
      return;
    }
  } else if (!isAgentId(agentId)) {
    res.status(400).json({ error: 'Invalid agentId' });
    return;
  } else if (!canControl(user, agentId)) {
    if (user.role === 'admin') res.status(404).json({ error: 'No such agent' });
    else res.status(403).json({ error: 'You do not own this agent' });
    return;
  }

  const target: string | null = agentId ?? null;
  const text = typeof reason === 'string' && reason ? reason.slice(0, 500) : defaultReason;
  // Stop it in memory and tell the clients first: a slow database must not delay a kill
  killSwitch.triggerKillSwitch(target, trigger, text);
  announceKill(target, text, user.id);

  const saved = await saveKill(target, text, user.id);
  return saved ? { saved } : { saved, warning: 'Killed, but not saved. An API restart would undo it. Kill it again later.' };
}

function refusal(reason: string, recommendation: string) {
  // A verdict, not an HTTP error: clients may be set to carry on after one of those
  return { allowed: false, riskScore: 100, riskLevel: 'critical' as const, reasons: [reason], recommendations: [recommendation] };
}

/** Run an action past the kill switch. An agent the user doesn't own is refused. */
async function assessAction(user: User, body: { agentId: unknown; action: unknown; target: unknown; amount: unknown }) {
  const { agentId, amount } = body;
  if (!isAgentId(agentId) || !canControl(user, agentId)) {
    return refusal('Agent is not registered to this account', 'Register the agent first');
  }
  if (amount !== undefined && amount !== null && !isLimit(amount)) {
    return refusal('Invalid amount', 'Send the amount as a number of 0 or more');
  }
  const tx: TransactionRequest = {
    agentId,
    action: String(body.action).slice(0, 500),
    target: String(body.target).slice(0, 500),
    amount: amount ?? undefined,
    timestamp: Date.now()
  };

  const wasActive = killSwitch.getAgentStatus(agentId) === 'active';
  const result = await killSwitch.validate(tx);
  if (wasActive && killSwitch.getAgentStatus(agentId) === 'suspended') {
    // The engine killed it: treat that like any other kill
    const reason = `Automatic: ${result.reasons.join(', ')}`;
    announceKill(agentId, reason, 'system');
    await saveKill(agentId, reason, 'system');
  }

  broadcastActivity({
    type: 'activity',
    agent_id: agentId,
    action: tx.action,
    target: tx.target,
    risk_score: result.riskScore,
    risk_level: result.riskLevel,
    allowed: result.allowed,
    timestamp: tx.timestamp,
  }, agentRecords.get(agentId)!.userId);
  return result;
}

function isLimit(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

const WS_AUTH_TIMEOUT_MS = 10_000;

/**
 * Initialize WebSocket server for SDK client connections.
 * The first message must carry an API key or JWT in `token`.
 * @param server - HTTP server to attach WebSocket server to
 */
export function initializeWebSocketServer(server: Server) {
  const wss = new WebSocketServer({ server, maxPayload: 16 * 1024 });

  wss.on('connection', (ws: WebSocket) => {
    let agentId: string | null = null;
    let joined = false;

    let expiryTimer: NodeJS.Timeout | undefined;

    const refuse = (message: string) => {
      ws.send(JSON.stringify({ type: 'error', message }));
      ws.close(1008, message);
    };
    const authTimer = setTimeout(() => ws.close(1008, 'Not authenticated'), WS_AUTH_TIMEOUT_MS);

    const join = async (msg: any) => {
      const user = typeof msg.token === 'string' ? await authenticateCredential(msg.token) : undefined;
      if (!user) return refuse('Unauthorized');

      if (msg.type === 'register') {
        if (!isAgentId(msg.agent_id) || !canControl(user, msg.agent_id)) {
          return refuse('Agent is not registered to this account');
        }
        if (ws.readyState !== WebSocket.OPEN) return;
        agentId = msg.agent_id as string;
        const connections = agentConnections.get(agentId) ?? new Set<WebSocket>();
        agentConnections.set(agentId, connections.add(ws));
        ws.send(JSON.stringify({ type: 'registered', agent_id: agentId }));

        // The kill may have gone out while this client was disconnected
        const global = killSwitch.isGlobalKillActive();
        if (global || killSwitch.getAgentStatus(agentId) === 'suspended') {
          ws.send(killMessage(global ? null : agentId, 'Killed before this client connected', 'system'));
        }
      } else {
        if (ws.readyState !== WebSocket.OPEN) return;
        if ([...dashboardClients.values()].filter(c => c.user.id === user.id).length >= MAX_DASHBOARDS_PER_USER) {
          return refuse('Too many dashboards open');
        }
        dashboardClients.set(ws, { user, credentialHash: credentialKey(msg.token) });
        const expires = verifyToken(msg.token)?.exp;
        if (expires) expiryTimer = setTimeout(() => ws.close(1008, 'Login expired'), expires * 1000 - Date.now());
        ws.send(JSON.stringify({ type: 'dashboard_connected' }));
      }
      clearTimeout(authTimer);
    };

    ws.on('message', (data) => {
      let msg: any;
      try {
        msg = JSON.parse(data.toString());
      } catch {
        return refuse('Invalid message format');
      }

      if (!joined && (msg?.type === 'register' || msg?.type === 'dashboard')) {
        joined = true;
        join(msg).catch(err => {
          console.error('WebSocket join failed:', err);
          refuse('Server error');
        });
      } else if (agentId && msg?.type === 'ack_kill') {
        // SDK confirms it received and applied the kill
        console.log(`WebSocket: Kill acknowledged by instance for agent ${agentId}`);
      }
    });

    ws.on('close', () => {
      clearTimeout(authTimer);
      clearTimeout(expiryTimer);
      dashboardClients.delete(ws);
      const connections = agentId ? agentConnections.get(agentId) : undefined;
      connections?.delete(ws);
      if (agentId && connections?.size === 0) agentConnections.delete(agentId);
    });

    ws.on('error', (err) => {
      console.error('WebSocket error:', err);
    });
  });

  return wss;
}

// How many proxies stand in front of the API. Without it everyone behind a proxy shares one rate limit.
// A number only: trusting every hop would let callers make up their address.
const TRUST_PROXY = process.env.TRUST_PROXY || '0';
if (!/^\d$/.test(TRUST_PROXY)) {
  throw new Error('TRUST_PROXY must be the number of proxies in front of the API, from 0 to 9');
}
app.set('trust proxy', Number(TRUST_PROXY));

app.use(helmet());
app.use(cors());
app.use(express.json());

// Kills have their own limit: a busy agent must not use up the requests its owner needs to stop it
const KILL_PATHS = ['/api/v1/killswitch/trigger', '/api/runtime/kill'];
const killRoute = [rateLimit(100, 60000, 'kill'), jsonObjectOnly, killAuth];

// Apply rate limiting globally
const globalRateLimit = rateLimit(100, 60000);
app.use((req: Request, res: Response, next: NextFunction) =>
  KILL_PATHS.includes(req.path) ? next() : globalRateLimit(req, res, next));

// ============================================
// Public Endpoints (no auth required)
// ============================================

app.get('/health', (req: Request, res: Response) => {
  res.json({ status: 'ok', timestamp: Date.now() });
});

// ============================================
// Auth Endpoints
// ============================================

app.post('/api/auth/register', async (req: Request, res: Response) => {
  try {
    const { email, password, role } = req.body;
    
    if (typeof email !== 'string' || typeof password !== 'string' || !email || !password) {
      return res.status(400).json({ error: 'Email and password required' });
    }
    // bcrypt ignores everything past 72 bytes
    if (password.length < 8 || Buffer.byteLength(password) > 72) {
      return res.status(400).json({ error: 'Password must be 8 to 72 characters' });
    }
    
    const existing = await getUserByEmail(email);
    if (existing) {
      return res.status(409).json({ error: 'Email already registered' });
    }
    
    // Only allow 'user' role for self-registration, 'agent' for API clients
    const allowedRole = role === 'agent' ? 'agent' : 'user';
    const user = await createUser(email, password, allowedRole);
    const token = generateToken(user);
    
    res.json({
      success: true,
      user: {
        id: user.id,
        email: user.email,
        role: user.role,
        apiKey: user.apiKey
      },
      token
    });
  } catch (err) {
    res.status(500).json({ error: 'Registration failed' });
  }
});

app.post('/api/auth/login', async (req: Request, res: Response) => {
  try {
    const { email, password } = req.body;
    if (typeof email !== 'string' || typeof password !== 'string') {
      return res.status(400).json({ error: 'Email and password required' });
    }
    
    const user = await getUserByEmail(email);
    if (!user) {
      return res.status(401).json({ error: 'Invalid credentials' });
    }
    
    const valid = await verifyPassword(password, user.passwordHash);
    if (!valid) {
      return res.status(401).json({ error: 'Invalid credentials' });
    }
    
    const token = generateToken(user);
    
    res.json({
      success: true,
      user: {
        id: user.id,
        email: user.email,
        role: user.role
      },
      token
    });
  } catch (err) {
    res.status(500).json({ error: 'Login failed' });
  }
});

app.post('/api/auth/refresh-key', authMiddleware, async (req: Request, res: Response) => {
  if (!req.user) return res.status(401).json({ error: 'Unauthorized' });
  
  const oldHash = req.user.apiKeyHash;
  const newKey = generateApiKey();
  const success = await updateUserApiKey(req.user.id, newKey);
  
  if (!success) {
    return res.status(500).json({ error: 'Failed to refresh API key' });
  }
  closeDashboards(oldHash);
  
  res.json({ success: true, apiKey: newKey });
});

app.get('/api/auth/me', authMiddleware, (req: Request, res: Response) => {
  if (!req.user) return res.status(401).json({ error: 'Unauthorized' });
  
  res.json({
    id: req.user.id,
    email: req.user.email,
    role: req.user.role,
    createdAt: req.user.createdAt
  });
});

/** Revoke the JWT this request came with. Throws if that can't be saved. */
async function revokeRequestToken(req: Request) {
  const token = bearerToken(req);
  const decoded = token && verifyToken(token);
  if (!token || !decoded) return;
  await revokeToken(token, new Date(decoded.exp * 1000));
  closeDashboards(credentialKey(token));
}

app.post('/api/auth/refresh', authMiddleware, async (req: Request, res: Response) => {
  try {
    await revokeRequestToken(req);
    res.json({ token: generateToken(req.user!), expiresIn: '24h' });
  } catch (error) {
    res.status(500).json({ error: 'Token refresh failed' });
  }
});

app.post('/api/auth/revoke', authMiddleware, async (req: Request, res: Response) => {
  try {
    await revokeRequestToken(req);
    res.json({ message: 'Token revoked successfully' });
  } catch (error) {
    res.status(500).json({ error: 'Token revocation failed' });
  }
});

// ============================================
// Agent Management (auth required)
// ============================================

app.post('/api/v1/agents', authMiddleware, route(async (req, res) => {
  const user = req.user!;
  const agent: AgentConfig = req.body;
  if (!isAgentId(agent.id) || typeof agent.name !== 'string' || !agent.name.trim()) {
    return res.status(400).json({ error: 'Agent needs a name, and an id of up to 128 letters, digits or . _ : -' });
  }

  const isStringList = (value: unknown) => Array.isArray(value) && value.length <= 1000 && value.every(v => typeof v === 'string');
  const config = {
    permissions: agent.permissions ?? [], spendingLimit: agent.spendingLimit ?? undefined,
    rateLimit: agent.rateLimit ?? undefined, allowedTargets: agent.allowedTargets ?? undefined
  };
  // A limit we can't read would never be enforced
  if (![config.spendingLimit, config.rateLimit].every(v => v === undefined || isLimit(v))) {
    return res.status(400).json({ error: 'spendingLimit and rateLimit must be numbers of 0 or more' });
  }
  if (!isStringList(config.permissions) || !(config.allowedTargets === undefined || isStringList(config.allowedTargets))) {
    return res.status(400).json({ error: 'permissions and allowedTargets must be lists of text' });
  }

  const existing = agentRecords.get(agent.id);
  if (existing && existing.userId !== user.id) {
    return res.status(409).json({ error: 'Agent id already in use' });
  }
  if (!existing && user.role !== 'admin' &&
      [...agentRecords.values()].filter(a => a.userId === user.id).length >= MAX_AGENTS_PER_USER) {
    return res.status(403).json({ error: `Limit of ${MAX_AGENTS_PER_USER} agents reached` });
  }

  if (existing) {
    if (isSupabaseConfigured()) {
      const { error } = await supabase.from('agents').update({ config, updated_at: Date.now() }).eq('id', agent.id);
      if (error) throw new Error(`Agent not saved: ${error.message}`);
    }
  } else {
    const record = { id: agent.id, userId: user.id, name: agent.name.trim().slice(0, 200), createdAt: Date.now() };
    if (isSupabaseConfigured()) {
      const { error } = await supabase.from('agents').insert({
        id: record.id,
        user_id: record.userId,
        name: record.name,
        status: 'active',
        config,
        created_at: record.createdAt
      });
      // 23505: someone else took the id between the lookup and the insert
      if (error?.code === '23505') return res.status(409).json({ error: 'Agent id already in use' });
      if (error) throw new Error(`Agent not saved: ${error.message}`);
    }
    agentRecords.set(record.id, record);
  }

  killSwitch.registerAgent({ ...config, id: agent.id, name: agent.name, owner: user.id });
  res.json({ success: true, agentId: agent.id });
}));

app.get('/api/v1/agents', authMiddleware, route(async (req, res) => {
  const user = req.user!;
  const agents = [...agentRecords.values()]
    .filter(a => a.userId === user.id)
    .sort((a, b) => b.createdAt - a.createdAt)
    .map(a => ({ id: a.id, name: a.name, createdAt: a.createdAt, status: killSwitch.getAgentStatus(a.id) }));
  res.json({ agents, globalKillActive: killSwitch.isGlobalKillActive() });
}));

app.get('/api/v1/admin/agents', authMiddleware, adminOnly, route(async (req, res) => {
  const agents = [...agentRecords.values()]
    .sort((a, b) => b.createdAt - a.createdAt)
    .map(a => ({
      id: a.id, name: a.name, ownerId: a.userId, createdAt: a.createdAt,
      status: killSwitch.getAgentStatus(a.id), connections: agentConnections.get(a.id)?.size ?? 0
    }));
  res.json({ agents, globalKillActive: killSwitch.isGlobalKillActive() });
}));

app.post('/api/v1/validate', authMiddleware, route(async (req, res) => {
  const { agentId, action, target, amount } = req.body;
  res.json(await assessAction(req.user!, { agentId, action, target, amount }));
}));

app.post('/api/v1/killswitch/trigger', killRoute, route(async (req, res) => {
  const kill = await handleKill(req, res, 'manual', 'Manual kill switch');
  if (kill) res.json({ success: true, triggered: true, ...kill });
}));

app.post('/api/v1/killswitch/reset', jsonObjectOnly, authMiddleware, adminOnly, route(async (req, res) => {
  const agentId: string | null = req.body.agentId ?? null;
  if (agentId !== null && !isAgentId(agentId)) return res.status(400).json({ error: 'Invalid agentId' });
  if (agentId !== null && !agentRecords.has(agentId)) return res.status(404).json({ error: 'No such agent' });

  // Clear the saved state first, so a failure here leaves the agent stopped
  if (isSupabaseConfigured()) {
    const killsBefore = killCount(agentId);
    const { error } = agentId === null
      ? await supabase.from('kill_signals').update({ agent_id: CLEARED_GLOBAL_KILL_ID }).eq('agent_id', GLOBAL_KILL_ID)
      : await supabase.from('agents').update({ status: 'active', updated_at: Date.now() }).eq('id', agentId);
    if (error) throw new Error(`Reset not saved: ${error.message}`);

    if (killCount(agentId) !== killsBefore) {
      // The kill wins. Save it again, since this reset may have just cleared it.
      await saveKill(agentId, 'Killed again during a reset', req.user!.id);
      return res.status(409).json({ error: 'A new kill arrived during the reset, so nothing was reset' });
    }
  }
  killSwitch.resetKillSwitch(agentId ?? undefined);

  // Audit log the reset
  console.log(`Kill switch reset by ${req.user!.id} for agent ${agentId ?? 'global'}`);
  
  res.json({ success: true, reset: true });
}));

app.get('/api/v1/killswitch/status', optionalAuth, (req: Request, res: Response) => {
  res.json({ globalKillActive: killSwitch.isGlobalKillActive() });
});

app.get('/api/v1/agents/:agentId/status', authMiddleware, route(async (req, res) => {
  const { agentId } = req.params;
  if (!isAgentId(agentId) || !canControl(req.user!, agentId)) {
    return res.status(403).json({ error: 'You do not own this agent' });
  }
  res.json({ agentId, status: killSwitch.getAgentStatus(agentId) });
}));

// ============================================
// Runtime Fence Endpoints (agent auth)
// ============================================

app.post('/api/runtime/assess', authMiddleware, agentAuth, route(async (req, res) => {
  const { agentId, action, context } = req.body;
  const result = await assessAction(req.user!, {
    agentId, action, target: context?.target || 'unknown', amount: context?.amount
  });

  res.json({
    agentId,
    riskScore: result.riskScore,
    riskLevel: result.riskLevel,
    allowed: result.allowed,
    reasons: result.reasons,
    timestamp: Date.now()
  });
}));

// NOTE: Kill endpoint uses authMiddleware only (not agentAuth) because this is a USER action,
// not an agent action. handleKill checks that the user owns the agent.
app.post('/api/runtime/kill', killRoute, route(async (req, res) => {
  const kill = await handleKill(req, res, 'emergency', 'Emergency kill');
  if (!kill) return;
  res.json({
    success: true,
    agentId: req.body.agentId || 'all',
    status: 'terminated',
    immediate: req.body.immediate ?? true,
    timestamp: Date.now(),
    ...kill
  });
}));

app.get('/api/runtime/status', optionalAuth, (req: Request, res: Response) => {
  const globalKillActive = killSwitch.isGlobalKillActive();
  res.json({
    operational: !globalKillActive,
    globalKillActive,
    version: '1.0.0',
    uptime: process.uptime(),
    timestamp: Date.now()
  });
});

// ============================================
// Audit Endpoints (auth required)
// ============================================

interface AuditRequest {
  id: string;
  requesterId: string;
  contractAddress: string;
  auditType: 'basic' | 'comprehensive' | 'emergency';
  status: 'pending' | 'in_progress' | 'complete' | 'failed';
  results: Record<string, unknown> | null;
  createdAt: number;
}

// In-memory audit requests store (fallback when Supabase is not configured)
const audits: Map<string, AuditRequest> = new Map();

app.post('/api/audit/submit', authMiddleware, async (req: Request, res: Response) => {
  const { contractAddress, auditType } = req.body;
  if (typeof contractAddress !== 'string' || !contractAddress || contractAddress.length > 200) {
    return res.status(400).json({ error: 'contractAddress required, up to 200 characters' });
  }
  if (auditType && !['basic', 'comprehensive', 'emergency'].includes(auditType)) {
    return res.status(400).json({ error: 'Unknown auditType' });
  }
  const requesterId = req.user?.id || 'anonymous';
  const id = 'AUDIT-' + randomUUID();
  const now = Date.now();
  
  const audit: AuditRequest = {
    id,
    requesterId,
    contractAddress,
    auditType: auditType || 'basic',
    status: 'pending',
    results: null,
    createdAt: now
  };
  
  if (isSupabaseConfigured()) {
    const { error } = await supabase
      .from('audit_requests')
      .insert({
        id: audit.id,
        requester_id: audit.requesterId,
        contract_address: audit.contractAddress,
        audit_type: audit.auditType,
        status: audit.status,
        results: audit.results,
        created_at: audit.createdAt
      });
    
    if (error) {
      console.error('Failed to insert audit request into Supabase:', error);
      return res.status(500).json({ error: 'Failed to submit audit request' });
    }
  } else {
    audits.set(id, audit);
  }
  
  res.json({ success: true, auditId: id, audit });
});

app.get('/api/audit/status/:id', authMiddleware, async (req: Request, res: Response) => {
  const auditId = req.params.id;
  
  if (isSupabaseConfigured()) {
    const { data, error } = await supabase
      .from('audit_requests')
      .select('*')
      .eq('id', auditId)
      .single();
    
    if (error || !data || (data.requester_id !== req.user!.id && req.user!.role !== 'admin')) {
      return res.status(404).json({ error: 'Audit not found' });
    }
    
    return res.json({
      id: data.id,
      requesterId: data.requester_id,
      contractAddress: data.contract_address,
      auditType: data.audit_type,
      status: data.status,
      results: data.results,
      createdAt: data.created_at,
      completedAt: data.completed_at
    });
  }
  
  // Fallback to in-memory
  const audit = audits.get(auditId);
  if (!audit || (audit.requesterId !== req.user!.id && req.user!.role !== 'admin')) {
    return res.status(404).json({ error: 'Audit not found' });
  }
  
  res.json(audit);
});

// Verify audit log chain integrity
app.get('/api/audit/verify', authMiddleware, async (req: Request, res: Response) => {
  if (isSupabaseConfigured()) {
    const { data, error } = await supabase
      .from('audit_logs')
      .select('*')
      .order('created_at', { ascending: true })
      .limit(1000);

    if (error) return res.status(500).json({ error: 'Failed to read the audit log' });

    const result = verifyAuditChain(data || []);
    res.json({ ...result, entries_checked: data?.length || 0 });
  } else {
    res.json({ valid: true, message: 'Audit logging not configured' });
  }
});

app.get('/api/audit/list', authMiddleware, async (req: Request, res: Response) => {
  const requesterId = req.user?.id;
  const isAdmin = req.user?.role === 'admin';

  if (isSupabaseConfigured()) {
    let query = supabase
      .from('audit_requests')
      .select('*')
      .order('created_at', { ascending: false });
    
    if (requesterId && !isAdmin) {
      query = query.eq('requester_id', requesterId);
    }
    
    const { data, error } = await query;
    
    if (error) {
      console.error('Failed to fetch audit list from Supabase:', error);
      return res.status(500).json({ error: 'Failed to fetch audit list' });
    }
    
    const results = (data || []).map(row => ({
      id: row.id,
      requesterId: row.requester_id,
      contractAddress: row.contract_address,
      auditType: row.audit_type,
      status: row.status,
      results: row.results,
      createdAt: row.created_at,
      completedAt: row.completed_at
    }));
    
    return res.json({ audits: results });
  }
  
  // Fallback to in-memory
  let results = Array.from(audits.values());
  if (requesterId && !isAdmin) {
    results = results.filter(a => a.requesterId === requesterId);
  }
  
  res.json({ audits: results });
});

// ============================================
// Error handling
// ============================================

app.use((err: Error, req: Request, res: Response, next: NextFunction) => {
  console.error(err.stack);
  res.status(500).json({ error: 'Internal server error' });
});

// ============================================
// Restore kill state from database on startup
// ============================================

/** Load every agent and kill. Throws on any failure: starting without them would revive killed agents. */
export async function restoreAgents() {
  if (!isSupabaseConfigured()) return;

  let killed = 0;
  // Page by id until a page is empty: the database caps how many rows it returns
  for (let last = ''; ;) {
    const { data, error } = await supabase
      .from('agents')
      .select('id, user_id, name, config, status, created_at')
      .gt('id', last)
      .order('id')
      .limit(1000);
    if (error) throw new Error(`Agents not restored: ${error.message}`);
    if (!data.length) break;

    for (const row of data) {
      agentRecords.set(row.id, { id: row.id, userId: row.user_id, name: row.name, createdAt: row.created_at });
      killSwitch.registerAgent({ permissions: [], ...row.config, id: row.id, name: row.name, owner: row.user_id });
      if (row.status !== 'active') {
        killSwitch.triggerKillSwitch(row.id, 'automatic', 'Restored from database');
        killed++;
      }
    }
    last = data[data.length - 1].id;
  }

  const { data, error } = await supabase.from('kill_signals').select('id').eq('agent_id', GLOBAL_KILL_ID).limit(1);
  if (error) throw new Error(`Global kill not restored: ${error.message}`);
  if (data.length) killSwitch.triggerKillSwitch(null, 'automatic', 'Restored from database');

  console.log(`Restored ${agentRecords.size} agents, ${killed} of them killed${data.length ? ', and a global kill' : ''}`);
}

const PORT = process.env.PORT || 3001;

// Restore kill state before starting server
// Only start the server if we're not in a test environment
if (process.env.NODE_ENV !== 'test') {
  restoreAgents().then(() => {
    const server = app.listen(PORT, () => console.log('API running on port ' + PORT));
    
    // Initialize WebSocket server on the same port
    initializeWebSocketServer(server);
    console.log('WebSocket server initialized for distributed kill propagation');
  }).catch(err => {
    console.error(err);
    process.exit(1);
  });
}

export default app;
