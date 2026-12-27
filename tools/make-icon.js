/* Turns assets/logo.svg (and logo-small.svg for 16 to 32 px) into assets/icon.ico,
   assets/icon-256.png and the installer's pictures. The results are committed, so
   you only need this after changing the drawing:  npm i playwright && node tools/make-icon.js */
const { chromium } = require("playwright"), fs = require("fs"), path = require("path");
const dir = path.join(__dirname, "..", "assets"), read = f => fs.readFileSync(path.join(dir, f), "utf8");

function ico(frames) {           // one PNG frame per size, each drawn at its own size
  const head = Buffer.alloc(6 + 16 * frames.length); head.writeUInt16LE(1, 2); head.writeUInt16LE(frames.length, 4);
  let at = head.length;
  frames.forEach(([size, png], i) => {
    const o = 6 + 16 * i; head[o] = head[o + 1] = size % 256; head.writeUInt16LE(1, o + 4); head.writeUInt16LE(32, o + 6);
    head.writeUInt32LE(png.length, o + 8); head.writeUInt32LE(at, o + 12); at += png.length;
  });
  return Buffer.concat([head, ...frames.map(f => f[1])]);
}

(async () => {
  const browser = await chromium.launch(), page = await browser.newPage();
  const shot = async (html, w, h, opts = {}) => {
    await page.setViewportSize({ width: w, height: h });
    await page.setContent(`<style>*{margin:0}svg{display:block}body{width:${w}px;height:${h}px;overflow:hidden}</style>${html}`);
    return page.screenshot({ omitBackground: true, ...opts });
  };
  const sized = (svg, n) => svg.replace(/width="\d+" height="\d+"/, `width="${n}" height="${n}"`);
  const big = read("logo.svg"), small = read("logo-small.svg"), frames = [];
  for (const n of [16, 20, 24, 32, 40, 48, 64, 128, 256]) frames.push([n, await shot(sized(n <= 32 ? small : big, n), n, n)]);
  fs.writeFileSync(path.join(dir, "icon.ico"), ico(frames));
  fs.writeFileSync(path.join(dir, "icon-256.png"), frames[frames.length - 1][1]);
  // the setup wizard's side picture and corner logo (Inno Setup 6 takes PNG from 6.3 on, so they are saved as BMP by make_icon.py)
  const side = `<div style="width:328px;height:628px;background:linear-gradient(#3b2146,#1c1022);display:grid;place-items:center">${sized(big, 250)}</div>`;
  fs.writeFileSync(path.join(dir, "setup-side.png"), await shot(side, 328, 628, { omitBackground: false }));
  fs.writeFileSync(path.join(dir, "setup-corner.png"), await shot(`<div style="background:#fff">${sized(big, 138)}</div>`, 138, 138, { omitBackground: false }));
  await browser.close();
  console.log("wrote icon.ico, icon-256.png, setup-side.png, setup-corner.png");
})();
