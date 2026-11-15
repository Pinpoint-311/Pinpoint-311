// @vitest-environment jsdom
import type React from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render as rtlRender, screen, cleanup } from '@testing-library/react';

/**
 * A report opened from a link (the one a resident gets after submitting, or
 * by email) showed no photos: the tracker used the list's copy, which leaves
 * photos out, and only a click in the list fetched the full record.
 */

const { LISTED, FULL } = vi.hoisted(() => {
    const LISTED = {
    service_request_id: 'REQ-002',
    service_code: 'trash',
    service_name: 'Trash / Litter',
    status: 'open',
    description: 'trash in storm drains',
    address: '185 Clarksville Rd',
    requested_datetime: '2026-11-15T01:48:04Z',
    media_urls: [],
    photo_count: 1,
    photos_pending_review: 0,
};
    const FULL = { ...LISTED, media_urls: ['data:image/png;base64,AA=='] };
    return { LISTED, FULL };
});

vi.mock('../services/api', () => {
    const api = {
        getPublicRequests: vi.fn().mockResolvedValue([LISTED]),
        getPublicRequestDetail: vi.fn().mockResolvedValue(FULL),
        getPublicComments: vi.fn().mockResolvedValue([]),
        getPublicAuditLog: vi.fn().mockResolvedValue([]),
        getMapsConfig: vi.fn().mockResolvedValue({}),
    };
    return { api, default: api };
});
vi.mock('../hooks/useContentTranslation', () => ({
    useContentTranslation: (text: string) => ({ translatedText: text, isTranslating: false }),
}));
vi.mock('../context/TranslationContext', () => ({ useTranslation: () => ({ language: 'en' }) }));
vi.mock('./RequestDetailMap', () => ({ default: () => null }));

import { AccessibilityProvider } from '../context/AccessibilityContext';
import TrackRequests from './TrackRequests';

const render = (ui: React.ReactElement) => rtlRender(ui, { wrapper: AccessibilityProvider });

beforeEach(() => {
    localStorage.clear();
    window.scrollTo = vi.fn();
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({ matches: false, addEventListener: () => { }, removeEventListener: () => { } });
    }
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('a report opened from a link', () => {
    it('shows its photos', async () => {
        render(<TrackRequests initialRequestId="REQ-002" />);
        expect(await screen.findByAltText('Submitted photo 1')).toBeTruthy();
    });
});
