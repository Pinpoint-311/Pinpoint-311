// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import RoadListInput, { parseRoadEntry, formatRoadEntry } from './RoadListInput';

vi.mock('../services/api', () => ({
    api: {
        searchRoads: vi.fn(async (q: string) => ({
            available: true,
            roads: [
                { name: 'Southfield Rd', ref: null, segments: 9 },
                { name: 'CR 571', ref: '571', segments: 12 },
                { name: 'New Village Rd', ref: null, segments: 4 },
            ].filter(r => !q || q.split(/\s+/).every(w => `${r.name} ${r.ref ?? ''}`.toLowerCase().includes(w.toLowerCase()))),
        })),
    },
}));

afterEach(cleanup);

describe('road entries with limits', () => {
    it('reads and writes the stored form', () => {
        expect(parseRoadEntry('Southfield Rd (from 571 to New Village Rd)'))
            .toEqual({ name: 'Southfield Rd', from: '571', to: 'New Village Rd' });
        expect(parseRoadEntry('Oak Rd (Elm St - Route 10)')).toEqual({ name: 'Oak Rd', from: 'Elm St', to: 'Route 10' });
        expect(parseRoadEntry('Main Street')).toEqual({ name: 'Main Street', from: '', to: '' });
        expect(formatRoadEntry('Southfield Rd', 'CR 571', 'New Village Rd')).toBe('Southfield Rd (CR 571 to New Village Rd)');
        expect(formatRoadEntry('Southfield Rd', 'CR 571', '')).toBe('Southfield Rd');
    });

    it('limits a road to a stretch picked from the road data', async () => {
        const user = userEvent.setup();
        let saved = '';
        function Harness() {
            const [v, setV] = useState('Southfield Rd');
            saved = v;
            return <RoadListInput value={v} onChange={setV} label="County roads" id="roads" />;
        }
        render(<Harness />);
        await user.click(screen.getByRole('button', { name: 'Limit Southfield Rd to a stretch' }));
        const from = screen.getByRole('combobox', { name: 'From' });
        await user.type(from, '571');
        await user.click(await screen.findByRole('option', { name: 'CR 571' }));
        const to = screen.getByRole('combobox', { name: 'To' });
        await user.type(to, 'village new');
        await user.click(await screen.findByRole('option', { name: 'New Village Rd' }));
        await user.click(screen.getByRole('button', { name: 'Apply stretch' }));
        expect(saved).toBe('Southfield Rd (CR 571 to New Village Rd)');
        expect(screen.getByText('· CR 571 to New Village Rd')).toBeTruthy();
    });
});
