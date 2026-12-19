// Rebuild ../vendor/vendor.js:  cd tools && npm install && npm run vendor
import { build } from "esbuild";
await build({
  entryPoints: ["vendor-entry.js"],
  bundle: true,
  format: "esm",
  minify: true,
  target: "es2020",
  outfile: "../vendor/vendor.js",
  legalComments: "eof",
});
console.log("wrote vendor/vendor.js");
