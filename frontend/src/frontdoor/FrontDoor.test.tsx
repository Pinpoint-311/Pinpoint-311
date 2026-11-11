// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

/**
 * The county front door, end to end against a fake hub: a pin in a member
 * town files a report; a pin in a non-member town is turned away with its
 * contacts; a state road redirects; a town's own 409 shows its redirect.
 */

const { api } = vi.hoisted(() => ({
    api: { getMapsConfig: vi.fn().mockResolvedValue({ map_provider: 'esri', map_provider_missing: ['apiKey'] }), screenPhoto: vi.fn() },
}));
vi.mock('../services/api', () => ({ api, default: api }));
// The map itself is the town portal's and is tested there; here a "pin" is a button.
vi.mock('../components/LocationPicker', () => ({
    default: ({ onChange }: { onChange: (p: { address: string; lat: number; lng: number }) => void }) => (
        <button type="button" onClick={() => onChange({ address: '1 Main St', lat: 40.18, lng: -74.98 })}>drop pin</button>
    ),
}));
vi.mock('../components/StaffDashboardMap', () => ({ default: () => null }));

import { AccessibilityProvider } from '../context/AccessibilityContext';
import FrontDoor, { viewFor } from './FrontDoor';

const CONFIG = {
    county: {
        name: 'Lakemoor County', short_name: 'Lakemoor', bbox: [-75.02, 40.08, -74.78, 40.32], center: [40.2, -74.9],
        zoom: 12, demo_banner: 'Demonstration site.', languages: ['en', 'es'],
    },
    members: [
        { id: 'lakemoor', display_name: 'Lakemoor County', color: '#f59e0b', public_url: 'https://lakemoor.example.org', phone: '555-0100', is_county: true },
        { id: 'alder', display_name: 'Alder Township', color: '#22c55e', public_url: 'https://alder.example.org', phone: '555-0101', is_county: false },
    ],
    strings: {}, overview_days: 90,
    limits: { description_min: 10, description_max: 4000, photos_max: 3, photo_bytes_max: 2621440 },
};
const ALDER = CONFIG.members[1];
const SERVICES = [
    { service_code: 'trash', service_name: 'Missed trash', description: 'Bins not collected', attributes: [] },
    {
        service_code: 'pothole', service_name: 'Pothole', description: null, icon: 'Construction', attributes: [
            { code: 'q1', datatype: 'singlevaluelist', required: true, placeholder: '', label: 'How big?', values: [{ key: 'S', name: 'Small' }, { key: 'L', name: 'Large' }] },
        ],
    },
];

type Answer = { status: number; body: unknown };
let routes: Record<string, Answer | ((init?: RequestInit) => Answer)>;
let calls: { url: string; init?: RequestInit }[];

function hub(overrides: typeof routes = {}) {
    routes = {
        'GET /api/config': { status: 200, body: CONFIG },
        'GET /api/services/alder': { status: 200, body: { member: ALDER, services: SERVICES } },
        ...overrides,
    };
}

beforeEach(() => {
    localStorage.clear();
    window.history.replaceState(null, '', '/');
    window.scrollTo = vi.fn();
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({ matches: false, addEventListener: () => { }, removeEventListener: () => { } });
    }
    calls = [];
    hub();
    globalThis.fetch = vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, init });
        const key = `${init?.method || 'GET'} ${url.split('?')[0]}`;
        const r = routes[key];
        const a = typeof r === 'function' ? r(init) : r || { status: 404, body: { error: 'not_found' } };
        return { ok: a.status < 400, status: a.status, json: async () => a.body } as Response;
    }) as any;
});

// jsdom has no PointerEvent; framer-motion's keyboard press fires one.
if (typeof window.PointerEvent === 'undefined') {
    (window as unknown as { PointerEvent: unknown }).PointerEvent = class PointerEvent extends MouseEvent { };
}

afterEach(() => cleanup());

const mount = () => render(<AccessibilityProvider><FrontDoor path="/" /></AccessibilityProvider>);

async function dropPinIn(resolve: unknown) {
    hub({ ...routes, 'GET /api/resolve': { status: 200, body: resolve } });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'drop pin' }));
    return user;
}

const MEMBER_HERE = { status: 'member', municipality: 'Alder Township', road: null, road_offer: null, member: ALDER };

describe('front door', () => {
    it('picks the view from the path', () => {
        expect(viewFor('/')).toBe('report');
        expect(viewFor('/find')).toBe('find');
        expect(viewFor('/county/')).toBe('county');
    });

    it('member town: names the town, shows its categories, files and links to its tracker', async () => {
        const user = await dropPinIn(MEMBER_HERE);
        expect(await screen.findByText('Alder Township will handle this.')).toBeTruthy();
        expect(screen.getByRole('note').textContent).toBe('Demonstration site.');
        expect(screen.getByText(/Non-Emergency Only/)).toBeTruthy();

        await user.click(screen.getByRole('button', { name: /Continue/ }));
        hub({
            ...routes,
            'POST /api/route': { status: 200, body: { action: 'file', member: ALDER, service_code: 'trash', service: SERVICES[0], changed: false, reason: 'local', road: null } },
            'POST /api/submit': { status: 201, body: { outcome: 'filed', service_request_id: 'REQ-20261110-ALDE0001', member: ALDER, track_url: 'https://alder.example.org/#track/REQ-20261110-ALDE0001', notice: null } },
        });
        await user.click(await screen.findByRole('button', { name: /Missed trash/ }));
        expect(await screen.findByRole('heading', { level: 1, name: 'Missed trash' })).toBeTruthy();

        await user.type(screen.getByLabelText(/Describe the problem/), 'Bins were not collected.');
        await user.click(screen.getByRole('button', { name: /Send report/ }));

        expect(await screen.findByRole('heading', { level: 1, name: 'Report sent' })).toBeTruthy();
        expect(screen.getByText('REQ-20261110-ALDE0001')).toBeTruthy();
        const track = screen.getByRole('link', { name: /Track it on Alder Township's site/ });
        expect(track.getAttribute('href')).toBe('https://alder.example.org/#track/REQ-20261110-ALDE0001');

        const sent = JSON.parse(String(calls.find((c) => c.url === '/api/submit')!.init!.body));
        expect(sent).toMatchObject({ member: 'alder', service_code: 'trash', target_member: 'alder', lat: 40.18, lng: -74.98, language: 'en', photos: [] });
    });

    it('non-member town: blocked, with its contacts, and no way to continue', async () => {
        await dropPinIn({
            status: 'non_member', municipality: 'Cedar Ridge Township', road: null, road_offer: null,
            non_member: { display_name: 'Cedar Ridge Township', phone: '555-0103', tool_url: 'https://cedarridge.example.org/requests', note: 'Weekdays only.' },
        });
        expect(await screen.findByText('Cedar Ridge Township handles this')).toBeTruthy();
        expect(screen.getByText('Report this to another agency')).toBeTruthy();
        expect(screen.getByRole('link', { name: /555-0103/ }).getAttribute('href')).toBe('tel:5550103');
        expect(screen.getByRole('link', { name: /cedarridge/ }).getAttribute('href')).toBe('https://cedarridge.example.org/requests');
        expect(screen.queryByRole('button', { name: /Continue/ })).toBeNull();
    });

    it('state road: the category is redirected to the agency, nothing filed', async () => {
        const user = await dropPinIn(MEMBER_HERE);
        await user.click(await screen.findByRole('button', { name: /Continue/ }));
        hub({
            ...routes,
            'POST /api/route': {
                status: 200, body: {
                    action: 'agency', reason: 'road_owner', road: { name: 'State Highway 29', owner_code: 'S', distance_m: 8 },
                    agency: { id: 'state_dot', name: 'State Department of Transportation', phone: '555-0199', url: 'https://dot.example.gov/report', note: null },
                },
            },
        });
        await user.click(await screen.findByRole('button', { name: /Pothole/ }));
        expect(await screen.findByText('Pothole reports on State Highway 29 are handled by State Department of Transportation')).toBeTruthy();
        expect(screen.getByRole('link', { name: /dot\.example\.gov/ }).getAttribute('href')).toBe('https://dot.example.gov/report');
        expect(calls.some((c) => c.url === '/api/submit')).toBe(false);
    });

    it("a town's own redirect (409) shows the redirect notice, and questions go as Open311 keys", async () => {
        const user = await dropPinIn(MEMBER_HERE);
        await user.click(await screen.findByRole('button', { name: /Continue/ }));
        hub({
            ...routes,
            'POST /api/route': { status: 200, body: { action: 'file', member: ALDER, service_code: 'pothole', service: SERVICES[1], changed: false, reason: 'local', road: null } },
            'POST /api/submit': {
                status: 409, body: {
                    outcome: 'redirected', member: ALDER, jurisdiction: 'Turnpike Authority', road: 'Turnpike', message: 'Call the Turnpike.',
                    contacts: [{ name: 'Turnpike Authority', phone: '555-0198', email: null, url: null }],
                },
            },
        });
        await user.click(await screen.findByRole('button', { name: /Pothole/ }));
        await screen.findByRole('heading', { level: 1, name: 'Pothole' });
        await user.type(screen.getByLabelText(/Describe the problem/), 'A deep pothole by the school.');
        await user.click(screen.getByRole('button', { name: /Send report/ }));
        // The required question stops it first, in the error summary.
        expect(await screen.findByRole('link', { name: /How big\?: This question is required/ })).toBeTruthy();
        expect(calls.some((c) => c.url === '/api/submit')).toBe(false);

        await user.click(within(screen.getByRole('group', { name: /How big/ })).getByLabelText('Large'));
        await user.click(screen.getByRole('button', { name: /Send report/ }));
        expect(await screen.findByText('Pothole reports on Turnpike are handled by Turnpike Authority')).toBeTruthy();
        expect(screen.getByText('Call the Turnpike.')).toBeTruthy();
        const sent = JSON.parse(String(calls.find((c) => c.url === '/api/submit')!.init!.body));
        expect(sent.attributes).toEqual({ q1: 'L' });
    });
});

describe('blocked town message', () => {
    it('keeps the title and a label-style note apart', async () => {
        const { blockedMessage } = await import('./ReportFlow');
        const t = ((key: string, vars?: Record<string, string>) => ({
            blocked_title: `${vars?.town} isn't part of this service yet`,
            blocked_contact: `Contact: ${vars?.note}.`,
        } as Record<string, string>)[key]) as never;
        expect(blockedMessage(t, 'Pennington Borough', 'Borough Hall'))
            .toBe("Pennington Borough isn't part of this service yet. Contact: Borough Hall.");
        expect(blockedMessage(t, 'East Windsor', 'The building is closed; call first.'))
            .toBe("East Windsor isn't part of this service yet. The building is closed; call first.");
        expect(blockedMessage(t, 'Hopewell', null)).toBe("Hopewell isn't part of this service yet.");
    });
});
