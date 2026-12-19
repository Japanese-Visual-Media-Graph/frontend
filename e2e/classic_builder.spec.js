const { test, expect } = require("playwright/test");

test("classic builder loads types and creates a query tree", async ({ page }) => {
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

  await page.goto("/applications/sparql_builder");

  await expect(page.locator("#types option")).toHaveCount(2);
  await page.selectOption("#types", "https://example.test/Type");
  await expect(page.locator("#sparqlTree > .entries h2")).toHaveText("https://example.test/Type");
  await expect(page.getByRole("link", { name: "add" })).toBeVisible();
});

test("classic builder displays a type-loading failure", async ({ page }) => {
  await page.route("**/applications/types", async (route) => {
    await route.fulfill({ status: 502, body: "RDF data service unavailable." });
  });

  await page.goto("/applications/sparql_builder");

  await expect(page.locator("#types option")).toHaveText("Failed to load types");
});

test("classic builder submits a selected predicate and renders results", async ({ page }) => {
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
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        predicates: [{
          pred: "https://example.test/related",
          label: "Related",
          domain: "https://example.test/Type",
          range: "https://example.test/OtherType",
        }],
      }),
    });
  });
  await page.route("**/applications/sparql_builder", async (route) => {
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

  await page.goto("/applications/sparql_builder");
  await page.selectOption("#types", "https://example.test/Type");
  await page.getByRole("link", { name: "add" }).click();
  await page.locator("#sparqlTree li.filter > select").selectOption("predicate");
  const predicateSelect = page.locator("#sparqlTree li.filter select").nth(1);
  await expect(predicateSelect).toHaveCount(1);
  await predicateSelect.selectOption("https://example.test/related");
  await page.getByRole("button", { name: "Select query" }).click();

  await expect(page.locator("#results h2")).toHaveText("Results: 1");
  expect(submittedQuery.queryType).toBe("select");
  expect(submittedQuery.children).toEqual([{
    type: "predicate",
    predUri: "https://example.test/related",
    children: [],
  }]);
});
