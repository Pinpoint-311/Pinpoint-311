import { afterEach, describe, expect, it } from 'vitest';

import { createGoogleGeocoder } from './geocoder';

/**
 * A key that permits Places but not the Geocoding service is common (the
 * Mercer demo key is one). Picking a suggestion must still land where the
 * suggestion said, not wherever another town has a street of the same name.
 */
const latLng = (lat: number, lng: number) => ({ lat: () => lat, lng: () => lng });

function stubGoogle(place: Record<string, unknown> | null) {
    (window as any).google = {
        maps: {
            Geocoder: class {
                geocode(_req: unknown, cb: (r: unknown, s: string) => void) { cb(null, 'REQUEST_DENIED'); }
            },
            places: {
                Place: class {
                    location: unknown = null;
                    formattedAddress: string | undefined;
                    viewport: unknown = null;
                    constructor(public opts: { id: string }) {}
                    async fetchFields() {
                        if (!place) throw new Error('denied');
                        Object.assign(this, place);
                    }
                },
            },
        },
    };
}

afterEach(() => { delete (window as any).google; });

describe('google resolveSuggestion', () => {
    it('asks Places for the picked place when the Geocoding service is refused', async () => {
        stubGoogle({ location: latLng(40.3291, -74.7922), formattedAddress: '30 N Main St, Pennington, NJ 08534, USA' });
        const result = await createGoogleGeocoder().resolveSuggestion!({
            id: 'ChIJM6P3', label: '30 N Main St', secondaryLabel: 'Pennington, NJ 08534, USA',
        });
        expect(result).toEqual({
            formattedAddress: '30 N Main St, Pennington, NJ 08534, USA',
            position: { lat: 40.3291, lng: -74.7922 },
            viewport: null,
        });
    });

    it('returns nothing, rather than a guess, when Places refuses too', async () => {
        stubGoogle(null);
        await expect(createGoogleGeocoder().resolveSuggestion!({ id: 'x', label: '30 N Main St' })).resolves.toBeNull();
    });
});
