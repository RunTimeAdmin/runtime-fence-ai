'use client';

import { useCallback } from 'react';
import { api } from './api';

interface User {
  id: string;
  email: string;
  role: string;
  apiKey?: string; // only in the answer to register
}

interface AuthResponse {
  token: string;
  user: User;
}

export function useAuth() {
  const store = ({ token, user }: AuthResponse) => {
    const { apiKey, ...profile } = user; // keep the API key out of localStorage
    localStorage.setItem('killswitch_token', token);
    localStorage.setItem('killswitch_user', JSON.stringify(profile));
    return apiKey;
  };

  const login = useCallback(async (email: string, password: string) => {
    store(await api.post<AuthResponse>('/api/auth/login', { email, password }));
  }, []);

  /** Returns the new account's API key. The server never sends it again. */
  const register = useCallback(async (email: string, password: string) => {
    // The 'agent' role lets this account's API key call /api/runtime/assess, which the SDK needs
    return store(await api.post<AuthResponse>('/api/auth/register', { email, password, role: 'agent' }));
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post('/api/auth/revoke', {});
    } finally {
      localStorage.removeItem('killswitch_token');
      localStorage.removeItem('killswitch_user');
    }
  }, []);

  return { login, register, logout };
}
