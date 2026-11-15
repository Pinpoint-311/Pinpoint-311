import { describe, it, expect, vi } from 'vitest';
import { render, fireEvent, act } from '@testing-library/react';
import { useState } from 'react';
import { Modal } from './Modal';

describe('Modal: nesting, scroll lock, focus return', () => {
    it('Escape closes only the top Modal', () => {
        const outer = vi.fn(); const inner = vi.fn();
        render(<><Modal isOpen onClose={outer} title="Outer"><p>o</p></Modal><Modal isOpen onClose={inner} title="Inner"><p>i</p></Modal></>);
        fireEvent.keyDown(document, { key: 'Escape' });
        console.log('outer closed:', outer.mock.calls.length, 'inner closed:', inner.mock.calls.length);
        expect(outer).not.toHaveBeenCalled();
    });
    it('closing an inner Modal keeps body scroll locked for the outer one', () => {
        function Two() {
            const [inner, setInner] = useState(true);
            return <><Modal isOpen onClose={() => {}} title="Outer"><button onClick={() => setInner(false)}>close inner</button></Modal><Modal isOpen={inner} onClose={() => setInner(false)} title="Inner"><p>i</p></Modal></>;
        }
        const r = render(<Two />);
        expect(document.body.style.overflow).toBe('hidden');
        act(() => { r.getByText('close inner').click(); });
        expect(document.body.style.overflow).toBe('hidden');
    });
    it('a Modal mounted closed leaves focus where it is', () => {
        function Page() {
            const ref = { current: null as HTMLButtonElement | null };
            return <><input data-testid="field" autoFocus /><button ref={(el) => { ref.current = el; }}>trigger</button><Modal isOpen={false} onClose={() => {}} title="X" triggerRef={ref as any}><p/></Modal></>;
        }
        const r = render(<Page />);
        console.log('active after mount:', document.activeElement?.textContent || document.activeElement?.tagName);
        expect(document.activeElement).toBe(r.getByTestId('field'));
    });
});
