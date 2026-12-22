// Use the installed Studio's catalog and payload mapper, including custom video models.
const fs = require("node:fs");
const path = require("node:path");
const ts = require(path.resolve("node_modules/typescript"));
require.extensions[".ts"] = (mod, filename) => {
  const { outputText } = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 }
  });
  mod._compile(outputText, filename);
};
const { MODELS, getModel, parseSettings } = require(path.resolve("src/generation/catalog/index.ts"));
const input = JSON.parse(fs.readFileSync(0, "utf8"));
if (!input.model) {
  process.stdout.write(JSON.stringify(MODELS.map(({id, label, surface}) => ({id, label, surface}))));
} else {
  const model = getModel(input.model);
  if (!input.prompt) {
    process.stdout.write(JSON.stringify(model));
  } else {
    const { toPlatform } = require(path.resolve("src/generation/to-platform.ts"));
    const settings = parseSettings(model, input.settings);
    process.stdout.write(JSON.stringify(toPlatform({...input, settings})));
  }
}
