import { expect, test } from "@playwright/test";

test("the business overview requires sign-in and renders filtered metrics at desktop and phone widths", async ({ page }) => {
  await page.goto("/admin/business");
  await expect(page.getByRole("heading", { name: "Operator sign-in" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Business metrics" })).toHaveCount(0);
  const email = process.env.PROOFSCAN_TEST_ADMIN_EMAIL;
  const password = process.env.PROOFSCAN_TEST_ADMIN_PASSWORD;
  if (email && password) {
    const login = await page.request.post("/api/v1/auth/login", { data: { email, password } });
    expect(login.ok()).toBeTruthy();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Completed workflows" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Weekly completions" })).toBeVisible();
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await page.getByLabel("Period").selectOption(width === 390 ? "7" : "56");
      await page.getByLabel("Platform").selectOption(width === 390 ? "visual" : "windows");
      await expect(page.getByRole("heading", { name: "Verification funnel" })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
  }
});
