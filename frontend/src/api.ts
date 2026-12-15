import {
  AlertInfo,
  AlertStyle,
  AlertTriggerSource,
  DrawingData,
  DrawingInfo,
  DrawingKind,
  HealthInfo,
  InstrumentOption,
  LayoutType,
  PaneInfo,
  PaneMode,
  SpreadConfig,
  SpreadSnapshot,
  TabInfo,
  UserInfo,
  WorkspaceResponse,
} from './types';

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getHealth: () => request<HealthInfo>('/api/health'),
  getMe: () => request<{ user: UserInfo }>('/api/auth/me'),
  devLogin: (username: string, telegramId?: number | null) =>
    request<{ user: UserInfo }>('/api/auth/dev', {
      method: 'POST',
      body: JSON.stringify({ username, telegram_id: telegramId ?? null }),
    }),
  passwordLogin: (username: string, password: string) =>
    request<{ user: UserInfo }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  telegramLogin: (payload: Record<string, unknown>) =>
    request<{ user: UserInfo }>('/api/auth/telegram', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),
  updateTelegramId: (telegramId: number) =>
    request<{ user: UserInfo }>('/api/auth/telegram-id', {
      method: 'PUT',
      body: JSON.stringify({ telegram_id: telegramId }),
    }),
  testTelegram: () =>
    request<{ ok: boolean; detail: string }>('/api/auth/test-telegram', {
      method: 'POST',
    }),
  getWorkspace: () => request<WorkspaceResponse>('/api/workspace'),
  updateLayout: (layout: LayoutType, tabId?: string | null) =>
    request<{ layout: LayoutType }>('/api/workspace/layout', {
      method: 'PUT',
      body: JSON.stringify({ layout, ...(tabId ? { tab_id: tabId } : {}) }),
    }),
  createTab: (name?: string, layout?: LayoutType) =>
    request<{ tab: TabInfo }>('/api/tabs', {
      method: 'POST',
      body: JSON.stringify({ ...(name ? { name } : {}), ...(layout ? { layout } : {}) }),
    }),
  updateTab: (tabId: string, payload: { name?: string; layout?: LayoutType }) =>
    request<{ tab: TabInfo }>(`/api/tabs/${tabId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteTab: (tabId: string) =>
    request<{ ok: boolean; tabs: TabInfo[]; panes: PaneInfo[] }>(`/api/tabs/${tabId}`, {
      method: 'DELETE',
    }),
  getPaneSnapshot: (paneId: string) =>
    request<{ pane: PaneInfo; snapshot: SpreadSnapshot }>(`/api/panes/${paneId}/snapshot`),
  loadMoreHistory: (paneId: string, beforeTs: number) =>
    request<{ snapshot: SpreadSnapshot; hasMore: boolean }>(
      `/api/panes/${paneId}/history-more?before=${beforeTs}`,
    ),
  createPane: (payload: {
    mode: PaneMode;
    instrument1: string;
    instrument2?: string;
    multiplier?: number;
    spread_type?: 'Divide' | 'Subtract';
    base_tf_sec?: number;
    slot_index?: number;
    tab_id?: string | null;
  }) =>
    request<{ pane: PaneInfo; snapshot: SpreadSnapshot }>('/api/panes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deletePane: (paneId: string) =>
    request<{ ok: boolean; panes?: PaneInfo[] }>(`/api/panes/${paneId}`, {
      method: 'DELETE',
    }),
  updatePaneConfig: (paneId: string, config: Partial<SpreadConfig>) =>
    request<{ pane: PaneInfo; snapshot: SpreadSnapshot; alertsCleared?: boolean }>(`/api/panes/${paneId}`, {
      method: 'PUT',
      body: JSON.stringify({ config }),
    }),
  reorderPane: (paneId: string, targetSlot: number) =>
    request<{ panes: PaneInfo[] }>('/api/panes/reorder', {
      method: 'PUT',
      body: JSON.stringify({ pane_id: paneId, target_slot: targetSlot }),
    }),
  createAlert: (paneId: string, price: number, style?: AlertStyle, triggerSource?: AlertTriggerSource) =>
    request<{ alert: AlertInfo }>(`/api/panes/${paneId}/alerts`, {
      method: 'POST',
      body: JSON.stringify({
        price,
        ...(style && Object.keys(style).length > 0 ? { style } : {}),
        ...(triggerSource ? { trigger_source: triggerSource } : {}),
      }),
    }),
  updateAlert: (
    alertId: string,
    payload: { price?: number; style?: AlertStyle; trigger_source?: AlertTriggerSource },
  ) =>
    request<{ alert: AlertInfo }>(`/api/alerts/${alertId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteAlert: (alertId: string) =>
    request<{ ok: boolean }>(`/api/alerts/${alertId}`, {
      method: 'DELETE',
    }),
  createDrawing: (paneId: string, kind: DrawingKind, data: DrawingData) =>
    request<{ drawing: DrawingInfo }>(`/api/panes/${paneId}/drawings`, {
      method: 'POST',
      body: JSON.stringify({ kind, data }),
    }),
  updateDrawing: (drawingId: string, data: DrawingData) =>
    request<{ drawing: DrawingInfo }>(`/api/drawings/${drawingId}`, {
      method: 'PUT',
      body: JSON.stringify({ data }),
    }),
  deleteDrawing: (drawingId: string) =>
    request<{ ok: boolean }>(`/api/drawings/${drawingId}`, {
      method: 'DELETE',
    }),
  clearPaneDrawings: (paneId: string) =>
    request<{ removed: number }>(`/api/panes/${paneId}/drawings`, {
      method: 'DELETE',
    }),
  searchInstruments: (q = '', market: 'all' | 'stock' | 'futures' = 'all', limit = 40) =>
    request<{ items: InstrumentOption[] }>(
      `/api/instruments?q=${encodeURIComponent(q)}&market=${market}&limit=${limit}`,
    ),
};

export function createWebSocketUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws`;
}
