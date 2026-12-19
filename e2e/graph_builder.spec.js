const { test, expect } = require("playwright/test");

test("graph builder initializes with local browser dependencies", async ({ page }) => {
  const externalAssetRequests = [];
  page.on("request", (request) => {
    if (/cdn\.jsdelivr\.net|unpkg\.com/.test(request.url())) {
      externalAssetRequests.push(request.url());
    }
  });

  await page.route("**/applications/types", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        types: [{
          type: "https://example.test/Type",
          label: "Example type",
          graphLabel: "Example graph",
        }],
      }),
    });
  });
  await page.route("**/applications/predicates_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });
  await page.route("**/applications/backlinks_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });

  await page.goto("/applications/sparql_builder_graph");

  await expect(page.locator("#cy canvas").first()).toBeVisible();
  await expect.poll(() => page.evaluate(() => typeof window.Choices)).toBe("function");
  expect(externalAssetRequests).toEqual([]);
});

test("graph builder creates and persists a node from the context menu", async ({ page }) => {
  await page.route("**/applications/types", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"types": []}' });
  });

  await page.goto("/applications/sparql_builder_graph");

  const canvas = page.locator("#cy canvas").first();
  await expect(canvas).toBeVisible();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });
  const createNode = page.locator(".cytoscape-context-menu-item", { hasText: "create Node" });
  await expect(createNode).toBeVisible();
  await createNode.click();
  await page.reload();

  await expect.poll(() => page.evaluate(() => {
    const graph = JSON.parse(localStorage.getItem("sparqlBuilderGraph"));
    return graph.elements.nodes.length;
  })).toBe(1);
});

test("graph builder assigns a type from the context-menu submenu", async ({ page }) => {
  await page.route("**/applications/types", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        types: [{
          type: "https://example.test/Type",
          label: "Example type",
          graphLabel: "Example graph",
        }],
      }),
    });
  });
  await page.route("**/applications/predicates_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });
  await page.route("**/applications/backlinks_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });

  await page.goto("/applications/sparql_builder_graph");

  const canvas = page.locator("#cy canvas").first();
  await expect(canvas).toBeVisible();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });
  await page.locator(".cytoscape-context-menu-item", { hasText: "create Node" }).click();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });

  const chooseType = page.locator(".cytoscape-context-menu-item", { hasText: "Choose type" });
  await chooseType.hover();
  await page.getByRole("button", {
    name: "Example type (Example graph)",
    exact: true,
  }).click();
  await page.reload();

  await expect.poll(() => page.evaluate(() => {
    const graph = JSON.parse(localStorage.getItem("sparqlBuilderGraph"));
    return graph.elements.nodes[0].data.type;
  })).toBe("https://example.test/Type");
});

test("graph builder executes a typed select query and renders its result", async ({ page }) => {
  let submittedQuery;
  await page.route("**/applications/types", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        types: [{
          type: "https://example.test/Type",
          label: "Example type",
          graphLabel: "Example graph",
        }],
      }),
    });
  });
  await page.route("**/applications/predicates_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });
  await page.route("**/applications/backlinks_for_type?*", async (route) => {
    await route.fulfill({ contentType: "application/json", body: '{"predicates": []}' });
  });
  await page.route("**/applications/sparql_builder_graph", async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    submittedQuery = route.request().postDataJSON();
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        head: { vars: ["entity"] },
        results: {
          bindings: [{ entity: { type: "uri", value: "https://example.test/entity" } }],
        },
      }),
    });
  });

  await page.goto("/applications/sparql_builder_graph");

  const canvas = page.locator("#cy canvas").first();
  await expect(canvas).toBeVisible();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });
  await page.locator(".cytoscape-context-menu-item", { hasText: "create Node" }).click();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });
  await page.locator(".cytoscape-context-menu-item", { hasText: "Choose type" }).hover();
  await page.getByRole("button", {
    name: "Example type (Example graph)",
    exact: true,
  }).click();
  await canvas.click({ button: "right", position: { x: 100, y: 100 } });
  await page.locator(".cytoscape-context-menu-item", { hasText: "Execute query" }).hover();
  await page.getByRole("button", { name: "select", exact: true }).click();

  await expect(page.locator("#results h2")).toHaveText("Results: 1");
  expect(submittedQuery.queryType).toBe("select");
  expect(Object.values(submittedQuery.nodes)[0].type).toBe("https://example.test/Type");
});
