// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest';
import { withViewTransition } from './viewTransition';

const doc = document as any;
// jsdom has no matchMedia; each test installs the answer it needs.
const motion = (reduce: boolean) => {
    (window as any).matchMedia = (q: string) =>
        ({ matches: reduce && q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} });
};

afterEach(() => { delete doc.startViewTransition; delete (window as any).matchMedia; });

describe('screen changes', () => {
    it('just happen where the browser has no View Transitions', () => {
        const update = vi.fn();
        withViewTransition(update);
        expect(update).toHaveBeenCalledOnce();
    });

    it('run inside a View Transition where there is one', () => {
        motion(false);
        const update = vi.fn();
        doc.startViewTransition = vi.fn((cb: () => void) => cb());
        withViewTransition(update);
        expect(doc.startViewTransition).toHaveBeenCalledOnce();
        expect(update).toHaveBeenCalledOnce();
    });

    it('never animate for someone who asked for reduced motion', () => {
        motion(true);
        const update = vi.fn();
        doc.startViewTransition = vi.fn();
        withViewTransition(update);
        expect(doc.startViewTransition).not.toHaveBeenCalled();
        expect(update).toHaveBeenCalledOnce();
    });

    it('still change if the transition itself throws', () => {
        motion(false);
        const update = vi.fn();
        doc.startViewTransition = vi.fn(() => { throw new Error('InvalidStateError'); });
        withViewTransition(update);
        expect(update).toHaveBeenCalledOnce();
    });
});
