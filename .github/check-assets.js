// CI sanity check: extract inline <script> blocks from the bundled web app
// and verify they parse. Fails the build early if the HTML is corrupted.
const fs = require("fs");
const vm = require("vm");

const file = process.argv[2] || "app/src/main/assets/index.html";
const html = fs.readFileSync(file, "utf8");

const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
if (scripts.length < 2) {
  throw new Error(`expected at least 2 inline scripts in ${file}, found ${scripts.length}`);
}
scripts.forEach((src, i) => {
  new vm.Script(src, { filename: `${file}#script${i}` });
});
console.log(`assets OK: ${scripts.length} script block(s), ${html.length} bytes`);
