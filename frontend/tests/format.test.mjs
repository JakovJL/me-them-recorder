// Stage 5 (W-10): numbers follow the interface locale while their SHAPE stays
// fixed — binary byte units with the historical precision, USD never
// converted with the footer's 3/2-decimal rule, the compact token bucket,
// and locale-aware search folding (the Turkish dotted I).
import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import {
  formatBytes, formatUsd, formatCompactThousands, localeLower,
  timestampSeconds,
} from '../src/lib/format.js';
import { closestTimestampIndex, itemTimestamp } from '../src/lib/meeting.js';

test('BUG-014: clock timestamps keep all fields instead of parsing only hours', () => {
  for (const value of ['00:02:15', '[02:15]', '2:15', 135, '135']) {
    assert.equal(timestampSeconds(value), 135);
  }
  assert.equal(timestampSeconds('1:02:03.5'), 3723.5);
  assert.equal(timestampSeconds('125:05'), 7505);
  assert.equal(timestampSeconds('00:00:00'), 0);
  assert.equal(itemTimestamp({ start: 0 }), '0');
  assert.equal(itemTimestamp(0), '0');
});

test('BUG-014: invalid clocks do not become a jump to zero', () => {
  for (const value of ['', null, undefined, NaN, Infinity, -1, 'oops', '1:60', '1:60:00', '00:02:15junk', '[2:15']) {
    assert.equal(timestampSeconds(value), null, String(value));
  }
});

test('BUG-014: reader timestamp fallback selects the nearest real segment', () => {
  const starts = ['00:00:00', '00:02:15', '00:05:12'];
  assert.equal(closestTimestampIndex(starts, '2:15'), 1);
  assert.equal(closestTimestampIndex(starts, '00:02:16'), 1);
  assert.equal(closestTimestampIndex(starts, '5:12'), 2);
  assert.equal(closestTimestampIndex(starts, 'invalid'), -1);
  assert.equal(closestTimestampIndex([], '0:00'), -1);
});

const t = (key) => ({ 'unit.gib': 'GiB', 'unit.mib': 'MiB', 'unit.kib': 'KiB' }[key]);

describe('formatBytes', () => {
  test('keeps binary units and the historical precision in en', () => {
    assert.equal(formatBytes(1530000000, t), '1.42 GiB');
    assert.equal(formatBytes(440000000, t), '419.6 MiB');
    assert.equal(formatBytes(52000, t), '51 KiB');
    assert.equal(formatBytes(1530000000, t), formatBytes(1530000000, t, 'en'),
      'the en default keeps existing callers byte-identical');
  });

  test('renders the digits in the active locale without decimalizing units', () => {
    assert.equal(formatBytes(1530000000, t, 'de'), '1,42 GiB');
    assert.equal(formatBytes(1530000000, t, 'ru'), '1,42 GiB');
    assert.equal(formatBytes(440000000, t, 'de'), '419,6 MiB');
    assert.equal(formatBytes(52000, t, 'ru'), '51 KiB');
    assert.equal(formatBytes(440000000, t, 'tr'), '419,6 MiB');
  });
});

describe('formatUsd', () => {
  test('three decimals below a cent, two otherwise (en)', () => {
    assert.equal(formatUsd(0.004, 'en'), '$0.004');
    assert.equal(formatUsd(0.0099, 'en'), '$0.010');
    assert.equal(formatUsd(0.1234, 'en'), '$0.12');
    assert.equal(formatUsd(1.5, 'en'), '$1.50');
  });

  test('the currency stays USD while separators follow the locale', () => {
    assert.equal(formatUsd(1.5, 'ru'), '1,50 $');
    assert.equal(formatUsd(0.004, 'de'), '0,004 $');
  });
});

describe('formatCompactThousands', () => {
  test('buckets thousands with the en shape', () => {
    assert.equal(formatCompactThousands(650, 'en'), '650');
    assert.equal(formatCompactThousands(1234, 'en'), '1.2');
    assert.equal(formatCompactThousands(25000, 'en'), '25');
    assert.equal(formatCompactThousands(0, 'en'), '0');
  });

  test('the decimal separator follows the locale', () => {
    assert.equal(formatCompactThousands(1234, 'ru'), '1,2');
    assert.equal(formatCompactThousands(1234, 'de'), '1,2');
  });
});

describe('localeLower (search folding)', () => {
  test('Turkish İ folds to plain i only under the tr locale', () => {
    assert.equal(localeLower('İlk', 'tr'), 'ilk');
    assert.equal(localeLower('İLK TOPLANTI', 'tr'), 'ilk toplantı');
    // Host-locale folding produces "i̇lk" (i + combining dot): the exact bug
    // this helper exists to prevent. Kept as documentation, not a goal.
    assert.notEqual(localeLower('İlk', 'en'), 'ilk');
  });

  test('tr folding is real Turkish: I→ı, so caps-typed text folds like a tr reader reads it', () => {
    assert.equal(localeLower('TOPLANTI', 'tr'), 'toplantı');
    // ASCII lowercase text keeps its dotted i — so a query typed normally
    // matches the same text, while ALL-CAPS queries fold per tr rules.
    assert.equal(localeLower('toplanti', 'tr'), 'toplanti');
  });

  test('query and haystack fold identically so the tr search matches', () => {
    const haystack = localeLower('İlk Toplantı — план релиза', 'tr');
    assert.ok(haystack.includes(localeLower('ilk', 'tr')));
    assert.ok(haystack.includes(localeLower('TOPLANTI', 'tr')));
  });
});
