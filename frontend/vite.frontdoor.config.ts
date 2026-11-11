import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * The county front door (hub/), built on its own from the portal's components.
 *
 * A separate config rather than a second input in vite.config.ts, so the town
 * portal's build is untouched by it. The hub image copies dist-frontdoor/ and
 * nothing else; public/ is not needed (the hub serves its own favicon).
 *
 *   npx vite build --config vite.frontdoor.config.ts
 */
export default defineConfig({
    plugins: [react()],
    publicDir: false,
    build: {
        outDir: 'dist-frontdoor',
        emptyOutDir: true,
        sourcemap: false,
        rollupOptions: { input: 'frontdoor.html' },
    },
    server: {
        host: '0.0.0.0',
        port: 5174,
        // The hub (uvicorn app.main:app --port 8080) answers /api, /static and /assets.
        proxy: { '/api': 'http://localhost:8080', '/static': 'http://localhost:8080' },
    },
});
