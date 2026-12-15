// Renders the BP2 and BP1 forms in Home Assistant's frontend (#35, #36), desktop and phone
// sizes, and saves screenshots. Usage: node ui_form.mjs <ha url> <out dir>
// Needs playwright-core (PLAYWRIGHT_CORE, default ./playwright-core) and the
// Chromium of the mcr.microsoft.com/playwright image.
import { writeFileSync } from "node:fs";
const core = process.env.PLAYWRIGHT_CORE || "./playwright-core/index.mjs";
const { chromium } = await import(core);
const [ha, out] = process.argv.slice(2);
const clientId = `${ha}/`;
const post = async (path, body, token, form) => {
  const r = await fetch(ha + path, {
    method: "POST",
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}),
               "Content-Type": form ? "application/x-www-form-urlencoded" : "application/json" },
    body: form ? new URLSearchParams(body) : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json();
};
const { auth_code } = await post("/api/onboarding/users",
  { client_id: clientId, name: "Test", username: "test", password: "bp2-test-only", language: "fr" });
const tokens = await post("/auth/token", { grant_type: "authorization_code", code: auth_code, client_id: clientId }, null, true);
for (const step of ["core_config", "analytics"]) await post(`/api/onboarding/${step}`, {}, tokens.access_token);
await post("/api/onboarding/integration", { client_id: clientId, redirect_uri: `${ha}/?auth_callback=1` }, tokens.access_token);
const stored = JSON.stringify({ ...tokens, hassUrl: ha, clientId, expires: Date.now() + tokens.expires_in * 1000 });

const browser = await chromium.launch({ executablePath: "/ms-playwright/chromium-1148/chrome-linux/chrome" });
const report = [];
const failures = [];
const must = (ok, what) => { if (!ok) failures.push(what); };
for (const [name, viewport] of [["desktop", { width: 1366, height: 1000 }], ["mobile", { width: 390, height: 844 }]]) {
  const context = await browser.newContext({ viewport, locale: "fr-FR", deviceScaleFactor: 1 });
  await context.addInitScript(t => localStorage.setItem("hassTokens", t), stored);
  const page = await context.newPage();
  page.on("pageerror", e => report.push(`${name} page error: ${e.message}`));
  await page.goto(`${ha}/config/automation/edit/std`);
  await page.getByText("Rules", { exact: true }).first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${out}/form-${name}.png`, fullPage: true });
  const seen = async labels => (await Promise.all(labels.map(async l =>
    (await page.getByText(l, { exact: true }).count()) > 0 ? l : null))).filter(Boolean);
  const bp2Sections = await seen(["Frigate", "Notification rules", "False alarm filter (optional)", "Advanced"]);
  report.push(`${name}: sections ${bp2Sections.join(", ")}`);
  must(bp2Sections.length === 4, `${name}: BP2 section missing`);
  report.push(`${name}: rules listed ${(await seen(["Main", "Delay"])).join(", ")}`);
  const bp2Collapsed = !(await page.getByText("Longest wait before notifying (seconds)", { exact: true }).first().isVisible());
  report.push(`${name}: advanced collapsed ${bp2Collapsed}`);
  must(bp2Collapsed, `${name}: BP2 Advanced not collapsed`);
  await page.locator("ha-selector-object ha-icon-button, ha-selector-object ha-button").first().click();
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${out}/rule-${name}.png` });
  const fields = await seen(["Cameras (empty = all)", "Notify for", "Only when",
    "Phones (Companion app)", "Cooldown between notifications (minutes)", "Critical notification (rings in silent mode)"]);
  report.push(`${name}: rule dialog fields ${fields.length}/6 (${fields.join(", ")})`);
  if (name === "desktop") {
    // Saving an untouched rule, then a new rule: which values the form writes.
    await page.getByRole("button", { name: /enregistrer|save/i }).last().click();
    await page.waitForTimeout(1000);
    await page.getByRole("button", { name: /^ajouter$|^add$/i }).last().click();
    await page.waitForTimeout(2000);
    await page.screenshot({ path: `${out}/rule-new-${name}.png` });
    const checked = await page.getByRole("checkbox", { name: "Alerts" }).isChecked().catch(() => "absent");
    report.push(`${name}: new rule, Alerts ticked by default: ${checked}`);
    await page.getByRole("textbox", { name: /Name/ }).first().fill("New");
    await page.getByRole("button", { name: /^ajouter$|^add$/i }).last().click();
    await page.waitForTimeout(1000);
    await page.getByRole("button", { name: /enregistrer|save/i }).first().click();
    await page.waitForTimeout(3000);
    await page.screenshot({ path: `${out}/saved-${name}.png` });
  }
  // BP1: only the Frigate section is open; the others are collapsed.
  await page.goto(`${ha}/config/automation/edit/bp1`);
  await page.getByText("Frigate instance", { exact: true }).first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${out}/bp1-form-${name}.png`, fullPage: true });
  const bp1Sections = await seen(["Frigate", "AI verdict exceptions (optional)", "Advanced"]);
  report.push(`${name}: BP1 sections ${bp1Sections.join(", ")}`);
  must(bp1Sections.length === 3, `${name}: BP1 section missing`);
  const bp1Collapsed = !(await page.getByText("MQTT topic prefix", { exact: true }).first().isVisible());
  report.push(`${name}: BP1 collapsed ${bp1Collapsed}`);
  must(bp1Collapsed, `${name}: BP1 Advanced not collapsed`);
  for (const section of ["AI verdict exceptions (optional)", "Advanced"]) await page.getByText(section, { exact: true }).first().click();
  await page.waitForTimeout(1000);
  await page.screenshot({ path: `${out}/bp1-form-open-${name}.png`, fullPage: true });
  report.push(`${name}: BP1 opened, prefix shown ${await page.getByText("MQTT topic prefix", { exact: true }).first().isVisible()}`);
  await context.close();
}
await browser.close();
writeFileSync(`${out}/ui.txt`, report.join("\n") + "\n");
console.log(report.join("\n"));
if (failures.length) { console.error(`FAILED: ${failures.join("; ")}`); process.exit(1); }
