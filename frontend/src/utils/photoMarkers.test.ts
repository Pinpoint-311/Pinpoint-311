import { describe, expect, it } from 'vitest';
import { photoMarkerText, photoMarkers } from './photoMarkers';
import { liveTags } from '../components/MentionInput';

describe('photoMarkers', () => {
    it('reads the list off the submitted entry, ignoring junk', () => {
        expect(photoMarkers({ photo_ai_markers: [{ marker: 'generated', photo: 1 }, null, 3] })).toEqual([{ marker: 'generated', photo: 1 }]);
        expect(photoMarkers(null)).toEqual([]);
        expect(photoMarkers({ routing: {} })).toEqual([]);
    });

    it('says what the file says and where', () => {
        expect(photoMarkerText({ marker: 'generated', source: 'c2pa', tool: 'ChatGPT' }))
            .toEqual({ headline: 'Possibly AI-generated', detail: 'Content Credentials: made with ChatGPT' });
        expect(photoMarkerText({ marker: 'edited', source: 'xmp', tool: null }))
            .toEqual({ headline: 'Possibly AI-altered', detail: 'Marked in photo metadata' });
    });
});

describe('liveTags', () => {
    it('drops a tag whose @name was deleted from the note', () => {
        const tags = [
            { kind: 'department' as const, id: 1, label: 'Parks & Recreation' },
            { kind: 'user' as const, id: 2, label: 'Jordan Lopez' },
        ];
        expect(liveTags('@Parks & Recreation please look', tags)).toEqual([tags[0]]);
    });
});
