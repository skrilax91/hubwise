import type { SidebarsConfig } from "@docusaurus/plugin-content-docs";

const group = (label: string, items: (string | { type: "doc"; id: string; label: string })[]) => ({
  type: "category" as const,
  label,
  collapsible: false,
  items,
});

const sidebars: SidebarsConfig = {
  docs: [
    "README",
    group("First steps", [
      "getting-started",
      "models",
      { type: "doc", id: "migrating", label: "Migrating" },
    ]),
    group("Work with records", ["records", "search", "batches", "associations", "lists", "imports-exports"]),
    group("Email", [{ type: "doc", id: "email-subscriptions", label: "Subscriptions" }]),
    group("Manage an account", [
      { type: "doc", id: "account-settings", label: "Account settings" },
      "files",
      { type: "doc", id: "users", label: "Users and teams" },
    ]),
    group("Run in production", ["authentication", "reliability", "webhooks", "raw-requests", "testing", { type: "doc", id: "versioning", label: "Versions" }]),
    group("Contribute", ["architecture"]),
  ],
};

export default sidebars;
