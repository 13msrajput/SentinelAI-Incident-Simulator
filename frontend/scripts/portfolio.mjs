import console from "node:console";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { fileURLToPath } from "node:url";
import { dirname, resolve, extname } from "node:path";
import {
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
  lstatSync,
  existsSync,
} from "node:fs";
import { gzipSync } from "node:zlib";
import process from "node:process";
import { build } from "vite";
const project = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const root = resolve(project, "portfolio"),
  out = resolve(
    project,
    "../.local/portfolio" +
      (process.env.SENTINEL_REVIEW_ID?.match(/^[a-z0-9]+$/)
        ? "-" + process.env.SENTINEL_REVIEW_ID
        : ""),
  ),
  site = resolve(out, "site");
const hash = (data) => createHash("sha256").update(data).digest("hex");
const headers = {
  "Content-Security-Policy":
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
};
const read = (file) => readFileSync(resolve(site, file));
const artifact =
  /^(?:index\.html|vercel\.json|notices\.txt|assets\/[a-z0-9_-]+\.(?:js|css|woff2))$/i;
function verify() {
  const expected = JSON.parse(
    readFileSync(resolve(out, "integrity.json"), "utf8"),
  );
  const entries = readdirSync(site, { recursive: true, withFileTypes: true });
  const files = entries.filter((e) => !e.isDirectory());
  if (
    entries.some((e) => e.isSymbolicLink()) ||
    files.length !== Object.keys(expected).length
  )
    throw Error("Unexpected file inventory");
  let total = 0,
    gzip = 0;
  for (const [file, sha] of Object.entries(expected)) {
    if (!artifact.test(file) || !lstatSync(resolve(site, file)).isFile())
      throw Error("Unexpected file");
    const bytes = read(file);
    if (hash(bytes) !== sha) throw Error("Artifact differs from its manifest");
    if (
      !file.endsWith("woff2") &&
      /supabase|127\.0\.0\.1|localhost|VITE_|\/api\/v1|sourceMappingURL|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}/i.test(
        bytes.toString(),
      )
    )
      throw Error("Unsafe artifact " + file);
    total += bytes.length;
    if (!["vercel.json", "notices.txt"].includes(file))
      gzip += file.endsWith("woff2") ? bytes.length : gzipSync(bytes).length;
    console.log(file, bytes.length, sha);
  }
  console.log("Total bytes", total, "page gzip estimate including fonts", gzip);
  return expected;
}
async function compile() {
  const manifest = readFileSync(resolve(root, "evidence/manifest.json"));
  if (
    hash(manifest) !==
    "3efc9850f45884762d6d26f03c0fd8d00a79082c62b6977ad40465a4c48fc356"
  )
    throw Error("Unreviewed evidence inventory");
  for (const [name, item] of Object.entries(JSON.parse(manifest).files)) {
    if (
      hash(readFileSync(resolve(root, "evidence", name + ".json"))) !==
      item.sha256
    )
      throw Error("Evidence mismatch");
  }
  const result = await build({
    configFile: false,
    envDir: false,
    envPrefix: "SENTINEL_PORTFOLIO_UNUSED_",
    root,
    base: "./",
    publicDir: false,
    plugins: [
      {
        name: "sentinel-design-system",
        enforce: "pre",
        load(id) {
          if (!id.endsWith("/src/styles/app.css")) return;
          // Same M10 tokens, accessibility defaults, fonts and shell. Omit Tailwind and operational views.
          const css = readFileSync(id, "utf8");
          if (!css.includes(".nav-zone {"))
            throw Error("Review the shared console styles");
          return css.slice(
            css.indexOf("@font-face"),
            css.indexOf(".nav-zone {"),
          );
        },
      },
    ],
    build: {
      write: false,
      sourcemap: false,
      modulePreload: false,
      assetsInlineLimit: 0,
      rollupOptions: { output: { entryFileNames: "assets/[name]-[hash].js" } },
    },
  });
  const files = new Map();
  for (const chunk of result.output) {
    if (chunk.type === "chunk") {
      for (const id of Object.keys(chunk.modules)) {
        if (/supabase|\/src\/(?:services|features|api)\//i.test(id))
          throw Error("Unexpected application module");
      }
    }
    files.set(
      chunk.fileName,
      chunk.type === "chunk" ? chunk.code : chunk.source,
    );
  }
  const licenses = [
    "react",
    "react-dom",
    "scheduler",
    "lucide-react",
    "@fontsource-variable/inter",
    "@fontsource-variable/jetbrains-mono",
  ];
  files.set(
    "notices.txt",
    licenses
      .map(
        (name) =>
          name +
          "\n" +
          readFileSync(
            resolve(project, "node_modules", name, "LICENSE"),
            "utf8",
          ),
      )
      .join("\n\n"),
  );
  files.set(
    "vercel.json",
    JSON.stringify(
      {
        framework: null,
        buildCommand: null,
        installCommand: "",
        headers: [
          {
            source: "/(.*)",
            headers: Object.entries(headers).map(([key, value]) => ({
              key,
              value,
            })),
          },
        ],
      },
      null,
      2,
    ) + "\n",
  );
  const integrity = {};
  for (const [file, data] of [...files].sort(([a], [b]) => (a < b ? -1 : 1))) {
    if (!artifact.test(file)) throw Error("Unexpected output " + file);
    integrity[file] = hash(data);
  }
  // Never clean an existing directory. A changed build needs its own empty output.
  if (!existsSync(resolve(out, "integrity.json"))) {
    mkdirSync(resolve(site, "assets"), { recursive: true });
    for (const [file, data] of files)
      writeFileSync(resolve(site, file), data, { flag: "wx" });
    writeFileSync(
      resolve(out, "integrity.json"),
      JSON.stringify(integrity, null, 2) + "\n",
      { flag: "wx" },
    );
  } else if (JSON.stringify(integrity) !== JSON.stringify(verify()))
    throw Error("Build differs");
}
export function startPreview(port) {
  const expected = verify();
  const types = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".woff2": "font/woff2",
    ".txt": "text/plain",
  };
  const cache = new Map(
    Object.keys(expected)
      .filter((k) => k !== "vercel.json")
      .map((k) => ["/" + k, read(k)]),
  );
  return createServer((req, res) => {
    const file = req.url === "/" ? "/index.html" : req.url;
    const data = cache.get(file);
    if (!data || !["GET", "HEAD"].includes(req.method)) {
      res.writeHead(404, headers).end();
      return;
    }
    res.writeHead(200, {
      ...headers,
      "Cache-Control": "no-store",
      "Content-Type": types[extname(file)],
    });
    res.end(data);
  }).listen(port, "127.0.0.1", function () {
    console.log("http://127.0.0.1:" + this.address().port + "/");
  });
}
const command = process.argv[2];
if (command === "build") await compile();
if (command === "preview") startPreview(4192);
else if (command === "build" || command === "verify") verify();
