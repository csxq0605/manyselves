// 用 Chromium 把 SVG 渲染为宽 1600 像素的 PNG
const { chromium } = require('playwright');
const fs = require('fs'); const path = require('path');
(async () => {
  const [srcdir, outdir, ...names] = process.argv.slice(2);
  const browser = await chromium.launch();
  for (const n of names) {
    const svg = fs.readFileSync(path.join(srcdir, n + '.svg'), 'utf8');
    const m = svg.match(/width="([\d.]+)" height="([\d.]+)"/);
    const W = +m[1], H = +m[2];
    const scale = 1600 / W;
    const ctx = await browser.newContext({ viewport: { width: Math.ceil(W), height: Math.ceil(H) }, deviceScaleFactor: scale });
    const page = await ctx.newPage();
    const html = path.join(__dirname, '_' + n + '.html');
    fs.writeFileSync(html, `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#fff}</style></head><body>${svg}</body></html>`);
    await page.goto('file://' + path.resolve(html));
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(300);
    const el = await page.$('svg');
    await el.screenshot({ path: path.join(outdir, n + '.png') });
    await ctx.close();
    console.log('rendered', n, W, H);
  }
  await browser.close();
})();
