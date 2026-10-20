import { describe, it, expect } from 'vitest';
import { changeLines } from './AuditLogViewer';

describe('what changed, under each audit entry', () => {
    it('reads the change lines the server wrote, and nothing else', () => {
        expect(changeLines({ action: 'Updated service category “Pothole”', changes: ['Name: Potholes → Pothole', 7] }))
            .toEqual(['Name: Potholes → Pothole']);
        expect(changeLines({ action: 'Signed in' })).toEqual([]);
        expect(changeLines(null)).toEqual([]);
    });
});
