export type IndicatorId = 'mtf';

export interface IndicatorCatalogItem {
  id: IndicatorId;
  name: string;
  shortName: string;
  description: string;
  spreadOnly?: boolean;
}

export const INDICATOR_CATALOG: IndicatorCatalogItem[] = [
  {
    id: 'mtf',
    name: 'Spread MTF (BB + HTF)',
    shortName: 'MTF BB',
    description: 'Полосы Боллинджера, старшие ТФ, фоновые сигналы и MTF-таблица',
    spreadOnly: true,
  },
];
