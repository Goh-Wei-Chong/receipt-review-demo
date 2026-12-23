import { writeFile } from "node:fs/promises";
import { scanSamples } from "./sample-reader.mjs";

const samples = await scanSamples();
await writeFile(
  new URL("../samples.js", import.meta.url),
  "// Generated from fictional images with scripts/samples.mjs.\nexport const samples = " +
    JSON.stringify(samples, null, 2) +
    ";\n",
);
