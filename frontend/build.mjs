// Construction de l'interface avec esbuild : dist/index.html + dist/assets/*-[hash].{js,css}.
// Reprise simplifiée de Maze (frontend/build.mjs) : sans éditeur ni catalogues de traduction.
import { build, context } from 'esbuild';
import { readFile, writeFile, rm, mkdir, cp } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));
const dist = path.join(root, 'dist');
const watch = process.argv.includes('--watch');

const writeIndex = async (metafile) => {
  const outputs = Object.keys(metafile.outputs);
  const js = outputs.find((f) => f.endsWith('.js'));
  const css = outputs.find((f) => f.endsWith('.css'));
  const rel = (f) => '/' + path.relative(dist, path.join(root, f)).split(path.sep).join('/');
  let html = await readFile(path.join(root, 'index.html'), 'utf8');
  html = html
    .replace('<!--CSS-->', css ? `<link rel="stylesheet" href="${rel(css)}">` : '')
    .replace('<!--JS-->', `<script type="module" src="${rel(js)}"></script>`);
  await writeFile(path.join(dist, 'index.html'), html);
};

const options = {
  absWorkingDir: root,
  entryPoints: [path.join(root, 'src/main.jsx')],
  bundle: true,
  outdir: path.join(dist, 'assets'),
  entryNames: watch ? '[name]' : '[name]-[hash]',
  format: 'esm',
  minify: !watch,
  sourcemap: watch ? 'inline' : false,
  jsx: 'automatic',
  target: ['es2020'],
  metafile: true,
  logLevel: 'info',
  define: { 'process.env.NODE_ENV': JSON.stringify(watch ? 'development' : 'production') },
  plugins: [{
    name: 'index-html',
    setup(b) {
      b.onEnd(async (result) => { if (result.metafile) await writeIndex(result.metafile); });
    },
  }],
};

await rm(dist, { recursive: true, force: true });
await mkdir(dist, { recursive: true });
await cp(path.join(root, 'public'), dist, { recursive: true });

if (watch) {
  const ctx = await context(options);
  await ctx.watch();
} else {
  await build(options);
}
