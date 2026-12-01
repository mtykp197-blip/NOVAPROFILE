// Decode the endpoint map of the site.
//
// The bundle keeps its API paths in a rotated string table and decodes
// them through a helper.  This script lifts the table and the decoder
// out of the downloaded chunk, lets the chunk's own rotation run, and
// prints the paths.
const fs = require("fs");
const path = require("path");

const root = process.argv[2] || path.join(__dirname, "..", "..", "bsjs");
const chunk = fs.readFileSync(path.join(root, "BnVl8l6v.js"), "utf8");

function grab(text, startPat, endPat) {
  const m = text.match(startPat);
  if (!m) throw new Error(`pattern not found: ${startPat}`);
  const start = m.index;
  const e = text.slice(start).match(endPat);
  if (!e) throw new Error(`end pattern not found for ${startPat}`);
  return text.slice(start, start + e.index + e[0].length);
}

const table = grab(chunk, /function Un\(\)\{const e=\[/, /\];return Un=function\(\)\{return e\},Un\(\)\}/);
const decoder = grab(chunk, /function Jt\(e,t\)\{const n=Un\(\);/, /,Jt\(e,t\)\}/);
const rotation = chunk.match(/\(function\(e,t\)\{const n=Jt,r=e\(\);for\(;;\)try\{[\s\S]*?\}\)\(Un,\d+\);/);

const program = `
${table}
${decoder}
${rotation[0]}
console.log(JSON.stringify({
  apiPrefix: Jt(555),
  postBrowser: Jt(517),
  postBrowserVersion: Jt(500) + "rsion",
  postHardware: "hardware",
  postGeo: Jt(537),
  postLanguage: Jt(544),
  postScan: Jt(526),
  browserFeature: Jt(542) + "atures",
  postIPCounter: Jt(532),
  getSyncTime: Jt(538),
  tls: Jt(499),
  getExchangeRate: Jt(527) + "ate",
}, null, 2));
`;

const script = path.join(root, "_endpoints.js");
fs.writeFileSync(script, program, "utf8");
const result = require("child_process").spawnSync(process.execPath, [script], {
  encoding: "utf8",
});
process.stdout.write(result.stdout || "");
process.stderr.write(result.stderr || "");
