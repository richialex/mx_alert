import { AlertStyle, DrawingData, DrawingKind } from './types';

const STORAGE_KEY = 'spread_mtf_tool_presets_v1';

export type DrawingStylePreset = Pick<
  DrawingData,
  'color' | 'lineWidth' | 'lineStyle' | 'fontSize' | 'size' | 'fillOpacity'
>;

interface StoredPresets {
  drawings?: Partial<Record<DrawingKind, DrawingStylePreset>>;
  alert?: AlertStyle;
}

function readStore(): StoredPresets {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return typeof parsed === 'object' && parsed !== null ? parsed : {};
  } catch {
    return {};
  }
}

function writeStore(next: StoredPresets): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage quota errors
  }
}

export function getDrawingPreset(kind: DrawingKind): DrawingStylePreset {
  const store = readStore();
  return store.drawings?.[kind] ?? {};
}

export function saveDrawingPreset(kind: DrawingKind, data: DrawingData): void {
  const preset: DrawingStylePreset = {};
  if (data.color !== undefined) preset.color = data.color;
  if (data.lineWidth !== undefined) preset.lineWidth = data.lineWidth;
  if (data.lineStyle !== undefined) preset.lineStyle = data.lineStyle;
  if (data.fontSize !== undefined) preset.fontSize = data.fontSize;
  if (data.size !== undefined) preset.size = data.size;
  if (data.fillOpacity !== undefined) preset.fillOpacity = data.fillOpacity;

  const store = readStore();
  writeStore({
    ...store,
    drawings: {
      ...(store.drawings ?? {}),
      [kind]: preset,
    },
  });
}

export function getAlertPreset(): AlertStyle | undefined {
  const store = readStore();
  if (!store.alert || Object.keys(store.alert).length === 0) {
    return undefined;
  }
  return store.alert;
}

export function saveAlertPreset(style: AlertStyle | undefined): void {
  const clean: AlertStyle = {};
  if (style?.color) clean.color = style.color;
  if (style?.lineWidth !== undefined) clean.lineWidth = style.lineWidth;
  if (style?.lineStyle !== undefined) clean.lineStyle = style.lineStyle;

  const store = readStore();
  if (Object.keys(clean).length === 0) {
    const rest = { ...store };
    delete rest.alert;
    writeStore(rest);
    return;
  }
  writeStore({
    ...store,
    alert: clean,
  });
}
