import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickChart, GitCompareArrows, LayoutGrid, Plus, RefreshCw, X } from 'lucide-react';
import { api, createWebSocketUrl } from './api';
import { AddPaneModal } from './components/AddPaneModal';
import { DrawingToolbar } from './components/DrawingToolbar';
import { LoginScreen } from './components/LoginScreen';
import { PaneSettingsModal } from './components/PaneSettingsModal';
import { SpreadChartPane } from './components/SpreadChartPane';
import { ToastContainer } from './components/ToastContainer';
import { TopBar } from './components/TopBar';
import { isValidLayout, LAYOUT_COUNTS } from './layouts';
import {
  AlertInfo,
  AlertStyle,
  AlertTriggerSource,
  DrawingData,
  DrawingInfo,
  DrawingKind,
  DrawingTool,
  HealthInfo,
  LayoutType,
  PaneInfo,
  PaneMode,
  PaneTickPayload,
  SpreadConfig,
  SpreadSnapshot,
  TabInfo,
  ThemeMode,
  ToastItem,
  UserInfo,
} from './types';

function buildVisibleSlots(
  panes: PaneInfo[],
  count: number,
): Array<{ slotIndex: number; pane: PaneInfo | null }> {
  const sorted = [...panes].sort((a, b) => a.slotIndex - b.slotIndex);
  const bySlot = new Map<number, PaneInfo>();
  const overflow: PaneInfo[] = [];
  for (const p of sorted) {
    if (p.slotIndex < count && !bySlot.has(p.slotIndex)) {
      bySlot.set(p.slotIndex, p);
    } else {
      overflow.push(p);
    }
  }
  let overflowIdx = 0;
  return Array.from({ length: count }, (_, idx) => {
    const direct = bySlot.get(idx);
    if (direct) return { slotIndex: idx, pane: direct };
    if (overflowIdx < overflow.length) {
      return { slotIndex: idx, pane: overflow[overflowIdx++] };
    }
    return { slotIndex: idx, pane: null };
  });
}

const EMPTY_ALERTS: AlertInfo[] = [];
const EMPTY_DRAWINGS: DrawingInfo[] = [];

function getInitialTheme(): ThemeMode {
  const saved = window.localStorage.getItem('spread_mtf_theme');
  return saved === 'light' ? 'light' : 'dark';
}

const DEFAULT_PINNED_TFS = [300, 3600];

function getInitialPinnedTfs(): number[] {
  try {
    const raw = window.localStorage.getItem('spread_mtf_pinned_tfs');
    if (!raw) return DEFAULT_PINNED_TFS;
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter((n): n is number => typeof n === 'number' && Number.isFinite(n));
    }
  } catch {
    // ignore
  }
  return DEFAULT_PINNED_TFS;
}

export function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [panes, setPanes] = useState<PaneInfo[]>([]);
  const [tabs, setTabs] = useState<TabInfo[]>([]);
  const [activeTabId, setActiveTabId] = useState<string | null>(() => {
    try {
      return window.localStorage.getItem('spread_mtf_active_tab');
    } catch {
      return null;
    }
  });
  const [alerts, setAlerts] = useState<AlertInfo[]>([]);
  const [drawings, setDrawings] = useState<DrawingInfo[]>([]);
  const [snapshots, setSnapshots] = useState<Record<string, SpreadSnapshot>>({});
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [editingPane, setEditingPane] = useState<{ pane: PaneInfo; section: 'pair' | 'mtf' | 'fv' } | null>(null);
  const [pinnedTfs, setPinnedTfs] = useState<number[]>(getInitialPinnedTfs);
  const [confirmClosePane, setConfirmClosePane] = useState<PaneInfo | null>(null);
  const [draggingPaneId, setDraggingPaneId] = useState<string | null>(null);
  const [dragOverSlot, setDragOverSlot] = useState<number | null>(null);
  const [addModalTarget, setAddModalTarget] = useState<{ mode: PaneMode; slotIndex: number } | null>(null);
  const [maximizedPaneId, setMaximizedPaneId] = useState<string | null>(null);
  const [activeTool, setActiveTool] = useState<DrawingTool>('cursor');
  const [magnetEnabled, setMagnetEnabled] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('spread_mtf_magnet') === '1';
    } catch {
      return false;
    }
  });
  const [drawingsLocked, setDrawingsLocked] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('spread_mtf_drawings_locked') === '1';
    } catch {
      return false;
    }
  });
  const [activePaneId, setActivePaneId] = useState<string | null>(null);
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [isMobile, setIsMobile] = useState<boolean>(() => window.matchMedia('(max-width: 768px)').matches);
  const [mobileView, setMobileView] = useState<'single' | 'all'>('single');
  const [mobileActiveSlot, setMobileActiveSlot] = useState<number>(0);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const inFlightPanesRef = useRef<Set<string>>(new Set());
  const pendingTicksRef = useRef<Map<string, PaneTickPayload>>(new Map());
  const tickRafRef = useRef<number | null>(null);
  const tickListenersRef = useRef<Map<string, Set<(tick: PaneTickPayload) => void>>>(new Map());
  const visiblePaneIdsRef = useRef<string[]>([]);
  const syncSeqRef = useRef(0);
  const hiddenSinceRef = useRef<number | null>(null);
  const hidePauseTimerRef = useRef<number | null>(null);
  const pausedWsWhileHiddenRef = useRef(false);
  const needsResyncOnVisibleRef = useRef(false);
  const resyncInFlightRef = useRef(false);
  const initialBuildVersionRef = useRef<string | null>(null);
  const [updateAvailable, setUpdateAvailable] = useState(false);
  const [updateDismissed, setUpdateDismissed] = useState(false);
  const snapshotsRef = useRef<Record<string, SpreadSnapshot>>({});
  snapshotsRef.current = snapshots;
  const draggingPaneIdRef = useRef<string | null>(null);
  draggingPaneIdRef.current = draggingPaneId;
  const panesRef = useRef<PaneInfo[]>([]);
  panesRef.current = panes;
  const alertsRef = useRef<AlertInfo[]>([]);
  alertsRef.current = alerts;
  const drawingsRef = useRef<DrawingInfo[]>([]);
  drawingsRef.current = drawings;

  const handleHealthResponse = useCallback((h: HealthInfo) => {
    setHealth(h);
    if (h.buildVersion && h.buildVersion !== 'dev') {
      if (initialBuildVersionRef.current === null) {
        initialBuildVersionRef.current = h.buildVersion;
      } else if (initialBuildVersionRef.current !== h.buildVersion) {
        setUpdateAvailable(true);
        setUpdateDismissed(false);
      }
    }
  }, []);

  const handleApplyUpdate = useCallback(async () => {
    try {
      if ('caches' in window) {
        const keys = await window.caches.keys();
        await Promise.all(keys.map((k) => window.caches.delete(k)));
      }
    } catch {
      // ignore cache API errors
    }
    const u = new URL(window.location.href);
    u.searchParams.set('_v', String(Date.now()));
    window.location.replace(u.toString());
  }, []);

  useEffect(() => {
    const mq = window.matchMedia('(max-width: 768px)');
    const onChange = (e: MediaQueryListEvent) => setIsMobile(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem('spread_mtf_magnet', magnetEnabled ? '1' : '0');
    } catch {
      // ignore storage quota errors
    }
  }, [magnetEnabled]);

  useEffect(() => {
    try {
      window.localStorage.setItem('spread_mtf_drawings_locked', drawingsLocked ? '1' : '0');
    } catch {
      // ignore storage quota errors
    }
  }, [drawingsLocked]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || addModalTarget || editingPane) return;
      if (confirmClosePane) {
        setConfirmClosePane(null);
        return;
      }
      if (activeTool !== 'cursor') {
        setActiveTool('cursor');
        return;
      }
      if (confirmClearOpen) {
        setConfirmClearOpen(false);
        return;
      }
      if (maximizedPaneId) {
        setMaximizedPaneId(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [maximizedPaneId, addModalTarget, editingPane, confirmClosePane, activeTool, confirmClearOpen]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem('spread_mtf_theme', theme);
  }, [theme]);

  const pushToast = useCallback((title: string, message: string, kind: ToastItem['kind'] = 'info') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev.slice(-4), { id, title, message, kind }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 6500);
  }, []);

  const loadWorkspace = useCallback(async () => {
    const ws = await api.getWorkspace();
    const freshHealth = await api.getHealth();
    handleHealthResponse(freshHealth);
    setUser(ws.user);
    const nextTabs: TabInfo[] =
      ws.tabs && ws.tabs.length > 0
        ? ws.tabs
        : [{ id: '', tabIndex: 0, name: 'Вкладка 1', layout: isValidLayout(ws.user.layout) ? ws.user.layout : '1x1' }];
    setTabs(nextTabs);
    let savedTabId: string | null = null;
    try {
      savedTabId = window.localStorage.getItem('spread_mtf_active_tab');
    } catch {
      savedTabId = null;
    }
    const chosenTab = (savedTabId ? nextTabs.find((t) => t.id === savedTabId) : null) ?? nextTabs[0];
    setActiveTabId(chosenTab.id);
    try {
      if (chosenTab.id) window.localStorage.setItem('spread_mtf_active_tab', chosenTab.id);
    } catch {
      // ignore
    }
    const nextLayout: LayoutType = isValidLayout(chosenTab.layout) ? chosenTab.layout : '1x1';
    setPanes(ws.panes);
    setAlerts(ws.alerts);
    setDrawings(ws.drawings ?? []);

    const tabPanes = chosenTab.id ? ws.panes.filter((p) => p.tabId === chosenTab.id) : ws.panes;
    const visibleCount = LAYOUT_COUNTS[nextLayout] ?? 1;
    const initialPanes = buildVisibleSlots(tabPanes, visibleCount)
      .map((s) => s.pane)
      .filter((p): p is PaneInfo => p !== null);
    await Promise.all(
      initialPanes.map(async (p) => {
        try {
          const res = await api.getPaneSnapshot(p.id);
          setSnapshots((prev) => ({ ...prev, [p.id]: res.snapshot }));
        } catch {
          // handled via WS or retry
        }
      }),
    );
  }, [handleHealthResponse]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const h = await api.getHealth();
        if (!active) return;
        handleHealthResponse(h);
        try {
          await loadWorkspace();
        } catch {
          // not logged in yet
        }
      } finally {
        if (active) setAuthChecked(true);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadWorkspace, handleHealthResponse]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      api.getHealth().then(handleHealthResponse).catch(() => {});
    }, 5 * 60 * 1000);
    return () => window.clearInterval(timer);
  }, [handleHealthResponse]);

  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) ?? tabs[0] ?? null,
    [tabs, activeTabId],
  );
  const layout: LayoutType = activeTab && isValidLayout(activeTab.layout) ? activeTab.layout : '1x1';
  const activeTabPanes = useMemo(
    () => (activeTab ? panes.filter((p) => !activeTab.id || p.tabId === activeTab.id) : panes),
    [panes, activeTab],
  );
  const slots = useMemo(
    () => buildVisibleSlots(activeTabPanes, LAYOUT_COUNTS[layout] ?? 1),
    [activeTabPanes, layout],
  );

  const sendActivePanes = useCallback((paneIds: string[]) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: 'active_panes', paneIds }));
    }
  }, []);

  useEffect(() => {
    const ids = slots.map((s) => s.pane?.id).filter((id): id is string => Boolean(id));
    visiblePaneIdsRef.current = ids;
    sendActivePanes(ids);
  }, [slots, sendActivePanes]);

  const resyncVisiblePanes = useCallback(async () => {
    if (!user || resyncInFlightRef.current) return;
    resyncInFlightRef.current = true;
    try {
      pendingTicksRef.current.clear();
      if (tickRafRef.current !== null) {
        window.cancelAnimationFrame(tickRafRef.current);
        tickRafRef.current = null;
      }

      const [ws] = await Promise.all([
        api.getWorkspace(),
        api.getHealth().then(handleHealthResponse).catch(() => {}),
      ]);
      if (ws.tabs && ws.tabs.length > 0) {
        setTabs(ws.tabs);
      }
      setPanes(ws.panes);
      setAlerts(ws.alerts);
      setDrawings(ws.drawings ?? []);

      const visibleIds = visiblePaneIdsRef.current;
      const paneIdsToFetch = visibleIds.length > 0 ? visibleIds : ws.panes.slice(0, 1).map((p) => p.id);
      const seq = ++syncSeqRef.current;

      const results = await Promise.all(
        paneIdsToFetch.map(async (pid) => {
          try {
            const res = await api.getPaneSnapshot(pid);
            return [pid, { ...res.snapshot, _syncSeq: seq }] as const;
          } catch {
            return null;
          }
        }),
      );

      setSnapshots((prev) => {
        const next = { ...prev };
        for (const item of results) {
          if (item) {
            next[item[0]] = item[1];
          }
        }
        return next;
      });
    } catch {
      // ignore transient network errors; next reconnect/visibility will retry
    } finally {
      resyncInFlightRef.current = false;
    }
  }, [user, handleHealthResponse]);

  const subscribePaneTicks = useCallback((paneId: string, cb: (tick: PaneTickPayload) => void) => {
    let set = tickListenersRef.current.get(paneId);
    if (!set) {
      set = new Set();
      tickListenersRef.current.set(paneId, set);
    }
    set.add(cb);
    return () => {
      const current = tickListenersRef.current.get(paneId);
      if (!current) return;
      current.delete(cb);
      if (current.size === 0) {
        tickListenersRef.current.delete(paneId);
      }
    };
  }, []);

  const flushPendingTicks = useCallback(() => {
    if (tickRafRef.current !== null || pendingTicksRef.current.size === 0) return;
    tickRafRef.current = window.requestAnimationFrame(() => {
      tickRafRef.current = null;
      const batch = pendingTicksRef.current;
      if (batch.size === 0) return;
      pendingTicksRef.current = new Map();
      for (const [pid, tick] of batch.entries()) {
        const listeners = tickListenersRef.current.get(pid);
        if (!listeners || listeners.size === 0) continue;
        for (const cb of listeners) {
          cb(tick);
        }
      }
    });
  }, []);

  // Fetch snapshots for newly exposed panes when switching layout up to 6
  useEffect(() => {
    if (!user || panes.length === 0) return;
    for (const { pane: p } of slots) {
      if (p && !snapshotsRef.current[p.id] && !inFlightPanesRef.current.has(p.id)) {
        inFlightPanesRef.current.add(p.id);
        api
          .getPaneSnapshot(p.id)
          .then((res) => setSnapshots((prev) => ({ ...prev, [p.id]: res.snapshot })))
          .catch(() => { })
          .finally(() => {
            inFlightPanesRef.current.delete(p.id);
          });
      }
    }
  }, [slots, panes.length, user]);

  // WebSocket subscription while authenticated
  useEffect(() => {
    if (!user) return;
    let closed = false;
    let hasConnectedOnce = false;
    let reconnectTimer: number | undefined;
    let pingTimer: number | undefined;

    const connect = () => {
      if (closed) return;
      const ws = new WebSocket(createWebSocketUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (pingTimer) window.clearInterval(pingTimer);
        pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 20000);
        ws.send(JSON.stringify({ type: 'active_panes', paneIds: visiblePaneIdsRef.current }));
        if (hasConnectedOnce) {
          if (document.hidden) {
            needsResyncOnVisibleRef.current = true;
          } else {
            void resyncVisiblePanes();
          }
        }
        hasConnectedOnce = true;
      };

      ws.onmessage = (ev) => {
        if (ev.data === 'pong') return;
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'pane_update') {
            setSnapshots((prev) => ({ ...prev, [msg.paneId]: msg.snapshot }));
          } else if (msg.type === 'pane_tick') {
            pendingTicksRef.current.set(msg.paneId, msg.tick);
            if (!document.hidden) {
              flushPendingTicks();
            }
          } else if (msg.type === 'alert_created') {
            const created: AlertInfo = msg.alert;
            setAlerts((prev) => (prev.some((a) => a.id === created.id) ? prev : [...prev, created]));
          } else if (msg.type === 'alert_updated') {
            const updated: AlertInfo = msg.alert;
            setAlerts((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
          } else if (msg.type === 'alert_deleted') {
            setAlerts((prev) => prev.filter((a) => a.id !== msg.alertId));
          } else if (msg.type === 'alert_triggered') {
            setAlerts((prev) => prev.filter((a) => a.id !== msg.alertId));
            pushToast(`Алерт ${msg.pair}`, msg.message, 'alert');
          } else if (msg.type === 'mtf_signal') {
            pushToast(`Сигнал ${msg.pair}`, msg.message, 'signal');
          } else if (msg.type === 'funding_alert') {
            pushToast(`Фандинг ${msg.symbol}`, msg.message, 'signal');
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        if (pingTimer) window.clearInterval(pingTimer);
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 2500);
        }
      };
    };

    const ensureConnected = () => {
      if (closed) return;
      const ws = wsRef.current;
      if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        if (reconnectTimer) {
          window.clearTimeout(reconnectTimer);
          reconnectTimer = undefined;
        }
        connect();
      }
    };

    const onVisibilityChange = () => {
      if (document.hidden) {
        hiddenSinceRef.current = Date.now();
        if (hidePauseTimerRef.current !== null) {
          window.clearTimeout(hidePauseTimerRef.current);
        }
        hidePauseTimerRef.current = window.setTimeout(() => {
          hidePauseTimerRef.current = null;
          if (!document.hidden || closed) return;
          pausedWsWhileHiddenRef.current = true;
          needsResyncOnVisibleRef.current = true;
          sendActivePanes([]);
        }, 5000);
        return;
      }
      if (hidePauseTimerRef.current !== null) {
        window.clearTimeout(hidePauseTimerRef.current);
        hidePauseTimerRef.current = null;
      }
      const hiddenMs = hiddenSinceRef.current !== null ? Date.now() - hiddenSinceRef.current : 0;
      hiddenSinceRef.current = null;
      ensureConnected();
      if (pausedWsWhileHiddenRef.current) {
        pausedWsWhileHiddenRef.current = false;
        sendActivePanes(visiblePaneIdsRef.current);
      }
      if (needsResyncOnVisibleRef.current || hiddenMs >= 15000) {
        needsResyncOnVisibleRef.current = false;
        void resyncVisiblePanes();
      } else if (pendingTicksRef.current.size > 0) {
        flushPendingTicks();
      }
    };

    const onOnline = () => {
      ensureConnected();
      if (!document.hidden) {
        needsResyncOnVisibleRef.current = false;
        void resyncVisiblePanes();
      }
    };

    document.addEventListener('visibilitychange', onVisibilityChange);
    window.addEventListener('online', onOnline);
    connect();
    return () => {
      closed = true;
      document.removeEventListener('visibilitychange', onVisibilityChange);
      window.removeEventListener('online', onOnline);
      if (hidePauseTimerRef.current !== null) {
        window.clearTimeout(hidePauseTimerRef.current);
        hidePauseTimerRef.current = null;
      }
      if (pingTimer) window.clearInterval(pingTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (tickRafRef.current !== null) {
        window.cancelAnimationFrame(tickRafRef.current);
        tickRafRef.current = null;
      }
      pendingTicksRef.current.clear();
      wsRef.current?.close();
    };
  }, [user, pushToast, resyncVisiblePanes, sendActivePanes, flushPendingTicks]);

  const handleLoggedIn = async (loggedUser: UserInfo) => {
    setUser(loggedUser);
    await loadWorkspace();
  };

  const handleLogout = async () => {
    await api.logout();
    setUser(null);
    setTabs([]);
    setActiveTabId(null);
    setPanes([]);
    setAlerts([]);
    setDrawings([]);
    setSnapshots({});
    api.getHealth().then(handleHealthResponse).catch(() => { });
  };

  const handleSelectTab = useCallback(
    async (tabId: string) => {
      if (tabId === activeTabId) return;
      setActiveTabId(tabId);
      setMaximizedPaneId(null);
      setActivePaneId(null);
      setMobileActiveSlot(0);
      try {
        window.localStorage.setItem('spread_mtf_active_tab', tabId);
      } catch {
        // ignore
      }
      const targetTab = tabs.find((t) => t.id === tabId);
      const targetLayout: LayoutType = targetTab && isValidLayout(targetTab.layout) ? targetTab.layout : '1x1';
      const targetPanes = buildVisibleSlots(
        panesRef.current.filter((p) => p.tabId === tabId),
        LAYOUT_COUNTS[targetLayout] ?? 1,
      )
        .map((s) => s.pane)
        .filter((p): p is PaneInfo => p !== null);

      const seq = ++syncSeqRef.current;
      const results = await Promise.all(
        targetPanes.map(async (p) => {
          try {
            const res = await api.getPaneSnapshot(p.id);
            return [p.id, { ...res.snapshot, _syncSeq: seq }] as const;
          } catch {
            return null;
          }
        }),
      );
      const visibleTargetIds = new Set(targetPanes.map((p) => p.id));
      setSnapshots((prev) => {
        const next: Record<string, SpreadSnapshot> = {};
        for (const id of visibleTargetIds) {
          if (prev[id]) next[id] = prev[id];
        }
        for (const item of results) {
          if (item) next[item[0]] = item[1];
        }
        return next;
      });
    },
    [activeTabId, tabs],
  );

  const handleCreateTab = useCallback(async () => {
    try {
      const res = await api.createTab();
      setTabs((prev) => [...prev, res.tab]);
      setActiveTabId(res.tab.id);
      setMaximizedPaneId(null);
      setActivePaneId(null);
      setMobileActiveSlot(0);
      try {
        window.localStorage.setItem('spread_mtf_active_tab', res.tab.id);
      } catch {
        // ignore
      }
    } catch (err) {
      pushToast('Вкладки', err instanceof Error ? err.message : 'Не удалось создать вкладку', 'info');
    }
  }, [pushToast]);

  const handleRenameTab = useCallback(
    async (tabId: string, name: string) => {
      const prevTab = tabs.find((t) => t.id === tabId);
      setTabs((prev) => prev.map((t) => (t.id === tabId ? { ...t, name } : t)));
      try {
        const res = await api.updateTab(tabId, { name });
        setTabs((prev) => prev.map((t) => (t.id === tabId ? res.tab : t)));
      } catch {
        if (prevTab) setTabs((prev) => prev.map((t) => (t.id === tabId ? prevTab : t)));
        pushToast('Ошибка', 'Не удалось переименовать вкладку', 'info');
      }
    },
    [tabs, pushToast],
  );

  const handleDeleteTab = useCallback(
    async (tabId: string) => {
      if (tabs.length <= 1) return;
      const tabPanes = panesRef.current.filter((p) => p.tabId === tabId);
      if (tabPanes.length > 0 && !window.confirm(`Удалить вкладку и ${tabPanes.length} график(а/ов) на ней?`)) {
        return;
      }
      try {
        const res = await api.deleteTab(tabId);
        const deletedIds = new Set(tabPanes.map((p) => p.id));
        setTabs(res.tabs);
        setPanes(res.panes);
        setAlerts((prev) => prev.filter((a) => !deletedIds.has(a.paneId)));
        setDrawings((prev) => prev.filter((d) => !deletedIds.has(d.paneId)));
        setSnapshots((prev) => {
          const copy = { ...prev };
          for (const id of deletedIds) delete copy[id];
          return copy;
        });
        if (activeTabId === tabId && res.tabs.length > 0) {
          const nextTabId = res.tabs[0].id;
          setActiveTabId(nextTabId);
          setMaximizedPaneId(null);
          try {
            window.localStorage.setItem('spread_mtf_active_tab', nextTabId);
          } catch {
            // ignore
          }
        }
      } catch (err) {
        pushToast('Ошибка', err instanceof Error ? err.message : 'Не удалось удалить вкладку', 'info');
      }
    },
    [tabs.length, activeTabId, pushToast],
  );

  const handleLayoutChange = async (nextLayout: LayoutType) => {
    setMaximizedPaneId(null);
    if (activeTab) {
      setTabs((prev) => prev.map((t) => (t.id === activeTab.id ? { ...t, layout: nextLayout } : t)));
    }
    await api.updateLayout(nextLayout, activeTab?.id);
  };

  const handleCreatePane = async (payload: {
    mode: PaneMode;
    instrument1: string;
    instrument2?: string;
    multiplier?: number;
    spread_type?: 'Divide' | 'Subtract';
    base_tf_sec?: number;
    slot_index?: number;
  }) => {
    const res = await api.createPane({ ...payload, tab_id: activeTab?.id ?? undefined });
    setPanes((prev) => [...prev, res.pane]);
    setSnapshots((prev) => ({ ...prev, [res.pane.id]: res.snapshot }));
    if (isMobile) {
      setMobileActiveSlot(res.pane.slotIndex);
      setMobileView('single');
    }
  };

  const handleDeletePane = async (paneId: string) => {
    const res = await api.deletePane(paneId);
    setMaximizedPaneId((prev) => (prev === paneId ? null : prev));
    if (res.panes) {
      setPanes(res.panes);
    } else {
      setPanes((prev) =>
        prev
          .filter((p) => p.id !== paneId)
          .sort((a, b) => a.slotIndex - b.slotIndex)
          .map((p, idx) => ({ ...p, slotIndex: idx })),
      );
    }
    setAlerts((prev) => prev.filter((a) => a.paneId !== paneId));
    setDrawings((prev) => prev.filter((d) => d.paneId !== paneId));
    setSnapshots((prev) => {
      const copy = { ...prev };
      delete copy[paneId];
      return copy;
    });
  };

  const handleReorderPane = useCallback(
    async (targetSlot: number) => {
      const sourceId = draggingPaneIdRef.current;
      setDraggingPaneId(null);
      setDragOverSlot(null);
      if (!sourceId) return;
      const sourcePane = panesRef.current.find((p) => p.id === sourceId);
      if (!sourcePane || sourcePane.slotIndex === targetSlot) return;
      try {
        const res = await api.reorderPane(sourceId, targetSlot);
        setPanes(res.panes);
      } catch {
        pushToast('Ошибка', 'Не удалось поменять окна местами', 'info');
      }
    },
    [pushToast],
  );

  const handleChangeTf = useCallback(async (paneId: string, baseTfSec: number) => {
    const res = await api.updatePaneConfig(paneId, { base_tf_sec: baseTfSec });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleTogglePinTf = useCallback((sec: number) => {
    setPinnedTfs((prev) => {
      const next = prev.includes(sec) ? prev.filter((x) => x !== sec) : [...prev, sec].sort((a, b) => a - b);
      try {
        window.localStorage.setItem('spread_mtf_pinned_tfs', JSON.stringify(next));
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const handleToggleMtf = useCallback(async (paneId: string, enabled: boolean) => {
    const res = await api.updatePaneConfig(paneId, {
      mtf_enabled: enabled,
      ...(enabled ? { mtf_visible: true } : {}),
    });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleToggleMtfVisible = useCallback(async (paneId: string, visible: boolean) => {
    const res = await api.updatePaneConfig(paneId, { mtf_visible: visible });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleToggleFv = useCallback(async (paneId: string, enabled: boolean) => {
    const res = await api.updatePaneConfig(paneId, {
      fv_enabled: enabled,
      ...(enabled ? { fv_visible: true } : {}),
    });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleToggleFvVisible = useCallback(async (paneId: string, visible: boolean) => {
    const res = await api.updatePaneConfig(paneId, { fv_visible: visible });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleToggleBidAsk = useCallback(async (paneId: string, showBidAsk: boolean) => {
    const res = await api.updatePaneConfig(paneId, { show_bid_ask: showBidAsk });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
  }, []);

  const handleToggleFundingAlert = useCallback(async (paneId: string, enabled: boolean) => {
    const res = await api.updatePaneConfig(paneId, { funding_alerts_enabled: enabled });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
    pushToast(
      'Алерт фандинга',
      enabled
        ? 'Уведомление в Telegram придёт сразу после объявления фандинга (18:50 мск)'
        : 'Уведомления о фандинге для этого графика выключены',
      'info',
    );
  }, [pushToast]);

  const handleToggleFundingCbrfAlert = useCallback(async (paneId: string, enabled: boolean) => {
    const res = await api.updatePaneConfig(paneId, { funding_cbrf_alerts_enabled: enabled });
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
    pushToast(
      'Прогноз фандинга (ЦБ)',
      enabled
        ? 'Уведомление в Telegram придёт после публикации курса ЦБ РФ (~17:00 мск)'
        : 'Уведомления о прогнозе по курсу ЦБ выключены',
      'info',
    );
  }, [pushToast]);

  const handleLoadMoreHistory = useCallback(async (paneId: string, beforeTs: number): Promise<boolean> => {
    const res = await api.loadMoreHistory(paneId, beforeTs);
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
    return res.hasMore;
  }, []);

  const handleSaveSettings = async (paneId: string, config: SpreadConfig) => {
    const res = await api.updatePaneConfig(paneId, config);
    setPanes((prev) => prev.map((p) => (p.id === paneId ? res.pane : p)));
    setSnapshots((prev) => ({ ...prev, [paneId]: res.snapshot }));
    if (res.alertsCleared) {
      setAlerts((prev) => prev.filter((a) => a.paneId !== paneId));
    }
  };

  const handleCreateAlert = useCallback(
    async (paneId: string, price: number, style?: AlertStyle, triggerSource?: AlertTriggerSource) => {
      const tempId = `tmp-alert-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const optimisticAlert: AlertInfo = {
        id: tempId,
        paneId,
        price,
        direction: 'above',
        active: true,
        createdAt: Math.floor(Date.now() / 1000),
        style,
        triggerSource: triggerSource ?? 'mid',
      };
      setAlerts((prev) => [...prev, optimisticAlert]);
      try {
        const res = await api.createAlert(paneId, price, style, triggerSource);
        setAlerts((prev) => {
          const withoutTemp = prev.filter((a) => a.id !== tempId);
          return withoutTemp.some((a) => a.id === res.alert.id)
            ? withoutTemp.map((a) => (a.id === res.alert.id ? res.alert : a))
            : [...withoutTemp, res.alert];
        });
        pushToast('Алерт установлен', `Уровень ${res.alert.price.toFixed(4)} сохранён (ПКМ — стиль / удалить, ЛКМ — подвинуть)`, 'info');
      } catch {
        setAlerts((prev) => prev.filter((a) => a.id !== tempId));
        pushToast('Ошибка', 'Не удалось сохранить алерт', 'info');
      }
    },
    [pushToast],
  );

  const handleUpdateAlert = useCallback(
    async (
      alertId: string,
      update: { price?: number; style?: AlertStyle; trigger_source?: AlertTriggerSource },
    ) => {
      const prevAlert = alertsRef.current.find((a) => a.id === alertId);
      setAlerts((prev) =>
        prev.map((a) =>
          a.id === alertId
            ? {
                ...a,
                ...(update.price !== undefined ? { price: update.price } : {}),
                ...(update.style !== undefined ? { style: update.style } : {}),
                ...(update.trigger_source !== undefined ? { triggerSource: update.trigger_source } : {}),
              }
            : a,
        ),
      );
      try {
        const res = await api.updateAlert(alertId, update);
        setAlerts((prev) => prev.map((a) => (a.id === res.alert.id ? res.alert : a)));
      } catch {
        if (prevAlert) {
          setAlerts((prev) => prev.map((a) => (a.id === alertId ? prevAlert : a)));
        }
        pushToast('Ошибка', 'Не удалось обновить алерт', 'info');
      }
    },
    [pushToast],
  );

  const handleDeleteAlert = useCallback(
    async (alertId: string) => {
      const prevAlert = alertsRef.current.find((a) => a.id === alertId);
      setAlerts((prev) => prev.filter((a) => a.id !== alertId));
      try {
        await api.deleteAlert(alertId);
      } catch {
        if (prevAlert) {
          setAlerts((prev) => (prev.some((a) => a.id === alertId) ? prev : [...prev, prevAlert]));
        }
        pushToast('Ошибка', 'Не удалось удалить алерт', 'info');
      }
    },
    [pushToast],
  );

  const handleCreateDrawing = useCallback(
    async (paneId: string, kind: DrawingKind, data: DrawingData) => {
      const tempId = `tmp-draw-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const optimisticDrawing: DrawingInfo = {
        id: tempId,
        paneId,
        kind,
        data,
        createdAt: Math.floor(Date.now() / 1000),
      };
      setDrawings((prev) => [...prev, optimisticDrawing]);
      try {
        const res = await api.createDrawing(paneId, kind, data);
        setDrawings((prev) => {
          const withoutTemp = prev.filter((d) => d.id !== tempId);
          return withoutTemp.some((d) => d.id === res.drawing.id)
            ? withoutTemp.map((d) => (d.id === res.drawing.id ? res.drawing : d))
            : [...withoutTemp, res.drawing];
        });
      } catch {
        setDrawings((prev) => prev.filter((d) => d.id !== tempId));
        pushToast('Ошибка', 'Не удалось сохранить рисунок', 'info');
      }
    },
    [pushToast],
  );

  const handleUpdateDrawing = useCallback(
    async (drawingId: string, data: DrawingData) => {
      const prevDrawing = drawingsRef.current.find((d) => d.id === drawingId);
      setDrawings((prev) => prev.map((d) => (d.id === drawingId ? { ...d, data } : d)));
      try {
        const res = await api.updateDrawing(drawingId, data);
        setDrawings((prev) => prev.map((d) => (d.id === res.drawing.id ? res.drawing : d)));
      } catch {
        if (prevDrawing) {
          setDrawings((prev) => prev.map((d) => (d.id === drawingId ? prevDrawing : d)));
        }
        pushToast('Ошибка', 'Не удалось обновить рисунок', 'info');
      }
    },
    [pushToast],
  );

  const handleDeleteDrawing = useCallback(
    async (drawingId: string) => {
      const prevDrawing = drawingsRef.current.find((d) => d.id === drawingId);
      setDrawings((prev) => prev.filter((d) => d.id !== drawingId));
      try {
        await api.deleteDrawing(drawingId);
      } catch {
        if (prevDrawing) {
          setDrawings((prev) => (prev.some((d) => d.id === drawingId) ? prev : [...prev, prevDrawing]));
        }
        pushToast('Ошибка', 'Не удалось удалить рисунок', 'info');
      }
    },
    [pushToast],
  );

  const handleClearDrawings = async (paneId: string) => {
    await api.clearPaneDrawings(paneId);
    setDrawings((prev) => prev.filter((d) => d.paneId !== paneId));
    setConfirmClearOpen(false);
  };

  const handleClearAllDrawings = async () => {
    const paneIdsWithDrawings = Array.from(new Set(drawings.map((d) => d.paneId)));
    await Promise.all(paneIdsWithDrawings.map((pid) => api.clearPaneDrawings(pid)));
    setDrawings([]);
    setConfirmClearOpen(false);
  };

  const maximizedPane = useMemo(
    () => (maximizedPaneId ? panes.find((p) => p.id === maximizedPaneId) ?? null : null),
    [maximizedPaneId, panes],
  );

  const visiblePaneIds = useMemo(
    () => new Set(slots.map((s) => s.pane?.id).filter((id): id is string => Boolean(id))),
    [slots],
  );

  const focusedPaneForClear = useMemo(() => {
    const withDrawings = panes.filter(
      (p) => visiblePaneIds.has(p.id) && drawings.some((d) => d.paneId === p.id),
    );
    if (activePaneId) {
      const activeMatch = withDrawings.find((p) => p.id === activePaneId);
      if (activeMatch) return activeMatch;
    }
    return withDrawings.length === 1 ? withDrawings[0] : null;
  }, [panes, drawings, visiblePaneIds, activePaneId]);

  const focusedPaneDrawingsCount = useMemo(
    () => (focusedPaneForClear ? drawings.filter((d) => d.paneId === focusedPaneForClear.id).length : 0),
    [drawings, focusedPaneForClear],
  );

  const safeMobileSlot = Math.min(mobileActiveSlot, Math.max(0, slots.length - 1));
  const useMobileTabs = isMobile && slots.length > 1 && !maximizedPane;

  const visibleSlots = useMobileTabs && mobileView === 'single' && !maximizedPane ? [slots[safeMobileSlot]] : slots;

  const gridClass = maximizedPane
    ? 'grid-1x1'
    : useMobileTabs
    ? mobileView === 'single'
      ? 'grid-1x1'
      : 'grid-mobile-all'
    : `grid-${layout}`;

  const alertsByPane = useMemo(() => {
    const map = new Map<string, AlertInfo[]>();
    for (const a of alerts) {
      const list = map.get(a.paneId);
      if (list) list.push(a);
      else map.set(a.paneId, [a]);
    }
    return map;
  }, [alerts]);

  const drawingsByPane = useMemo(() => {
    const map = new Map<string, DrawingInfo[]>();
    for (const d of drawings) {
      const list = map.get(d.paneId);
      if (list) list.push(d);
      else map.set(d.paneId, [d]);
    }
    return map;
  }, [drawings]);

  const handleToggleMaximize = useCallback(
    (id: string) => setMaximizedPaneId((prev) => (prev === id ? null : id)),
    [],
  );
  const handleQuickEditPair = useCallback(
    (p: PaneInfo) => setEditingPane({ pane: p, section: 'pair' }),
    [],
  );
  const handleOpenSettings = useCallback(
    (p: PaneInfo) => setEditingPane({ pane: p, section: 'pair' }),
    [],
  );
  const handleOpenMtfSettings = useCallback(
    (p: PaneInfo) => setEditingPane({ pane: p, section: 'mtf' }),
    [],
  );
  const handleOpenFvSettings = useCallback(
    (p: PaneInfo) => setEditingPane({ pane: p, section: 'fv' }),
    [],
  );
  const handleRequestDeletePane = useCallback((paneId: string) => {
    setPanes((curr) => {
      const target = curr.find((p) => p.id === paneId) ?? null;
      if (target) setConfirmClosePane(target);
      return curr;
    });
  }, []);
  const handleDragStartPane = useCallback((id: string) => setDraggingPaneId(id), []);
  const handleDragOverSlot = useCallback((idx: number) => setDragOverSlot(idx), []);
  const handleDragEndPane = useCallback(() => {
    setDraggingPaneId(null);
    setDragOverSlot(null);
  }, []);
  const handleToggleTheme = useCallback(() => setTheme((t) => (t === 'dark' ? 'light' : 'dark')), []);
  const handleToggleMagnet = useCallback(() => setMagnetEnabled((v) => !v), []);
  const handleToggleLock = useCallback(() => setDrawingsLocked((v) => !v), []);
  const handleRequestClearDrawings = useCallback(() => setConfirmClearOpen(true), []);
  const handleDismissToast = useCallback(
    (id: string) => setToasts((prev) => prev.filter((t) => t.id !== id)),
    [],
  );

  const canDragPanes = slots.length > 1 && !maximizedPane && !useMobileTabs;

  const confirmCloseAlertsCount = confirmClosePane
    ? alerts.filter((a) => a.paneId === confirmClosePane.id).length
    : 0;
  const confirmCloseDrawingsCount = confirmClosePane
    ? drawings.filter((d) => d.paneId === confirmClosePane.id).length
    : 0;

  if (!authChecked || !health) {
    return <div className="boot-screen">Запуск Spread MTF Terminal...</div>;
  }

  if (!user) {
    return <LoginScreen health={health} onLoggedIn={handleLoggedIn} />;
  }

  return (
    <div className="app-shell">
      <TopBar
        user={user}
        tabs={tabs}
        activeTabId={activeTab?.id ?? null}
        layout={layout}
        theme={theme}
        onSelectTab={handleSelectTab}
        onCreateTab={handleCreateTab}
        onRenameTab={handleRenameTab}
        onDeleteTab={handleDeleteTab}
        onLayoutChange={handleLayoutChange}
        onToggleTheme={handleToggleTheme}
        onLogout={handleLogout}
      />

      {updateAvailable && !updateDismissed && (
        <div className="update-popup" role="status" aria-live="polite">
          <div className="update-popup-head">
            <span className="update-popup-title">
              <RefreshCw size={15} />
              <span>Доступна новая версия</span>
            </span>
            <button
              type="button"
              className="icon-btn update-popup-close"
              onClick={() => setUpdateDismissed(true)}
              title="Скрыть уведомление"
              aria-label="Скрыть уведомление об обновлении"
            >
              <X size={14} />
            </button>
          </div>
          <button
            type="button"
            className="btn btn-primary update-popup-btn"
            onClick={handleApplyUpdate}
          >
            Обновить
          </button>
        </div>
      )}

      {useMobileTabs && (
        <div className="mobile-pane-tabs">
          {slots.map(({ slotIndex, pane }) => {
            const label = pane
              ? pane.config.mode === 'single'
                ? pane.config.instrument1
                : `${pane.config.instrument1}/${pane.config.instrument2}`
              : `Окно #${slotIndex + 1}`;
            const active = mobileView === 'single' && safeMobileSlot === slotIndex;
            return (
              <button
                key={`tab-${slotIndex}`}
                type="button"
                className={`mobile-pane-tab ${active ? 'active' : ''}`}
                onClick={() => {
                  setMobileActiveSlot(slotIndex);
                  setMobileView('single');
                }}
              >
                {label}
              </button>
            );
          })}
          <button
            type="button"
            className={`mobile-pane-tab mobile-pane-tab-all ${mobileView === 'all' ? 'active' : ''}`}
            onClick={() => setMobileView('all')}
          >
            <LayoutGrid size={13} /> Все
          </button>
        </div>
      )}

      <div className="workspace-body">
        <DrawingToolbar
          activeTool={activeTool}
          magnetEnabled={magnetEnabled}
          drawingsLocked={drawingsLocked}
          totalDrawingsCount={drawings.length}
          onSelectTool={setActiveTool}
          onToggleMagnet={handleToggleMagnet}
          onToggleLock={handleToggleLock}
          onRequestClearDrawings={handleRequestClearDrawings}
        />

        <main className={`charts-grid ${gridClass}`}>
          {visibleSlots.map(({ slotIndex, pane }) => {
            const isHiddenByMaximize = Boolean(maximizedPane && pane?.id !== maximizedPane.id);
            return pane ? (
              <SpreadChartPane
                key={pane.id}
                pane={pane}
                slotIndex={slotIndex}
                snapshot={snapshots[pane.id]}
                alerts={alertsByPane.get(pane.id) ?? EMPTY_ALERTS}
                drawings={drawingsByPane.get(pane.id) ?? EMPTY_DRAWINGS}
                theme={theme}
                activeTool={activeTool}
                magnetEnabled={magnetEnabled}
                drawingsLocked={drawingsLocked}
                isActivePane={activePaneId === pane.id}
                hidden={isHiddenByMaximize}
                isMaximized={maximizedPaneId === pane.id}
                canMaximize={slots.length > 1 || maximizedPaneId === pane.id}
                canDrag={canDragPanes}
                isDragging={draggingPaneId === pane.id}
                isDragOver={dragOverSlot === slotIndex && draggingPaneId !== pane.id}
                onSelectTool={setActiveTool}
                onActivatePane={setActivePaneId}
                onToggleMaximize={handleToggleMaximize}
                onQuickEditPair={handleQuickEditPair}
                onOpenSettings={handleOpenSettings}
                onOpenMtfSettings={handleOpenMtfSettings}
                onOpenFvSettings={handleOpenFvSettings}
                onDeletePane={handleRequestDeletePane}
                onChangeTf={handleChangeTf}
                pinnedTfs={pinnedTfs}
                onTogglePinTf={handleTogglePinTf}
                onToggleMtf={handleToggleMtf}
                onToggleMtfVisible={handleToggleMtfVisible}
                onToggleFv={handleToggleFv}
                onToggleFvVisible={handleToggleFvVisible}
                onToggleBidAsk={handleToggleBidAsk}
                onToggleFundingAlert={handleToggleFundingAlert}
                onToggleFundingCbrfAlert={handleToggleFundingCbrfAlert}
                onLoadMoreHistory={handleLoadMoreHistory}
                onCreateAlert={handleCreateAlert}
                onUpdateAlert={handleUpdateAlert}
                onDeleteAlert={handleDeleteAlert}
                onCreateDrawing={handleCreateDrawing}
                onUpdateDrawing={handleUpdateDrawing}
                onDeleteDrawing={handleDeleteDrawing}
                onDragStartPane={handleDragStartPane}
                onDragOverSlot={handleDragOverSlot}
                onDropOnSlot={handleReorderPane}
                onDragEndPane={handleDragEndPane}
                subscribePaneTicks={subscribePaneTicks}
              />
            ) : (
              <div
                key={`empty-${slotIndex}`}
                className={`empty-slot-pane${maximizedPane ? ' pane-hidden' : ''}${canDragPanes && dragOverSlot === slotIndex && draggingPaneId ? ' pane-drag-over' : ''}`}
                onDragOver={(e) => {
                  if (!canDragPanes || !draggingPaneId) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = 'move';
                  setDragOverSlot(slotIndex);
                }}
                onDrop={(e) => {
                  if (!canDragPanes || !draggingPaneId) return;
                  e.preventDefault();
                  handleReorderPane(slotIndex);
                }}
              >
                <div className="empty-slot-badge">Окно #{slotIndex + 1}</div>
                <div className="empty-slot-actions">
                  <button
                    type="button"
                    className="empty-action-btn"
                    onClick={() => setAddModalTarget({ mode: 'single', slotIndex })}
                  >
                    <CandlestickChart size={18} />
                    <span>
                      <strong>
                        <Plus size={13} /> Добавить график
                      </strong>
                      <small>1 тикер</small>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="empty-action-btn empty-action-spread"
                    onClick={() => setAddModalTarget({ mode: 'spread', slotIndex })}
                  >
                    <GitCompareArrows size={18} />
                    <span>
                      <strong>
                        <Plus size={13} /> Добавить спред
                      </strong>
                      <small>2 тикера (MTF)</small>
                    </span>
                  </button>
                </div>
              </div>
            );
          })}
        </main>
      </div>

      {confirmClearOpen && (
        <div className="modal-backdrop" onClick={() => setConfirmClearOpen(false)}>
          <div className="modal-card modal-card-sm" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>Удалить рисунки?</h3>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setConfirmClearOpen(false)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body">
              <p className="confirm-text">
                {focusedPaneForClear
                  ? `На активном графике (${
                      focusedPaneForClear.config.mode === 'single'
                        ? focusedPaneForClear.config.instrument1
                        : `${focusedPaneForClear.config.instrument1}/${focusedPaneForClear.config.instrument2}`
                    }): ${focusedPaneDrawingsCount} рис. Всего на всех графиках: ${drawings.length}.`
                  : `Будут удалены все нарисованные элементы (${drawings.length}) на всех графиках.`}
              </p>
              <div className="modal-footer">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setConfirmClearOpen(false)}
                >
                  Отмена
                </button>
                {focusedPaneForClear && drawings.length > focusedPaneDrawingsCount && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    onClick={() => handleClearDrawings(focusedPaneForClear.id)}
                  >
                    Только текущий ({focusedPaneDrawingsCount})
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => {
                    if (focusedPaneForClear && drawings.length === focusedPaneDrawingsCount) {
                      handleClearDrawings(focusedPaneForClear.id);
                    } else {
                      handleClearAllDrawings();
                    }
                  }}
                >
                  {focusedPaneForClear && drawings.length === focusedPaneDrawingsCount
                    ? `Удалить (${drawings.length})`
                    : `Удалить на всех (${drawings.length})`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {confirmClosePane && (
        <div className="modal-backdrop" onClick={() => setConfirmClosePane(null)}>
          <div className="modal-card modal-card-sm" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>
                Закрыть{' '}
                {confirmClosePane.config.mode === 'single'
                  ? confirmClosePane.config.instrument1
                  : `${confirmClosePane.config.instrument1}/${confirmClosePane.config.instrument2}`}
                ?
              </h3>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setConfirmClosePane(null)}
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-body">
              <p className="confirm-text">
                {confirmCloseAlertsCount > 0 || confirmCloseDrawingsCount > 0
                  ? `Вместе с окном будут безвозвратно удалены: алертов — ${confirmCloseAlertsCount}, рисунков — ${confirmCloseDrawingsCount}.`
                  : 'Окно графика будет закрыто и удалено из текущей сетки.'}
              </p>
              <div className="modal-footer">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setConfirmClosePane(null)}
                >
                  Отмена
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={async () => {
                    const targetId = confirmClosePane.id;
                    setConfirmClosePane(null);
                    await handleDeletePane(targetId);
                  }}
                >
                  Закрыть график
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {addModalTarget && (
        <AddPaneModal
          initialMode={addModalTarget.mode}
          slotIndex={addModalTarget.slotIndex}
          onClose={() => setAddModalTarget(null)}
          onCreate={handleCreatePane}
        />
      )}

      {editingPane && (
        <PaneSettingsModal
          pane={editingPane.pane}
          section={editingPane.section}
          onClose={() => setEditingPane(null)}
          onSave={handleSaveSettings}
        />
      )}

      <ToastContainer
        toasts={toasts}
        onDismiss={handleDismissToast}
      />
    </div>
  );
}

export default App;
