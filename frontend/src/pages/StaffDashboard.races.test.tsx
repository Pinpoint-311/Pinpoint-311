// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render as rtlRender, screen, cleanup, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

/**
 * The keyboard and screen-reader contract for the staff request queue.
 *
 * Four things were broken here, and each one ends a keyboard-only or
 * screen-reader shift rather than merely slowing it down:
 *
 *  - Evidence photos were bare `<img onClick>`: not focusable, no role, no key
 *    handler. A staff member without a mouse could read a report about a
 *    flooded basement and never open a single photo of it.
 *  - The lightbox those photos opened had no dialog role, moved no focus,
 *    trapped none, handled no Escape, and told the user on screen to "click
 *    anywhere to close" -- an instruction that is simply false without a
 *    pointer.
 *  - Selecting a request scrolled the detail panel and left focus on the list
 *    row. Below 1024px, where the panel is a `fixed inset-0` overlay, the next
 *    Tab then walked the list *behind* it: no focus ring anywhere on screen.
 *  - Filtering the list said nothing and showed no count, so there was nothing
 *    to hear and nothing to go back and read.
 *
 * Real key presses throughout: a synthetic click cannot tell you where focus
 * went, and where focus went is the entire subject.
 */

const { REQUESTS, DETAIL } = vi.hoisted(() => {
    const base = { service_code: 'pothole', service_name: 'Pothole', status: 'open', address: '1 Main', assigned_to: null, photos_pending_review: 0, manual_priority_score: null };
    const REQUESTS = [
        { ...base, id: 1, service_request_id: 'SR-001', description: 'Roads one', requested_datetime: '2026-06-03T10:00:00Z', assigned_department_id: 1, ai_analysis: { priority_score: 9 } },
        { ...base, id: 2, service_request_id: 'SR-002', service_name: 'Streetlight Out', service_code: 'streetlight', description: 'Parks two', requested_datetime: '2026-06-04T10:00:00Z', assigned_department_id: 2, ai_analysis: { priority_score: 2 } },
    ];
    const DETAIL = { ...REQUESTS[0], email: 'a@example.test', phone: null, first_name: 'A', last_name: 'B', lat: null, long: null, media_urls: [], ai_summary: null, custom_fields: null, external_links: [] };
    return { REQUESTS, DETAIL };
});

vi.mock('../services/api', () => {
    const api = {
        getRequests: vi.fn().mockResolvedValue(REQUESTS),
        getServices: vi.fn().mockResolvedValue([
            { id: 1, service_code: 'pothole', service_name: 'Pothole' },
            { id: 2, service_code: 'streetlight', service_name: 'Streetlight Out' },
        ]),
        getDepartments: vi.fn().mockResolvedValue([]),
        getStaffMembers: vi.fn().mockResolvedValue([]),
        getMapLayers: vi.fn().mockResolvedValue([]),
        getMapsConfig: vi.fn().mockResolvedValue({}),
        getRequestDetail: vi.fn().mockResolvedValue(DETAIL),
        getComments: vi.fn().mockResolvedValue([]),
        getAuditLog: vi.fn().mockResolvedValue([]),
        getRequestIntegrationLinks: vi.fn().mockResolvedValue([]),
        getAssetRelatedRequests: vi.fn().mockResolvedValue([]),
        updateRequest: vi.fn().mockResolvedValue(DETAIL),
        setPublicArchived: vi.fn().mockResolvedValue(DETAIL),
        acceptAiPriority: vi.fn().mockResolvedValue({}),
        deleteRequest: vi.fn().mockResolvedValue({}),
        createComment: vi.fn().mockResolvedValue({}),
        createManualIntake: vi.fn().mockResolvedValue({}),
        refreshRequestWorkOrder: vi.fn().mockResolvedValue({ ok: true, detail: 'Up to date.' }),
        exportRequests: vi.fn().mockResolvedValue({}),
        exportStatistics: vi.fn().mockResolvedValue({}),
        getStatistics: vi.fn().mockResolvedValue({}),
        getAdvancedStatistics: vi.fn().mockResolvedValue({}),
        getHeatmapData: vi.fn().mockResolvedValue(null),
        getSlaPerformance: vi.fn().mockResolvedValue(null),
        getRedirectedStatistics: vi.fn().mockResolvedValue(null),
        uploadImage: vi.fn().mockResolvedValue({ url: '' }),
        analyticsChat: vi.fn().mockResolvedValue({ response: '' }),
    };
    return { api, default: api };
});

// Map canvases, the print window and the side panels are each covered by their
// own suites; what is under test is the queue's own keyboard behaviour.
vi.mock('../components/StaffDashboardMap', () => ({ default: () => null }));
vi.mock('../components/DialogProvider', () => ({ useDialog: () => ({ confirm: async () => true, alert: async () => {} }) }));
vi.mock('../components/RequestDetailMap', () => ({ default: () => null }));
vi.mock('../components/SpatialBiasHeatmap', () => ({ default: () => null }));
vi.mock('../components/PrintWorkOrder', () => ({ default: () => null }));
vi.mock('../components/ActivityFeed', () => ({ default: () => null }));
vi.mock('../components/ManualIntake', () => ({ default: () => null }));
vi.mock('../components/NotificationSettings', () => ({ default: () => null }));
vi.mock('../context/SettingsContext', () => ({
    useSettings: () => ({ settings: { township_name: 'Testville', modules: {} }, isLoading: false }),
}));
vi.mock('../context/AuthContext', () => ({
    useAuth: () => ({
        user: { id: 1, username: 'clerk', full_name: 'Casey Clerk', role: 'staff', departments: [{ id: 1, name: 'Roads' }, { id: 2, name: 'Parks' }] },
        logout: vi.fn(),
    }),
}));

import { MemoryRouter } from 'react-router-dom';
import { AccessibilityProvider } from '../context/AccessibilityContext';
import StaffDashboard from './StaffDashboard';

const mount = () =>
    rtlRender(<StaffDashboard />, {
        wrapper: ({ children }) => (
            <MemoryRouter>
                <AccessibilityProvider>{children}</AccessibilityProvider>
            </MemoryRouter>
        ),
    });

// jsdom has no PointerEvent; framer-motion fires one when Enter lands on a
// whileTap element, which every request row is.
if (typeof window.PointerEvent === 'undefined') {
    (window as any).PointerEvent = class PointerEvent extends MouseEvent { };
}

beforeEach(() => {
    localStorage.clear();
    window.history.replaceState(null, '', '/');
    window.scrollTo = vi.fn();
    Element.prototype.scrollTo = vi.fn();
    Element.prototype.scrollIntoView = vi.fn();
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({
            matches: false,
            addEventListener: () => { },
            removeEventListener: () => { },
        });
    }
    // The focus moves are scheduled on rAF so they land after React commits.
    // Running it synchronously puts them inside act() where the test can see them.
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { cb(0); return 0; });
    vi.stubGlobal('cancelAnimationFrame', () => { });
});

afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
});

const gotoQueue = async (user: ReturnType<typeof userEvent.setup>) => {
    const nav = screen.getByRole('navigation', { name: 'Main' });
    await user.click(await within(nav).findByRole('button', { name: /^Open \d+ requests$/ }));
};

describe('staff dashboard: races, filters, double submits', () => {
    it('Clear all filters also clears a single-department scope (staff)', async () => {
        const user = userEvent.setup();
        mount();
        await gotoQueue(user);
        const group = await screen.findByRole('group', { name: 'Filter by assignment' });
        await user.click(within(group).getByRole('button', { name: /Roads/ }));
        expect(await screen.findByRole('button', { name: /Pothole/ })).toBeTruthy();
        expect(screen.queryByRole('button', { name: /Streetlight Out/ })).toBeNull();
        await user.click(screen.getByRole('button', { name: /^Filters/ }));
        await user.click(screen.getByRole('button', { name: 'Clear all filters' }));
        // after "clear all", the user expects both department's requests
        const g2 = screen.getByRole('group', { name: 'Filter by assignment' });
        const pressed = within(g2).getAllByRole('button').filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.textContent);
        console.log('selected rows after clear:', pressed);
        expect(screen.queryByRole('button', { name: /Streetlight Out/ })).toBeTruthy();
    });

    it('the Priority Level filter filters the list', async () => {
        const user = userEvent.setup();
        mount();
        await gotoQueue(user);
        const group = await screen.findByRole('group', { name: 'Filter by assignment' });
        await user.click(within(group).getByRole('button', { name: /My Departments/ }));
        await user.click(screen.getByRole('button', { name: /^Filters/ }));
        await user.selectOptions(screen.getByLabelText('Priority Level'), 'high');
        expect(screen.getByRole('button', { name: /Filters, 1 active/ })).toBeTruthy();
        // SR-002 has priority 2 (low) -- it should be gone
        expect(screen.queryByRole('button', { name: /Streetlight Out/ })).toBeNull();
    });

    it('Enter twice in the comment box posts the comment once', async () => {
        const { api } = await import('../services/api');
        let release: () => void = () => {};
        (api.createComment as any).mockImplementation(() => new Promise<void>(r => { release = r; }));
        const user = userEvent.setup();
        mount();
        await gotoQueue(user);
        const group = await screen.findByRole('group', { name: 'Filter by assignment' });
        await user.click(within(group).getByRole('button', { name: /My Departments/ }));
        await user.click(await screen.findByRole('button', { name: /Pothole/ }));
        const box = await screen.findByRole('combobox', { name: 'Add internal note' });
        await user.type(box, 'hello');
        await user.keyboard('{Enter}{Enter}');
        release();
        expect((api.createComment as any).mock.calls.length).toBe(1);
    });

    it('a slow response for an earlier click never replaces the request opened later', async () => {
        const { api } = await import('../services/api');
        let releaseA: (v: any) => void = () => {};
        (api.getRequestDetail as any).mockImplementation((id: string) => id === 'SR-001'
            ? new Promise(r => { releaseA = r; })
            : Promise.resolve({ ...DETAIL, ...REQUESTS[1] }));
        const user = userEvent.setup();
        mount();
        await gotoQueue(user);
        const group = await screen.findByRole('group', { name: 'Filter by assignment' });
        await user.click(within(group).getByRole('button', { name: /My Departments/ }));
        await user.click(await screen.findByRole('button', { name: /Pothole/ }));
        await user.click(await screen.findByRole('button', { name: /Streetlight Out/ }));
        await screen.findAllByText(/SR-002/);
        const { act } = await import('@testing-library/react');
        await act(async () => { releaseA({ ...DETAIL }); });
        console.log('title after both resolved:', document.title, '| hash:', window.location.hash);
        expect(document.title).toMatch(/SR-002/);
    });
});
