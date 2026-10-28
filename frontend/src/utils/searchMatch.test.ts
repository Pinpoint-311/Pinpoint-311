import { describe, it, expect } from 'vitest';
import { matchesSearch } from './searchMatch';

const r = ['REQ-20261020-FF3C6BCD', 'Pothole', '17 Slayback Dr, West Windsor Township, NJ 08550, USA', 'Deep hole by the curb'];

describe('request search', () => {
    it('finds an address typed the long way when it is stored the short way', () => {
        expect(matchesSearch('17 Slayback Drive', r)).toBe(true);
        expect(matchesSearch('slayback dr.', r)).toBe(true);
        expect(matchesSearch('219 varsity avenue', ['219 Varsity Ave, Princeton, NJ'])).toBe(true);
        expect(matchesSearch('Route 9', ['US-9 North, Rte 9'])).toBe(true);
    });

    it('takes the words in any order, and commas or not', () => {
        expect(matchesSearch('slayback 17', r)).toBe(true);
        expect(matchesSearch('west windsor twp', r)).toBe(true);
        expect(matchesSearch('Slayback Dr West Windsor', r)).toBe(true);
    });

    it('matches while the last word is still being typed', () => {
        expect(matchesSearch('Slayback Dri', r)).toBe(true);
        expect(matchesSearch('Slay', r)).toBe(true);
    });

    it('still finds IDs, categories and descriptions', () => {
        expect(matchesSearch('REQ-20261020-FF3C', r)).toBe(true);
        expect(matchesSearch('ff3c6bcd', r)).toBe(true);
        expect(matchesSearch('pothole', r)).toBe(true);
        expect(matchesSearch('curb', r)).toBe(true);
    });

    it('does not match a different street or a word inside another', () => {
        expect(matchesSearch('19 Slayback Drive', r)).toBe(false);
        expect(matchesSearch('Slayback Court', r)).toBe(false);
        expect(matchesSearch('st', ['West Windsor'])).toBe(false);
    });

    it('treats an empty search as matching everything', () => {
        expect(matchesSearch('  ', r)).toBe(true);
    });
});
