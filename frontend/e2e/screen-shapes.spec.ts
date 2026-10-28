import { test, expect, type Page } from '@playwright/test';
import { fakeApi } from './fixtures';

/**
 * Most residents report from a phone, and phones are no longer one shape. A
 * layout that strands someone must fail here, not in a town: on a folded
 * iPhone Duo and a small iPhone the welcome dialog once put "Get started"
 * below the screen with no way to scroll to it, and nobody could get in.
 *
 * Sizes are what Safari and Chrome actually hand the page (CSS px), measured,
 * not the spec-sheet numbers.
 */
const SHAPES = [
    { name: 'iPhone Duo folded', width: 382, height: 580 },
    { name: 'iPhone Duo open', width: 669, height: 825 },
    { name: 'iPhone Duo open sideways', width: 951, height: 543 },
    { name: 'Galaxy Z Fold cover', width: 344, height: 882 },
    { name: 'small iPhone', width: 320, height: 568 },
    { name: 'phone sideways', width: 844, height: 390 },
    { name: 'square split view', width: 600, height: 600 },
    { name: 'ordinary iPhone', width: 390, height: 844 },
];

async function noSidewaysScroll(page: Page) {
    const { scroll, client } = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
    }));
    expect(scroll, 'the page scrolls sideways').toBeLessThanOrEqual(client);
}

for (const shape of SHAPES) {
    test.describe(`${shape.name} (${shape.width}x${shape.height})`, () => {
        test.use({ viewport: { width: shape.width, height: shape.height }, isMobile: true, hasTouch: true });

        test('the welcome dialog can always be got past', async ({ page }) => {
            await fakeApi(page, { welcomed: false });
            await page.goto('/');
            const dialog = page.getByRole('dialog');
            await expect(dialog).toBeVisible();
            await dialog.getByRole('checkbox').check();
            const start = page.getByRole('button', { name: /get started/i });
            await start.scrollIntoViewIfNeeded();
            const box = await start.boundingBox();
            expect(box, '"Get started" has no box').not.toBeNull();
            expect(box!.y, '"Get started" is above the screen').toBeGreaterThanOrEqual(0);
            expect(box!.y + box!.height, '"Get started" is below the screen').toBeLessThanOrEqual(shape.height);
            await start.tap();
            await expect(dialog).toBeHidden();
        });

        test('every category is reachable and opens the report form', async ({ page }) => {
            await fakeApi(page);
            await page.goto('/');
            await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
            await noSidewaysScroll(page);
            const last = page.getByText('Other Issue', { exact: true });
            await last.scrollIntoViewIfNeeded();
            await expect(last).toBeInViewport();
            await page.getByText('Traffic Safety Concerns (Non-Emergency)', { exact: true }).tap();
            await expect(page.locator('#field-description')).toBeVisible();
            await noSidewaysScroll(page);
            const submit = page.getByRole('button', { name: /submit request/i });
            await submit.scrollIntoViewIfNeeded();
            await expect(submit).toBeInViewport();
        });

        test('the header stays on screen while the page scrolls', async ({ page }) => {
            await fakeApi(page);
            await page.goto('/');
            await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
            await page.mouse.wheel(0, 1200);
            await page.waitForTimeout(300);
            await expect(page.getByRole('navigation', { name: 'Main navigation' })).toBeInViewport();
        });

        test('the tracker lists and searches without scrolling sideways', async ({ page }) => {
            await fakeApi(page);
            await page.goto('/#track');
            const search = page.getByRole('textbox', { name: /search requests/i });
            await expect(search).toBeVisible();
            await search.fill('15 Example Road');
            await expect(page.getByText('REQ-20261028-1005')).toBeVisible();
            await noSidewaysScroll(page);
        });
    });
}
