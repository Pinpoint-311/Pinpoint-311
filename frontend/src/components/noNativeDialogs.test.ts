import { describe, it, expect } from 'vitest';

/**
 * No native alert() or confirm() anywhere in the app.
 *
 * The browser's own dialogs block the page, ignore the theme, can't be
 * styled for danger or success, and some browsers let a person suppress them
 * for good, after which a destructive confirm() silently returns false. Every
 * prompt goes through useDialog() from DialogProvider instead.
 *
 * Source-reading, in the style of the other `?raw` tests: the frontend
 * tsconfig has no node types, and vite/client already declares this form.
 */
const sources = import.meta.glob(['../**/*.ts', '../**/*.tsx'], {
    query: '?raw',
    import: 'default',
    eager: true,
}) as Record<string, string>;

const NATIVE = /(^|[^.\w])(alert|confirm)\(|window\.(alert|confirm)\(/;

function isComment(line: string): boolean {
    const t = line.trim();
    return t.startsWith('//') || t.startsWith('*') || t.startsWith('/*');
}

describe('native browser dialogs', () => {
    const files = Object.entries(sources).filter(([path]) =>
        !/\.test\.tsx?$/.test(path) && !path.endsWith('/DialogProvider.tsx'));

    it('scans the app source', () => {
        expect(files.length).toBeGreaterThan(50);
        expect(files.some(([p]) => p.endsWith('/pages/AdminConsole.tsx'))).toBe(true);
    });

    it('are never called; useDialog() is used instead', () => {
        const hits: string[] = [];
        for (const [path, src] of files) {
            src.split('\n').forEach((line, i) => {
                if (!isComment(line) && NATIVE.test(line)) hits.push(`${path}:${i + 1}: ${line.trim()}`);
            });
        }
        expect(hits).toEqual([]);
    });
});
