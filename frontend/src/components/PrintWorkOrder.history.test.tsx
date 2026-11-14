// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';

/**
 * The work order printed "3 similar reports found" and nothing a crew could
 * use. It now lists them -- the same similar_reports the dashboard shows --
 * with the AI's Historical Trend line. Location history only: nothing about
 * who filed what.
 */
import PrintWorkOrder from './PrintWorkOrder';
import { AccessibilityProvider } from '../context/AccessibilityContext';

if (!window.matchMedia) {
    (window as any).matchMedia = (query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: () => { }, removeEventListener: () => { },
        addListener: () => { }, removeListener: () => { }, dispatchEvent: () => false,
    });
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function print(ai: any) {
    let written = '';
    vi.spyOn(window, 'open').mockReturnValue({
        document: { write: (h: string) => { written += h; }, close: () => { } }, print: vi.fn(), onload: null,
    } as any);
    const request: any = {
        service_request_id: 'REQ-1', service_name: 'Pothole', service_code: 'pothole', status: 'open',
        description: 'Deep hole', address: '1 Main St', lat: null, long: null,
        requested_datetime: '2026-06-03T10:00:00Z', email: 'r@example.test', source: 'resident_portal',
        media_urls: [], custom_fields: {}, staff_notes: null, gis_context: [], ai_analysis: ai,
    };
    render(<AccessibilityProvider><PrintWorkOrder request={request} comments={[]} auditLog={[]} townshipName="Town" /></AccessibilityProvider>);
    fireEvent.click(screen.getByRole('button', { name: /print work order/i }));
    return written;
}

describe('location history on the work order', () => {
    it('lists the nearby earlier reports as facts, escaped once', () => {
        const html = print({
            priority_score: 5,
            diagnostic_context: { historical_trend: { details: 'Third report here since September.' } },
            similar_reports: [
                { id: 'REQ-20260903-AAAA1111', description: 'Pothole <b>patched</b> & back', similarity: 0.9, justification: 'Within 50m • Same category' },
            ],
        });
        expect(html).toContain('History at this location');
        // The AI's interpretation is not printed; only the matched reports are.
        expect(html).not.toContain('Third report here since September.');
        expect(html).toContain('REQ-20260903-AAAA1111');
        expect(html).toContain('Pothole &lt;b&gt;patched&lt;/b&gt; &amp; back');
        expect(html).not.toContain('&amp;amp;');
        expect(html).toContain('50 m away');
        expect(html).toContain('Sep 3, 2026');
        expect(html).toContain('1 earlier report');
        expect(html).not.toContain('similar reports found');
    });

    it('prints no history block when there is none', () => {
        expect(print({ priority_score: 5 })).not.toContain('History at this location');
    });
});
