import React, { useState } from 'react';
import { X } from 'lucide-react';
import { PaneInfo, SpreadConfig } from '../types';
import { TickerAutocomplete } from './TickerAutocomplete';

interface Props {
  pane: PaneInfo;
  section?: 'pair' | 'mtf' | 'fv';
  onClose: () => void;
  onSave: (paneId: string, config: SpreadConfig) => Promise<void>;
}

const TF_OPTIONS = [
  { label: '1m', value: 60 },
  { label: '5m', value: 300 },
  { label: '15m', value: 900 },
  { label: '30m', value: 1800 },
  { label: '1H', value: 3600 },
  { label: '4H', value: 14400 },
  { label: '1D', value: 86400 },
];

export const PaneSettingsModal: React.FC<Props> = ({ pane, section = 'pair', onClose, onSave }) => {
  const isMtfSection = section === 'mtf' && pane.config.mode !== 'single';
  const isFvSection = section === 'fv' && pane.config.mode !== 'single';
  const [form, setForm] = useState<SpreadConfig>({
    ...pane.config,
    mtf_alert_lvl1: pane.config.mtf_alert_lvl1 ?? true,
    mtf_alert_lvl2: pane.config.mtf_alert_lvl2 ?? true,
    mtf_alert_lvl3: pane.config.mtf_alert_lvl3 ?? true,
    fv_rate_mode: pane.config.fv_rate_mode ?? 'auto',
    fv_manual_rate: pane.config.fv_manual_rate ?? 14.0,
    fv_rate_adj: pane.config.fv_rate_adj ?? 0.0,
    fv_dividends: pane.config.fv_dividends ?? 0.0,
    fv_show_band: pane.config.fv_show_band ?? false,
    fv_band_pct: pane.config.fv_band_pct ?? 1.5,
    fv_color: pane.config.fv_color ?? '#eab308',
  });
  const [saving, setSaving] = useState(false);

  const set = <K extends keyof SpreadConfig>(key: K, value: SpreadConfig[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSave(pane.id, {
        ...form,
        instrument1: form.instrument1.trim().toUpperCase(),
        instrument2: form.instrument2.trim().toUpperCase(),
      });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className={isMtfSection ? 'modal-card' : 'modal-card modal-card-sm'} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>
            {isFvSection
              ? `Справедливый спред (Fair Value) — ${form.instrument1}/${form.instrument2}`
              : isMtfSection
              ? `Настройки индикатора MTF — ${form.instrument1}/${form.instrument2}`
              : form.mode === 'single'
              ? `Настройки графика — окно #${pane.slotIndex + 1}`
              : `Настройки спреда — окно #${pane.slotIndex + 1}`}
          </h3>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-body">
          {isFvSection ? (
            <>
              <div className="settings-section">
                <div className="section-title">1. Ставка фондирования (Cost of Carry)</div>
                <div className="grid-2">
                  <label className="field">
                    <span>Источник ставки</span>
                    <select
                      value={form.fv_rate_mode ?? 'auto'}
                      onChange={(e) =>
                        set('fv_rate_mode', e.target.value as 'auto' | 'implied_hist' | 'funding' | 'rusfar' | 'manual')
                      }
                    >
                      <option value="auto">Авто (умный по типу пары)</option>
                      <option value="implied_hist">По истории спреда (медиана)</option>
                      <option value="funding">По фандингу вечного (ср. 30д)</option>
                      <option value="rusfar">По RUSFAR MOEX (спот)</option>
                      <option value="manual">Вручную (% годовых)</option>
                    </select>
                  </label>
                  {(form.fv_rate_mode ?? 'auto') === 'manual' ? (
                    <label className="field">
                      <span>Ставка (% годовых)</span>
                      <input
                        type="number"
                        step="0.05"
                        value={form.fv_manual_rate ?? 14}
                        onChange={(e) => set('fv_manual_rate', Number(e.target.value))}
                      />
                    </label>
                  ) : (
                    <label className="field">
                      <span>Поправка к ставке (±% год.)</span>
                      <input
                        type="number"
                        step="0.1"
                        value={form.fv_rate_adj ?? 0}
                        onChange={(e) => set('fv_rate_adj', Number(e.target.value))}
                      />
                    </label>
                  )}
                  {(form.fv_rate_mode ?? 'auto') === 'manual' && (
                    <label className="field">
                      <span>Поправка к ставке (±% год.)</span>
                      <input
                        type="number"
                        step="0.1"
                        value={form.fv_rate_adj ?? 0}
                        onChange={(e) => set('fv_rate_adj', Number(e.target.value))}
                      />
                    </label>
                  )}
                  <label className="field">
                    <span>Дивиденды до экспирации (₽)</span>
                    <input
                      type="number"
                      min={0}
                      step="0.1"
                      value={form.fv_dividends ?? 0}
                      onChange={(e) => set('fv_dividends', Math.max(0, Number(e.target.value) || 0))}
                    />
                  </label>
                </div>
              </div>

              <div className="settings-section">
                <div className="section-title">2. Отображение и коридор</div>
                <div className="grid-2">
                  <label className="field">
                    <span>Цвет линии</span>
                    <input
                      type="color"
                      value={form.fv_color ?? '#eab308'}
                      onChange={(e) => set('fv_color', e.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span>Ширина коридора (±% год.)</span>
                    <input
                      type="number"
                      min={0.1}
                      max={50}
                      step="0.1"
                      value={form.fv_band_pct ?? 1.5}
                      onChange={(e) => set('fv_band_pct', Number(e.target.value) || 1.5)}
                      disabled={!(form.fv_show_band ?? false)}
                    />
                  </label>
                </div>
                <div className="checks-row" style={{ marginTop: 8 }}>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.fv_show_band ?? false}
                      onChange={(e) => set('fv_show_band', e.target.checked)}
                    />
                    <span>Показать линии коридора (±% годовых от справедливой)</span>
                  </label>
                </div>
              </div>
            </>
          ) : !isMtfSection ? (
            form.mode === 'single' ? (
              <div className="settings-section">
                <div className="section-title">Инструмент</div>
                <label className="field">
                  <span>Тикер (MOEX / FORTS)</span>
                  <TickerAutocomplete
                    value={form.instrument1}
                    onChange={(val) => set('instrument1', val)}
                    placeholder="TATN или CNYRUBF"
                  />
                </label>
              </div>
            ) : (
              <div className="settings-section">
                <div className="section-title">Инструменты и спред</div>
                <div className="grid-2">
                  <label className="field">
                    <span>Instrument 1</span>
                    <TickerAutocomplete
                      value={form.instrument1}
                      onChange={(val) => set('instrument1', val)}
                      placeholder="TATN или CNY-12.26"
                    />
                  </label>
                  <label className="field">
                    <span>Instrument 2</span>
                    <TickerAutocomplete
                      value={form.instrument2}
                      onChange={(val) => set('instrument2', val)}
                      placeholder="TATNP или CNYRUBF"
                    />
                  </label>
                  <label className="field">
                    <span>Multiplier</span>
                    <input
                      type="number"
                      step="any"
                      value={form.multiplier}
                      onChange={(e) => set('multiplier', Number(e.target.value) || 1)}
                    />
                  </label>
                  <label className="field">
                    <span>Spread Calculation</span>
                    <select
                      value={form.spread_type}
                      onChange={(e) => set('spread_type', e.target.value as 'Divide' | 'Subtract')}
                    >
                      <option value="Divide">Divide</option>
                      <option value="Subtract">Subtract</option>
                    </select>
                  </label>
                </div>
              </div>
            )
          ) : (
            <>
          <div className="settings-section">
            <div className="section-title">1. Полосы Боллинджера (общие для всех ТФ)</div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.line1} onChange={(e) => set('line1', e.target.checked)} />
                <span>BB 1</span>
              </label>
              <label className="field-inline">
                <span>Период</span>
                <input type="number" min={2} value={form.len1} onChange={(e) => set('len1', Number(e.target.value))} />
              </label>
              <label className="field-inline">
                <span>σ</span>
                <input type="number" step="0.1" min={0.1} value={form.mult1} onChange={(e) => set('mult1', Number(e.target.value))} />
              </label>
            </div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.line2} onChange={(e) => set('line2', e.target.checked)} />
                <span>BB 2</span>
              </label>
              <label className="field-inline">
                <span>Период</span>
                <input type="number" min={2} value={form.len2} onChange={(e) => set('len2', Number(e.target.value))} />
              </label>
              <label className="field-inline">
                <span>σ</span>
                <input type="number" step="0.1" min={0.1} value={form.mult2} onChange={(e) => set('mult2', Number(e.target.value))} />
              </label>
            </div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.line3} onChange={(e) => set('line3', e.target.checked)} />
                <span>BB 3</span>
              </label>
              <label className="field-inline">
                <span>Период</span>
                <input type="number" min={2} value={form.len3} onChange={(e) => set('len3', Number(e.target.value))} />
              </label>
              <label className="field-inline">
                <span>σ</span>
                <input type="number" step="0.1" min={0.1} value={form.mult3} onChange={(e) => set('mult3', Number(e.target.value))} />
              </label>
            </div>
            <div className="checks-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.show_main} onChange={(e) => set('show_main', e.target.checked)} />
                <span>Полосы текущего графика</span>
              </label>
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.show_mid} onChange={(e) => set('show_mid', e.target.checked)} />
                <span>Средние линии (по BB 1)</span>
              </label>
            </div>
          </div>

          <div className="settings-section">
            <div className="section-title">2. Таймфреймы (свечи, сигнал и средние)</div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.show1} onChange={(e) => set('show1', e.target.checked)} />
                <span>ТФ 1</span>
              </label>
              <select value={form.tf1_sec} onChange={(e) => set('tf1_sec', Number(e.target.value))}>
                {TF_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.bb_t1} onChange={(e) => set('bb_t1', e.target.checked)} />
                <span>Средняя ТФ 1</span>
              </label>
            </div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.show2} onChange={(e) => set('show2', e.target.checked)} />
                <span>ТФ 2</span>
              </label>
              <select value={form.tf2_sec} onChange={(e) => set('tf2_sec', Number(e.target.value))}>
                {TF_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.bb_t2} onChange={(e) => set('bb_t2', e.target.checked)} />
                <span>Средняя ТФ 2</span>
              </label>
            </div>
            <div className="bb-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.show3} onChange={(e) => set('show3', e.target.checked)} />
                <span>ТФ 3</span>
              </label>
              <select value={form.tf3_sec} onChange={(e) => set('tf3_sec', Number(e.target.value))}>
                {TF_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.bb_t3} onChange={(e) => set('bb_t3', e.target.checked)} />
                <span>Средняя ТФ 3</span>
              </label>
            </div>
          </div>

          <div className="settings-section">
            <div className="section-title">3. Заливка фона и Telegram MTF-сигналы</div>
            <div className="checks-row">
              <label className="checkbox-inline">
                <input type="checkbox" checked={form.use_bg} onChange={(e) => set('use_bg', e.target.checked)} />
                <span>Заливать фон при сигнале</span>
              </label>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={form.mtf_alerts_enabled}
                  onChange={(e) => set('mtf_alerts_enabled', e.target.checked)}
                />
                <span>Слать авто-сигналы MTF в Telegram (по закрытию свечи)</span>
              </label>
            </div>
            {form.mtf_alerts_enabled && (
              <div className="mtf-levels-row">
                <label className="checkbox-inline">
                  <input
                    type="checkbox"
                    checked={form.mtf_alert_lvl1 ?? true}
                    onChange={(e) => set('mtf_alert_lvl1', e.target.checked)}
                  />
                  <span>🟡 Ур. 1 (слабый)</span>
                </label>
                <label className="checkbox-inline">
                  <input
                    type="checkbox"
                    checked={form.mtf_alert_lvl2 ?? true}
                    onChange={(e) => set('mtf_alert_lvl2', e.target.checked)}
                  />
                  <span>🟠 Ур. 2 (сильный)</span>
                </label>
                <label className="checkbox-inline">
                  <input
                    type="checkbox"
                    checked={form.mtf_alert_lvl3 ?? true}
                    onChange={(e) => set('mtf_alert_lvl3', e.target.checked)}
                  />
                  <span>🔴 Ур. 3 (максимальный)</span>
                </label>
              </div>
            )}
            <div className="grid-3">
              <label className="field">
                <span>Ур. 1 (%)</span>
                <input type="number" min={0} max={100} value={form.op1} onChange={(e) => set('op1', Number(e.target.value))} />
              </label>
              <label className="field">
                <span>Ур. 2 (%)</span>
                <input type="number" min={0} max={100} value={form.op2} onChange={(e) => set('op2', Number(e.target.value))} />
              </label>
              <label className="field">
                <span>Ур. 3 (%)</span>
                <input type="number" min={0} max={100} value={form.op3} onChange={(e) => set('op3', Number(e.target.value))} />
              </label>
            </div>
          </div>
            </>
          )}

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Отмена
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? 'Применение...' : 'Применить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
