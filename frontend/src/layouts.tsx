import React from 'react';
import { LayoutType } from './types';

export const LAYOUT_COUNTS: Record<LayoutType, number> = {
  '1x1': 1,
  '2x1': 2,
  '1x2': 2,
  '3x1': 3,
  '1x3': 3,
  '3-left': 3,
  '3-top': 3,
  '2x2': 4,
  '4x1': 4,
  '1x4': 4,
  '4-left': 4,
  '5-3top2bot': 5,
  '3x2': 6,
  '2x3': 6,
};

export interface LayoutOption {
  id: LayoutType;
  title: string;
}

export interface LayoutRow {
  count: 1 | 2 | 3 | 4 | 5 | 6;
  items: LayoutOption[];
}

export const LAYOUT_ROWS: LayoutRow[] = [
  {
    count: 1,
    items: [{ id: '1x1', title: '1 окно' }],
  },
  {
    count: 2,
    items: [
      { id: '2x1', title: '2 столбца' },
      { id: '1x2', title: '2 строки' },
    ],
  },
  {
    count: 3,
    items: [
      { id: '3x1', title: '3 столбца' },
      { id: '1x3', title: '3 строки' },
      { id: '3-left', title: '1 слева + 2 справа' },
      { id: '3-top', title: '1 сверху + 2 снизу' },
    ],
  },
  {
    count: 4,
    items: [
      { id: '2x2', title: 'Сетка 2 × 2' },
      { id: '4x1', title: '4 столбца' },
      { id: '1x4', title: '4 строки' },
      { id: '4-left', title: '1 слева + 3 справа' },
    ],
  },
  {
    count: 5,
    items: [{ id: '5-3top2bot', title: '3 сверху + 2 снизу' }],
  },
  {
    count: 6,
    items: [
      { id: '3x2', title: 'Сетка 3 × 2' },
      { id: '2x3', title: 'Сетка 2 × 3' },
    ],
  },
];

export function isValidLayout(val: unknown): val is LayoutType {
  return typeof val === 'string' && Object.prototype.hasOwnProperty.call(LAYOUT_COUNTS, val);
}

export const LayoutSchematicIcon: React.FC<{ layout: LayoutType }> = ({ layout }) => {
  return (
    <svg
      width="22"
      height="18"
      viewBox="0 0 22 18"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="1.5" y="1.5" width="19" height="15" rx="2.5" />
      {layout === '2x1' && <line x1="11" y1="1.5" x2="11" y2="16.5" />}
      {layout === '1x2' && <line x1="1.5" y1="9" x2="20.5" y2="9" />}
      {layout === '3x1' && (
        <>
          <line x1="7.8" y1="1.5" x2="7.8" y2="16.5" />
          <line x1="14.2" y1="1.5" x2="14.2" y2="16.5" />
        </>
      )}
      {layout === '1x3' && (
        <>
          <line x1="1.5" y1="6.5" x2="20.5" y2="6.5" />
          <line x1="1.5" y1="11.5" x2="20.5" y2="11.5" />
        </>
      )}
      {layout === '3-left' && (
        <>
          <line x1="11" y1="1.5" x2="11" y2="16.5" />
          <line x1="11" y1="9" x2="20.5" y2="9" />
        </>
      )}
      {layout === '3-top' && (
        <>
          <line x1="1.5" y1="9" x2="20.5" y2="9" />
          <line x1="11" y1="9" x2="11" y2="16.5" />
        </>
      )}
      {layout === '2x2' && (
        <>
          <line x1="11" y1="1.5" x2="11" y2="16.5" />
          <line x1="1.5" y1="9" x2="20.5" y2="9" />
        </>
      )}
      {layout === '4x1' && (
        <>
          <line x1="6.25" y1="1.5" x2="6.25" y2="16.5" />
          <line x1="11" y1="1.5" x2="11" y2="16.5" />
          <line x1="15.75" y1="1.5" x2="15.75" y2="16.5" />
        </>
      )}
      {layout === '1x4' && (
        <>
          <line x1="1.5" y1="5.25" x2="20.5" y2="5.25" />
          <line x1="1.5" y1="9" x2="20.5" y2="9" />
          <line x1="1.5" y1="12.75" x2="20.5" y2="12.75" />
        </>
      )}
      {layout === '4-left' && (
        <>
          <line x1="11" y1="1.5" x2="11" y2="16.5" />
          <line x1="11" y1="6.5" x2="20.5" y2="6.5" />
          <line x1="11" y1="11.5" x2="20.5" y2="11.5" />
        </>
      )}
      {layout === '5-3top2bot' && (
        <>
          <line x1="1.5" y1="9" x2="20.5" y2="9" />
          <line x1="7.8" y1="1.5" x2="7.8" y2="9" />
          <line x1="14.2" y1="1.5" x2="14.2" y2="9" />
          <line x1="11" y1="9" x2="11" y2="16.5" />
        </>
      )}
      {layout === '3x2' && (
        <>
          <line x1="7.8" y1="1.5" x2="7.8" y2="16.5" />
          <line x1="14.2" y1="1.5" x2="14.2" y2="16.5" />
          <line x1="1.5" y1="9" x2="20.5" y2="9" />
        </>
      )}
      {layout === '2x3' && (
        <>
          <line x1="11" y1="1.5" x2="11" y2="16.5" />
          <line x1="1.5" y1="6.5" x2="20.5" y2="6.5" />
          <line x1="1.5" y1="11.5" x2="20.5" y2="11.5" />
        </>
      )}
    </svg>
  );
};
