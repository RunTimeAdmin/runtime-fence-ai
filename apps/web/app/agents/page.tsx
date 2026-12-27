'use client';

import { useEffect, useState, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import { api, ApiError } from '../../lib/api';
import { useAuth } from '../../lib/useAuth';

interface Agent {
  id: string;
  name: string;
  status: 'active' | 'suspended' | 'terminated' | 'unknown';
  createdAt: number;
}

export default function AgentsPage() {
  const router = useRouter();
  const { logout } = useAuth();
  const [agents, setAgents] = useState<Agent[]>([]);
  const [globalKill, setGlobalKill] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [registerName, setRegisterName] = useState('');
  const [registering, setRegistering] = useState(false);

  const fetchAgents = useCallback(async () => {
    setError(null);
    
    try {
      const data = await api.get<{ agents: Agent[]; globalKillActive: boolean }>('/api/v1/agents');
      setAgents(data.agents);
      setGlobalKill(data.globalKillActive);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push('/login');
        return;
      }
      console.error('Failed to fetch agents:', err);
      setError('Failed to load agents');
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  const killAgent = async (agentId: string) => {
    if (!confirm('Are you sure you want to kill this agent?')) return;

    try {
      const { warning } = await api.post<{ warning?: string }>('/api/runtime/kill', { agentId, reason: 'Manual kill from dashboard' });
      if (warning) alert(warning);
    } catch (err) {
      console.error('Failed to kill agent:', err);
      alert(`Kill not confirmed: ${err instanceof Error ? err.message : 'no answer from the API'}`);
    }
    await fetchAgents();
  };

  const registerAgent = async () => {
    if (!registerName.trim()) {
      alert('Please enter an agent name');
      return;
    }

    setRegistering(true);
    
    try {
      await api.post('/api/v1/agents', { id: `agent-${crypto.randomUUID()}`, name: registerName });

      setRegisterName('');
      await fetchAgents();
    } catch (err) {
      console.error('Failed to register agent:', err);
      alert('Failed to register agent');
    } finally {
      setRegistering(false);
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'active': return 'bg-green-500';
      case 'suspended':
      case 'terminated': return 'bg-red-500';
      default: return 'bg-gray-500';
    }
  };

  return (
    <main className="min-h-screen bg-black text-white">
      <div className="container mx-auto px-4 py-8">
        <div className="flex items-center justify-between mb-8">
          <h1 className="text-3xl font-bold">
            <span className="text-red-500">Agent</span> Dashboard
          </h1>
          <div className="flex gap-4">
            <a href="/" className="text-gray-400 hover:text-white">← Home</a>
            <a href="/dashboard/live" className="text-gray-400 hover:text-white">Live Activity</a>
            <button onClick={() => logout().finally(() => router.push('/login'))} className="text-gray-400 hover:text-white">Log out</button>
          </div>
        </div>

        {globalKill && (
          <div role="alert" className="bg-red-900/50 border border-red-500 text-red-200 px-4 py-3 rounded mb-6">
            Global kill is active. Every agent is stopped until an admin resets it.
          </div>
        )}

        {/* Error Banner */}
        {error && (
          <div className="bg-red-900/50 border border-red-500 text-red-200 px-4 py-3 rounded mb-6">
            {error}
            <button 
              onClick={fetchAgents}
              className="ml-4 underline hover:text-white"
            >
              Retry
            </button>
          </div>
        )}

        {/* Stats Summary */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-8">
          <div className="bg-gray-900 p-4 rounded-lg border border-gray-800">
            <p className="text-gray-400 text-sm">Total Agents</p>
            <p className="text-2xl font-bold">{agents.length}</p>
          </div>
          <div className="bg-gray-900 p-4 rounded-lg border border-gray-800">
            <p className="text-gray-400 text-sm">Active</p>
            <p className="text-2xl font-bold text-green-400">
              {agents.filter(a => a.status === 'active').length}
            </p>
          </div>
          <div className="bg-gray-900 p-4 rounded-lg border border-gray-800">
            <p className="text-gray-400 text-sm">Killed</p>
            <p className="text-2xl font-bold text-red-400">
              {agents.filter(a => a.status === 'suspended').length}
            </p>
          </div>
        </div>

        {/* Agents List */}
        <h2 className="text-xl font-semibold mb-4">Your Agents</h2>

        {loading ? (
          <div className="flex items-center justify-center py-20">
            <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-red-500"></div>
          </div>
        ) : agents.length === 0 ? (
          <div className="bg-gray-900 p-8 rounded-lg border border-gray-800 text-center">
            <p className="text-gray-400 mb-4">No agents registered yet</p>
          </div>
        ) : (
          <div className="space-y-4">
            {agents.map((agent) => (
              <div key={agent.id} className="bg-gray-900 p-6 rounded-lg border border-gray-800">
                <div className="flex justify-between items-start">
                  <div className="flex items-center gap-3">
                    <div className={`w-3 h-3 rounded-full ${getStatusColor(agent.status)}`} />
                    <div>
                      <h3 className="text-lg font-semibold">{agent.name}</h3>
                    </div>
                  </div>
                  <span className={`text-xs px-2 py-1 rounded ${getStatusColor(agent.status)}`}>
                    {agent.status === 'suspended' ? 'KILLED' : agent.status.toUpperCase()}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-4 mt-4 text-sm">
                  <div>
                    <p className="text-gray-400">Registered</p>
                    <p className="font-semibold">
                      {new Date(agent.createdAt).toLocaleDateString()}
                    </p>
                  </div>
                  <div>
                    <p className="text-gray-400">ID</p>
                    <p className="font-mono text-xs">{agent.id}</p>
                  </div>
                </div>

                {agent.status === 'active' && (
                  <button
                    onClick={() => killAgent(agent.id)}
                    className="mt-4 bg-red-600 hover:bg-red-700 px-4 py-2 rounded text-sm"
                  >
                    Kill
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Register New Agent CTA */}
        <div className="mt-8 p-6 bg-gray-900 rounded-lg border border-gray-800">
          <h3 className="text-lg font-semibold mb-2">Register a New Agent</h3>
          <p className="text-gray-400 text-sm mb-4">
            Add the Runtime Fence to your AI agent for real-time monitoring and control.
          </p>
          
          <div className="flex gap-4 mb-4">
            <input
              type="text"
              value={registerName}
              onChange={(e) => setRegisterName(e.target.value)}
              placeholder="Enter agent name..."
              className="flex-1 bg-black border border-gray-700 rounded px-4 py-2 text-white placeholder-gray-500"
              disabled={registering}
            />
            <button
              onClick={registerAgent}
              disabled={registering || !registerName.trim()}
              className="bg-red-600 hover:bg-red-700 disabled:bg-gray-600 disabled:cursor-not-allowed px-6 py-2 rounded font-semibold"
            >
              {registering ? 'Registering...' : 'Register'}
            </button>
          </div>
          
          <code className="block bg-black p-4 rounded text-sm text-green-400 mb-4">
            pip install runtime-fence
          </code>
          <a href="/docs" className="text-red-400 hover:text-red-300 text-sm">
            View Integration Guide →
          </a>
        </div>
      </div>
    </main>
  );
}