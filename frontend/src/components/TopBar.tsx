import React, { useEffect, useRef, useState } from 'react';
import { Activity, LayoutGrid, LogOut, Moon, Send, Sun } from 'lucide-react';
import { HealthInfo, LayoutType, ThemeMode, UserInfo } from '../types';

interface Props {
  user: UserInfo;
  health: HealthInfo;
  layout: LayoutType;
  theme: ThemeMode;
  wsConnected: boolean;
  onLayoutChange: (layout: LayoutType) => void;
  onToggleTheme: () => void;
  onSaveTelegramId: (telegramId: number) => Promise<void>;
  onTestTelegram: () => Promise<void>;
  onLogout: () => void;
}

const LAYOUT_OPTIONS: Array<{ id: LayoutType; label: string; count: number }> = [
  { id: '1x1', label: '1', count: 1 },
  { id: '2x1', label: '2', count: 2 },
  { id: '2x2', label: '4', count: 4 },
  { id: '3x2', label: '6', count: 6 },
];

export const TopBar: React.FC<Props> = ({
  user,
  health,
  layout,
  theme,
  wsConnected,
  onLayoutChange,
  onToggleTheme,
  onSaveTelegramId,
  onTestTelegram,
  onLogout,
}) => {
  const [tgOpen, setTgOpen] = useState(false);
  const [tgInput, setTgInput] = useState(user.telegramId ? String(user.telegramId) : '');
  const [tgSaving, setTgSaving] = useState(false);
  const [tgTesting, setTgTesting] = useState(false);
  const [tgErr, setTgErr] = useState<string | null>(null);
  const popRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setTgInput(user.telegramId ? String(user.telegramId) : '');
  }, [user.telegramId]);

  useEffect(() => {
    if (!tgOpen) return;
    const onDown = (e: MouseEvent) => {
      if (popRef.current && !popRef.current.contains(e.target as Node)) {
        setTgOpen(false);
      }
    };
    window.addEventListener('mousedown', onDown);
    return () => window.removeEventListener('mousedown', onDown);
  }, [tgOpen]);

  const providerLabel =
    health.provider === 'alor'
      ? 'Alor Live'
      : health.provider === 'moex_iss'
      ? 'MOEX ISS / Demo'
      : health.provider === 'mock'
      ? 'Demo'
      : '...';

  const handleSaveTg = async (e: React.FormEvent) => {
    e.preventDefault();
    const num = Number(tgInput.trim());
    if (!Number.isInteger(num) || num <= 0) {
      setTgErr('Введите числовой Telegram ID');
      return;
    }
    setTgErr(null);
    setTgSaving(true);
    try {
      await onSaveTelegramId(num);
    } catch (err) {
      setTgErr(err instanceof Error ? err.message : 'Ошибка сохранения');
    } finally {
      setTgSaving(false);
    }
  };

  const handleTest = async () => {
    setTgErr(null);
    setTgTesting(true);
    try {
      await onTestTelegram();
    } finally {
      setTgTesting(false);
    }
  };

  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="topbar-title">
          <Activity size={18} className="accent-icon" />
          <span>Spread MTF</span>
        </div>
        <span className={`pill ${health.provider === 'alor' ? 'pill-green' : 'pill-blue'}`}>
          {providerLabel}
        </span>
        <span className={`pill ${wsConnected ? 'pill-green' : 'pill-warn'}`}>
          <span className="dot" /> {wsConnected ? 'WS Live' : 'Переподключение'}
        </span>
      </div>

      <div className="topbar-center">
        <LayoutGrid size={14} className="muted-icon" />
        <div className="layout-switcher">
          {LAYOUT_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              className={`layout-btn ${layout === opt.id ? 'active' : ''}`}
              onClick={() => onLayoutChange(opt.id)}
              title={`Сетка ${opt.count} окон (${opt.id})`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <div className="topbar-right">
        <div className="tg-pill-wrap" ref={popRef}>
          <button
            type="button"
            className={`pill pill-btn ${health.telegramBotConfigured && user.telegramId ? 'pill-green' : 'pill-warn'}`}
            onClick={() => setTgOpen((v) => !v)}
            title="Настройка и тест Telegram-уведомлений"
          >
            <Send size={12} />
            {user.telegramId ? `TG #${user.telegramId}` : 'Привязать TG ID'}
          </button>

          {tgOpen && (
            <div className="tg-popover">
              <div className="tg-popover-title">Telegram-уведомления</div>
              <form onSubmit={handleSaveTg} className="tg-popover-form">
                <input
                  type="text"
                  value={tgInput}
                  onChange={(e) => setTgInput(e.target.value)}
                  placeholder="Ваш TG ID (напр. 123456789)"
                />
                <button type="submit" className="context-save-btn" disabled={tgSaving}>
                  {tgSaving ? '...' : 'Ок'}
                </button>
              </form>
              {tgErr && <div className="tg-popover-err">{tgErr}</div>}
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-full"
                disabled={tgTesting || !user.telegramId}
                onClick={handleTest}
              >
                {tgTesting ? 'Отправка...' : 'Отправить тест в Telegram'}
              </button>
              <div className="tg-popover-hint">
                Перед тестом нажмите /start у бота{health.telegramBotUsername ? ` @${health.telegramBotUsername}` : ''}.
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          className="icon-btn"
          onClick={onToggleTheme}
          title={theme === 'dark' ? 'Включить светлую тему' : 'Включить тёмную тему'}
        >
          {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        <span className="user-badge">@{user.username}</span>
        <button type="button" className="icon-btn" onClick={onLogout} title="Выйти">
          <LogOut size={15} />
        </button>
      </div>
    </header>
  );
};
