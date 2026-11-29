import { $, el, button, label, api } from "./ui.js";

function input(type, value, required = false) {
  const node = el("input");
  node.type = type;
  if (type === "checkbox") node.checked = Boolean(value);
  else node.value = value ?? "";
  node.required = required;
  return node;
}
function select(options, value) {
  const node = el("select");
  options.forEach(([k, v]) => node.add(new Option(v, k)));
  node.value = value ?? "";
  return node;
}
function field(title, control, hint) {
  const wrap = el("label", title);
  wrap.append(control);
  if (hint) wrap.append(el("small", hint, "hint"));
  return wrap;
}
function rowsEditor(f, value) {
  const group = el("div", null, "field"),
    rows = el("div");
  group.append(el("strong", f.label), el("small", f.hint, "hint"), rows);
  const entries = new Map();
  function add(initial = {}) {
    const box = el("fieldset", null, "row-fields"),
      controls = {};
    const keys = f.schemaBuilder
      ? ["key", "type", "required", "options"]
      : f.rows;
    keys.forEach((k) => {
      let control;
      if (f.schemaBuilder && k === "type")
        control = select(
          ["text", "number", "date", "boolean", "choice"].map((v) => [v, v]),
          initial[k] || "text",
        );
      else if (f.schemaBuilder && k === "required")
        control = input("checkbox", initial[k]);
      else
        control = input(
          "text",
          Array.isArray(initial[k]) ? initial[k].join(", ") : initial[k],
        );
      box.append(
        field(
          k === "options" ? "Options (comma separated)" : label(k),
          control,
        ),
      );
      controls[k] = control;
    });
    box.append(
      button("Remove", () => {
        entries.delete(box);
        box.remove();
      }),
    );
    rows.append(box);
    entries.set(box, controls);
  }
  (value || []).forEach(add);
  if (!value?.length && f.required) add();
  group.append(button(f.schemaBuilder ? "Add field" : "Add row", () => add()));
  return [
    group,
    () =>
      [...entries.values()].map((controls) =>
        Object.fromEntries(
          Object.entries(controls).map(([k, c]) => [
            k,
            c.type === "checkbox"
              ? c.checked
              : k === "options" && f.schemaBuilder
                ? c.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean)
                : c.value.trim(),
          ]),
        ),
      ),
  ];
}
async function relationEditor(service, f, value, currentLabel) {
  const node = select([], ""),
    search = input("search", "");
  search.placeholder = "Find " + f.label.toLowerCase();
  search.setAttribute("aria-label", search.placeholder);
  node.required = f.required;
  let seq = 0;
  async function load() {
    const request = ++seq;
    const data = await api(
      "/api/" +
        service +
        "/" +
        f.relation +
        "?q=" +
        encodeURIComponent(search.value),
    );
    if (seq !== request) return;
    const selected = node.value || value;
    node.replaceChildren(new Option("Select…", ""));
    data.items.forEach((i) => node.add(new Option(i.label, i.id)));
    if (selected && ![...node.options].some((o) => o.value === selected))
      node.add(new Option(currentLabel || selected, selected));
    node.value = selected || "";
  }
  let timer;
  search.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(
      () => load().catch((e) => ($("#error").textContent = e.message)),
      200,
    );
  };
  await load();
  const box = el("div");
  box.append(search, field(f.label, node, f.hint));
  return [box, () => node.value, node];
}
export async function editor({ service, spec, record, command, onSave }) {
  const dialog = $("#modal"),
    fields = $("#fields"),
    error = $("#error");
  fields.replaceChildren();
  error.textContent = "";
  $("#form-title").textContent = command
    ? spec.actions[command].label
    : (record ? "Edit " : "New ") + spec.singular.toLowerCase();
  const desc = command
    ? spec.actions[command].fields.map((k) =>
        typeof k === "string"
          ? { name: k, label: label(k), required: true, type: "CharField" }
          : k,
      )
    : spec.fields;
  const getters = {},
    controls = {};
  dialog.showModal();
  $("#save").disabled = true;
  try {
    for (const f of desc) {
      const val = record?.[f.name] ?? f.default;
      let wrap, read, control;
      if (f.rows || f.schemaBuilder) [wrap, read] = rowsEditor(f, val);
      else if (f.relation)
        [wrap, read, control] = await relationEditor(
          service,
          f,
          val,
          record?.labels?.[f.name],
        );
      else if (f.attributeSource) {
        wrap = el("fieldset");
        const inner = el("div");
        wrap.append(el("legend", f.label), inner);
        let attrs = {},
          rev = 0;
        const category = controls[f.attributeSource];
        async function rebuild() {
          const version = ++rev;
          const c = category.value
            ? await api("/api/inventory/category/" + category.value)
            : { schema: [] };
          if (rev !== version) return;
          attrs = {};
          inner.replaceChildren();
          for (const a of c.schema || []) {
            const v = val?.[a.key];
            const n =
              a.type === "choice"
                ? select([["", "Select…"], ...a.options.map((o) => [o, o])], v)
                : input(
                    { boolean: "checkbox", number: "number", date: "date" }[
                      a.type
                    ] || "text",
                    v,
                  );
            n.required = Boolean(a.required && a.type !== "boolean");
            if (n.type === "number") n.step = "any";
            inner.append(field(label(a.key), n));
            attrs[a.key] = n;
          }
        }
        category.onchange = () =>
          rebuild().catch((e) => (error.textContent = e.message));
        await rebuild();
        read = () =>
          Object.fromEntries(
            Object.entries(attrs).map(([k, n]) => [
              k,
              n.type === "checkbox" ? n.checked : n.value,
            ]),
          );
      } else {
        if (f.choices) control = select([["", "Select…"], ...f.choices], val);
        else if (["TextField", "JSONField"].includes(f.type)) {
          control = el("textarea");
          control.value =
            f.type === "JSONField"
              ? JSON.stringify(val ?? {}, null, 2)
              : (val ?? "");
        } else
          control = input(
            {
              EmailField: "email",
              DateField: "date",
              DecimalField: "number",
              BooleanField: "checkbox",
            }[f.type] || "text",
            val,
          );
        if (control.type === "number") control.step = "any";
        control.required = Boolean(f.required && control.type !== "checkbox");
        wrap = field(f.label, control, f.hint);
        read = () =>
          control.type === "checkbox"
            ? control.checked
            : f.type === "JSONField"
              ? JSON.parse(control.value || "{}")
              : control.value;
      }
      fields.append(wrap);
      getters[f.name] = read;
      controls[f.name] = control;
    }
    if (!desc.length)
      fields.append(
        el("p", "Apply this action to " + record.label + "?", "note"),
      );
    $("#save").disabled = false;
  } catch (e) {
    error.textContent = e.message;
    return;
  }
  $("#editor").onsubmit = async (event) => {
    event.preventDefault();
    $("#save").disabled = true;
    error.textContent = "";
    try {
      const values = Object.fromEntries(
        Object.entries(getters).map(([k, get]) => [k, get()]),
      );
      if (record && !command) values._updated = record.updated;
      await onSave(values);
      dialog.close();
    } catch (e) {
      error.textContent = e.message;
    } finally {
      $("#save").disabled = false;
    }
  };
}
$("#cancel").onclick = $("#close").onclick = () => $("#modal").close();
