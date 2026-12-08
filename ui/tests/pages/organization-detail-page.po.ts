import { type Page } from "@playwright/test";

export class OrganizationDetailPage {
  constructor(private page: Page) {}

  async toggleSwitcher() {
    await this.page.locator('button[aria-haspopup="listbox"]').click();
  }

  switcherOption(name: string) {
    return this.page.getByRole("listbox").getByRole("option", { name, exact: true });
  }

  async deleteOrganization(name: string) {
    await this.page.getByRole("button", { name: "Delete organization" }).click();
    const dialog = this.page.getByRole("dialog");
    await dialog.getByLabel("Confirm organization name").fill(name);
    await dialog.getByRole("button", { name: "Delete organization" }).click();
  }
}
