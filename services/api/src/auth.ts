import { Request, Response, NextFunction } from 'express';
import jwt from 'jsonwebtoken';
import bcrypt from 'bcryptjs';
import crypto from 'crypto';
import { supabase, isSupabaseConfigured } from './db';

const JWT_SECRET = process.env.JWT_SECRET;
if (!JWT_SECRET) {
  console.error('FATAL: JWT_SECRET environment variable is required.');
  console.error('Generate one with: node -e "console.log(require(\'crypto\').randomBytes(64).toString(\'hex\'))"');
  process.exit(1);
}
// TypeScript now knows JWT_SECRET is defined after the check
const JWT_SECRET_VALID: string = JWT_SECRET;
const JWT_EXPIRES = '24h';

// In-memory user store (fallback when Supabase is not configured)
export interface User {
  id: string;
  email: string;
  passwordHash: string;
  apiKeyHash: string;
  role: 'user' | 'admin' | 'agent';
  tier?: string;
  createdAt: number;
}

const users: Map<string, User> = new Map();
const apiKeys: Map<string, User> = new Map(); // by hash

// Extend Express Request type
declare global {
  namespace Express {
    interface Request {
      user?: User;
    }
  }
}

// ============================================
// Password hashing
// ============================================

export async function hashPassword(password: string): Promise<string> {
  return bcrypt.hash(password, 10);
}

export async function verifyPassword(password: string, hash: string): Promise<boolean> {
  return bcrypt.compare(password, hash);
}

// ============================================
// JWT Token handling
// ============================================

export function generateToken(user: User): string {
  return jwt.sign(
    { 
      id: user.id, 
      email: user.email, 
      role: user.role,
      jti: crypto.randomUUID() // two tokens made in the same second must differ
    },
    JWT_SECRET_VALID,
    { expiresIn: JWT_EXPIRES }
  );
}

export function verifyToken(token: string): { id: string; email: string; role: string; exp: number } | null {
  try {
    return jwt.verify(token, JWT_SECRET_VALID) as { id: string; email: string; role: string; exp: number };
  } catch {
    return null;
  }
}

// ============================================
// Token Blacklist (JWT Revocation)
// ============================================

// In-memory fallback blacklist
const tokenBlacklist = new Set<string>();

/** Throws if the database can't answer, so that an outage never makes a revoked token good again. */
export async function isTokenRevoked(token: string): Promise<boolean> {
  if (isSupabaseConfigured()) {
    const tokenHash = crypto.createHash('sha256').update(token).digest('hex');
    const { data, error } = await supabase
      .from('token_blacklist')
      .select('id')
      .eq('token_hash', tokenHash)
      .gt('expires_at', new Date().toISOString())
      .limit(1);
    if (error) throw new Error(`Token check failed: ${error.message}`);
    return data.length > 0;
  }
  return tokenBlacklist.has(token);
}

export async function revokeToken(token: string, expiresAt: Date): Promise<void> {
  recentUsers.delete(credentialKey(token));
  if (isSupabaseConfigured()) {
    const tokenHash = crypto.createHash('sha256').update(token).digest('hex');
    const { error } = await supabase.from('token_blacklist').insert({
      token_hash: tokenHash,
      revoked_at: new Date().toISOString(),
      expires_at: expiresAt.toISOString()
    });
    if (error) throw new Error(`Token not revoked: ${error.message}`);
  } else {
    tokenBlacklist.add(token);
  }
}

// ============================================
// API Key generation
// ============================================

export function generateApiKey(): string {
  return 'ks_' + crypto.randomBytes(24).toString('hex');
}

// ============================================
// User management
// ============================================

/** The only place besides refresh-key where the API key itself is available. Only its hash is kept. */
export async function createUser(email: string, password: string, role: 'user' | 'admin' | 'agent' = 'user'): Promise<User & { apiKey: string }> {
  const id = 'user_' + crypto.randomUUID();
  const passwordHash = await hashPassword(password);
  const apiKey = generateApiKey();
  const apiKeyHash = credentialKey(apiKey);
  const now = Date.now();
  
  const user: User = {
    id,
    email,
    passwordHash,
    apiKeyHash,
    role,
    createdAt: now
  };
  
  if (isSupabaseConfigured()) {
    const { error } = await supabase
      .from('users')
      .insert({
        id,
        email,
        password_hash: passwordHash,
        api_key: apiKeyHash,
        role,
        tier: 'basic',
        created_at: now
      });
    
    if (error) {
      console.error('Failed to create user in Supabase:', error);
      throw new Error('Failed to create user');
    }
  }
  
  // Always update in-memory cache
  users.set(id, user);
  users.set(email, user);
  apiKeys.set(apiKeyHash, user);
  
  return { ...user, apiKey };
}

/** Look a user up in the database. Throws if it can't answer: "no such user" is a different thing. */
async function fetchUser(column: 'id' | 'email' | 'api_key', value: string): Promise<User | undefined> {
  const { data, error } = await supabase.from('users').select('*').eq(column, value).maybeSingle();
  if (error) throw new Error(`User lookup failed: ${error.message}`);
  if (!data) return undefined;

  return {
    id: data.id,
    email: data.email,
    passwordHash: data.password_hash,
    apiKeyHash: data.api_key.startsWith('ks_') ? credentialKey(data.api_key) : data.api_key,
    role: data.role,
    tier: data.tier,
    createdAt: data.created_at
  };
}

export async function getUserById(id: string): Promise<User | undefined> {
  return isSupabaseConfigured() ? fetchUser('id', id) : users.get(id);
}

export async function getUserByEmail(email: string): Promise<User | undefined> {
  return isSupabaseConfigured() ? fetchUser('email', email) : users.get(email);
}

export async function getUserByApiKey(apiKey: string): Promise<User | undefined> {
  const hash = credentialKey(apiKey);
  if (!isSupabaseConfigured()) return apiKeys.get(hash);
  // shortcut: rows from before keys were hashed hold the key itself, drop the second lookup
  // once every database has run infrastructure/database/hash_api_keys.sql.
  // A stolen hash can't get in this way, because authenticateCredential only sends keys that start with ks_.
  return await fetchUser('api_key', hash) ?? fetchUser('api_key', apiKey);
}

export async function updateUserApiKey(userId: string, newApiKey: string): Promise<boolean> {
  const newHash = credentialKey(newApiKey);
  // The old key must stop working for kills during an outage too
  const forgetRecent = () => recentUsers.forEach((entry, key) => { if (entry.user.id === userId) recentUsers.delete(key); });
  forgetRecent();

  if (isSupabaseConfigured()) {
    const { error } = await supabase
      .from('users')
      .update({ api_key: newHash, updated_at: Date.now() })
      .eq('id', userId);
    
    if (error) {
      console.error('Failed to update API key in Supabase:', error);
      return false;
    }
    forgetRecent(); // the old key may have been used while the database was writing
  }
  
  // Update in-memory cache
  const user = users.get(userId);
  if (user) {
    apiKeys.delete(user.apiKeyHash);
    user.apiKeyHash = newHash;
    apiKeys.set(newHash, user);
    users.set(userId, user);
    users.set(user.email, user);
  }
  
  return true;
}

// ============================================
// Authentication Middleware
// ============================================

// Who used which credential lately. Only killAuth reads this, and only when the database is down.
const recentUsers = new Map<string, { user: User; at: number }>();
const RECENT_MS = 15 * 60_000;
const RECENT_MAX = 10_000;

export function credentialKey(credential: string): string {
  return crypto.createHash('sha256').update(credential).digest('hex');
}

/**
 * Resolve an API key or a JWT to its user. Throws if the database can't answer.
 * The SDKs send the API key as a Bearer token, so both kinds are accepted here.
 */
export async function authenticateCredential(credential: string): Promise<User | undefined> {
  let user: User | undefined;
  if (credential.startsWith('ks_')) {
    user = await getUserByApiKey(credential);
  } else {
    const decoded = verifyToken(credential);
    if (!decoded || await isTokenRevoked(credential)) return undefined;
    user = await getUserById(decoded.id);
  }

  if (user) {
    const key = credentialKey(credential);
    recentUsers.delete(key); // so that the oldest entry stays first
    recentUsers.set(key, { user, at: Date.now() });
    if (recentUsers.size > RECENT_MAX) recentUsers.delete(recentUsers.keys().next().value!);
  }
  return user;
}

function recentUser(credential: string): User | undefined {
  if (!credential.startsWith('ks_') && !verifyToken(credential)) return undefined;
  const entry = recentUsers.get(credentialKey(credential));
  return entry && Date.now() - entry.at < RECENT_MS ? entry.user : undefined;
}

export function bearerToken(req: Request): string | undefined {
  const header = req.headers.authorization;
  return header?.startsWith('Bearer ') ? header.substring(7) : undefined;
}

function credentialsOf(req: Request): string[] {
  const apiKey = req.headers['x-api-key'];
  return [
    typeof apiKey === 'string' && apiKey.startsWith('ks_') ? apiKey : undefined,
    bearerToken(req)
  ].filter((c): c is string => !!c);
}

async function authenticateRequest(req: Request): Promise<User | undefined> {
  for (const credential of credentialsOf(req)) {
    const user = await authenticateCredential(credential);
    if (user) return user;
  }
  return undefined;
}

function requireUser(findDuringOutage: (req: Request) => User | undefined) {
  return async (req: Request, res: Response, next: NextFunction): Promise<void> => {
    try {
      req.user = await authenticateRequest(req);
    } catch (err) {
      console.error('Authentication lookup failed:', err);
      req.user = findDuringOutage(req);
      if (!req.user) {
        res.status(503).json({ error: 'Login check unavailable, try again' });
        return;
      }
    }
    if (req.user) return next();

    res.status(401).json({ 
      error: 'Unauthorized', 
      message: 'Valid API key or JWT token required' 
    });
  };
}

export const authMiddleware = requireUser(() => undefined);

/**
 * For the kill routes only: a kill must work while the database is down.
 * Accepts a credential that this process checked in the last 15 minutes and has not revoked since.
 */
export const killAuth = requireUser(req => credentialsOf(req).map(recentUser).find(Boolean));

// Optional auth - doesn't fail if no auth provided
export async function optionalAuth(req: Request, res: Response, next: NextFunction): Promise<void> {
  try {
    req.user = await authenticateRequest(req);
  } catch (err) {
    console.error('Authentication lookup failed:', err);
  }
  next();
}

// Admin-only middleware
export async function adminOnly(req: Request, res: Response, next: NextFunction): Promise<void> {
  if (!req.user) {
    res.status(401).json({ error: 'Unauthorized' });
    return;
  }
  
  if (req.user.role !== 'admin') {
    res.status(403).json({ error: 'Forbidden', message: 'Admin access required' });
    return;
  }
  
  next();
}

// Agent-only middleware (for fence clients)
export async function agentAuth(req: Request, res: Response, next: NextFunction): Promise<void> {
  if (!req.user) {
    res.status(401).json({ error: 'Unauthorized' });
    return;
  }
  
  if (req.user.role !== 'agent' && req.user.role !== 'admin') {
    res.status(403).json({ error: 'Forbidden', message: 'Agent access required' });
    return;
  }
  
  next();
}

// ============================================
// Rate limiting
// ============================================

interface RateLimitEntry {
  count: number;
  resetAt: number;
}

const rateLimits: Map<string, RateLimitEntry> = new Map();

/**
 * @param bucket - Name of a separate in-memory count. It works without the database.
 */
export function rateLimit(maxRequests: number = 100, windowMs: number = 60000, bucket?: string) {
  return async (req: Request, res: Response, next: NextFunction): Promise<void> => {
    const key = (bucket ? bucket + ':' : '') + (req.user?.id || req.ip || 'anonymous');
    const now = Date.now();
    
    if (isSupabaseConfigured() && !bucket) {
      // Use Supabase for rate limiting
      const { data, error } = await supabase
        .from('rate_limits')
        .select('*')
        .eq('key', key)
        .single();
      
      let entry: RateLimitEntry;
      
      if (error || !data || now > data.window_reset_at) {
        // Reset or create new entry
        entry = { count: 0, resetAt: now + windowMs };
        await supabase
          .from('rate_limits')
          .upsert({
            key,
            request_count: 0,
            window_reset_at: now + windowMs
          });
      } else {
        entry = { count: data.request_count, resetAt: data.window_reset_at };
      }
      
      entry.count++;
      
      await supabase
        .from('rate_limits')
        .update({ request_count: entry.count })
        .eq('key', key);
      
      res.setHeader('X-RateLimit-Limit', maxRequests);
      res.setHeader('X-RateLimit-Remaining', Math.max(0, maxRequests - entry.count));
      res.setHeader('X-RateLimit-Reset', entry.resetAt);
      
      if (entry.count > maxRequests) {
        res.status(429).json({ 
          error: 'Too Many Requests', 
          retryAfter: Math.ceil((entry.resetAt - now) / 1000) 
        });
        return;
      }
    } else {
      // Fallback to in-memory
      let entry = rateLimits.get(key);
      
      if (!entry || now > entry.resetAt) {
        entry = { count: 0, resetAt: now + windowMs };
        rateLimits.set(key, entry);
      }
      
      entry.count++;
      
      res.setHeader('X-RateLimit-Limit', maxRequests);
      res.setHeader('X-RateLimit-Remaining', Math.max(0, maxRequests - entry.count));
      res.setHeader('X-RateLimit-Reset', entry.resetAt);
      
      if (entry.count > maxRequests) {
        res.status(429).json({ 
          error: 'Too Many Requests', 
          retryAfter: Math.ceil((entry.resetAt - now) / 1000) 
        });
        return;
      }
    }
    
    next();
  };
}

// ============================================
// Supabase-backed Rate Limiting (alternative approach)
// ============================================

// In-memory fallback for checkRateLimit
const rateLimitMap = new Map<string, { count: number; resetTime: number }>();

export async function checkRateLimit(
  key: string, 
  maxRequests: number = 100, 
  windowMs: number = 60000
): Promise<{ allowed: boolean; remaining: number }> {
  if (isSupabaseConfigured()) {
    const windowStart = new Date(Date.now() - windowMs).toISOString();
    
    // Count requests in current window
    // Note: This requires rate_limits table to have 'created_at' column
    // If using existing schema with 'request_count'/'window_reset_at', use the rateLimit middleware instead
    const { count } = await supabase
      .from('rate_limits')
      .select('*', { count: 'exact', head: true })
      .eq('key', key)
      .gt('created_at', windowStart);
    
    const requestCount = count || 0;
    
    if (requestCount >= maxRequests) {
      return { allowed: false, remaining: 0 };
    }
    
    // Record this request
    await supabase.from('rate_limits').insert({
      key,
      created_at: new Date().toISOString()
    });
    
    return { allowed: true, remaining: maxRequests - requestCount - 1 };
  }
  
  // In-memory fallback
  const now = Date.now();
  const record = rateLimitMap.get(key);
  
  if (!record || now > record.resetTime) {
    rateLimitMap.set(key, { count: 1, resetTime: now + windowMs });
    return { allowed: true, remaining: maxRequests - 1 };
  }
  
  record.count++;
  if (record.count > maxRequests) {
    return { allowed: false, remaining: 0 };
  }
  
  return { allowed: true, remaining: maxRequests - record.count };
}
