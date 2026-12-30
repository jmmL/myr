// Replay the release weights using the unmodified upstream browser loader.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createWriteStream } from "node:fs";
import { readFile } from "node:fs/promises";
import { once } from "node:events";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [release, loader, output] = process.argv.slice(2);
const { compileEngine, createEngine, decompress, playGame } =
  await import(pathToFileURL(resolve(loader)));
const read = (name) => readFile(resolve(release, name));
const [archive, body, manifest] = await Promise.all([
  read("engine.wasm.gz"), read("basilisk-3.bin"),
  read("basilisk-3.manifest.json").then(JSON.parse),
]);
const digest = (data) => createHash("sha256").update(data).digest("hex");
assert.equal(digest(body),
  "605b2e78701db20eb122b6eb8e0feaa3a8287ed4e42b072f474775a8e45f16dd");
assert.equal(digest(archive),
  "d694ee9bcfb015f261c92442879af851c3d28593a4656ec86bb9771d46b99117");
assert.equal(digest(body), manifest.bot_sha256);
assert.equal(manifest.state_sha256,
  "36ac3d34e7a7a87acc1a08193f83e6e94ba741b7908bb1197c1309919d5f0553");

const engine = await createEngine(await compileEngine(await decompress(archive)), body);
const decks = engine.request({ op: "info" }).decks.map(({ id }) => id);
assert.equal(decks.length, 8);
const known = { seed: "130", decks: ["Spy", "Faeries"], startingSeat: 0 };
const expected = playGame(engine, known).trace;
assert.deepEqual(expected.result.life, [14, -13]);
assert.equal(expected.result.winner, 0);
assert.equal(expected.result.turn, 5);
assert.deepEqual(playGame(engine, known).trace, expected);

const stream = createWriteStream(output);
for (const [a, first] of decks.entries()) {
  for (const [b, second] of decks.entries()) {
    const game = 8 * a + b;
    const { trace } = playGame(engine, {
      seed: String(21300 + game), decks: [first, second], startingSeat: (a + b) % 2,
    });
    assert.equal(trace.result.reason, "game_over");
    if (!stream.write(JSON.stringify(trace) + "\n")) await once(stream, "drain");
  }
}
stream.end();
await once(stream, "finish");
