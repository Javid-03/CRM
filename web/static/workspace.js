import {
  $,
  api,
  button,
  definitions,
  display,
  el,
  label,
  link,
  table,
} from "./ui.js";
import { editor } from "./forms.js";
import { related, report } from "./crm.js";

const access = JSON.parse($("#access").textContent);
const modules = {
  crm: ["Sales CRM", "◈"],
  inventory: ["Inventory", "▦"],
  mes: ["Manufacturing", "▤"],
  billing: ["Billing", "▧"],
};
const first = {
  crm: "opportunity",
  inventory: "product",
  mes: "workorder",
  billing: "invoice",
};
const schemas = {};
const view = $("#view");
const currency = (n) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(n);
const fmtDate = (d) =>
  new Date(d).toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Asia/Kolkata",
  });
$("#today").textContent = new Date().toLocaleDateString("en-IN", {
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Kolkata",
});
function title(parent, text) {
  const t = el("div", null, "title");
  t.append(el("h1", text));
  parent.append(t);
  return t;
}
function nav(active) {
  const n = $("#nav");
  n.replaceChildren();
  for (const [key, [name, icon]] of Object.entries({
    home: ["Overview", "⊞"],
    ...modules,
  })) {
    if (key !== "home" && !access[key]) continue;
    const a = link(
      "",
      key === "home" ? "#/" : "#/" + key + "/" + first[key],
      active === key ? "active" : "",
    );
    a.append(el("b", icon), el("span", name));
    n.append(a);
  }
}
async function overview(root) {
  title(root, "Operations overview");
  const data = await api("/overview"),
    metrics = el("div", null, "metrics"),
    events = [];
  root.append(metrics);
  for (const [key, d] of Object.entries(data)) {
    const card = link("", "#/" + key + "/" + first[key], "metric");
    card.append(
      el("span", modules[key][0], "section-name"),
      el(
        "strong",
        d.unavailable ? "—" : d.currency ? currency(d.value) : d.value,
      ),
      el("small", d.unavailable ? "Service unavailable" : d.label),
    );
    metrics.append(card);
    (d.events || []).forEach((item) => events.push({ ...item, service: key }));
  }
  if (!Object.keys(data).length) {
    root.append(
      el(
        "p",
        "Ask your workspace administrator to assign a service role.",
        "empty",
      ),
    );
    return;
  }
  const lower = el("div", null, "lower");
  root.append(lower);
  if (data.crm?.breakdown) {
    const p = el("section", null, "panel");
    p.append(el("h2", "Sales pipeline"));
    p.append(link("Sales and marketing reports", "#/crm/reports"));
    const max = Math.max(1, ...Object.values(data.crm.breakdown));
    for (const [name, n] of Object.entries(data.crm.breakdown)) {
      const r = el("div", null, "bar-row"),
        track = el("div", null, "track"),
        fill = el("div", null, "fill");
      fill.style.width = (100 * n) / max + "%";
      track.append(fill);
      r.append(el("span", name), track, el("b", n));
      p.append(r);
    }
    lower.append(p);
  }
  const feed = el("section", null, "panel");
  feed.append(el("h2", "Recent activity"));
  events
    .sort((a, b) => b.created.localeCompare(a.created))
    .slice(0, 9)
    .forEach((e) => {
      const a = link(
        "",
        "#/" + [e.service, e.resource, e.record_id].join("/"),
        "event",
      );
      a.append(
        el("strong", e.description),
        el(
          "small",
          modules[e.service][0] + " · " + e.actor + " · " + fmtDate(e.created),
        ),
      );
      feed.append(a);
    });
  if (!events.length)
    feed.append(
      el(
        "p",
        "Activity appears here when your team creates or updates records.",
        "empty",
      ),
    );
  lower.append(feed);
}
function invoice(root, row) {
  const d = row.document;
  if (d.brand) {
    const brand = el("div", null, "brand");
    if (d.brand.logo) {
      const image = el("img", null, "company-logo");
      image.src = d.brand.logo;
      image.alt = "";
      brand.append(image);
    }
    brand.append(el("span", d.brand.name));
    root.append(brand);
    const contact = [d.brand.email, d.brand.phone].filter(Boolean).join(" · ");
    if (contact) root.append(el("p", contact));
  }
  root.append(
    el(
      "h2",
      (row.status === "Awaiting IRP"
        ? "Pending IRP registration · "
        : "Tax invoice · ") + row.number,
    ),
    definitions({
      issued: row.issued,
      due: row.due,
      order: row.order,
      status: row.status,
      currency: row.currency,
    }),
  );
  for (const [title, party] of [
    ["Supplier", d.seller],
    ["Billed to", d.buyer],
  ])
    root.append(el("h3", title), definitions(party));
  root.append(
    definitions({
      delivery_address: d.delivery_address,
      place_of_supply: row.place,
      reverse_charge: d.reverse_charge,
    }),
  );
  const keys = [
    "sku",
    "description",
    "hsn",
    "quantity",
    "unit",
    "price",
    "discount",
    "taxable",
    "gst",
    "cgst",
    "sgst",
    "utgst",
    "igst",
    "cess",
    "cess_amount",
    "total",
  ];
  root.append(
    table(
      keys.map(label),
      d.lines.map((l) => keys.map((k) => l[k])),
    ),
  );
  const totals = el("div", null, "invoice-totals");
  totals.append(
    definitions({
      ...d.totals,
      paid: row.paid,
      outstanding: currency(Number(row.total) - Number(row.paid)),
    }),
  );
  root.append(totals);
  if (row.irn) {
    root.append(definitions({ irn: row.irn }));
    const img = el("img");
    img.alt = "IRP signed QR code";
    img.width = 230;
    img.src = "/invoice-qr/" + row.id;
    root.append(img);
  }
  if (row.status !== "Awaiting IRP")
    root.append(
      el("p", "Authorised signatory ____________________", "note"),
      button("Print invoice", () => window.print(), "no-print"),
    );
}
let generation = 0;
async function render() {
  const version = ++generation;
  const [path, query = ""] = (location.hash.slice(1) || "/").split("?");
  const [service, key, id] = path.split("/").filter(Boolean),
    params = new URLSearchParams(query);
  const root = el("div");
  nav(service || "home");
  $("#crumb").textContent =
    "Workspace  /  " + (modules[service]?.[0] || "Overview");
  try {
    if (!service) await overview(root);
    else {
      if (!access[service])
        throw Error("This workspace is unavailable for your role.");
      const schema = (schemas[service] ||= await api(
        "/api/" + service + "/schema",
      ));
      const isReport = service === "crm" && key === "reports";
      const spec = isReport ? { title: "Reports" } : schema[key];
      if (!spec) throw Error("Unknown resource.");
      const base = "#/" + service + "/" + key,
        url = "/api/" + service + "/" + key;
      const head = title(root, id ? spec.singular : modules[service][0]);
      const tabs = el("div", null, "tabs");
      Object.entries(schema).forEach(([k, s]) =>
        tabs.append(
          link(s.title, "#/" + service + "/" + k, k === key ? "active" : ""),
        ),
      );
      if (service === "crm")
        tabs.append(link("Reports", "#/crm/reports", isReport ? "active" : ""));
      root.append(tabs);
      const open = (record, command) =>
        editor({
          service,
          spec,
          record,
          command,
          onSave: async (values) => {
            const result = await api(
              url +
                (record ? "/" + record.id : "") +
                (command ? "/" + command : ""),
              values,
            );
            const dest = base + "/" + result.id;
            if (location.hash === dest) await render();
            else location.hash = dest;
          },
        });
      if (isReport) {
        await report(root);
      } else if (!id) {
        if (spec.create && access[service] === "write")
          head.append(
            button(
              "+ New " + spec.singular.toLowerCase(),
              () => open(),
              "primary",
            ),
          );
        const result = await api(url + "?" + params),
          panel = el("section", null, "panel"),
          tools = el("div", null, "toolbar");
        tools.append(el("h2", spec.title + " (" + result.count + ")"));
        const search = el("form"),
          input = el("input");
        input.type = "search";
        input.placeholder = "Search records";
        input.ariaLabel = "Search records";
        input.value = params.get("q") || "";
        search.append(input, el("button", "Search"));
        search.onsubmit = (e) => {
          e.preventDefault();
          location.hash = base + "?q=" + encodeURIComponent(input.value);
        };
        tools.append(search);
        panel.append(tools);
        root.append(panel);
        if (result.items.length)
          panel.append(
            table(
              spec.columns.map(label),
              result.items.map((r) =>
                spec.columns.map((k, i) => {
                  const v = display(r.labels[k] || r[k]);
                  return i === 0
                    ? link(v, base + "/" + r.id)
                    : ["status", "stage"].includes(k)
                      ? el("span", v, "pill")
                      : v;
                }),
              ),
            ),
          );
        else
          panel.append(
            el(
              "p",
              input.value ? "No matching records." : "No records yet.",
              "empty",
            ),
          );
        if (result.pages > 1) {
          const pages = el("div", null, "pages");
          for (const [name, n] of [
            ["Previous", result.page - 1],
            ["Next", result.page + 1],
          ])
            if (n >= 1 && n <= result.pages) {
              const p = new URLSearchParams(params);
              p.set("page", n);
              pages.append(link(name, base + "?" + p));
            }
          panel.append(pages);
        }
      } else {
        const row = await api(url + "/" + id),
          panel = el("article", null, "record");
        root.append(link("← " + spec.title, base, "back"), panel);
        if (key === "invoice") invoice(panel, row);
        else {
          panel.append(el("h2", row.label));
          const values = {};
          for (const k of new Set([
            ...spec.columns,
            ...spec.fields.map((f) => f.name),
            ...spec.details,
          ])) {
            if (typeof row[k] === "object" && row[k] !== null) continue;
            values[k] = row.labels[k] || row[k];
          }
          panel.append(definitions(values));
          for (const f of spec.fields) {
            const val = row[f.name];
            if (f.type !== "JSONField" || !val) continue;
            panel.append(el("h3", f.label));
            if (Array.isArray(val) && val.length) {
              const keys = Object.keys(val[0]);
              panel.append(
                table(
                  keys.map(label),
                  val.map((r) => keys.map((k) => display(r[k]))),
                ),
              );
            } else if (!Array.isArray(val)) panel.append(definitions(val));
          }
        }
        if (access[service] === "write") {
          const actions = el("div", null, "actions");
          if (row.editable)
            actions.append(button("Edit record", () => open(row)));
          row.actions.forEach((k) =>
            actions.append(
              button(spec.actions[k].label, () => open(row, k), "primary"),
            ),
          );
          panel.append(actions);
        }
        if (service === "crm") await related(root, key, id);
      }
    }
  } catch (e) {
    root.append(el("p", e.message, "problem"), button("Retry", render));
  }
  if (version === generation) view.replaceChildren(root);
}
window.addEventListener("hashchange", render);
render();
