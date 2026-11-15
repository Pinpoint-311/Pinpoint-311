/**
 * Shared body scroll lock. Several things lock the page at once (a dialog over
 * the phone request overlay, a dialog over a dialog), so each lock is counted
 * and only the last release restores what `overflow` was before the first.
 */
let lockCount = 0;
let savedOverflow = '';

export function lockBodyScroll(): () => void {
    if (lockCount === 0) {
        savedOverflow = document.body.style.overflow;
        document.body.style.overflow = 'hidden';
    }
    lockCount += 1;
    let released = false;
    return () => {
        if (released) return;
        released = true;
        lockCount -= 1;
        if (lockCount === 0) document.body.style.overflow = savedOverflow;
    };
}
