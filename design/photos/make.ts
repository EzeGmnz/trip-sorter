// Draws the made-up photos used for the review and the mockups. Run from anywhere: design/run.sh design/photos/make.ts [out] [names]
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { COVERS, SHOTS, sizeOf } from "./shots.ts";

const here = join(process.env.ROOT!, "design/photos");
const out = process.argv[2] ?? "/tmp/ts-design/photos";
const only = process.argv[3]?.split(",");
mkdirSync(out, { recursive: true });

const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"] });
const page = await browser.newPage();
page.on("console", (m) => console.log(m.text()));
await page.setContent("<canvas></canvas>");
await page.evaluate((source: string) => {
  const canvas = document.querySelector("canvas")!;
  const gl = canvas.getContext("webgl2", { preserveDrawingBuffer: true, premultipliedAlpha: true })!;
  const program = gl.createProgram()!;
  for (const [type, text] of [
    [gl.VERTEX_SHADER, "#version 300 es\nin vec2 p;void main(){gl_Position=vec4(p,0,1);}"],
    [gl.FRAGMENT_SHADER, source],
  ] as const) {
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) console.log(gl.getShaderInfoLog(shader));
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const at = (name: string) => gl.getUniformLocation(program, name);
  const copy = document.createElement("canvas");
  const pen = copy.getContext("2d")!;
  const layer = (w: number, h: number, values: Record<string, number>, blur: number) => {
    canvas.width = w;
    canvas.height = h;
    gl.uniform2f(at("R"), w, h);
    for (const [name, value] of Object.entries(values)) gl.uniform1f(at(name), value);
    // In strips, so the screen of whoever uses this Mac never waits for one long draw.
    gl.enable(gl.SCISSOR_TEST);
    for (let y = 0; y < h; y += 64) {
      gl.viewport(0, 0, w, h);
      gl.scissor(0, y, w, 64);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.finish();
    }
    pen.filter = blur ? `blur(${blur}px)` : "none";
    // A little larger when it's blurred, so the edges don't fade out.
    pen.drawImage(canvas, -blur * 2, -blur * 2, w + blur * 4, h + blur * 4);
  };
  (window as never as { draw: unknown }).draw = (w: number, h: number, values: Record<string, number>, blur: number) => {
    copy.width = w;
    copy.height = h;
    // Someone up close is in focus, and what's behind them isn't.
    const near = values.who >= 0 && values.var > 1.5;
    layer(w, h, { ...values, layer: 0, ...(near && { who: -1, var: 0 }) }, near ? 14 : blur);
    if (near) layer(w, h, { ...values, layer: 1 }, blur);
    return copy.toDataURL("image/jpeg", 0.86);
  };
}, readFileSync(join(here, "scenes.glsl"), "utf8"));

const started = Date.now();
for (const shot of [...SHOTS, ...COVERS]) {
  if (only && !only.includes(shot.name)) continue;
  const { w, h } = sizeOf(shot);
  const { scene, seed, tod = 0.4, cx = 0, cy = 0, zoom = 1, who = -1, look = 0, blur = 0 } = shot;
  const url: string = await page.evaluate(([w, h, values, blur]: [number, number, object, number]) => (window as never as { draw: (...a: unknown[]) => string }).draw(w, h, values, blur), [w, h, { scene, seed, tod, cx, cy, zoom, who, var: look }, blur]);
  writeFileSync(join(out, `${shot.name}.jpg`), Buffer.from(url.split(",")[1], "base64"));
}
console.log(`${SHOTS.length} shots, ${Date.now() - started} ms`);
await browser.close();
