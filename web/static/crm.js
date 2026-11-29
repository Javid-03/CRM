import { api, el, link, table, display } from "./ui.js";

function section(root, title, headings, rows) {
  const panel = el("section", null, "panel");
  panel.append(el("h2", title));
  panel.append(
    rows.length
      ? table(headings, rows)
      : el("p", "No matching records.", "empty"),
  );
  root.append(panel);
}

const rupees = (value) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(
    value,
  );
const percent = (value) => (value == null ? "—" : value + "%");
const recordLink = (key, id, text) => link(text, "#/crm/" + key + "/" + id);

export async function report(root) {
  const data = await api("/api/crm/reports");
  const grid = el("div", null, "crm-report");
  root.append(
    el(
      "p",
      "Sales values are confirmed bookings after discounts, before GST. The current month is month to date.",
      "note",
    ),
    grid,
  );
  section(
    grid,
    "Sales pipeline",
    ["Stage", "Deals", "Deal value", "Weight", "Weighted forecast"],
    data.pipeline.map((r) => [
      r.stage,
      r.deals,
      rupees(r.value),
      percent(r.probability),
      r.forecast == null ? "—" : rupees(r.forecast),
    ]),
  );
  section(
    grid,
    "Forecast by target close month",
    ["Month", "Expected revenue"],
    data.forecast.map((r) => [r.month, rupees(r.expected)]),
  );
  section(
    grid,
    "Sales and customer retention",
    [
      "Month",
      "Orders",
      "Net bookings",
      "Buying accounts",
      "Returning from prior month",
      "Retention",
    ],
    data.trend.map((r) => [
      r.month,
      r.orders,
      rupees(r.bookings),
      r.buyers,
      r.retained,
      percent(r.retention),
    ]),
  );
  section(
    grid,
    "Campaign return on spend",
    ["Campaign", "Email accepted", "Spend", "Attributed bookings", "ROI"],
    data.campaigns.map((r) => [
      r.campaign,
      r.sent,
      rupees(r.cost),
      rupees(r.bookings),
      percent(r.roi),
    ]),
  );
  grid.append(
    el(
      "p",
      "ROI uses (attributed bookings − spend) / spend. Retention uses the prior month's buying accounts. A dash indicates no denominator.",
      "note",
    ),
    link("Open activities · " + data.overdue + " overdue", "#/crm/activity"),
  );
}

export async function related(root, key, id) {
  const base = "/api/crm/" + key + "/" + id + "/";
  if (key === "contact" || key === "account") {
    const d = await api(base + "history");
    if (d.deals)
      section(
        root,
        "Deals",
        ["Deal", "Stage", "Target close", "Value"],
        d.deals.map((r) => [
          recordLink("opportunity", r.id, r.name),
          r.stage,
          r.target,
          rupees(r.value),
        ]),
      );
    section(
      root,
      "Purchase history",
      ["Order", "Confirmed", "Net bookings", "Status"],
      d.purchases.map((r) => [
        recordLink("order", r.id, r.reference),
        r.confirmed_at?.slice(0, 10),
        rupees(r.net_value),
        r.status,
      ]),
    );
    section(
      root,
      "Interaction log",
      ["Interaction", "Channel", "Notes", "Due", "Status"],
      d.interactions.map((r) => [
        recordLink("activity", r.id, r.subject),
        r.kind,
        r.notes,
        r.due,
        r.status,
      ]),
    );
    if (d.support)
      section(
        root,
        "Support history",
        ["Ticket", "Status", "Rating"],
        d.support.map((r) => [
          recordLink("case", r.id, r.subject),
          r.status,
          display(r.rating),
        ]),
      );
    if (d.campaigns)
      section(
        root,
        "Marketing history",
        ["Subject", "Status", "Scheduled"],
        d.campaigns.map((r) => [r.subject, r.status, r.due.slice(0, 10)]),
      );
  } else if (key === "opportunity") {
    const d = await api(base + "history");
    section(
      root,
      "Quotes and orders",
      ["Reference", "Net value", "Status"],
      d.quotes.map((r) => [
        recordLink("order", r.id, r.reference),
        rupees(r.net_value),
        r.status,
      ]),
    );
    section(
      root,
      "Follow-ups",
      ["Activity", "Owner", "Due", "Status"],
      d.followups.map((r) => [
        recordLink("activity", r.id, r.subject),
        r.owner,
        r.due,
        r.status,
      ]),
    );
  } else if (key === "case") {
    const d = await api(base + "conversation");
    section(
      root,
      "Customer conversation",
      ["From", "Channel", "Message", "Date"],
      d.messages.map((r) => [
        r.sender,
        r.channel,
        r.body,
        r.created.slice(0, 10),
      ]),
    );
  } else if (key === "segment") {
    const d = await api(base + "audience");
    section(
      root,
      "Eligible contacts (" + d.count + ")",
      ["Contact", "Email", "Lifecycle"],
      d.items.map((r) => [r.name, r.email, r.lifecycle]),
    );
  }
}
