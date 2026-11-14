import { describe, it, expect } from 'vitest';
import { analyzedByLabel } from './analyzedBy';

describe('analyzedByLabel', () => {
    it('names the model and its provider', () => {
        expect(analyzedByLabel({ provider: 'azure', model: 'gpt-4o' })).toBe('gpt-4o (Azure OpenAI)');
        expect(analyzedByLabel({ provider: 'vertex', model: 'gemini-3.1-flash-lite' }))
            .toBe('gemini-3.1-flash-lite (Google Vertex AI)');
    });
    it('shows what it has, and nothing for older analyses', () => {
        expect(analyzedByLabel({ provider: 'bedrock' })).toBe('AWS Bedrock');
        expect(analyzedByLabel(undefined)).toBe('');
        expect(analyzedByLabel({ provider: 5, model: null })).toBe('');
    });
});
