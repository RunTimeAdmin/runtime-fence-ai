'use client';

import { useEffect, useState, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { api, ApiError } from '../../lib/api';

interface Agent {
  id: string;
  name: string;
  ownerId: string;
  status: 'active' | 'suspended' | 'terminated' | 'unknown';
  createdAt: number;
  connections: number;
}

interface Overview {
  agents: Agent[];
  globalKillActive: boolean;
}

export default function AdminPage() {
  const router = useRouter();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastRefresh, setLastRefresh] = useState<Date | null>(null);
  const [busy, setBusy] = useState(false);

  const fetchData = useCallback(async () => {
    try {
      setData(await api.get<Overview>('/api/v1/admin/agents'));
      setLastRefresh(new Date());
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push('/login');
        return;
      }
      if (err instanceof ApiError && err.status === 403) {
        setData(null);
        setError('This page needs an admin account.');
        return;
      }
      // Keep the last answer on screen; the refresh time shows how old it is
      setError('No answer from the API. What you see may be out of date.');
    }
  }, [router]);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 30000);
    return () => clearInterval(interval);
  }, [fetchData]);

  const run = async (question: string, path: string, body: object) => {
    if (!confirm(question)) return;
    setBusy(true);
    try {
      const { warning } = await api.post<{ warning?: string }>(path, body);
      if (warning) alert(warning);
    } catch (err) {
      alert(`Not confirmed: ${err instanceof Error ? err.message : 'no answer from the API'}`);
    }
    await fetchData();
    setBusy(false);
  };

  const killAll = () => run('Stop every agent of every user?', '/api/v1/killswitch/trigger', { reason: 'Global kill from the admin page' });
  const resetAll = () => run('Lift the global kill? Agents that were killed one by one stay killed.', '/api/v1/killswitch/reset', {});
  const kill = (a: Agent) => run(`Kill ${a.name}?`, '/api/v1/killswitch/trigger', { agentId: a.id, reason: 'Killed from the admin page' });
  const reset = (a: Agent) => run(`Let ${a.name} run again?`, '/api/v1/killswitch/reset', { agentId: a.id });

  const agents = data?.agents ?? [];
  const killed = agents.filter(a => a.status !== 'active').length;
  const cards = [
    { label: 'Agents', value: agents.length, color: '' },
    // A global kill stops every agent without changing its own status
    { label: 'Allowed to run', value: data?.globalKillActive ? 0 : agents.length - killed, color: 'text-green-400' },
    { label: 'Killed one by one', value: killed, color: 'text-red-400' },
    { label: 'Connected now', value: agents.filter(a => a.connections > 0).length, color: 'text-blue-400' },
  ];

  return (
    <main className="min-h-screen bg-black text-white">
      <div className="container mx-auto px-4 py-8">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
          <div>
            <h1 className="text-3xl font-bold">
              <span className="text-red-500">Runtime Fence</span> Admin
            </h1>
            {lastRefresh && (
              <p className="text-gray-400 text-sm mt-1">
                Last refresh: {lastRefresh.toLocaleTimeString()} (every 30 seconds)
              </p>
            )}
          </div>
          <div className="flex gap-4 items-center">
            <a href="/dashboard/live" className="text-gray-400 hover:text-white">Live Activity</a>
            <a href="/agents" className="text-gray-400 hover:text-white">Your Agents</a>
            <Link href="/" className="text-gray-400 hover:text-white">Home</Link>
          </div>
        </div>

        {error && (
          <div role="alert" className="bg-red-900/50 border border-red-500 text-red-200 px-4 py-3 rounded mb-6">
            {error}
            <button onClick={fetchData} className="ml-4 underline hover:text-white">Retry</button>
          </div>
        )}

        {!data && !error && <p className="text-gray-400 py-20 text-center">Loading...</p>}

        {data && (
          <>
            <div className={`flex flex-wrap items-center justify-between gap-4 p-6 rounded-lg border mb-8 ${
              data.globalKillActive ? 'bg-red-900/50 border-red-500' : 'bg-gray-900 border-gray-800'
            }`}>
              <div>
                <p className="font-semibold">{data.globalKillActive ? 'Global kill is active' : 'No global kill'}</p>
                <p className="text-gray-400 text-sm">
                  {data.globalKillActive ? 'Every agent is stopped until you lift it.' : 'A global kill stops every agent of every user.'}
                </p>
              </div>
              <button
                onClick={data.globalKillActive ? resetAll : killAll}
                disabled={busy}
                className={`px-6 py-3 rounded font-semibold disabled:opacity-50 ${
                  data.globalKillActive ? 'bg-gray-700 hover:bg-gray-600' : 'bg-red-600 hover:bg-red-700'
                }`}
              >
                {data.globalKillActive ? 'Lift global kill' : 'Kill all agents'}
              </button>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
              {cards.map(card => (
                <div key={card.label} className="bg-gray-900 p-4 rounded-lg border border-gray-800">
                  <p className="text-gray-400 text-sm">{card.label}</p>
                  <p className={`text-2xl font-bold ${card.color}`}>{card.value}</p>
                </div>
              ))}
            </div>

            <div className="bg-gray-900 p-6 rounded-lg border border-gray-800">
              <h2 className="text-lg font-semibold mb-4">All agents</h2>
              {agents.length === 0 ? (
                <p className="text-gray-400 text-center py-8">No agents registered yet</p>
              ) : (
                <div className="relative overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-gray-400 border-b border-gray-800">
                        <th className="pb-3 pr-4">Agent</th>
                        <th className="pb-3 pr-4"><span className="sr-only">Actions</span></th>
                        <th className="pb-3 pr-4">Status</th>
                        <th className="pb-3 pr-4">Connections</th>
                        <th className="pb-3 pr-4">Owner</th>
                        <th className="pb-3 pr-4">Registered</th>
                      </tr>
                    </thead>
                    <tbody>
                      {agents.map(agent => (
                        <tr key={agent.id} className="border-b border-gray-800">
                          <td className="py-3 pr-4">
                            {agent.name}
                            <span className="block font-mono text-xs text-gray-400">{agent.id}</span>
                          </td>
                          <td className="py-3 pr-4">
                            <button
                              onClick={() => (agent.status === 'active' ? kill(agent) : reset(agent))}
                              disabled={busy}
                              aria-label={`${agent.status === 'active' ? 'Kill' : 'Reset'} ${agent.name}`}
                              className={`disabled:opacity-50 ${agent.status === 'active' ? 'text-red-400 hover:text-red-300' : 'text-blue-400 hover:text-blue-300'}`}
                            >
                              {agent.status === 'active' ? 'Kill' : 'Reset'}
                            </button>
                          </td>
                          <td className={`py-3 pr-4 ${agent.status === 'active' ? 'text-green-400' : 'text-red-400'}`}>
                            {agent.status === 'suspended' ? 'killed' : agent.status}
                          </td>
                          <td className="py-3 pr-4">{agent.connections}</td>
                          <td className="py-3 pr-4 font-mono text-xs">{agent.ownerId}</td>
                          <td className="py-3 pr-4 text-gray-400">{new Date(agent.createdAt).toLocaleDateString()}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
