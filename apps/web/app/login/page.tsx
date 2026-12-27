'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '../../lib/useAuth';

export default function LoginPage() {
  const router = useRouter();
  const { login, register } = useAuth();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [apiKey, setApiKey] = useState<string | null>(null);
  const isLogin = mode === 'login';

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (isLogin) {
        await login(email, password);
        router.push('/agents');
      } else {
        setApiKey(await register(email, password) ?? null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-screen bg-black text-white flex items-center justify-center p-4">
      <div className="w-full max-w-sm bg-gray-900 p-6 rounded-lg border border-gray-800">
        {apiKey ? (
          <>
            <h1 className="text-2xl font-bold mb-2">Your API key</h1>
            <p className="text-gray-400 text-sm mb-4">
              Copy it now. It won&apos;t be shown again. Pass it to the fence as <code>api_key</code>.
            </p>
            <code className="block bg-black p-4 rounded text-sm text-green-400 break-all mb-4">{apiKey}</code>
            <a href="/agents" className="block text-center bg-red-600 hover:bg-red-700 px-6 py-2 rounded font-semibold">
              Go to your agents
            </a>
          </>
        ) : (
          <form onSubmit={submit}>
            <h1 className="text-2xl font-bold mb-6">{isLogin ? 'Log in' : 'Create an account'}</h1>
            <label htmlFor="email" className="block text-sm text-gray-400 mb-2">Email</label>
            <input
              id="email" type="email" required autoComplete="email"
              value={email} onChange={(e) => setEmail(e.target.value)}
              className="w-full bg-black border border-gray-700 rounded px-4 py-2 mb-4"
            />
            <label htmlFor="password" className="block text-sm text-gray-400 mb-2">
              Password{isLogin ? '' : ' (at least 8 characters)'}
            </label>
            <input
              id="password" type="password" required minLength={isLogin ? undefined : 8}
              autoComplete={isLogin ? 'current-password' : 'new-password'}
              value={password} onChange={(e) => setPassword(e.target.value)}
              className="w-full bg-black border border-gray-700 rounded px-4 py-2 mb-4"
            />
            {error && <p role="alert" className="text-red-400 text-sm mb-4">{error}</p>}
            <button
              type="submit" disabled={busy}
              className="w-full bg-red-600 hover:bg-red-700 disabled:bg-gray-600 px-6 py-2 rounded font-semibold"
            >
              {isLogin ? 'Log in' : 'Create account'}
            </button>
            <button
              type="button"
              onClick={() => { setMode(isLogin ? 'register' : 'login'); setError(null); }}
              className="w-full mt-4 text-sm text-gray-400 hover:text-white"
            >
              {isLogin ? 'No account? Create one' : 'Have an account? Log in'}
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
