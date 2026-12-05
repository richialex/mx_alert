import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickChart, GitCompareArrows, LayoutGrid, Plus, X } from 'lucide-react';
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
  BgSignal,
  BidAskLiveInfo,
  DrawingData,
  DrawingInfo,
  DrawingKind,
  DrawingTool,
  FundingItem,
  HealthInfo,
  HtfCandle,
  InfoTableData,
  LayoutType,
  LinePoint,
  OhlcPoint,
  PaneInfo,
  PaneMode,
  SpreadConfig,
  SpreadLegsInfo,
  SpreadSnapshot,
  ThemeMode,
  ToastItem,
  UserInfo,
} from './types';

interface PaneTickPayload {
  candle: OhlcPoint | null;
  exitCandle?: OhlcPoint | null;
  bidAsk?: BidAskLiveInfo | null;
  bbMain: Record<string, LinePoint>;
  htfBasis: Record<string, LinePoint>;
  htfCandles: HtfCandle[];
  bgSignal: BgSignal | null;
  table: InfoTableData | null;
  lastPrice: number | null;
  legs?: SpreadLegsInfo | null;
  funding?: FundingItem[];
}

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

function upsertTimePoint<T extends { time: number }>(arr: T[], pt: T | undefined | null, maxLen = 2000): T[] {
  if (!pt) return arr;
  if (arr.length === 0) return [pt];
  const last = arr[arr.length - 1];
  if (last.time === pt.time) {
    const copy = arr.slice();
    copy[copy.length - 1] = pt;
    return copy;
  }
  if (pt.time > last.time) {
    const copy = [...arr, pt];
    return copy.length > maxLen ? copy.slice(copy.length - maxLen) : copy;
  }
  return arr;
}

const EMPTY_ALERTS: AlertInfo[] = [];
const EMPTY_DRAWINGS: DrawingInfo[] = [];

function mergePaneTick(prev: SpreadSnapshot | undefined, tick: PaneTickPayload): SpreadSnapshot | undefined {
  if (!prev || !tick.candle) return prev;
  const cap = Math.max(2000, prev.candles.length + 2);
  const candles = upsertTimePoint(prev.candles, tick.candle, cap);
  const exitCandles = tick.exitCandle
    ? upsertTimePoint(prev.exitCandles ?? [], tick.exitCandle, cap)
    : prev.exitCandles;
  const bbMain = {
    u1: upsertTimePoint(prev.bbMain.u1, tick.bbMain.u1, cap),
    l1: upsertTimePoint(prev.bbMain.l1, tick.bbMain.l1, cap),
    u2: upsertTimePoint(prev.bbMain.u2, tick.bbMain.u2, cap),
    l2: upsertTimePoint(prev.bbMain.l2, tick.bbMain.l2, cap),
    u3: upsertTimePoint(prev.bbMain.u3, tick.bbMain.u3, cap),
    l3: upsertTimePoint(prev.bbMain.l3, tick.bbMain.l3, cap),
    mid: upsertTimePoint(prev.bbMain.mid, tick.bbMain.mid, cap),
  };
  const htfBasis = {
    tf1: upsertTimePoint(prev.htfBasis.tf1, tick.htfBasis.tf1, cap),
    tf2: upsertTimePoint(prev.htfBasis.tf2, tick.htfBasis.tf2, cap),
    tf3: upsertTimePoint(prev.htfBasis.tf3, tick.htfBasis.tf3, cap),
  };
  let htfCandles = prev.htfCandles.slice();
  for (const hc of tick.htfCandles) {
    const idx = htfCandles.findIndex((x) => x.tfIndex === hc.tfIndex && x.tStart === hc.tStart);
    if (idx >= 0) htfCandles[idx] = hc;
    else htfCandles.push(hc);
  }
  const bgSignals = tick.bgSignal
    ? upsertTimePoint(prev.bgSignals, tick.bgSignal, cap)
    : prev.bgSignals.length > 0 && prev.bgSignals[prev.bgSignals.length - 1].time === tick.candle.time
    ? prev.bgSignals.slice(0, -1)
    : prev.bgSignals;
  return {
    ...prev,
    candles,
    exitCandles,
    bidAsk: tick.bidAsk !== undefined ? tick.bidAsk : prev.bidAsk,
    bbMain,
    htfBasis,
    htfCandles,
    bgSignals,
    table: tick.table ?? prev.table,
    lastPrice: tick.lastPrice ?? prev.lastPrice,
    legs: tick.legs !== undefined ? tick.legs : prev.legs,
    funding: tick.funding !== undefined ? tick.funding : prev.funding,
  };
}

function getInitialTheme(): ThemeMode {
  const saved = window.localStorage.getItem('spread_mtf_theme');
  return saved === 'light' ? 'light' : 'dark';
}

export function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [panes, setPanes] = useState<PaneInfo[]>([]);
  const [alerts, setAlerts] = useState<AlertInfo[]>([]);
  const [drawings, setDrawings] = useState<DrawingInfo[]>([]);
  const [snapshots, setSnapshots] = useState<Record<string, SpreadSnapshot>>({});
  const [layout, setLayout] = useState<LayoutType>('1x1');
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [editingPane, setEditingPane] = useState<{ pane: PaneInfo; pairOnly: boolean } | null>(null);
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
  const visiblePaneIdsRef = useRef<string[]>([]);
  const syncSeqRef = useRef(0);
  const hiddenSinceRef = useRef<number | null>(null);
  const needsResyncOnVisibleRef = useRef(false);
  const resyncInFlightRef = useRef(false);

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
    setHealth(freshHealth);
    setUser(ws.user);
    const nextLayout: LayoutType = isValidLayout(ws.user.layout) ? ws.user.layout : '1x1';
    setLayout(nextLayout);
    setPanes(ws.panes);
    setAlerts(ws.alerts);
    setDrawings(ws.drawings ?? []);

    const visibleCount = LAYOUT_COUNTS[nextLayout] ?? 1;
    const initialPanes = buildVisibleSlots(ws.panes, visibleCount)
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
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const h = await api.getHealth();
        if (!active) return;
        setHealth(h);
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
  }, [loadWorkspace]);

  const slots = useMemo(
    () => buildVisibleSlots(panes, LAYOUT_COUNTS[layout] ?? 1),
    [panes, layout],
  );

  useEffect(() => {
    visiblePaneIdsRef.current = slots
      .map((s) => s.pane?.id)
      .filter((id): id is string => Boolean(id));
  }, [slots]);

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
        api.getHealth().then(setHealth).catch(() => {}),
      ]);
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
  }, [user]);

  // Fetch snapshots for newly exposed panes when switching layout up to 6
  useEffect(() => {
    if (!user || panes.length === 0) return;
    for (const { pane: p } of slots) {
      if (p && !snapshots[p.id] && !inFlightPanesRef.current.has(p.id)) {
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
  }, [slots, panes.length, user, snapshots]);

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
            if (document.hidden) {
              needsResyncOnVisibleRef.current = true;
              return;
            }
            pendingTicksRef.current.set(msg.paneId, msg.tick);
            if (tickRafRef.current === null) {
              tickRafRef.current = window.requestAnimationFrame(() => {
                tickRafRef.current = null;
                const batch = pendingTicksRef.current;
                if (batch.size === 0) return;
                pendingTicksRef.current = new Map();
                setSnapshots((prev) => {
                  let next: Record<string, SpreadSnapshot> | null = null;
                  for (const [pid, tick] of batch.entries()) {
                    const merged = mergePaneTick(prev[pid], tick);
                    if (merged && merged !== prev[pid]) {
                      if (!next) next = { ...prev };
                      next[pid] = merged;
                    }
                  }
                  return next ?? prev;
                });
              });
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
        return;
      }
      const hiddenMs = hiddenSinceRef.current !== null ? Date.now() - hiddenSinceRef.current : 0;
      hiddenSinceRef.current = null;
      ensureConnected();
      if (needsResyncOnVisibleRef.current || hiddenMs >= 3000) {
        needsResyncOnVisibleRef.current = false;
        void resyncVisiblePanes();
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
      if (pingTimer) window.clearInterval(pingTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (tickRafRef.current !== null) {
        window.cancelAnimationFrame(tickRafRef.current);
        tickRafRef.current = null;
      }
      pendingTicksRef.current.clear();
      wsRef.current?.close();
    };
  }, [user, pushToast, resyncVisiblePanes]);

  const handleLoggedIn = async (loggedUser: UserInfo) => {
    setUser(loggedUser);
    await loadWorkspace();
  };

  const handleLogout = async () => {
    await api.logout();
    setUser(null);
    setPanes([]);
    setAlerts([]);
    setDrawings([]);
    setSnapshots({});
    api.getHealth().then(setHealth).catch(() => { });
  };

  const handleLayoutChange = async (nextLayout: LayoutType) => {
    setMaximizedPaneId(null);
    setLayout(nextLayout);
    await api.updateLayout(nextLayout);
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
    const res = await api.createPane(payload);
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

  const handleReorderPane = async (targetSlot: number) => {
    const sourceId = draggingPaneId;
    setDraggingPaneId(null);
    setDragOverSlot(null);
    if (!sourceId) return;
    const sourcePane = panes.find((p) => p.id === sourceId);
    if (!sourcePane || sourcePane.slotIndex === targetSlot) return;
    try {
      const res = await api.reorderPane(sourceId, targetSlot);
      setPanes(res.panes);
    } catch {
      pushToast('Ошибка', 'Не удалось поменять окна местами', 'info');
    }
  };

  const handleChangeTf = useCallback(async (paneId: string, baseTfSec: number) => {
    const res = await api.updatePaneConfig(paneId, { base_tf_sec: baseTfSec });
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
      const res = await api.createAlert(paneId, price, style, triggerSource);
      setAlerts((prev) => (prev.some((a) => a.id === res.alert.id) ? prev : [...prev, res.alert]));
      pushToast('Алерт установлен', `Уровень ${res.alert.price.toFixed(4)} сохранён (ПКМ — стиль / удалить, ЛКМ — подвинуть)`, 'info');
    },
    [pushToast],
  );

  const handleUpdateAlert = useCallback(
    async (
      alertId: string,
      update: { price?: number; style?: AlertStyle; trigger_source?: AlertTriggerSource },
    ) => {
      const res = await api.updateAlert(alertId, update);
      setAlerts((prev) => prev.map((a) => (a.id === res.alert.id ? res.alert : a)));
    },
    [],
  );

  const handleDeleteAlert = useCallback(async (alertId: string) => {
    await api.deleteAlert(alertId);
    setAlerts((prev) => prev.filter((a) => a.id !== alertId));
  }, []);

  const handleCreateDrawing = useCallback(async (paneId: string, kind: DrawingKind, data: DrawingData) => {
    const res = await api.createDrawing(paneId, kind, data);
    setDrawings((prev) => [...prev, res.drawing]);
  }, []);

  const handleUpdateDrawing = useCallback(async (drawingId: string, data: DrawingData) => {
    const res = await api.updateDrawing(drawingId, data);
    setDrawings((prev) => prev.map((d) => (d.id === res.drawing.id ? res.drawing : d)));
  }, []);

  const handleDeleteDrawing = useCallback(async (drawingId: string) => {
    await api.deleteDrawing(drawingId);
    setDrawings((prev) => prev.filter((d) => d.id !== drawingId));
  }, []);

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

  const visibleSlots = maximizedPane
    ? [{ slotIndex: maximizedPane.slotIndex, pane: maximizedPane }]
    : useMobileTabs && mobileView === 'single'
    ? [slots[safeMobileSlot]]
    : slots;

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
    (p: PaneInfo) => setEditingPane({ pane: p, pairOnly: true }),
    [],
  );
  const handleOpenSettings = useCallback(
    (p: PaneInfo) => setEditingPane({ pane: p, pairOnly: false }),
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
        layout={layout}
        theme={theme}
        onLayoutChange={handleLayoutChange}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onLogout={handleLogout}
      />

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
          onToggleMagnet={() => setMagnetEnabled((v) => !v)}
          onToggleLock={() => setDrawingsLocked((v) => !v)}
          onRequestClearDrawings={() => setConfirmClearOpen(true)}
        />

        <main className={`charts-grid ${gridClass}`}>
          {visibleSlots.map(({ slotIndex, pane }) =>
            pane ? (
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
                onDeletePane={handleRequestDeletePane}
                onChangeTf={handleChangeTf}
                onToggleBidAsk={handleToggleBidAsk}
                onToggleFundingAlert={handleToggleFundingAlert}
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
              />
            ) : (
              <div
                key={`empty-${slotIndex}`}
                className={`empty-slot-pane${canDragPanes && dragOverSlot === slotIndex && draggingPaneId ? ' pane-drag-over' : ''}`}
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
            ),
          )}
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
          pairOnly={editingPane.pairOnly}
          onClose={() => setEditingPane(null)}
          onSave={handleSaveSettings}
        />
      )}

      <ToastContainer
        toasts={toasts}
        onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
      />
    </div>
  );
}

export default App;
