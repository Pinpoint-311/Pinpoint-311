// @vitest-environment jsdom
import { describe, it, expect, beforeEach } from 'vitest';
import { applyFavicon, DEFAULT_FAVICON } from './SettingsContext';

const icon = () => document.head.querySelector<HTMLLinkElement>('link[rel="icon"]');
const touch = () => document.head.querySelector<HTMLLinkElement>('link[rel="apple-touch-icon"]');

describe("the town's uploaded favicon", () => {
    beforeEach(() => {
        document.head.innerHTML = `<link rel="icon" type="image/png" href="${DEFAULT_FAVICON}" />`
            + `<link rel="apple-touch-icon" href="${DEFAULT_FAVICON}" />`;
    });

    it('replaces the Pinpoint icon in the tab and on the home screen', () => {
        applyFavicon('/api/uploads/abc.png');
        expect(icon()?.getAttribute('href')).toBe('/api/uploads/abc.png');
        expect(touch()?.getAttribute('href')).toBe('/api/uploads/abc.png');
    });

    it('sets the type from the file, so an .ico or .svg is read as one', () => {
        applyFavicon('/api/uploads/town.ico');
        expect(icon()?.type).toBe('image/x-icon');
        applyFavicon('https://cdn.example.org/seal.svg');
        expect(icon()?.type).toBe('image/svg+xml');
    });

    it('falls back to the default when cleared or not a usable URL', () => {
        applyFavicon('/api/uploads/abc.png');
        applyFavicon('');
        expect(icon()?.getAttribute('href')).toBe(DEFAULT_FAVICON);
        for (const bad of ['javascript:alert(1)', '//evil.example/x.png', 'http://plain.example/x.png']) {
            applyFavicon(bad);
            expect(icon()?.getAttribute('href')).toBe(DEFAULT_FAVICON);
        }
    });

    it('creates the links when the page has none', () => {
        document.head.innerHTML = '';
        applyFavicon('/api/uploads/abc.png');
        expect(icon()?.getAttribute('href')).toBe('/api/uploads/abc.png');
        expect(touch()).not.toBeNull();
    });
});
