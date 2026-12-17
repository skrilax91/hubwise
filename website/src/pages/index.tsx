import Link from "@docusaurus/Link";
import useBaseUrl from "@docusaurus/useBaseUrl";
import Layout from "@theme/Layout";
import MDXContent from "@theme/MDXContent";
import TabItem from "@theme/TabItem";
import Tabs from "@theme/Tabs";
import type { ReactNode } from "react";

import Associate from "../examples/associate.md";
import Batch from "../examples/batch.md";
import Install from "../examples/install.md";
import Search from "../examples/search.md";
import Update from "../examples/update.md";
import styles from "./index.module.css";

const EXAMPLES = [
  { value: "update", label: "Update", Example: Update },
  { value: "search", label: "Search", Example: Search },
  { value: "batch", label: "Batch", Example: Batch },
  { value: "associate", label: "Associate", Example: Associate },
];

const GUARANTEES: { title: string; to: string; text: ReactNode }[] = [
  {
    title: "Your properties have types",
    to: "/docs/models",
    text: "A score is an int, a close date is a datetime. Your editor knows it, and so does mypy. One command writes the models from your account.",
  },
  {
    title: "One bad record does not block the others",
    to: "/docs/batches",
    text: "Batches of any size are split for you. Invalid records are isolated and reported, and the rest is saved.",
  },
  {
    title: "Quotas are respected",
    to: "/docs/reliability",
    text: "Requests are paced before HubSpot refuses them, and repeated only when that cannot create duplicates.",
  },
  {
    title: "Sync and async are the same",
    to: "/docs/getting-started#async",
    text: "Client and AsyncClient have the same methods. Tests check that they never drift apart.",
  },
  {
    title: "Tokens renew themselves",
    to: "/docs/authentication#oauth",
    text: "OAuth tokens are renewed before they expire, once for all the threads or tasks that share a client.",
  },
  {
    title: "Every endpoint is within reach",
    to: "/docs/raw-requests",
    text: "If there is no dedicated method yet, call the endpoint directly. You keep the quotas, the retries and the errors.",
  },
];

function Hero() {
  return (
    <header className={styles.hero}>
      <div className={styles.heroInner}>
        <div>
          <h1>HubSpot records, as typed Python objects</h1>
          <p className={styles.lead}>
            hubwise is a community-built SDK for HubSpot's new date-based APIs. You write Python. It takes care of
            batches, quotas and retries.
          </p>
          <div className={styles.actions}>
            <Link className={styles.primary} to="/docs/getting-started">
              Get started
            </Link>
            <Link className={styles.secondary} to="/docs/migrating">
              Migrate from hubspot-api-client
            </Link>
          </div>
          <div className={styles.install}>
            <MDXContent>
              <Install />
            </MDXContent>
            <p>Python 3.14 or later. In alpha: the API may still change between versions.</p>
          </div>
        </div>
        <img className={styles.owl} src={useBaseUrl("/logo.svg")} alt="" width="280" height="280" />
      </div>
    </header>
  );
}

function Examples() {
  return (
    <section className={styles.section}>
      <h2>See exactly what is sent</h2>
      <p className={styles.intro}>Attributes never send a request, and updates only send what you changed.</p>
      <Tabs className={styles.tabs}>
        {EXAMPLES.map(({ value, label, Example }) => (
          <TabItem key={value} value={value} label={label}>
            <div className={styles.exchange}>
              <MDXContent>
                <Example />
              </MDXContent>
            </div>
          </TabItem>
        ))}
      </Tabs>
    </section>
  );
}

function Guarantees() {
  return (
    <section className={styles.section}>
      <h2>What you no longer have to write</h2>
      <ul className={styles.guarantees}>
        {GUARANTEES.map(({ title, to, text }) => (
          <li key={to}>
            <h3>
              <Link to={to}>{title}</Link>
            </h3>
            <p>{text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Deadlines() {
  return (
    <section className={styles.section}>
      <div className={styles.deadlines}>
        <div>
          <h2>The older APIs are on their way out</h2>
          <p>
            HubSpot stops supporting them on these dates. Both libraries can be installed side by side, so you can
            move one call at a time.
          </p>
          <Link to="/docs/migrating">Read the migration guide</Link>
        </div>
        <dl>
          <div>
            <dt>v4</dt>
            <dd>March 30, 2027</dd>
          </div>
          <div>
            <dt>v1, v2, v3</dt>
            <dd>September 2027</dd>
          </div>
        </dl>
      </div>
    </section>
  );
}

export default function Home() {
  return (
    <Layout description="A typed, community-built Python SDK for HubSpot's date-based APIs, with batches, quotas and retries taken care of.">
      <Hero />
      <main>
        <Examples />
        <Guarantees />
        <Deadlines />
      </main>
    </Layout>
  );
}
