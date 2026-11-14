// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';

/**
 * The print dialog opened over a blank map: the Google map is an embedded
 * frame that was lazy (so the window's load event did not wait for it) and
 * then had only half a second to draw. The frame now loads eagerly and an
 * embedded map gets MAP_EMBED_SETTLE_MS before printing.
 */
import PrintWorkOrder, { MAP_EMBED_SETTLE_MS } from './PrintWorkOrder';
import { AccessibilityProvider } from '../context/AccessibilityContext';

if (!window.matchMedia) {
    (window as any).matchMedia = (query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: () => { }, removeEventListener: () => { },
        addListener: () => { }, removeListener: () => { }, dispatchEvent: () => false,
    });
}

const request = {
    service_request_id: 'REQ-1', service_name: 'Pothole', service_code: 'pothole', status: 'open',
    closed_substatus: null, description: 'Deep hole', address: '1 Main St', lat: 39.7, long: -74.3,
    requested_datetime: '2026-06-03T10:00:00Z', updated_datetime: null, closed_datetime: null,
    email: 'r@example.test', first_name: null, last_name: null, source: 'resident_portal',
    media_urls: [], custom_fields: {}, matched_asset: null, staff_notes: null, ai_analysis: null,
    manual_priority_score: null, gis_context: [],
} as any;

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

function openPrint(config?: any) {
    let written = '';
    const win: any = {
        document: { write: (html: string) => { written += html; }, close: () => { } },
        print: vi.fn(), onload: null,
    };
    vi.spyOn(window, 'open').mockReturnValue(win);
    render(
        <AccessibilityProvider>
            <PrintWorkOrder request={request} comments={[]} auditLog={[]} townshipName="Town" config={config} />
        </AccessibilityProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: /print work order/i }));
    return { win, written: () => written };
}

describe('print waits for the map', () => {
    it('loads an embedded map eagerly and gives it time to draw', () => {
        vi.useFakeTimers();
        const { win, written } = openPrint({ provider: 'google', apiKey: 'k' });
        expect(written()).toContain('<iframe');
        expect(written()).not.toContain('loading="lazy"');
        win.onload();
        vi.advanceTimersByTime(MAP_EMBED_SETTLE_MS - 100);
        expect(win.print).not.toHaveBeenCalled();
        vi.advanceTimersByTime(200);
        expect(win.print).toHaveBeenCalledOnce();
    });

    it('prints promptly when there is no embedded map', () => {
        vi.useFakeTimers();
        const { win } = openPrint(undefined);
        win.onload();
        vi.advanceTimersByTime(600);
        expect(win.print).toHaveBeenCalledOnce();
    });
});
