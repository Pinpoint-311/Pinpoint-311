// @vitest-environment jsdom
import { describe, it, expect, beforeEach } from 'vitest';
import { redirectPopup } from './RedirectStatsPanel';
import { preferredBaseMap, rememberBaseMap } from '../maps';

describe('a redirect pin, clicked', () => {
    it('says everything recorded about that redirect', () => {
        const text = redirectPopup({
            lat: 39.7, lng: -74.27, agency: 'NJ Dept. of Transportation', road: 'Route 72', service: 'Pothole',
            kind: 'road_based', contacted: true, when: '2026-10-19T14:05:00Z', ended_by: 'left', contact_kind: 'phone',
        }, '#fbbf24').textContent || '';
        expect(text.split('Route 72').length - 1).toBe(1);      // the heading, not repeated
        for (const part of ['NJ Dept. of Transportation', 'Route 72', 'Pothole', 'Contacted', 'Yes, by phone',
            'Left the page', 'This road belongs to this agency', 'nothing about the resident is kept']) {
            expect(text).toContain(part);
        }
    });

    it('reads right for a whole category nobody followed up', () => {
        const text = redirectPopup({
            lat: 39.7, lng: -74.27, agency: 'Stafford MUA', road: null, service: 'Water and Sewer',
            kind: 'category', contacted: false, when: null, ended_by: 'back', contact_kind: null,
        }, '#2dd4bf').textContent || '';
        expect(text).toContain('Not contacted');
        expect(text).toContain('The whole category is handled by this agency');
        expect(text).toContain('Went back to choose again');
        expect(text).not.toContain('Road');
    });
});

describe('the map type is shared between maps', () => {
    beforeEach(() => localStorage.clear());
    it('starts on satellite with labels and remembers a change', () => {
        expect(preferredBaseMap()).toBe('hybrid');
        rememberBaseMap('roadmap');
        expect(preferredBaseMap()).toBe('roadmap');
        rememberBaseMap('nonsense' as never);
        expect(preferredBaseMap()).toBe('roadmap');
    });
});
