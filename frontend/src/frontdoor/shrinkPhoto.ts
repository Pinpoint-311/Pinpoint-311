/**
 * A photo as the hub accepts it: JPEG, at most `edge` pixels on the long side
 * and `maxBytes` decoded. The portal sends originals to its own backend; the
 * hub forwards a report to a town in one JSON body, so photos travel small.
 */
export async function shrinkPhoto(dataUrl: string, edge = 1600, maxBytes = 2.5 * 1024 * 1024): Promise<string> {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const i = new Image();
        i.onload = () => resolve(i);
        i.onerror = () => reject(new Error('decode'));
        i.src = dataUrl;
    });
    const scale = Math.min(1, edge / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('canvas');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.8, 0.65, 0.5]) {
        const uri = canvas.toDataURL('image/jpeg', quality);
        if ((uri.length - 23) * 0.75 <= maxBytes) return uri;
    }
    throw new Error('size');
}
