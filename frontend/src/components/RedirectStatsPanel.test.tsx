// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const stats = {
    days: 90, total: 58, previous_total: 46, road_based: 49, category: 9, contacted: 37,
    by_jurisdiction: [], by_road: [{ label: 'Route 72', count: 19 }, { label: 'US 9', count: 12 }, { label: 'CR 539', count: 16 }], by_service: [],
    by_agency: [
        { label: 'NJDOT', count: 31, contacted: 22, roads: [{ label: 'Route 72', count: 19 }, { label: 'US 9', count: 12 }],
          services: [{ label: 'Pothole', count: 18 }] },
        { label: 'Utility Authority', count: 9, contacted: 5, roads: [], services: [{ label: 'Water and Sewer', count: 9 }] },
    ],
    trend: [{ week: '2026-07-22', count: 3 }, { week: '2026-07-29', count: 9 }],
    start: '2026-07-22', end: '2026-10-19',
    points: [],
};

const getRedirectedStatistics = vi.fn(async (days: number) => ({ ...stats, days }));
const downloadRedirects = vi.fn(async () => undefined);
vi.mock('../services/api', () => ({ api: { getRedirectedStatistics: (d: number) => getRedirectedStatistics(d),
    downloadRedirects: (...a: unknown[]) => (downloadRedirects as any)(...a),
    getBlockedRoads: async () => ({ type: 'FeatureCollection', features: [] }) } }));

import RedirectStatsPanel from './RedirectStatsPanel';

describe('the redirect statistics panel', () => {
    beforeEach(() => { getRedirectedStatistics.mockClear(); downloadRedirects.mockClear(); localStorage.clear(); });
    afterEach(cleanup);

    it('says how many, the change, and who they were sent to', async () => {
        render(<RedirectStatsPanel mapConfig={null} />);
        expect(await screen.findByText('+12 vs previous period')).toBeTruthy();
        expect(screen.getByText('64%')).toBeTruthy();                 // 37 of 58 contacted
        const njdot = screen.getByText('NJDOT').closest('li')!;
        expect(within(njdot).getByText('Route 72 · 19')).toBeTruthy();
        expect(within(njdot).getByText('71% contacted')).toBeTruthy();
        const utility = screen.getByText('Utility Authority').closest('li')!;
        expect(within(utility).getByText('Whole category')).toBeTruthy();
    });

    it('draws the trend inside the Redirected card, from the first day of the period', async () => {
        render(<RedirectStatsPanel mapConfig={null} />);
        await screen.findByText('NJDOT');
        expect(screen.queryByText('Per week')).toBeNull();
        const line = screen.getByRole('img', { name: /redirects each week/i });
        const card = line.closest('div.rounded-xl')!;
        expect(within(card as HTMLElement).getByText('Redirected')).toBeTruthy();
        const label = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
        expect(within(card as HTMLElement).getByText(label('2026-07-22'))).toBeTruthy();
        expect(within(card as HTMLElement).getByText(label('2026-10-19'))).toBeTruthy();
    });

    it('switches the period', async () => {
        render(<RedirectStatsPanel mapConfig={null} />);
        await screen.findByText('NJDOT');
        await userEvent.click(screen.getByRole('button', { name: '1 year' }));
        expect(getRedirectedStatistics).toHaveBeenLastCalledWith(365);
    });

    it("exports only the residents who didn't contact one agency", async () => {
        render(<RedirectStatsPanel mapConfig={null} />);
        await screen.findByText('NJDOT');
        await userEvent.click(screen.getByRole('button', { name: /export/i }));
        await userEvent.click(screen.getByLabelText("Didn't contact the agency"));
        await userEvent.selectOptions(screen.getByLabelText('Agency'), 'NJDOT');
        await userEvent.click(screen.getByRole('button', { name: /download csv/i }));
        expect(downloadRedirects).toHaveBeenCalledWith(90, 'NJDOT', true);
    });

    it('collapses to a one-line summary and remembers it', async () => {
        render(<RedirectStatsPanel mapConfig={null} />);
        await screen.findByText('NJDOT');
        await userEvent.click(screen.getByRole('button', { name: /redirected to other agencies/i }));
        expect(screen.queryByText('NJDOT')).toBeNull();
        expect(screen.getByText('58 redirected · 90 days')).toBeTruthy();
        expect(screen.getByText('64% contacted')).toBeTruthy();
        expect(screen.queryByRole('button', { name: /export/i })).toBeNull();
        cleanup();
        render(<RedirectStatsPanel mapConfig={null} />);         // remembered
        expect(await screen.findByText('58 redirected · 90 days')).toBeTruthy();
    });
});
