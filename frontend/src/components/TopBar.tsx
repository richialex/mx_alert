import React, { useEffect, useRef, useState } from 'react';
import { Activity, LogOut, Moon, Plus, RefreshCw, Sun, X } from 'lucide-react';
import { LAYOUT_ROWS, LayoutSchematicIcon } from '../layouts';
import { LayoutType, TabInfo, ThemeMode, UserInfo } from '../types';

interface Props {
  user: UserInfo;
  tabs: TabInfo[];
  activeTabId: string | null;
  layout: LayoutType;
  theme: ThemeMode;
  updateAvailable?: boolean;
  onSelectTab: (tabId: string) => void;
  onCreateTab: () => void;
  onRenameTab: (tabId: string, name: string) => void;
  onDeleteTab: (tabId: string) => void;
  onLayoutChange: (layout: LayoutType) => void;
  onToggleTheme: () => void;
  onApplyUpdate?: () => void;
  onLogout: () => void;
}

export const TopBar: React.FC<Props> = React.memo(({
  user,
  tabs,
  activeTabId,
  layout,
  theme,
  updateAvailable = false,
  onSelectTab,
  onCreateTab,
  onRenameTab,
  onDeleteTab,
  onLayoutChange,
  onToggleTheme,
  onApplyUpdate,
  onLogout,
}) => {
  const [layoutOpen, setLayoutOpen] = useState(false);
  const [editingTabId, setEditingTabId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState('');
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

  const commitRename = () => {
    if (!editingTabId) return;
    const trimmed = editingName.trim();
    if (trimmed) {
      onRenameTab(editingTabId, trimmed);
    }
    setEditingTabId(null);
  };

  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="topbar-title">
          <Activity size={18} className="accent-icon" />
          <span>Spread MTF</span>
        </div>

        <div className="workspace-tabs" role="tablist" aria-label="Вкладки графиков">
          {tabs.map((tab) => {
            const isActive = tab.id === activeTabId;
            const isEditing = editingTabId === tab.id;
            return (
              <div
                key={tab.id}
                role="tab"
                aria-selected={isActive}
                className={`workspace-tab ${isActive ? 'active' : ''}`}
                onClick={() => {
                  if (!isEditing) onSelectTab(tab.id);
                }}
                onDoubleClick={() => {
                  setEditingTabId(tab.id);
                  setEditingName(tab.name);
                }}
                title="Клик — переключить, двойной клик — переименовать"
              >
                {isEditing ? (
                  <input
                    className="workspace-tab-input"
                    value={editingName}
                    autoFocus
                    maxLength={24}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) => setEditingName(e.target.value)}
                    onBlur={commitRename}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') commitRename();
                      else if (e.key === 'Escape') setEditingTabId(null);
                    }}
                  />
                ) : (
                  <span className="workspace-tab-label">{tab.name}</span>
                )}
                {tabs.length > 1 && !isEditing && (
                  <button
                    type="button"
                    className="workspace-tab-close"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteTab(tab.id);
                    }}
                    title="Удалить вкладку"
                    aria-label={`Удалить ${tab.name}`}
                  >
                    <X size={11} />
                  </button>
                )}
              </div>
            );
          })}
          {tabs.length < 5 && (
            <button
              type="button"
              className="workspace-tab-add"
              onClick={onCreateTab}
              title="Добавить вкладку (до 6 графиков)"
              aria-label="Добавить вкладку"
            >
              <Plus size={13} />
            </button>
          )}
        </div>
      </div>

      <div className="topbar-right">
        {updateAvailable && onApplyUpdate && (
          <button
            type="button"
            className="update-pill-btn"
            onClick={onApplyUpdate}
            title="Доступно обновление — нажмите, чтобы обновить"
          >
            <RefreshCw size={12} />
            <span>Обновить</span>
          </button>
        )}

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
});
