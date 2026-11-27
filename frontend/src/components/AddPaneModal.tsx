import React, { useState } from 'react';
import { X } from 'lucide-react';
import { PaneMode } from '../types';
import { TickerAutocomplete } from './TickerAutocomplete';

interface Props {
  initialMode: PaneMode;
  slotIndex?: number | null;
  onClose: () => void;
  onCreate: (payload: {
    mode: PaneMode;
    instrument1: string;
    instrument2?: string;
    multiplier?: number;
    spread_type?: 'Divide' | 'Subtract';
    base_tf_sec?: number;
    slot_index?: number;
  }) => Promise<void>;
}

const SINGLE_PRESETS = ['TATN', 'SBER', 'GAZP', 'LKOH', 'ROSN', 'CNYRUBF'];
const SPREAD_PRESETS: Array<[string, string]> = [
  ['TATN', 'TATNP'],
  ['SBER', 'SBERP'],
  ['SNGS', 'SNGSP'],
  ['RTKM', 'RTKMP'],
  ['CNY-12.26', 'CNYRUBF'],
  ['SI-12.26', 'USDRUBF'],
];

export const AddPaneModal: React.FC<Props> = ({ initialMode, slotIndex, onClose, onCreate }) => {
  const [mode, setMode] = useState<PaneMode>(initialMode);
  const [instrument1, setInstrument1] = useState('TATN');
  const [instrument2, setInstrument2] = useState('TATNP');
  const [multiplier, setMultiplier] = useState(100);
  const [spreadType, setSpreadType] = useState<'Divide' | 'Subtract'>('Divide');
  const [baseTfSec, setBaseTfSec] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const s1 = instrument1.trim().toUpperCase();
    const s2 = instrument2.trim().toUpperCase();
    if (!s1) {
      setError('Укажите тикер');
      return;
    }
    if (mode === 'spread' && !s2) {
      setError('Укажите второй тикер для спреда');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      await onCreate({
        mode,
        instrument1: s1,
        instrument2: mode === 'spread' ? s2 : s1,
        multiplier,
        spread_type: spreadType,
        base_tf_sec: baseTfSec,
        ...(slotIndex !== undefined && slotIndex !== null ? { slot_index: slotIndex } : {}),
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось добавить график');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card modal-card-sm" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>
            {mode === 'single' ? 'Добавить график (1 тикер)' : 'Добавить спред (2 тикера)'}
            {slotIndex !== undefined && slotIndex !== null ? ` — окно #${slotIndex + 1}` : ''}
          </h3>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="modal-body">
          <div className="mode-tabs">
            <button
              type="button"
              className={`mode-tab ${mode === 'single' ? 'active' : ''}`}
              onClick={() => setMode('single')}
            >
              График (1 тикер)
            </button>
            <button
              type="button"
              className={`mode-tab ${mode === 'spread' ? 'active' : ''}`}
              onClick={() => setMode('spread')}
            >
              Спред (2 тикера)
            </button>
          </div>

          <div className="presets-wrap">
            <span className="presets-label">Быстрый выбор:</span>
            <div className="presets-chips">
              {mode === 'single'
                ? SINGLE_PRESETS.map((sym) => (
                    <button
                      key={sym}
                      type="button"
                      className={`preset-chip ${instrument1.toUpperCase() === sym ? 'active' : ''}`}
                      onClick={() => setInstrument1(sym)}
                    >
                      {sym}
                    </button>
                  ))
                : SPREAD_PRESETS.map(([a, b]) => (
                    <button
                      key={`${a}/${b}`}
                      type="button"
                      className={`preset-chip ${
                        instrument1.toUpperCase() === a && instrument2.toUpperCase() === b ? 'active' : ''
                      }`}
                      onClick={() => {
                        setInstrument1(a);
                        setInstrument2(b);
                      }}
                    >
                      {a}/{b}
                    </button>
                  ))}
            </div>
          </div>

          {mode === 'single' ? (
            <div className="grid-2">
              <label className="field">
                <span>Тикер (MOEX / FORTS)</span>
                <TickerAutocomplete
                  value={instrument1}
                  onChange={setInstrument1}
                  placeholder="TATN или CNYRUBF"
                />
              </label>
              <label className="field">
                <span>Таймфрейм</span>
                <select value={baseTfSec} onChange={(e) => setBaseTfSec(Number(e.target.value))}>
                  <option value={60}>1m</option>
                  <option value={300}>5m</option>
                  <option value={900}>15m</option>
                  <option value={1800}>30m</option>
                  <option value={3600}>1H</option>
                  <option value={14400}>4H</option>
                  <option value={86400}>1D</option>
                </select>
              </label>
            </div>
          ) : (
            <div className="grid-2">
              <label className="field">
                <span>Instrument 1</span>
                <TickerAutocomplete
                  value={instrument1}
                  onChange={setInstrument1}
                  placeholder="TATN или CNY-12.26"
                />
              </label>
              <label className="field">
                <span>Instrument 2</span>
                <TickerAutocomplete
                  value={instrument2}
                  onChange={setInstrument2}
                  placeholder="TATNP или CNYRUBF"
                />
              </label>
              <label className="field">
                <span>Spread Calculation</span>
                <select
                  value={spreadType}
                  onChange={(e) => setSpreadType(e.target.value as 'Divide' | 'Subtract')}
                >
                  <option value="Divide">Divide</option>
                  <option value="Subtract">Subtract</option>
                </select>
              </label>
              <label className="field">
                <span>Multiplier</span>
                <input
                  type="number"
                  step="any"
                  value={multiplier}
                  onChange={(e) => setMultiplier(Number(e.target.value) || 1)}
                />
              </label>
              <label className="field">
                <span>Таймфрейм</span>
                <select value={baseTfSec} onChange={(e) => setBaseTfSec(Number(e.target.value))}>
                  <option value={60}>1m</option>
                  <option value={300}>5m</option>
                  <option value={900}>15m</option>
                  <option value={1800}>30m</option>
                  <option value={3600}>1H</option>
                  <option value={14400}>4H</option>
                  <option value={86400}>1D</option>
                </select>
              </label>
            </div>
          )}

          {error && <div className="error-banner">{error}</div>}

          <div className="modal-footer">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Отмена
            </button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Добавляем...' : 'Добавить'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
