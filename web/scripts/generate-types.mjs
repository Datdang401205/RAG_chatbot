import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const openapi = JSON.parse(readFileSync(path.join(root, "backend", "openapi.json"), "utf8"));
const schemas = openapi.components?.schemas ?? {};

function pascal(value) {
  return value
    .replace(/[^A-Za-z0-9]+/g, " ")
    .trim()
    .split(/\s+/)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join("");
}

function refName(ref) {
  return pascal(ref.split("/").pop());
}

function render(schema) {
  if (schema === null) return "null";
  if (!schema || typeof schema !== "object") return "unknown";
  if (schema.$ref) return refName(schema.$ref);
  if (schema.anyOf) {
    const parts = schema.anyOf.map(render);
    const unique = [...new Set(parts)];
    return unique.length === 1 ? unique[0] : `(${unique.join(" | ")})`;
  }
  if (schema.allOf) return schema.allOf.map(render).join(" & ");
  if (schema.enum) return schema.enum.map((item) => JSON.stringify(item)).join(" | ");
  if (schema.properties) {
    const required = new Set(schema.required ?? []);
    const lines = Object.entries(schema.properties).map(([key, value]) => {
      const safe = /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(key) ? key : JSON.stringify(key);
      const optional = required.has(key) ? "" : "?";
      return `  ${safe}${optional}: ${render(value)};`;
    });
    return `{\n${lines.join("\n")}\n}`;
  }
  if (schema.type === "array") {
    const item = render(schema.items);
    return /^[A-Za-z_$][A-Za-z0-9_$|() ]*$/.test(item) && !item.includes(" ") ? `${item}[]` : `Array<${item}>`;
  }
  if (schema.type === "null") return "null";
  if (schema.type === "integer" || schema.type === "number") return "number";
  if (schema.type === "boolean") return "boolean";
  if (schema.type === "string") return "string";
  if (schema.type === "object") return "Record<string, unknown>";
  return "unknown";
}

const output = Object.keys(schemas)
  .sort()
  .map((name) => `export type ${pascal(name)} = ${render(schemas[name])};`)
  .join("\n\n");

writeFileSync(path.join(root, "web", "lib", "types.ts"), `${output}\n`, "utf8");
process.stdout.write(`generated ${Object.keys(schemas).length} types\n`);
