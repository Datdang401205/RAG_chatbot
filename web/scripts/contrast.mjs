import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const css = readFileSync(path.join(root, "app", "globals.css"), "utf8");

function variables(block) {
  const values = {};
  for (const match of block.matchAll(/(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    values[match[1]] = match[2];
  }
  return values;
}

const dark = variables(css.match(/:root\s*\{([\s\S]*?)\}/)?.[1] ?? "");
const light = variables(css.match(/html\[data-theme="light"\]\s*\{([\s\S]*?)\}/)?.[1] ?? "");

function rgb(hex) {
  const value = hex.replace("#", "");
  return [0, 2, 4].map((index) => parseInt(value.slice(index, index + 2), 16) / 255);
}

function luminance(hex) {
  const channels = rgb(hex).map((channel) =>
    channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function ratio(foreground, background) {
  const first = luminance(foreground);
  const second = luminance(background);
  return Number(((Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05)).toFixed(2));
}

const pairs = [
  ["body text", "text", "bg", 4.5],
  ["body muted", "muted", "bg", 4.5],
  ["panel text", "text", "panel", 4.5],
  ["panel muted", "muted", "panel", 4.5],
  ["panel accent", "accent", "panel", 4.5],
  ["accent button label", "accent-fg", "accent", 4.5],
  ["chat bubble label", "accent-fg", "accent", 4.5],
  ["panel-2 text", "text", "panel-2", 4.5],
  ["panel-2 muted", "muted", "panel-2", 4.5],
  ["danger badge", "danger", "danger-soft", 4.5],
  ["danger button label", "danger-fg", "danger", 4.5],
  ["success badge", "success", "success-soft", 4.5],
  ["warning badge", "warning", "warning-soft", 4.5],
  ["info badge", "info", "info-soft", 4.5],
];

const rows = [];
for (const [theme, tokens] of [
  ["dark", dark],
  ["light", light],
]) {
  for (const [label, foregroundToken, backgroundToken, required] of pairs) {
    const foreground = tokens[`--${foregroundToken}`];
    const background = tokens[`--${backgroundToken}`];
    const actual = ratio(foreground, background);
    rows.push({
      theme,
      pair: label,
      foregroundToken,
      backgroundToken,
      foreground,
      background,
      ratio: actual,
      required,
      pass: actual >= required ? "PASS" : "FAIL",
    });
  }
}

const failures = rows.filter((row) => row.pass === "FAIL").length;
const exitCode = failures ? 1 : 0;
const result = { rows, failures, exitCode };

writeFileSync(path.join(root, "contrast.json"), `${JSON.stringify(result, null, 2)}\n`, "utf8");
process.stdout.write("theme   pair                     fg       bg       ratio  required  result\n");
for (const row of rows) {
  process.stdout.write(
    `${row.theme.padEnd(7)} ${row.pair.padEnd(24)} ${row.foreground.padEnd(8)} ${row.background.padEnd(8)} ${String(row.ratio).padEnd(6)} ${String(row.required).padEnd(9)} ${row.pass}\n`,
  );
}
process.stdout.write(`exitCode: ${exitCode}\n`);
process.exitCode = exitCode;
