// @vitest-environment jsdom
import { describe, it, expect, beforeEach } from 'vitest';
import { redirectPopup } from './RedirectStatsPanel';
import { preferredBaseMap, rememberBaseMap } from '../maps';

describe('a redirect pin, clicked', () => {
    it("follows the staff map's popup: when, status pill, category, sentence, pin line", () => {
        const root = redirectPopup({
            lat: 39.7, lng: -74.27, agency: 'NJ Dept. of Transportation', road: 'Route 72', service: 'Pothole',
            kind: 'road_based', contacted: true, when: '2026-10-19T14:05:00Z', ended_by: 'left', contact_kind: 'phone',
        });
        const [header, title, sentence, pin] = Array.from(root.children) as HTMLElement[];
        expect(header.children[0].getAttribute('style')).toContain('monospace');
        expect(header.children[1].textContent).toBe('Contacted');
        expect(title.tagName).toBe('H3');
        expect(title.textContent).toBe('Pothole');
        expect(sentence.textContent).toBe('Sent to NJ Dept. of Transportation, which looks after this road. Contacted them by phone.');
        expect(pin.textContent).toContain('Route 72');
        expect(root.querySelector('button')).toBeNull();          // nothing to open
    });

    it('reads right for a whole category nobody followed up', () => {
        const root = redirectPopup({
            lat: 39.7, lng: -74.27, agency: 'Stafford MUA', road: null, service: 'Water and Sewer',
            kind: 'category', contacted: false, when: null, ended_by: 'back', contact_kind: null,
        });
        expect(root.textContent).toContain('Not contacted');
        expect(root.textContent).toContain("Sent to Stafford MUA, which handles all of these reports. Didn't contact them; went back to choose again.");
        expect(root.children.length).toBe(3);                     // no pin line without a road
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
