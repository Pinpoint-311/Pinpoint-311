// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render as rtlRender, screen, cleanup, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type React from 'react';

/**
 * A front door that merges several towns' lists tags each row with the town
 * that has it (agency_name). The tracker then offers a town filter; a town's
 * own list carries no tag, so its tracker shows no such row.
 */

const lists = vi.hoisted(() => ({ rows: [] as Record<string, unknown>[] }));

vi.mock('../services/api', () => {
    const api = {
        getPublicRequests: vi.fn().mockImplementation(async () => lists.rows),
        getPublicRequestDetail: vi.fn(),
        getPublicComments: vi.fn().mockResolvedValue([]),
        getPublicAuditLog: vi.fn().mockResolvedValue([]),
        getMapsConfig: vi.fn().mockResolvedValue({}),
    };
    return { api, default: api };
});
vi.mock('../hooks/useContentTranslation', () => ({
    useContentTranslation: (text: string) => ({ translatedText: text, isTranslating: false }),
}));
vi.mock('../context/TranslationContext', () => ({
    useTranslation: () => ({ language: 'en' }),
}));
vi.mock('./RequestDetailMap', () => ({ default: () => null }));

import { AccessibilityProvider } from '../context/AccessibilityContext';
import TrackRequests from './TrackRequests';

const render = (ui: React.ReactElement) => rtlRender(ui, { wrapper: AccessibilityProvider });

const row = (id: string, name: string, status: string, town?: string) => ({
    service_request_id: id,
    service_code: name.toLowerCase(),
    service_name: name,
    status,
    description: `${name} here`,
    address: '1 Main St',
    requested_datetime: '2026-06-03T10:00:00Z',
    photo_count: 0,
    ...(town ? { agency_name: town } : {}),
});

beforeEach(() => {
    localStorage.clear();
    window.scrollTo = vi.fn();
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({
            matches: false,
            addEventListener: () => { },
            removeEventListener: () => { },
        });
    }
});
afterEach(cleanup);

describe('TrackRequests town filter', () => {
    it('filters a merged list by town and counts only that town', async () => {
        lists.rows = [
            row('REQ-1', 'Pothole', 'open', 'Hamilton Township'),
            row('REQ-2', 'Streetlight', 'open', 'Ewing Township'),
            row('REQ-3', 'Graffiti', 'closed', 'Hamilton Township'),
        ];
        const user = userEvent.setup();
        render(<TrackRequests />);

        const group = await screen.findByRole('group', { name: 'Filter by town' });
        expect(within(group).getAllByRole('button').map(b => b.textContent))
            .toEqual(['All towns', 'Ewing Township', 'Hamilton Township']);
        expect(await screen.findByRole('button', { name: /Streetlight, at 1 Main St, handled by Ewing Township/ }))
            .toBeTruthy();

        await user.click(within(group).getByRole('button', { name: 'Hamilton Township' }));
        expect(within(group).getByRole('button', { name: 'Hamilton Township' }).getAttribute('aria-pressed')).toBe('true');
        expect(screen.queryByRole('button', { name: /^Streetlight,/ })).toBeNull();
        expect(screen.getByRole('button', { name: /^Pothole,/ })).toBeTruthy();
        expect(screen.getByRole('button', { name: /^Graffiti,/ })).toBeTruthy();
        // The Open tile counts Hamilton's one open request, not both towns'.
        const openTile = screen.getAllByRole('button').filter(b => /^\d+OpenOpen$/.test(b.textContent || ''));
        expect(openTile.map(b => b.textContent)).toEqual(['1OpenOpen']);
    });

    it("shows no town filter for a town's own list", async () => {
        lists.rows = [row('REQ-1', 'Pothole', 'open'), row('REQ-2', 'Streetlight', 'open')];
        render(<TrackRequests />);
        await screen.findByRole('button', { name: /^Pothole,/ });
        expect(screen.queryByRole('group', { name: 'Filter by town' })).toBeNull();
        expect(screen.queryByText(/handled by/)).toBeNull();
    });
});
