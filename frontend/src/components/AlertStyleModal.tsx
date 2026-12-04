import React, { useState } from 'react';
import { X } from 'lucide-react';
import { AlertInfo, AlertStyle, AlertTriggerSource } from '../types';
import { saveAlertPreset } from '../toolPresets';

interface Props {
  alert: AlertInfo;
  isLight: boolean;
  isSpread?: boolean;
  onClose: () => void;
  onSave: (alertId: string, update: { style: AlertStyle; trigger_source?: AlertTriggerSource }) => void;
}

const ALERT_COLOR_SWATCHES = [
  '#ea580c',
  '#f59e0b',
  '#dc2626',
  '#ef4444',
  '#22c55e',
  '#2962ff',
  '#38bdf8',
  '#a78bfa',
  '#ec4899',
  '#0f172a',
  '#ffffff',
];

export const AlertStyleModal: React.FC<Props> = ({ alert, isLight, isSpread = false, onClose, onSave }) => {
  const defaultColor = isLight ? '#ea580c' : '#f59e0b';
  const defaultLineWidth = isLight ? 2 : 1;

  const [color, setColor] = useState<string | undefined>(alert.style?.color);
  const [lineWidth, setLineWidth] = useState<1 | 2 | 3 | 4>(alert.style?.lineWidth ?? defaultLineWidth);
  const [lineStyle, setLineStyle] = useState<'solid' | 'dashed' | 'dotted'>(
    alert.style?.lineStyle ?? 'dashed',
  );
  const [triggerSource, setTriggerSource] = useState<AlertTriggerSource>(alert.triggerSource ?? 'mid');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanStyle: AlertStyle = {
      ...(color ? { color } : {}),
      lineWidth,
      lineStyle,
    };
    saveAlertPreset(cleanStyle);
    onSave(alert.id, {
      style: cleanStyle,
      ...(isSpread ? { trigger_source: triggerSource } : {}),
    });
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card modal-card-sm" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>Стиль алерта ({alert.price.toFixed(4)})</h3>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-body">
          <div className="settings-section">
            <div className="section-title">Цвет</div>
            <div className="color-swatches">
              <button
                type="button"
                className={`style-opt-btn ${!color ? 'active' : ''}`}
                onClick={() => setColor(undefined)}
                title="Автоматический контрастный цвет для светлой и тёмной темы"
              >
                Авто (под тему)
              </button>
              {ALERT_COLOR_SWATCHES.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`color-swatch ${color === c ? 'active' : ''}`}
                  style={{ backgroundColor: c }}
                  onClick={() => setColor(c)}
                  title={c}
                />
              ))}
              <input
                type="color"
                className="color-picker-native"
                value={color || defaultColor}
                onChange={(e) => setColor(e.target.value)}
                title="Произвольный цвет"
              />
            </div>
          </div>

          <div className="settings-section">
            <div className="section-title">Толщина линии</div>
            <div className="style-btn-group">
              {([1, 2, 3, 4] as const).map((w) => (
                <button
                  key={w}
                  type="button"
                  className={`style-opt-btn ${lineWidth === w ? 'active' : ''}`}
                  onClick={() => setLineWidth(w)}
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
                  className={`style-opt-btn ${lineStyle === st ? 'active' : ''}`}
                  onClick={() => setLineStyle(st)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {isSpread && (
            <div className="settings-section">
              <div className="section-title">Срабатывание (Bid/Ask)</div>
              <div className="style-btn-group">
                {(
                  [
                    ['mid', 'Mid (середина)'],
                    ['entry', 'Купить (Ask)'],
                    ['exit', 'Продать (Bid)'],
                  ] as const
                ).map(([src, label]) => (
                  <button
                    key={src}
                    type="button"
                    className={`style-opt-btn ${triggerSource === src ? 'active' : ''}`}
                    onClick={() => setTriggerSource(src)}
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
