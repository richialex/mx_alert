import React, { useEffect, useRef, useState } from 'react';
import { Activity, LogOut, Moon, Sun } from 'lucide-react';
import { LAYOUT_ROWS, LayoutSchematicIcon } from '../layouts';
import { LayoutType, ThemeMode, UserInfo } from '../types';

interface Props {
  user: UserInfo;
  layout: LayoutType;
  theme: ThemeMode;
  onLayoutChange: (layout: LayoutType) => void;
  onToggleTheme: () => void;
  onLogout: () => void;
}

export const TopBar: React.FC<Props> = ({
  user,
  layout,
  theme,
  onLayoutChange,
  onToggleTheme,
  onLogout,
}) => {
  const [layoutOpen, setLayoutOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!layoutOpen) return;
    const onDown = (e: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(e.target as Node)) {
        setLayoutOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setLayoutOpen(false);
      }
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKey);
    };
  }, [layoutOpen]);

  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="topbar-title">
          <Activity size={18} className="accent-icon" />
          <span>Spread MTF</span>
        </div>
      </div>

      <div className="topbar-right">
        <div className="layout-picker-wrap" ref={pickerRef}>
          <button
            type="button"
            className={`layout-trigger-btn ${layoutOpen ? 'open' : ''}`}
            onClick={() => setLayoutOpen((v) => !v)}
            title="Раскладка графиков"
            aria-label="Выбор раскладки графиков"
            aria-expanded={layoutOpen}
          >
            <LayoutSchematicIcon layout={layout} />
          </button>

          {layoutOpen && (
            <div className="layout-dropdown" role="menu">
              {LAYOUT_ROWS.map((row) => (
                <div key={row.count} className="layout-dropdown-row">
                  <span className="layout-row-num">{row.count}</span>
                  <div className="layout-row-icons">
                    {row.items.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        className={`layout-icon-btn ${layout === item.id ? 'active' : ''}`}
                        onClick={() => {
                          onLayoutChange(item.id);
                          setLayoutOpen(false);
                        }}
                        title={item.title}
                        aria-label={item.title}
                      >
                        <LayoutSchematicIcon layout={item.id} />
                      </button>
                    ))}
                  </div>
                </div>
              ))}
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
