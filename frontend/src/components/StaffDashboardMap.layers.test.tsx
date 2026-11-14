// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { AccessibilityProvider } from '../context/AccessibilityContext';

/**
 * A parcel or zone layer is in mapLayers with no shapes, and again in the
 * outline layers fetched per viewport. The legend listed it in both, so
 * "Stafford Tax GIS" showed twice and its first checkbox did nothing.
 */

const fakeMap = {
    createPopup: () => ({ setContent: vi.fn(), openAt: vi.fn(), close: vi.fn() }),
    createMarkerLayer: () => ({ setMarkers: () => [], addMarker: vi.fn(), clear: vi.fn() }),
    on: vi.fn(),
    addGeoJsonLayer: () => ({ remove: vi.fn() }),
    fitBounds: vi.fn(),
    setCenter: vi.fn(),
    destroy: vi.fn(),
};

vi.mock('../maps', async () => {
    const actual = await vi.importActual<any>('../maps');
    return { ...actual, hasMapCredential: () => true, createMap: vi.fn(async () => fakeMap) };
});
vi.mock('../context/TranslationContext', () => ({ useTranslation: () => ({ language: 'en' }) }));
vi.mock('./useContextLayerOutlines', () => ({
    useContextLayerOutlines: () => ({
        layers: [{ id: 13, name: 'Stafford Tax GIS', stroke_color: '#334155' }],
        visible: { 13: true },
        setVisible: vi.fn(),
        status: { 13: 'zoom_in' },
    }),
}));

import StaffDashboardMap from './StaffDashboardMap';

beforeEach(() => {
    if (!window.matchMedia) {
        (window as any).matchMedia = () => ({ matches: false, addEventListener() { }, removeEventListener() { }, addListener() { }, removeListener() { } });
    }
});

describe('map layers legend', () => {
    it('lists an outline layer once, with its zoom hint', async () => {
        render(
            <AccessibilityProvider>
                <StaffDashboardMap
                    config={{ provider: 'google', apiKey: 'k' } as any}
                    requests={[]}
                    services={[]}
                    departments={[]}
                    users={[]}
                    operationalFilters
                    mapLayers={[
                        { id: 10, name: 'Demo — Fire Hydrants', fill_color: '#f00', stroke_color: '#900', geojson: null } as any,
                        { id: 13, name: 'Stafford Tax GIS', fill_color: '#ccc', stroke_color: '#333', geojson: null } as any,
                    ]}
                    onRequestSelect={vi.fn()}
                />
            </AccessibilityProvider>,
        );
        const heading = await screen.findByText('Map Layers');
        if (!screen.queryByText('Show All')) fireEvent.click(heading);
        expect(await screen.findByText('Demo — Fire Hydrants')).toBeTruthy();
        expect(screen.getAllByText('Stafford Tax GIS')).toHaveLength(1);
        expect(screen.getByText('Zoom in to see outlines')).toBeTruthy();
    });
});
