/** Only web and inline-image addresses may appear in an <img src> or a link
 *  opened from one: a stored `javascript:` URL would otherwise run on click. */
export function safeImageUrl(url: unknown): string | null {
    const u = String(url ?? '').trim();
    return /^(https?:\/\/|data:image\/(png|jpe?g|gif|webp);base64,|\/(?!\/))/i.test(u) ? u : null;
}

/** An https link, or nothing. */
export function safeHttpsUrl(url: unknown): string | null {
    const u = String(url ?? '').trim();
    return /^https:\/\//i.test(u) ? u : null;
}
