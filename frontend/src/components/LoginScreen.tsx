import React, { useEffect, useRef, useState } from 'react';
import { Activity, KeyRound, ShieldCheck } from 'lucide-react';
import { api } from '../api';
import { HealthInfo, UserInfo } from '../types';

interface Props {
  health: HealthInfo;
  onLoggedIn: (user: UserInfo) => void;
}

declare global {
  interface Window {
    onTelegramAuth?: (user: Record<string, unknown>) => void;
  }
}

export const LoginScreen: React.FC<Props> = ({ health, onLoggedIn }) => {
  const widgetRef = useRef<HTMLDivElement | null>(null);
  const [loginName, setLoginName] = useState('');
  const [loginPass, setLoginPass] = useState('');
  const [username, setUsername] = useState('trader');
  const [tgChatId, setTgChatId] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const isLocalhost =
    window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';
  const showTelegramWidget =
    Boolean(health.telegramBotUsername) && !(isLocalhost && health.devAuthBypass);

  useEffect(() => {
    if (!showTelegramWidget || !health.telegramBotUsername || !widgetRef.current) return;

    window.onTelegramAuth = async (tgUser) => {
      setError(null);
      setLoading(true);
      try {
        const res = await api.telegramLogin(tgUser);
        onLoggedIn(res.user);
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Ошибка входа через Telegram');
      } finally {
        setLoading(false);
      }
    };

    const container = widgetRef.current;
    container.innerHTML = '';
    const script = document.createElement('script');
    script.async = true;
    script.src = 'https://telegram.org/js/telegram-widget.js?22';
    script.setAttribute('data-telegram-login', health.telegramBotUsername);
    script.setAttribute('data-size', 'large');
    script.setAttribute('data-radius', '8');
    script.setAttribute('data-onauth', 'onTelegramAuth(user)');
    script.setAttribute('data-request-access', 'write');
    container.appendChild(script);

    return () => {
      delete window.onTelegramAuth;
    };
  }, [showTelegramWidget, health.telegramBotUsername, onLoggedIn]);

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.passwordLogin(loginName.trim(), loginPass);
      onLoggedIn(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Неверный логин или пароль');
    } finally {
      setLoading(false);
    }
  };

  const handleDevSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const parsedTg = tgChatId.trim() ? Number(tgChatId.trim()) : null;
      const res = await api.devLogin(username.trim() || 'trader', Number.isFinite(parsedTg) ? parsedTg : null);
      onLoggedIn(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка входа');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <div className="brand-icon">
            <Activity size={24} />
          </div>
          <div>
            <h1>Spread MTF Terminal</h1>
          </div>
        </div>

        {health.passwordAuthEnabled && (
          <form onSubmit={handlePasswordSubmit} className="dev-login-form">
            <div className="section-label">
              <KeyRound size={14} /> Вход по логину и паролю
            </div>
            <label className="field">
              <span>Логин</span>
              <input
                type="text"
                value={loginName}
                onChange={(e) => setLoginName(e.target.value)}
                placeholder="alex"
                autoComplete="username"
              />
            </label>
            <label className="field">
              <span>Пароль</span>
              <input
                type="password"
                value={loginPass}
                onChange={(e) => setLoginPass(e.target.value)}
                placeholder="••••••••"
                autoComplete="current-password"
              />
            </label>
            <button type="submit" className="btn btn-primary btn-full" disabled={loading}>
              {loading ? 'Входим...' : 'Войти'}
            </button>
          </form>
        )}

        {showTelegramWidget && (
          <div className="tg-widget-section">
            <div className="section-label">Вход через Telegram</div>
            <div ref={widgetRef} className="tg-widget-mount" />
          </div>
        )}

        {health.devAuthBypass && (
          <form onSubmit={handleDevSubmit} className="dev-login-form">
            <div className="section-label">
              <ShieldCheck size={14} /> Быстрый вход (Dev / Локальный режим)
            </div>
            <label className="field">
              <span>Имя пользователя</span>
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="trader"
              />
            </label>
            <label className="field">
              <span>Telegram Chat ID (опционально для алертов)</span>
              <input
                type="text"
                value={tgChatId}
                onChange={(e) => setTgChatId(e.target.value)}
                placeholder="Например: 123456789"
              />
            </label>
            <button type="submit" className="btn btn-primary btn-full" disabled={loading}>
              {loading ? 'Входим...' : 'Войти в терминал'}
            </button>
          </form>
        )}

        {!showTelegramWidget && !health.passwordAuthEnabled && !health.devAuthBypass && (
          <div className="error-banner">
            Настройте <code>TELEGRAM_BOT_USERNAME</code>, <code>STATIC_USERS</code> или включите <code>DEV_AUTH_BYPASS=true</code> в <code>.env</code>.
          </div>
        )}

        {error && <div className="error-banner">{error}</div>}
      </div>
    </div>
  );
};
