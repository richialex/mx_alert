import React from 'react';
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  BellPlus,
  Lock,
  Magnet,
  Minus,
  MousePointer2,
  Square,
  Trash2,
  TrendingUp,
  Type,
  Unlock,
} from 'lucide-react';
import { DrawingTool } from '../types';

const PriceRangeIcon = () => (
  <svg
    width="19"
    height="19"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <line x1="4" y1="5" x2="20" y2="5" />
    <line x1="4" y1="19" x2="20" y2="19" />
    <line x1="12" y1="19" x2="12" y2="5" />
    <polyline points="9 8 12 5 15 8" />
  </svg>
);

const DRAWING_TOOLS: Array<{ id: DrawingTool; label: string; icon: React.ReactNode }> = [
  { id: 'cursor', label: 'Курсор', icon: <MousePointer2 size={19} /> },
  { id: 'alert', label: 'Поставить алерт (клик/тап)', icon: <BellPlus size={19} /> },
  { id: 'hline', label: 'Горизонтальный уровень', icon: <Minus size={19} /> },
  { id: 'ray', label: 'Горизонтальный луч', icon: <ArrowRight size={19} /> },
  { id: 'trendline', label: 'Линия тренда', icon: <TrendingUp size={19} /> },
  { id: 'rect', label: 'Область (прямоугольник)', icon: <Square size={19} /> },
  { id: 'price_range', label: 'Диапазон цен (измерение)', icon: <PriceRangeIcon /> },
  { id: 'text', label: 'Текст', icon: <Type size={19} /> },
  { id: 'marker_up', label: 'Значок вверх ▲', icon: <ArrowUp size={19} /> },
  { id: 'marker_down', label: 'Значок вниз ▼', icon: <ArrowDown size={19} /> },
];

interface Props {
  activeTool: DrawingTool;
  magnetEnabled: boolean;
  drawingsLocked: boolean;
  totalDrawingsCount: number;
  onSelectTool: (tool: DrawingTool) => void;
  onToggleMagnet: () => void;
  onToggleLock: () => void;
  onRequestClearDrawings: () => void;
}

export const DrawingToolbar: React.FC<Props> = React.memo(({
  activeTool,
  magnetEnabled,
  drawingsLocked,
  totalDrawingsCount,
  onSelectTool,
  onToggleMagnet,
  onToggleLock,
  onRequestClearDrawings,
}) => {
  return (
    <aside
      className="draw-toolbar global-draw-toolbar"
      title="Инструменты рисования (выберите инструмент и нажмите на нужный график)"
    >
      {DRAWING_TOOLS.map((t) => (
        <button
          key={t.id}
          type="button"
          className={`draw-tool-btn ${activeTool === t.id ? 'active' : ''}`}
          onClick={() => onSelectTool(t.id)}
          title={t.label}
        >
          {t.icon}
        </button>
      ))}
      <div className="draw-tool-divider" />
      <button
        type="button"
        className={`draw-tool-btn ${magnetEnabled ? 'magnet-active' : ''}`}
        onClick={onToggleMagnet}
        title={
          magnetEnabled
            ? 'Магнит к OHLC свечей ВКЛ (кроме алертов)'
            : 'Магнит к OHLC свечей ВЫКЛ (кроме алертов)'
        }
      >
        <Magnet size={19} />
      </button>
      <button
        type="button"
        className={`draw-tool-btn ${drawingsLocked ? 'lock-active' : ''}`}
        onClick={onToggleLock}
        title={
          drawingsLocked
            ? 'Объекты рисования заблокированы (кроме алертов)'
            : 'Заблокировать объекты рисования (кроме алертов)'
        }
      >
        {drawingsLocked ? <Lock size={19} /> : <Unlock size={19} />}
      </button>
      {totalDrawingsCount > 0 && (
        <button
          type="button"
          className="draw-tool-btn draw-tool-clear"
          onClick={onRequestClearDrawings}
          title={`Удалить рисунки (${totalDrawingsCount})`}
        >
          <Trash2 size={19} />
        </button>
      )}
    </aside>
  );
});
