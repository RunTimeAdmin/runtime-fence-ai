import { AgentConfig, KillSwitchConfig, TransactionRequest, ValidationResult, KillSwitchEvent, RiskLevel, AgentStatus } from './types';
import { CircuitBreaker } from './circuit-breaker';
import { BehavioralAnalyzer } from './behavioral-analyzer';

const RATE_WINDOW_MS = 60_000;

export class KillSwitch {
  private config: KillSwitchConfig;
  private agents: Map<string, AgentConfig> = new Map();
  private agentStatus: Map<string, AgentStatus> = new Map();
  private checkCounts: Map<string, { count: number; resetAt: number }> = new Map();
  private circuitBreaker: CircuitBreaker;
  private behavioralAnalyzer: BehavioralAnalyzer;
  private eventListeners: ((event: KillSwitchEvent) => void)[] = [];
  private globalKillActive = false;

  constructor(config: Partial<KillSwitchConfig> = {}) {
    this.config = {
      enabled: config.enabled ?? true,
      autoTriggerThreshold: config.autoTriggerThreshold ?? 'critical',
      cooldownPeriod: config.cooldownPeriod ?? 300000,
      requireMultiSig: config.requireMultiSig ?? false,
      notifyOnTrigger: config.notifyOnTrigger ?? true,
      webhookUrl: config.webhookUrl
    };
    this.circuitBreaker = new CircuitBreaker();
    this.behavioralAnalyzer = new BehavioralAnalyzer();
  }

  registerAgent(agent: AgentConfig): void {
    this.agents.set(agent.id, agent);
    // Registering again must not bring a killed agent back
    if (!this.agentStatus.has(agent.id)) this.agentStatus.set(agent.id, 'active');
  }

  async validate(tx: TransactionRequest): Promise<ValidationResult> {
    if (this.globalKillActive) {
      return { allowed: false, riskScore: 100, riskLevel: 'critical', reasons: ['Global kill switch active'], recommendations: ['Wait for system reset'] };
    }
    const status = this.agentStatus.get(tx.agentId);
    if (!status || status !== 'active') {
      return { allowed: false, riskScore: 100, riskLevel: 'critical', reasons: ['Agent not active'], recommendations: ['Register or reactivate agent'] };
    }
    const agent = this.agents.get(tx.agentId);
    if (!agent) {
      return { allowed: false, riskScore: 100, riskLevel: 'critical', reasons: ['Agent not found'], recommendations: ['Register agent first'] };
    }
    const reasons: string[] = [];
    const recommendations: string[] = [];
    let riskScore = 0;
    let limitBroken = false;

    if (agent.allowedTargets && !agent.allowedTargets.includes(tx.target)) {
      riskScore += 50; limitBroken = true; reasons.push('Target not in allowlist');
    }
    if (agent.spendingLimit !== undefined && tx.amount && tx.amount > agent.spendingLimit) {
      riskScore += 40; limitBroken = true; reasons.push('Exceeds spending limit');
    }
    // These two don't add to the score: a refusal is enough, and a busy agent shouldn't get itself killed
    if (agent.permissions?.length && !agent.permissions.includes(tx.action)) {
      limitBroken = true; reasons.push('Action not permitted');
    }
    if (agent.rateLimit !== undefined && this.countCheck(tx.agentId) > agent.rateLimit) {
      limitBroken = true; reasons.push('Exceeds rate limit');
    }
    const behavior = this.behavioralAnalyzer.analyzeTransaction(tx);
    riskScore += behavior.anomalyScore * 0.5;
    reasons.push(...behavior.flags);

    const riskLevel = this.getRiskLevel(riskScore);
    const tooRisky = riskScore >= this.getRiskThreshold();
    // A limit is a limit, whatever the score. Only the score can kill the agent.
    const allowed = !tooRisky && !limitBroken;

    if (tooRisky && this.shouldAutoTrigger(riskLevel)) {
      this.triggerKillSwitch(tx.agentId, 'automatic', reasons.join(', '));
    }
    return { allowed, riskScore: Math.min(riskScore, 100), riskLevel, reasons, recommendations };
  }

  /** How many checks the agent has made in the current minute, this one included. */
  private countCheck(agentId: string): number {
    const now = Date.now();
    let entry = this.checkCounts.get(agentId);
    if (!entry || now >= entry.resetAt) {
      entry = { count: 0, resetAt: now + RATE_WINDOW_MS };
      this.checkCounts.set(agentId, entry);
    }
    return ++entry.count;
  }

  triggerKillSwitch(agentId: string | null, trigger: 'manual' | 'automatic' | 'policy' | 'emergency', reason: string): void {
    if (agentId) {
      this.agentStatus.set(agentId, 'suspended');
    } else {
      this.globalKillActive = true;
    }
    this.emitEvent({ type: 'triggered', agentId: agentId || undefined, trigger, reason, timestamp: Date.now() });
  }

  resetKillSwitch(agentId?: string): void {
    if (agentId) {
      this.agentStatus.set(agentId, 'active');
    } else {
      this.globalKillActive = false;
    }
    this.emitEvent({ type: 'reset', agentId, trigger: 'manual', reason: 'Manual reset', timestamp: Date.now() });
  }

  private getRiskLevel(score: number): RiskLevel {
    if (score >= 80) return 'critical';
    if (score >= 50) return 'high';
    if (score >= 25) return 'medium';
    return 'low';
  }

  private getRiskThreshold(): number {
    const thresholds: Record<RiskLevel, number> = { low: 25, medium: 50, high: 75, critical: 90 };
    return thresholds[this.config.autoTriggerThreshold];
  }

  private shouldAutoTrigger(riskLevel: RiskLevel): boolean {
    const levels: RiskLevel[] = ['low', 'medium', 'high', 'critical'];
    return levels.indexOf(riskLevel) >= levels.indexOf(this.config.autoTriggerThreshold);
  }

  onEvent(listener: (event: KillSwitchEvent) => void): void { this.eventListeners.push(listener); }
  private emitEvent(event: KillSwitchEvent): void { this.eventListeners.forEach(l => l(event)); }
  getAgentStatus(agentId: string): AgentStatus { return this.agentStatus.get(agentId) || 'unknown'; }
  isGlobalKillActive(): boolean { return this.globalKillActive; }
}
