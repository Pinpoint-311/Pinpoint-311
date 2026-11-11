// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, cleanup, waitFor } from '@testing-library/react';

/**
 * A pin that is already placed when the map appears (a restored draft, or a
 * spot chosen before the form, as on a county front door) keeps the view on
 * the pin. Fitting the whole boundary instead left the pin a speck on a map
 * of the county.
 */

const fake = vi.hoisted(() => {
    const stub: any = new Proxy(function () { /* noop */ }, {
        get: (_t, key) => (key === 'then' ? undefined : stub),
        apply: () => stub,
    });
    const map = new Proxy({
        getBounds: () => ({ north: 40.4, south: 40.1, east: -74.4, west: -74.9 }),
        getZoom: () => 11,
        on: () => () => { /* off */ },
        fitBounds: vi.fn(),
        setCenter: vi.fn(),
        setZoom: vi.fn(),
        destroy: () => { /* gone */ },
    } as Record<string, unknown>, {
        get: (t, key) => (key in t ? t[key as string] : key === 'then' ? undefined : stub),
    });
    return { map };
});

vi.mock('../maps', async () => {
    const actual = await vi.importActual<any>('../maps');
    return {
        ...actual,
        hasMapCredential: () => true,
        createMap: vi.fn(async () => fake.map),
        createGeocoder: vi.fn(async () => null),
    };
});

const api = vi.hoisted(() => ({
    getMapLayers: vi.fn(async () => []),
    getPublicLayerOutlines: vi.fn(),
    geocodeAddress: vi.fn(async () => null),
    reverseGeocode: vi.fn(async () => null),
}));
vi.mock('../services/api', () => ({ api, default: api }));

import LocationPicker from './LocationPicker';

const county = {
    type: 'Feature', properties: {},
    geometry: { type: 'Polygon', coordinates: [[[-74.9, 40.1], [-74.4, 40.1], [-74.4, 40.4], [-74.9, 40.4], [-74.9, 40.1]]] },
};
const config = { provider: 'google', apiKey: 'k' } as any;

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('a pin placed before the map', () => {
    it('keeps the view on the pin instead of fitting the boundary', async () => {
        render(<LocationPicker config={config} onChange={() => {}} defaultZoom={17} townshipBoundary={county}
            value={{ address: '1 Main St', lat: 40.23, lng: -74.72 }} />);
        const maps = await import('../maps');
        await waitFor(() => expect(maps.createMap).toHaveBeenCalled());
        expect((maps.createMap as any).mock.calls[0][2]).toMatchObject({ center: { lat: 40.23, lng: -74.72 }, zoom: 17 });
        await new Promise(r => setTimeout(r, 300));
        expect(fake.map.fitBounds).not.toHaveBeenCalled();
    });

    it('still fits the boundary when nothing is placed', async () => {
        render(<LocationPicker config={config} onChange={() => {}} townshipBoundary={county} />);
        await waitFor(() => expect(fake.map.fitBounds).toHaveBeenCalled());
    });
});
