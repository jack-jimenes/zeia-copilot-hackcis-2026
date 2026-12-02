import { copyFile, mkdir, writeFile } from "node:fs/promises";

const value = process.env.NEXT_PUBLIC_API_URL?.trim();
const origin = URL.canParse(value ?? "") ? new URL(value) : null;
if (!origin || origin.protocol !== "https:" || origin.username || origin.password ||
    origin.pathname !== "/" || origin.search || origin.hash) {
  throw new Error("Configura NEXT_PUBLIC_API_URL con el origen HTTPS del backend de ZEIA.");
}

const root = new URL("./", import.meta.url);
const output = new URL("dist/", root);
await mkdir(output, { recursive: true });
await Promise.all([
  ...["index.html", "admin.css", "app.js", "zeia-avatar.png"]
    .map(file => copyFile(new URL(file, root), new URL(file, output))),
  writeFile(new URL("api-config.js", output), `export const configuredApiOrigin = ${JSON.stringify(origin.origin)};\n`),
]);
