import type { Options, ThemeConfig } from "@docusaurus/preset-classic";
import type { Config } from "@docusaurus/types";
import { type PrismTheme, themes } from "prism-react-renderer";

const repository = "https://github.com/skrilax91/hubwise";

// Night Owl Light, darkened to stay readable on the tinted background of the code blocks.
const READABLE: Record<string, string> = {
  "rgb(152, 159, 177)": "#62678a", // comments
  "rgb(72, 118, 214)": "#2f5bb7", // strings
  "rgb(12, 150, 155)": "#0b6e73", // keywords
};
const lightCode: PrismTheme = {
  plain: { ...themes.nightOwlLight.plain, backgroundColor: "#eef2ff" },
  styles: themes.nightOwlLight.styles.map(({ types, style }) => ({
    types,
    style: { ...style, color: READABLE[style.color ?? ""] ?? style.color },
  })),
};
const darkCode: PrismTheme = {
  ...themes.nightOwl,
  plain: { ...themes.nightOwl.plain, backgroundColor: "#1e1d45" },
};

const config: Config = {
  title: "hubwise",
  tagline: "A typed Python SDK for HubSpot's date-based APIs",
  favicon: "logo.svg",
  url: "https://skrilax91.github.io",
  baseUrl: "/hubwise/",
  organizationName: "skrilax91",
  projectName: "hubwise",
  trailingSlash: false,
  onBrokenLinks: "throw",
  onBrokenAnchors: "throw",
  future: { v4: true, faster: true },

  // The pages stay in docs/, where they can also be read on GitHub.
  staticDirectories: ["static", "../docs/assets"],
  markdown: {
    format: "detect", // plain Markdown in .md files: no need to escape "{" and "<"
    mermaid: true,
    hooks: { onBrokenMarkdownLinks: "throw", onBrokenMarkdownImages: "throw" },
  },

  presets: [
    [
      "classic",
      {
        docs: {
          path: "../docs",
          sidebarPath: "./sidebars.ts",
          editUrl: ({ docPath }) => `${repository}/edit/main/docs/${docPath}`,
          showLastUpdateTime: true,
        },
        blog: false,
        theme: { customCss: "./src/css/custom.css" },
      } satisfies Options,
    ],
  ],
  themes: [
    "@docusaurus/theme-mermaid",
    [
      "@easyops-cn/docusaurus-search-local",
      { hashed: true, indexBlog: false, docsDir: "../docs", highlightSearchTermsOnTargetPage: true },
    ],
  ],

  themeConfig: {
    image: "social-card.png",
    colorMode: { respectPrefersColorScheme: true },
    navbar: {
      title: "hubwise",
      logo: { alt: "", src: "logo.svg" },
      items: [
        { type: "docSidebar", sidebarId: "docs", label: "Docs", position: "left" },
        { to: "/changelog", label: "Changelog", position: "left" },
        { href: "https://pypi.org/project/hubwise/", label: "PyPI", position: "right" },
        { href: repository, label: "GitHub", position: "right" },
      ],
    },
    footer: {
      links: [
        {
          title: "Documentation",
          items: [
            { label: "Getting started", to: "/docs/getting-started" },
            { label: "Migrating", to: "/docs/migrating" },
            { label: "Changelog", to: "/changelog" },
          ],
        },
        {
          title: "Community",
          items: [
            { label: "Discussions", href: `${repository}/discussions` },
            { label: "Report a bug", href: `${repository}/issues/new/choose` },
            { label: "Contribute", href: `${repository}/blob/main/CONTRIBUTING.md` },
          ],
        },
      ],
      copyright:
        "Apache 2.0. hubwise is an independent project, not affiliated with or endorsed by HubSpot, Inc. HubSpot is a trademark of HubSpot, Inc.",
    },
    prism: {
      theme: lightCode,
      darkTheme: darkCode,
      additionalLanguages: ["bash", "json"],
    },
  } satisfies ThemeConfig,
};

export default config;
