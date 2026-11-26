import React, { useState } from 'react';
import { X } from 'lucide-react';
import { DrawingData, DrawingInfo, DrawingKind } from '../types';
import { saveDrawingPreset } from '../toolPresets';

interface Props {
  drawing: DrawingInfo;
  onClose: () => void;
  onSave: (drawingId: string, data: DrawingData) => void;
}

const COLOR_SWATCHES = [
  '#2962ff',
  '#38bdf8',
  '#3b82f6',
  '#a78bfa',
  '#22c55e',
  '#ef4444',
  '#f59e0b',
  '#ec4899',
  '#ffffff',
  '#94a3b8',
  '#0f172a',
];

const KIND_TITLES: Record<DrawingKind, string> = {
  hline: 'Горизонтальный уровень',
  ray: 'Горизонтальный луч',
  trendline: 'Линия тренда',
  rect: 'Область (прямоугольник)',
  price_range: 'Диапазон цен',
  text: 'Текст',
  marker_up: 'Значок вверх ▲',
  marker_down: 'Значок вниз ▼',
};

function defaultColorForKind(kind: DrawingKind): string {
  switch (kind) {
    case 'hline':
    case 'rect':
      return '#38bdf8';
    case 'price_range':
      return '#2962ff';
    case 'ray':
      return '#a78bfa';
    case 'trendline':
      return '#60a5fa';
    case 'marker_up':
      return '#22c55e';
    case 'marker_down':
      return '#ef4444';
    case 'text':
      return '#f8fafc';
  }
}

export const DrawingStyleModal: React.FC<Props> = ({ drawing, onClose, onSave }) => {
  const [data, setData] = useState<DrawingData>(() => ({
    ...drawing.data,
    color: drawing.data.color ?? defaultColorForKind(drawing.kind),
    lineWidth: drawing.data.lineWidth ?? 2,
    lineStyle: drawing.data.lineStyle ?? (drawing.kind === 'hline' ? 'dashed' : 'solid'),
    fontSize:
      drawing.data.fontSize ??
      (drawing.kind === 'price_range' || drawing.kind === 'ray' ? 12 : 11),
    size: drawing.data.size ?? 7,
    fillOpacity: drawing.data.fillOpacity ?? (drawing.kind === 'price_range' ? 0.06 : 0.14),
  }));

  const isLineShape =
    drawing.kind === 'hline' ||
    drawing.kind === 'ray' ||
    drawing.kind === 'trendline' ||
    drawing.kind === 'rect' ||
    drawing.kind === 'price_range';
  const isMarker = drawing.kind === 'marker_up' || drawing.kind === 'marker_down';

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    saveDrawingPreset(drawing.kind, data);
    onSave(drawing.id, data);
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card modal-card-sm" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>Стиль — {KIND_TITLES[drawing.kind]}</h3>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-body">
          <div className="settings-section">
            <div className="section-title">Цвет</div>
            <div className="color-swatches">
              {COLOR_SWATCHES.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`color-swatch ${data.color === c ? 'active' : ''}`}
                  style={{ backgroundColor: c }}
                  onClick={() => setData((p) => ({ ...p, color: c }))}
                  title={c}
                />
              ))}
              <input
                type="color"
                className="color-picker-native"
                value={data.color || '#38bdf8'}
                onChange={(e) => setData((p) => ({ ...p, color: e.target.value }))}
                title="Произвольный цвет"
              />
            </div>
          </div>

          {isLineShape && (
            <>
              <div className="settings-section">
                <div className="section-title">Толщина линии</div>
                <div className="style-btn-group">
                  {[1, 2, 3, 4].map((w) => (
                    <button
                      key={w}
                      type="button"
                      className={`style-opt-btn ${data.lineWidth === w ? 'active' : ''}`}
                      onClick={() => setData((p) => ({ ...p, lineWidth: w }))}
                    >
                      {w}px
                    </button>
                  ))}
                </div>
              </div>

              <div className="settings-section">
                <div className="section-title">Стиль линии</div>
                <div className="style-btn-group">
                  {(
                    [
                      ['solid', 'Сплошная'],
                      ['dashed', 'Пунктир'],
                      ['dotted', 'Точки'],
                    ] as const
                  ).map(([st, label]) => (
                    <button
                      key={st}
                      type="button"
                      className={`style-opt-btn ${data.lineStyle === st ? 'active' : ''}`}
                      onClick={() => setData((p) => ({ ...p, lineStyle: st }))}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}

          {(drawing.kind === 'rect' || drawing.kind === 'price_range') && (
            <div className="settings-section">
              <div className="section-title">
                Прозрачность заливки: {Math.round((data.fillOpacity ?? (drawing.kind === 'price_range' ? 0.06 : 0.14)) * 100)}%
              </div>
              <input
                type="range"
                min={0}
                max={50}
                value={Math.round((data.fillOpacity ?? (drawing.kind === 'price_range' ? 0.06 : 0.14)) * 100)}
                onChange={(e) =>
                  setData((p) => ({ ...p, fillOpacity: Number(e.target.value) / 100 }))
                }
              />
            </div>
          )}

          {(drawing.kind === 'text' || drawing.kind === 'ray') && (
            <div className="settings-section">
              <label className="field">
                <span>
                  {drawing.kind === 'ray'
                    ? 'Текст (у шкалы цен, опционально)'
                    : 'Текст'}
                </span>
                <input
                  type="text"
                  value={data.text ?? ''}
                  onChange={(e) => setData((p) => ({ ...p, text: e.target.value }))}
                  placeholder={drawing.kind === 'ray' ? 'Например: 50 или Цель' : ''}
                />
              </label>
            </div>
          )}

          {(drawing.kind === 'text' || drawing.kind === 'price_range' || drawing.kind === 'ray') && (
            <div className="settings-section">
              <div className="section-title">Размер шрифта</div>
              <div className="style-btn-group">
                {[10, 12, 14, 16, 20].map((fs) => (
                  <button
                    key={fs}
                    type="button"
                    className={`style-opt-btn ${data.fontSize === fs ? 'active' : ''}`}
                    onClick={() => setData((p) => ({ ...p, fontSize: fs }))}
                  >
                    {fs}px
                  </button>
                ))}
              </div>
            </div>
          )}

          {isMarker && (
            <div className="settings-section">
              <div className="section-title">Размер значка</div>
              <div className="style-btn-group">
                {(
                  [
                    [5, 'S'],
                    [7, 'M'],
                    [10, 'L'],
                    [13, 'XL'],
                  ] as const
                ).map(([sz, label]) => (
                  <button
                    key={sz}
                    type="button"
                    className={`style-opt-btn ${data.size === sz ? 'active' : ''}`}
                    onClick={() => setData((p) => ({ ...p, size: sz }))}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Отмена
            </button>
            <button type="submit" className="btn btn-primary">
              Применить
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
