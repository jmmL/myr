// Use the browser's verified tensor layout. Relocate its virtual paths to a
// scratch directory for the native loader, then rehash the source descriptor.
import { createHash } from "node:crypto";
import { writeFile, readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [release, upstream] = process.argv.slice(2).map((p) => resolve(p));
const adapter = resolve(release, "native-engine.mjs");
await writeFile(adapter, (await readFile(upstream, "utf8")).concat("\nexport { leanFiles };\n"));
const { leanFiles } = await import(pathToFileURL(adapter));
const { files, source } = await leanFiles(await readFile(resolve(release, "basilisk-3.bin")));
const descriptorPath = resolve(release, "lean-import.json");
for (const [name, bytes] of files) {
  if (name !== "lean-import.json") await writeFile(resolve(release, name), bytes);
}
const descriptor = JSON.parse(new TextDecoder().decode(files.get("lean-import.json")));
for (const record of [descriptor.initialization, descriptor.parameters]) {
  record.path = resolve(release, record.path.split("/").pop());
}
const data = JSON.stringify(descriptor);
await writeFile(descriptorPath, data);
source.play_import = {
  path: descriptorPath,
  sha256: createHash("sha256").update(data).digest("hex"),
};
await writeFile(resolve(release, "native-source.json"), JSON.stringify(source));
