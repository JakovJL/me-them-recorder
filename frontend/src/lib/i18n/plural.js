const PLURAL_RULES = {
  en: (n) => (n === 1 ? 'one' : 'other'),
  de: (n) => (n === 1 ? 'one' : 'other'),
  es: (n) => (n === 1 ? 'one' : 'other'),
  it: (n) => (n === 1 ? 'one' : 'other'),
  tr: (n) => (n === 1 ? 'one' : 'other'),
  fr: (n) => (n === 0 || n === 1 ? 'one' : 'other'),
  pt: (n) => (n === 0 || n === 1 ? 'one' : 'other'),
  ru: (n) => {
    const lastTwo = n % 100;
    const last = n % 10;
    if (last === 1 && lastTwo !== 11) return 'one';
    if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return 'few';
    return 'many';
  },
  uk: (n) => {
    const lastTwo = n % 100;
    const last = n % 10;
    if (last === 1 && lastTwo !== 11) return 'one';
    if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return 'few';
    return 'many';
  },
  pl: (n) => {
    if (n === 1) return 'one';
    const last = n % 10;
    const lastTwo = n % 100;
    if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return 'few';
    return 'many';
  },
  zh: () => 'other',
  ja: () => 'other',
  ko: () => 'other',
  id: () => 'other',
  vi: () => 'other',
};

export function pluralCategory(locale, count) {
  const rule = PLURAL_RULES[locale] || PLURAL_RULES.en;
  return rule(Math.abs(Number(count) || 0));
}
