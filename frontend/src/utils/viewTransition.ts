import { flushSync } from 'react-dom';

/**
 * Change screens with the browser's own View Transition: the old screen fades
 * out while the new one rises in, the way a native app moves between steps.
 * Safari 18 and Chrome have it (Interop 2026); elsewhere, and for anyone who
 * has asked their device for reduced motion, the change is simply instant --
 * exactly what happened before.
 *
 * `update` must be synchronous state changes. flushSync makes React apply them
 * inside the transition's callback, so the browser captures the real "after".
 * The site header carries its own view-transition-name (see index.css), so it
 * stays still while the page beneath it changes.
 */
export function withViewTransition(update: () => void): void {
    const doc = typeof document !== 'undefined'
        ? document as Document & { startViewTransition?: (cb: () => void) => unknown }
        : null;
    const reduced = typeof window !== 'undefined'
        && typeof window.matchMedia === 'function'
        && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!doc?.startViewTransition || reduced) {
        update();
        return;
    }
    try {
        doc.startViewTransition(() => flushSync(update));
    } catch {
        update();
    }
}
