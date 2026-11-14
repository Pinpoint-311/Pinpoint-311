const PROVIDERS: Record<string, string> = {
    vertex: 'Google Vertex AI',
    azure: 'Azure OpenAI',
    bedrock: 'AWS Bedrock',
};

/**
 * "gpt-4o (Azure OpenAI)" for the model that wrote an AI analysis, from the
 * `analyzed_by` the worker stores beside it. Empty for analyses made before
 * that was recorded. On Azure the name is the town's deployment name, which
 * is what the town chose and can find in its Azure portal.
 */
export function analyzedByLabel(by: unknown): string {
    if (!by || typeof by !== 'object') return '';
    const { provider, model } = by as { provider?: unknown; model?: unknown };
    const p = typeof provider === 'string' ? (PROVIDERS[provider] || provider) : '';
    const m = typeof model === 'string' ? model.trim() : '';
    if (m && p) return `${m} (${p})`;
    return m || p;
}
