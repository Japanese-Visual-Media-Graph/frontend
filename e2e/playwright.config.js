const { defineConfig } = require("playwright/test");

module.exports = defineConfig({
  testDir: ".",
  testMatch: "*.spec.js",
  timeout: 30_000,
  use: {
    baseURL: "http://127.0.0.1:8000",
    headless: true,
  },
  webServer: {
    command: "python manage.py runserver 127.0.0.1:8000 --noreload",
    cwd: "..",
    url: "http://127.0.0.1:8000/applications/sparql_builder",
    reuseExistingServer: false,
  },
});
