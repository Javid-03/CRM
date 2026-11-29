export const $ = (selector) => document.querySelector(selector);
export function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
export function link(text, href, cls) {
  const a = el("a", text, cls);
  a.href = href;
  return a;
}
export function button(text, action, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}
export const label = (key) =>
  ({
    sku: "SKU",
    hsn: "HSN/SAC",
    gst: "GST %",
    cess: "Cess %",
    discount: "Discount %",
    irn: "IRN",
    signed_qr: "Signed QR",
    gstin: "GSTIN",
    cgst: "CGST",
    igst: "IGST",
    utgst: "UTGST",
    sgst: "SGST",
    cess_amount: "Cess amount",
  })[key] || key.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
export async function api(path, data) {
  const options =
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": document.querySelector("[name=csrfmiddlewaretoken]")
              .value,
          },
          body: JSON.stringify(data),
        };
  const res = await fetch(path, options);
  if (res.status === 401 || res.redirected) {
    location.assign("/login/");
    throw Error("Please sign in.");
  }
  const result = await res.json().catch(() => ({}));
  if (!res.ok)
    throw Error(
      result.error ||
        "The request could not be completed (" + res.status + ").",
    );
  return result;
}
export function table(headers, rows) {
  const wrap = el("div", null, "table-wrap"),
    t = el("table"),
    head = t.createTHead().insertRow();
  headers.forEach((h) => head.append(el("th", h)));
  const body = t.createTBody();
  rows.forEach((cells) => {
    const row = body.insertRow();
    cells.forEach((value) => {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? "—";
    });
  });
  wrap.append(t);
  return wrap;
}
export const display = (value) =>
  typeof value === "boolean"
    ? value
      ? "Yes"
      : "No"
    : value == null || value === ""
      ? "—"
      : String(value);
export function definitions(data) {
  const dl = el("dl");
  Object.entries(data).forEach(([k, v]) =>
    dl.append(el("dt", label(k)), el("dd", display(v))),
  );
  return dl;
}
