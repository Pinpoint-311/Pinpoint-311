import { defineConfig } from '@playwright/test';

/**
 * Browser checks that jsdom cannot make: real layout at real screen sizes.
 * `npm run test:screens`. The portal runs on the Vite dev server with every
 * /api call answered from e2e/fixtures.ts, so no backend, database or map key
 * is involved and the result depends only on the frontend.
 */
export default defineConfig({
    testDir: './e2e',
    timeout: 45_000,
    fullyParallel: true,
    retries: process.env.CI ? 1 : 0,
    reporter: process.env.CI ? [['list'], ['junit', { outputFile: 'e2e-results.xml' }]] : 'list',
    use: {
        baseURL: 'http://127.0.0.1:4317',
        // The portal's service worker would answer /api itself, out of reach
        // of page.route, and the fake API would never be asked.
        serviceWorkers: 'block',
        // CHROMIUM_PATH lets a machine with its own Chromium skip the download.
        launchOptions: process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
    },
    webServer: {
        command: 'npx vite --host 127.0.0.1 --port 4317 --strictPort',
        url: 'http://127.0.0.1:4317',
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
    },
});
