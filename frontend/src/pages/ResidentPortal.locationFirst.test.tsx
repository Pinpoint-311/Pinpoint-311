// @vitest-environment jsdom
import type React from 'react';
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render as rtlRender, screen, cleanup, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

/**
 * Location-first mode: the portal a regional front door (hub/) serves, where
 * the resident picks the spot before the problem. Off everywhere else -- the
 * last block checks a town's portal does none of this.
 */

const SPOTS = {
    hamilton: { address: '1 Main St, Hamilton', lat: 40.21, lng: -74.68 },
    ewing: { address: '2 Elm St, Ewing', lat: 40.27, lng: -74.8 },
    pennington: { address: '3 Oak St, Pennington', lat: 40.33, lng: -74.79 },
    outside: { address: 'Far away', lat: 39.0, lng: -75.5 },
} as const;

const { state, api } = vi.hoisted(() => {
    const svc = (id: number, code: string, name: string, extra: object = {}) => ({
        id, service_code: code, service_name: name, description: `${name} description`, icon: 'Circle',
        is_active: true, display_order: id, departments: [], location_mode: 'required',
        routing_mode: 'road_based', routing_config: {}, ...extra,
    });
    const lists: Record<string, any[]> = {
        hamilton: [svc(1, 'POTHOLE', 'Pothole'), svc(2, 'STREETLIGHT', 'Streetlight out'), svc(3, 'PARK', 'County park')],
        ewing: [svc(1, 'TRASH', 'Missed trash'), svc(2, 'PARK', 'County park')],
        pennington: [svc(1, 'POTHOLE', 'Pothole on a county road'), svc(2, 'PARK', 'County park')],
        outside: [],
    };
    const resolutions: Record<string, any> = {
        hamilton: { status: 'member', key: 'member:Hamilton Township', notice: null,
            place: { id: 'hamilton', name: 'Hamilton Township', color: '#1d4ed8', seal_url: null } },
        ewing: { status: 'member', key: 'member:Ewing Township', notice: null,
            place: { id: 'ewing', name: 'Ewing Township', color: '#047857', seal_url: '/brand/seal/ewing' } },
        pennington: { status: 'non_member', key: 'non_member:Pennington Borough',
            place: { id: null, name: 'Pennington Borough', color: null, seal_url: null },
            notice: { jurisdiction: 'Pennington Borough', message: 'Call borough hall for town services.',
                message_is_default: false,
                contacts: [{ name: 'Pennington Borough', phone: '609-737-0276', url: 'https://pennington.example', email: null }] } },
        outside: { status: 'outside', key: 'outside:', place: null, notice: null },
    };
    const which = (lat: number) =>
        lat === 40.21 ? 'hamilton' : lat === 40.27 ? 'ewing' : lat === 40.33 ? 'pennington' : 'outside';
    const state = {
        settings: { township_name: 'Mercer County', location_first: true } as any,
        pickerProps: [] as any[],
    };
    const api = {
        getServices: vi.fn(async (near?: { lat: number; lng: number }) => (near ? lists[which(near.lat)] : [])),
        resolveLocation: vi.fn(async (lat: number) => resolutions[which(lat)]),
        getMapsConfig: vi.fn(async () => ({
            map_provider: 'google', map_credentials: { apiKey: 'k' }, map_provider_missing: [],
            township_boundary: { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [] } },
            region_outlines: [{ id: 'hamilton', name: 'Hamilton Township', color: '#1d4ed8', geojson: {} },
                { id: 'ewing', name: 'Ewing Township', color: '#047857', geojson: {} }],
        })),
        getMapLayers: vi.fn(async () => []),
        getPublicRequests: vi.fn(async () => []),
        roadCheck: vi.fn(async () => ({ blocked: false, detected_road: null })),
        createRequest: vi.fn(async () => ({
            service_request_id: 'REQ-20261111-ABCD1234', handled_by: { id: 'county', name: 'Mercer County' },
        })),
        reportRedirectVisitEnd: vi.fn(),
    };
    return { state, api };
});

vi.mock('../services/api', () => ({ api, default: api }));
vi.mock('../components/StaffDashboardMap', () => ({ default: () => null }));
vi.mock('../components/TrackRequests', () => ({ default: () => <div data-testid="tracker">tracker</div> }));
/* The real picker needs a map SDK. This one records its props and offers one
 * button per known spot, standing in for a search result or a tap. The form's
 * picker is told apart by its outlineCategory. */
vi.mock('../components/LocationPicker', () => ({
    default: (props: any) => {
        state.pickerProps.push(props);
        const where = props.outlineCategory ? 'form' : 'home';
        return (
            <div data-testid={`${where}-picker`}>
                {(['hamilton', 'ewing', 'pennington', 'outside'] as const).map((k) => (
                    <button key={k} type="button" onClick={() => props.onChange({
                        hamilton: { address: '1 Main St, Hamilton', lat: 40.21, lng: -74.68 },
                        ewing: { address: '2 Elm St, Ewing', lat: 40.27, lng: -74.8 },
                        pennington: { address: '3 Oak St, Pennington', lat: 40.33, lng: -74.79 },
                        outside: { address: 'Far away', lat: 39.0, lng: -75.5 },
                    }[k])}>{`${where} pin ${k}`}</button>
                ))}
            </div>
        );
    },
}));
vi.mock('../context/SettingsContext', () => ({
    useSettings: () => ({ settings: state.settings, isLoading: false, refreshSettings: () => { } }),
}));
vi.mock('../context/TranslationContext', () => ({
    useTranslation: () => ({ language: 'en', setLanguage: () => { } }),
}));

import { MemoryRouter } from 'react-router-dom';
import { AccessibilityProvider } from '../context/AccessibilityContext';
import ResidentPortal from './ResidentPortal';

const render = (ui: React.ReactElement) =>
    rtlRender(ui, {
        wrapper: ({ children }) => (
            <MemoryRouter>
                <AccessibilityProvider>{children}</AccessibilityProvider>
            </MemoryRouter>
        ),
    });

if (typeof window.PointerEvent === 'undefined') {
    (window as any).PointerEvent = class PointerEvent extends MouseEvent { };
}

beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem('disclaimer_acknowledged_v1', 'true');
    window.history.replaceState(null, '', '/');
    window.scrollTo = vi.fn();
    Element.prototype.scrollIntoView = vi.fn();
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({ matches: false, addEventListener: () => { }, removeEventListener: () => { } });
    }
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { cb(0); return 0; });
    vi.stubGlobal('cancelAnimationFrame', () => { });
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) }) as any;
    state.settings = { township_name: 'Mercer County', location_first: true };
    state.pickerProps = [];
    Object.values(api).forEach((fn) => (fn as any).mockClear?.());
});

afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
});

type User = ReturnType<typeof userEvent.setup>;

const pinAt = async (user: User, where: keyof typeof SPOTS, picker: 'home' | 'form' = 'home') => {
    await user.click(await screen.findByRole('button', { name: `${picker} pin ${where}` }));
};

describe('location-first home', () => {
    it('asks where first, in place of the category grid, with the county and town outlines', async () => {
        render(<ResidentPortal />);
        expect(await screen.findByRole('heading', { level: 1, name: 'How can we help?' })).toBeTruthy();
        expect(screen.getByRole('heading', { name: 'Where is the problem?' })).toBeTruthy();
        // Nothing to search until there is a spot.
        expect(screen.queryByLabelText('Search services...')).toBeNull();
        expect(screen.getByRole('button', { name: /Track Requests/ })).toBeTruthy();
        await screen.findByTestId('home-picker');
        // No problems before there is a spot, and no staff side.
        expect(screen.queryByRole('button', { name: /Pothole/ })).toBeNull();
        expect(screen.queryByRole('link', { name: 'Staff Login' })).toBeNull();
        const props = state.pickerProps.filter((p) => !p.outlineCategory).slice(-1)[0];
        expect(props.regionOutlines.map((r: any) => r.name)).toEqual(['Hamilton Township', 'Ewing Township']);
        expect(props.townshipBoundary).toMatchObject({ type: 'Feature' });
        // The spot-less list is never asked for.
        expect(api.getServices).not.toHaveBeenCalledWith();
    });

    it('a pin shows the town it falls within, then that spot\'s problems', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'hamilton');
        const card = await screen.findByTestId('within-town-card');
        expect(within(card).getByText('This falls within')).toBeTruthy();
        expect(within(card).getByRole('heading', { name: 'Hamilton Township' })).toBeTruthy();
        expect(api.resolveLocation).toHaveBeenCalledWith(40.21, -74.68);
        expect(api.getServices).toHaveBeenCalledWith({ lat: 40.21, lng: -74.68 });
        expect(await screen.findByRole('button', { name: /Streetlight out/ })).toBeTruthy();
        expect(screen.getByRole('button', { name: /County park/ })).toBeTruthy();
        // The same search filters the spot's list.
        await user.type(screen.getByLabelText('Search services...'), 'street');
        expect(screen.queryByRole('button', { name: /^Pothole/ })).toBeNull();
        expect(screen.getByRole('button', { name: /Streetlight out/ })).toBeTruthy();
    });

    it('a seal is shown when the town has one', async () => {
        const user = userEvent.setup();
        const { container } = render(<ResidentPortal />);
        await pinAt(user, 'ewing');
        await screen.findByTestId('within-town-card');
        expect(container.querySelector('img[src="/brand/seal/ewing"]')).toBeTruthy();
    });

    it('a town outside the service shows its contacts and still offers the county\'s problems', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'pennington');
        expect(await screen.findByText(/Pennington Borough handles this/)).toBeTruthy();
        expect(screen.getByText('Call borough hall for town services.')).toBeTruthy();
        expect(screen.getByRole('link', { name: /609-737-0276/ }).getAttribute('href')).toBe('tel:6097370276');
        expect(screen.queryByTestId('within-town-card')).toBeNull();
        expect(screen.getByRole('heading', { name: 'You can still report these here' })).toBeTruthy();
        expect(screen.getByRole('button', { name: /Pothole on a county road/ })).toBeTruthy();
    });

    it('outside the county says so and offers nothing', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'outside');
        expect(await screen.findByText(/outside the area this service covers/)).toBeTruthy();
        expect(api.getServices).not.toHaveBeenCalled();
        expect(screen.queryByRole('button', { name: /Pothole/ })).toBeNull();
    });
});

describe('location-first report', () => {
    it('the form starts at the spot, checks it, and files through the same call', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'hamilton');
        await user.click(await screen.findByRole('button', { name: /^Pothole/ }));
        await screen.findByRole('heading', { level: 1, name: 'Pothole' });
        const formPicker = state.pickerProps.filter((p) => p.outlineCategory).slice(-1)[0];
        expect(formPicker.value).toEqual({ address: '1 Main St, Hamilton', lat: 40.21, lng: -74.68 });
        expect(formPicker.regionOutlines).toHaveLength(2);
        await waitFor(() => expect(api.roadCheck).toHaveBeenCalledWith('POTHOLE', 40.21, -74.68));

        await user.type(screen.getByLabelText(/Description/), 'Deep pothole by the school');
        await user.type(screen.getByLabelText(/^Email/), 'resident@example.com');
        await user.click(screen.getByRole('button', { name: /Submit Request/ }));
        await screen.findByRole('heading', { level: 1, name: 'Request submitted' });
        expect(api.createRequest).toHaveBeenCalledTimes(1);
        const sent = (api.createRequest.mock.calls[0] as any[])[0];
        expect(sent).toMatchObject({ service_code: 'POTHOLE', lat: 40.21, long: -74.68,
            address: '1 Main St, Hamilton', description: 'Deep pothole by the school' });
        // Who has it, for information.
        expect(screen.getByText(/Mercer County has your report/)).toBeTruthy();
    });

    it('moving the pin into another town sends the resident back to choose again, keeping what they typed', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'hamilton');
        await user.click(await screen.findByRole('button', { name: /^Pothole/ }));
        await screen.findByRole('heading', { level: 1, name: 'Pothole' });
        await user.type(screen.getByLabelText(/Description/), 'Something is broken here');

        await pinAt(user, 'ewing', 'form');
        expect(await screen.findByText('That spot is in Ewing Township. Choose the problem again for this spot.'))
            .toBeTruthy();
        expect(within(await screen.findByTestId('within-town-card'))
            .getByRole('heading', { name: 'Ewing Township' })).toBeTruthy();
        expect(screen.queryByRole('button', { name: /^Pothole/ })).toBeNull();

        await user.click(screen.getByRole('button', { name: /Missed trash/ }));
        await screen.findByRole('heading', { level: 1, name: 'Missed trash' });
        expect((screen.getByLabelText(/Description/) as HTMLTextAreaElement).value).toBe('Something is broken here');
        const formPicker = state.pickerProps.filter((p) => p.outlineCategory).slice(-1)[0];
        expect(formPicker.value).toMatchObject({ lat: 40.27, lng: -74.8 });
    });

    it('moving the pin within the same town keeps the form', async () => {
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'hamilton');
        await user.click(await screen.findByRole('button', { name: /^Pothole/ }));
        await screen.findByRole('heading', { level: 1, name: 'Pothole' });
        await pinAt(user, 'hamilton', 'form');
        await waitFor(() => expect(api.resolveLocation).toHaveBeenCalledTimes(2));
        expect(screen.getByRole('heading', { level: 1, name: 'Pothole' })).toBeTruthy();
        expect(screen.queryByText(/Choose the problem again/)).toBeNull();
    });

    it('a refusal from the front door is shown as it was given', async () => {
        api.createRequest.mockRejectedValueOnce(new Error("That problem isn't offered at this spot. Choose it again."));
        const user = userEvent.setup();
        render(<ResidentPortal />);
        await pinAt(user, 'hamilton');
        await user.click(await screen.findByRole('button', { name: /^Pothole/ }));
        await user.type(await screen.findByLabelText(/Description/), 'Deep pothole by the school');
        await user.type(screen.getByLabelText(/^Email/), 'resident@example.com');
        await user.click(screen.getByRole('button', { name: /Submit Request/ }));
        expect(await screen.findByText("That problem isn't offered at this spot. Choose it again.")).toBeTruthy();
    });
});

describe('a town portal (mode off)', () => {
    it('loads its one list, shows Staff Login and never looks up a spot', async () => {
        state.settings = { township_name: 'Testville' };
        render(<ResidentPortal />);
        await screen.findByRole('heading', { level: 1, name: 'How can we help?' });
        await waitFor(() => expect(api.getServices).toHaveBeenCalledWith());
        expect(screen.getByRole('link', { name: 'Staff Login' })).toBeTruthy();
        expect(screen.queryByRole('heading', { name: 'Where is the problem?' })).toBeNull();
        expect(screen.getByText(/Select a category below to get started/)).toBeTruthy();
        expect(api.resolveLocation).not.toHaveBeenCalled();
    });
});
