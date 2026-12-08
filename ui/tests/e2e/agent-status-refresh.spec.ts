import { expect, test } from "@playwright/test";

import { AgentDetailPage } from "../pages/agent-detail-page.po";
import { DataSupport } from "../pages/data-support/data-support.po";

test.use({ storageState: { cookies: [], origins: [] } });

test.beforeEach(async ({ page }) => {
  const data = new DataSupport(page);
  await data.auth.interceptRefreshRequest();
  await data.users.interceptGetUserContextRequest();
  await data.users.interceptGetOrganizationsRequest();
  await page.clock.install();
});

test("picks up external starts and stops on the ten-second detail poll", async ({ page }) => {
  const data = new DataSupport(page);
  const detail = new AgentDetailPage(page);
  const server = await data.agents.serveAgentLifecycle("STOPPED");
  await data.agents.interceptGetAgentHealthRequest();

  await detail.goto();
  await expect(detail.runtimeChip()).toContainText("Idle");

  server.status = "RUNNING";
  await page.clock.fastForward(10_000);
  await expect(detail.runtimeChip()).toContainText("Working", { timeout: 5_000 });

  server.status = "STOPPED";
  await page.clock.fastForward(10_000);
  await expect(detail.runtimeChip()).toContainText("Idle", { timeout: 5_000 });
});

test("refreshes lifecycle, health, and the active Agent list on return to the page", async ({ page }) => {
  const data = new DataSupport(page);
  const detail = new AgentDetailPage(page);
  const server = await data.agents.serveAgentLifecycle("RUNNING");
  const health = await data.agents.interceptGetAgentHealthRequest();
  await data.agents.interceptGetAgentsRequest();

  await detail.goto();
  await expect(detail.runtimeChip()).toContainText("Working");
  await Promise.all([detail.waitForAgentSummaries(), detail.agentName("Maya").click()]);

  // Make the change while hidden, then return without advancing the poll interval.
  await detail.setVisibility("hidden");
  const previousHealthReads = health.count;
  server.status = "ERROR";
  const refreshedList = detail.waitForAgentSummaries();
  // If the list is not refreshed, the test fails at the status or list assertion.
  await Promise.all([
    refreshedList,
    detail.setVisibility("visible"),
    expect(detail.runtimeChip()).toContainText("Needs attention", { timeout: 5_000 }),
  ]);
  await expect.poll(() => health.count).toBeGreaterThan(previousHealthReads);
});

test("stops polling when the Agent read fails", async ({ page }) => {
  const data = new DataSupport(page);
  const detail = new AgentDetailPage(page);
  const server = await data.agents.serveAgentLifecycle("STOPPED");

  await detail.goto();
  await expect(detail.runtimeChip()).toContainText("Idle");

  server.unavailable = true;
  await page.clock.fastForward(10_000);
  await expect(detail.loadError()).toBeVisible({ timeout: 5_000 });

  const readsAfterError = server.reads;
  await page.clock.runFor(30_000);
  expect(server.reads).toBe(readsAfterError);
});
