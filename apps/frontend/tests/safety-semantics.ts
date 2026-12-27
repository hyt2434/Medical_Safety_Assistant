import type { Page } from '@playwright/test';
import type { IntakeDetails } from '../src/api';

/* Compares the results page with the stored Module 3 result. The expected side is worked out here from the raw findings,
   on purpose without src/safetyPresentation.ts, so that a warning lost by the page code is noticed. */
const GAPS = ['UNRESOLVED', 'COVERAGE_LIMITATION', 'SYSTEM_ISSUE'];
const LEVELS: Record<string, string> = { CONTRAINDICATED: 'Chống chỉ định', MAJOR: 'Nghiêm trọng', MODERATE: 'Trung bình', MINOR: 'Nhẹ' };
const URGENT = ['Chống chỉ định', 'Nghiêm trọng', 'Nguồn chưa thống nhất'];
type Row = { raw_source_row?: { Level: string; Drug_A: string; Drug_B: string } };
type Source = { record?: Row; source_id?: string; locator?: { filename?: string; csv_record_1_based?: number } };

export function storedMeaning({ review, assessment }: IntakeDetails) {
  const all = review.entries.map(item => (item.medication.name_raw || '').trim().toLowerCase());
  const name = (id: string) => { const at = review.entries.findIndex(item => item.entry_version_id === id), own = review.entries[at].medication.name_raw!;
    return all.filter(item => item === all[at]).length > 1 ? `${own} (thuốc số ${at + 1})` : own; };
  const pair = (names: string[]) => [...names].sort().join(' | ');
  const warnings = assessment!.findings.filter(item => !GAPS.includes(item.finding_type)), gaps = assessment!.findings.filter(item => GAPS.includes(item.finding_type));
  const label = ({ finding_type: type, severity }: { finding_type: string; severity: string }) => type === 'DDI' ? LEVELS[severity] || 'Chưa rõ mức độ'
    : type === 'SOURCE_CONFLICT' ? 'Nguồn chưa thống nhất' : type === 'DUPLICATE_INGREDIENT' ? 'Trùng hoạt chất' : 'Cần xem lại';
  const shown = warnings.map(item => `${label(item)}: ${pair(item.medicines!.map(one => name(one.entry_version_id)))}`).sort();
  const sources = warnings.flatMap(item => ((item.evidence as { sources?: Source[] }).sources || []).map(source => { const row = source.record?.raw_source_row;
    return row ? `${row.Drug_A} – ${row.Drug_B}, ${row.Level}, ${source.locator!.filename}, bản ghi số ${source.locator!.csv_record_1_based}` : source.source_id || 'không có mã'; })).sort();
  const status: Record<string, string> = { INTERACTION_DETECTED: 'Có cảnh báo', SOURCE_CONFLICT: 'Nguồn chưa thống nhất', NO_RECORD_IN_LOADED_SUBSET: 'Không thấy bản ghi trong DDInter' };
  return { warnings: shown, urgent: shown.filter(item => URGENT.some(level => item.startsWith(level))), sources,
    gaps: [...new Set(gaps.map(item => name(item.medicines![0].entry_version_id)))].sort(),
    pairs: (assessment!.check_results.ddi?.pair_results || []).map(item => `${pair(item.entry_version_ids.map(name))}: ${status[item.status] || 'Chưa kiểm tra được'}`).sort() };
}

/** Warnings, urgent pairs and gaps are read before anything is opened; sources and the checked pairs after opening every detail. */
export async function shownMeaning(page: Page) {
  const read = () => page.locator('.safety-results').evaluate(root => {
    const visible = <T extends Element = HTMLElement>(from: Element, selector: string) => [...from.querySelectorAll<T>(selector)].filter(item => item.checkVisibility({ visibilityProperty: true, opacityProperty: true }));
    const pair = (names: string[]) => [...names].sort().join(' | '), text = (item: Element) => (item.textContent || '').replace(/\s+/g, ' ').trim(), split = (item: Element) => pair(text(item).split(' và '));
    const warnings: string[] = [];
    for (const card of visible(root, 'article')) {
      const level = visible(card, 'header .badge').map(text).join(), list = card.querySelector(':scope > .safety-rows');
      if (!list) warnings.push(...visible(card, 'h3').map(item => `${level}: ${split(item)}`));
      else for (const row of visible(list, ':scope > li')) {
        if (row.matches('.safety-medicine-row')) for (const partner of visible(row, '.safety-partner')) warnings.push(`${level}: ${pair([text(row.querySelector('strong')!), text(partner).replace(/ \([^()]* – [^()]*\)$/, '')])}`);
        else warnings.push(...visible(row, 'summary > strong').map(item => `${level}: ${split(item)}`));
      }
    }
    const fact = (list: Element, label: string) => text([...list.querySelectorAll('dt')].find(item => text(item) === label)?.nextElementSibling || document.createElement('i'));
    return { warnings: warnings.sort(), urgent: visible(root, '.safety-urgent li').map(item => `${text(item.querySelector('span')!)}: ${split(item.querySelector('strong')!)}`).sort(),
      gaps: visible(root, '.safety-gaps > ul strong').flatMap(item => text(item).replace(/:$/, '').split(', ')).sort(),
      sources: visible(root, 'article dl').map(list => fact(list, 'Cặp hoạt chất trong nguồn') ? `${fact(list, 'Cặp hoạt chất trong nguồn')}, ${fact(list, 'Mức độ ghi trong nguồn')}, ${fact(list, 'Vị trí bản ghi')}` : fact(list, 'Mã bản ghi') || 'không có mã').sort(),
      pairs: visible(root, '.safety-pairs li').map(item => `${split(item.querySelector('strong')!)}: ${text(item.querySelector('span')!).replace('Tương tác thuốc: ', '').split(/[;.,]/)[0]}`).sort() };
  });
  const closed = await read();
  await page.locator('.safety-results details').evaluateAll(all => all.forEach(item => { (item as HTMLDetailsElement).open = true; }));
  const opened = await read();
  return { warnings: closed.warnings, urgent: closed.urgent, sources: opened.sources, gaps: closed.gaps, pairs: opened.pairs };
}
