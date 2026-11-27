import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { InstrumentOption } from '../types';

interface Props {
  value: string;
  onChange: (val: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
}

type MarketFilter = 'all' | 'stock' | 'futures';

export const TickerAutocomplete: React.FC<Props> = ({
  value,
  onChange,
  placeholder,
  autoFocus,
}) => {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [marketFilter, setMarketFilter] = useState<MarketFilter>('all');
  const [items, setItems] = useState<InstrumentOption[]>([]);
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onMouseDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener('mousedown', onMouseDown);
    return () => window.removeEventListener('mousedown', onMouseDown);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.searchInstruments(value, marketFilter, 40);
        if (!cancelled) {
          setItems(res.items);
          setHighlightIdx(0);
        }
      } catch {
        if (!cancelled) setItems([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 100);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, value, marketFilter]);

  const handleSelect = (symbol: string) => {
    onChange(symbol);
    setOpen(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      setHighlightIdx((prev) => (items.length > 0 ? (prev + 1) % items.length : 0));
    } else if (e.key === 'ArrowUp') {
      if (!open || items.length === 0) return;
      e.preventDefault();
      setHighlightIdx((prev) => (prev - 1 + items.length) % items.length);
    } else if (e.key === 'Enter') {
      if (open && items.length > 0 && highlightIdx >= 0 && highlightIdx < items.length) {
        e.preventDefault();
        handleSelect(items[highlightIdx].symbol);
      }
    } else if (e.key === 'Escape') {
      if (open) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
      }
    }
  };

  return (
    <div className="ticker-ac-wrap" ref={wrapRef}>
      <input
        type="text"
        value={value}
        autoFocus={autoFocus}
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          onChange(e.target.value);
          if (!open) setOpen(true);
        }}
        onKeyDown={handleKeyDown}
      />

      {open && (
        <div className="ticker-ac-menu">
          <div className="ticker-ac-filters">
            {(
              [
                ['all', 'Все'],
                ['stock', 'Акции'],
                ['futures', 'Фьючерсы'],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`ticker-ac-filter-btn ${marketFilter === id ? 'active' : ''}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  setMarketFilter(id);
                }}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="ticker-ac-list">
            {loading && items.length === 0 ? (
              <div className="ticker-ac-empty">Загрузка списка...</div>
            ) : items.length === 0 ? (
              <div className="ticker-ac-empty">Ничего не найдено</div>
            ) : (
              items.map((it, idx) => (
                <button
                  key={`${it.board}-${it.secid}`}
                  type="button"
                  className={`ticker-ac-item ${idx === highlightIdx ? 'highlighted' : ''}`}
                  onMouseEnter={() => setHighlightIdx(idx)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    handleSelect(it.symbol);
                  }}
                >
                  <span className="ticker-ac-main">
                    <strong>{it.symbol}</strong>
                    {it.secid.toUpperCase() !== it.symbol.toUpperCase() && (
                      <small className="ticker-ac-secid">({it.secid})</small>
                    )}
                    <span className="ticker-ac-name">{it.name}</span>
                  </span>
                  <span className={`ticker-ac-badge ${it.marketType}`}>
                    {it.marketType === 'futures' ? 'Фьюч' : `Акция · ${it.lotSize}`}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};
