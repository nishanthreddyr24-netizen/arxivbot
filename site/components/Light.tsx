"use client";

import { useEffect, useRef } from "react";

/**
 * A page standing in a dark room with words cut out of it, lit from behind.
 *
 * The beams are not painted. For each point in the air, the shader follows the
 * line back to the lamp and asks whether it passes through a hole in the page.
 * Move the lamp and every beam swings from its own missing word.
 *
 * The page is placed over the element marked `data-page`, so the layout decides
 * where it stands and the shader follows.
 */

/** `_` runs are the holes. The text is ours, and every gap in it is a common one. */
const PAGE: [kind: "h" | "p" | "row", text: string][] = [
  ["h", "4   Implementation details"],
  [
    "p",
    "All linear layers are initialised with ______________ . We train for 100,000 steps with a batch size of 64 and a learning rate of ________ , which is warmed up over the first ______ steps. Dropout of 0.1 is applied ____________________ .",
  ],
  [
    "p",
    "Each block has 8 heads and a hidden size of 512. We found it helpful to normalise ____________ each block, with the epsilon left at ________ . Gradients are clipped to a norm of ______ .",
  ],
  ["h", "4.1   Data and sampling"],
  [
    "p",
    "Sequences longer than 512 tokens are ________________ , and shorter ones are padded with ______ . At test time we sample with a temperature of ________ . All other settings follow common practice __________________________ .",
  ],
  ["row", "Hidden size|512"],
  ["row", "Heads|8"],
  ["row", "Weight decay|______"],
  ["row", "Random seeds|________"],
];

const W = 1024;
const H = 1448;

/** Red channel: ink. Green channel: holes. */
function drawPage(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const c = canvas.getContext("2d")!;
  c.fillStyle = "#000";
  c.fillRect(0, 0, W, H);
  c.textBaseline = "alphabetic";
  c.globalCompositeOperation = "lighter";
  const left = 104;
  const right = W - 104;
  const size = 35;
  const lead = 54;
  let y = 150;
  const cut = (x: number, base: number, width: number) => {
    c.fillStyle = "#0f0";
    c.fillRect(x, base - size * 0.86, width, size * 1.16);
  };
  for (const [kind, text] of PAGE) {
    c.fillStyle = "#f00";
    if (kind === "h") {
      y += 22;
      c.font = `700 ${size * 1.12}px KaTeX_Main, "Times New Roman", serif`;
      c.fillText(text, left, y);
      y += lead * 1.25;
      continue;
    }
    c.font = `400 ${size}px KaTeX_Main, "Times New Roman", serif`;
    if (kind === "row") {
      const [name, value] = text.split("|");
      c.fillRect(left, y - lead * 0.72, right - left, 2);
      c.fillText(name, left + 8, y);
      const width = value.startsWith("_") ? value.length * 15 : c.measureText(value).width;
      if (value.startsWith("_")) cut(right - width, y, width);
      else c.fillText(value, right - width - 8, y);
      y += lead;
      continue;
    }
    const space = 10;
    const words = text.split(" ").map((w) => ({
      w,
      hole: w.startsWith("__"),
      width: w.startsWith("__") ? w.length * 15 : c.measureText(w).width,
      // A full stop after a hole sits against it.
      tight: w === "." || w === ",",
    }));
    let line: typeof words = [];
    const flush = (last: boolean) => {
      const used = line.reduce((sum, w) => sum + w.width, 0);
      const gaps = line.slice(1).filter((w) => !w.tight).length;
      const gap = last || !gaps ? space : (right - left - used) / gaps;
      let x = left;
      line.forEach((w, at) => {
        if (at && !w.tight) x += gap;
        if (w.hole) cut(x, y, w.width);
        else {
          c.fillStyle = "#f00";
          c.fillText(w.w, x, y);
        }
        x += w.width;
      });
      y += lead;
      line = [];
    };
    for (const word of words) {
      const used = line.reduce((sum, w) => sum + w.width + space, 0);
      if (line.length && !word.tight && used + word.width > right - left) flush(false);
      line.push(word);
    }
    flush(true);
    y += lead * 0.42;
  }
  return canvas;
}

const VERT = `#version 300 es
in vec2 p; void main(){ gl_Position = vec4(p,0.,1.); }`;

/** Shared by both passes: where the camera, the page, the floor and the lamp are. */
const SCENE = `#version 300 es
precision highp float;
uniform sampler2D page;
uniform vec2 res;      // pixels of this pass
uniform vec4 slot;     // page centre (xy) and height (z), as fractions of the canvas height
uniform vec2 lamp;     // where the lamp is, in page widths from the middle
uniform float on, time;
const float PH = 1.414;
const float YAW = 0.46;
const vec3 eye = vec3(0., .10, 3.4);
const float FLOOR = -PH*.5;
const vec3 N = vec3(-sin(YAW), 0., cos(YAW));   // out of the page, to the reader
const vec3 U = vec3(cos(YAW), 0., sin(YAW));
const float BACK = .62;                         // how far behind the page the lamp is
vec3 lampAt(){ return -N*BACK + U*lamp.x + vec3(0.,lamp.y,0.); }
vec3 ray(vec2 frag){
  vec2 q = (frag/res.y - slot.xy)/slot.z*PH;
  return normalize(vec3(q,0.) - eye);
}
vec2 uvAt(vec3 p){ return vec2(dot(p,U)+.5, .5 - p.y/PH); }
float inside(vec2 uv){ vec2 d = abs(uv-.5); return step(max(d.x,d.y), .5); }
// How much lamp light reaches a point. The further from the page, the softer the edge.
float reach(vec3 p, vec3 L){
  vec3 d = p - L;
  float front = dot(p, N);
  float cone = smoothstep(.52, .97, dot(normalize(d), N));
  float fall = cone/(.22 + dot(d,d));
  if (front <= 0.) return fall*.08;
  vec3 q = L + d*(BACK/(BACK+front));
  vec2 uv = uvAt(q);
  float lod = clamp(log2(1. + front*11.), 0., 4.6);
  vec2 soft = vec2(.003 + front*.008);
  vec2 e = abs(uv-.5);
  float body = smoothstep(.5+soft.x, .5-soft.x, max(e.x,e.y));
  return fall*mix(.3, textureLod(page, clamp(uv,0.,1.), lod).g, body);
}
float front(vec3 p){ return dot(p, N); }
float hash(vec2 p){ vec3 q = fract(vec3(p.xyx)*.1031); q += dot(q, q.yzx+33.33); return fract((q.x+q.y)*q.z); }
`;

/** The lit air, at low resolution. */
const AIR = `${SCENE}
out vec4 o;
void main(){
  vec3 rd = ray(gl_FragCoord.xy), L = lampAt();
  float end = 5.4;
  if (rd.y < 0.) end = min(end, (FLOOR-eye.y)/rd.y);
  float tp = -dot(eye,N)/dot(rd,N);
  vec3 hit = eye + rd*tp;
  if (tp > 0. && inside(uvAt(hit)) > .5 && texture(page, uvAt(hit)).g < .5) end = min(end, tp);
  float start = 1.1, n = 44., dt = (end-start)/n, sum = 0.;
  float t = start + dt*hash(gl_FragCoord.xy + fract(time)*61.);
  for (float i = 0.; i < n; i++, t += dt) {
    vec3 p = eye + rd*t;
    vec3 s = p*7. + vec3(time*.10, -time*.05, time*.07);
    float dust = .80 + .20*sin(s.x + 1.7*sin(s.y*1.3))*sin(s.z*1.1 + sin(s.x*.7));
    sum += reach(p, L)*dust*dt;
  }
  o = vec4(sqrt(clamp(sum*on*.40, 0., 1.)));
}`;

/** The page, the floor and the air in front of them. */
const ROOM = `${SCENE}
uniform sampler2D air;
out vec4 o;
const vec3 RED = vec3(.86,.006,.022), HOT = vec3(1.,.20,.11);
vec3 sheet(vec2 uv, vec3 p, vec3 L){
  vec4 t = texture(page, uv);
  // A little room light from the upper left, so the page can be read.
  float lit = .42 - .24*uv.y - .09*uv.x;
  vec3 paper = vec3(1.,.965,.945)*lit;
  vec3 d = p - L;
  float glow = on*.085/(.10 + dot(d,d) - BACK*BACK*.72);
  paper += RED*glow*.55;
  paper = mix(paper, vec3(.012,.008,.010), t.r*.94);
  return paper;
}
void main(){
  vec3 rd = ray(gl_FragCoord.xy), L = lampAt(), col = vec3(.0022,.0019,.0020);
  float tp = -dot(eye,N)/dot(rd,N), tf = rd.y < 0. ? (FLOOR-eye.y)/rd.y : 1e5;
  vec3 hp = eye + rd*tp; vec2 uv = uvAt(hp);
  bool onPage = inside(uv) > .5 && tp < tf;
  float hole = onPage ? texture(page, uv).g : 0.;
  // The floor, and what it reflects.
  vec3 back = col;
  if (tf < 40.) {
    vec3 p = eye + rd*tf;
    float far = exp(-max(tf-2.8,0.)*.55);
    float light = reach(p, L)*max(0., (L.y-FLOOR)/length(p-L) + .12);
    back += RED*light*on*(front(p) > 0. ? 5.0 : .55)*far;
    vec3 rr = vec3(rd.x,-rd.y,rd.z);
    float tr = -dot(p,N)/dot(rr,N);
    vec3 q = p + rr*tr; vec2 ruv = uvAt(q);
    if (tr > 0. && inside(ruv) > .5) {
      vec4 t = textureLod(page, ruv, 1.2 + tr*5.);
      vec3 m = mix(sheet(ruv, q, L), RED*2.2*on, t.g);
      back += m*.20*exp(-tr*3.2);
    }
  }
  // The lamp itself, seen through a hole.
  float ld = length(cross(L-eye, rd));
  vec3 behind = back + on*(HOT*3.2*exp(-ld*ld*16.) + RED*(2.6*exp(-ld*.75)));
  if (onPage) {
    col = mix(sheet(uv, hp, L), behind, smoothstep(.35,.65,hole));
    // The thickness of the paper, lit on the edge that faces the lamp.
    vec2 toL = normalize(uvAt(L)-uv+1e-4)*vec2(1.,.707)*.0032;
    float rim = clamp(texture(page, uv - toL).g - hole, 0., 1.);
    col += HOT*rim*on*.9;
    vec2 e = abs(uv-.5);
    col += RED*on*.5*smoothstep(.4965,.5,max(e.x, .5+(e.y-.5)*PH));
  } else col = back;
  vec2 px = 1.1/vec2(textureSize(air,0)), at = gl_FragCoord.xy/res;
  float a = texture(air,at).r*.4;
  a += (texture(air,at+px*vec2(1,.4)).r + texture(air,at+px*vec2(-.4,1)).r + texture(air,at-px*vec2(1,.4)).r + texture(air,at-px*vec2(-.4,1)).r)*.15;
  a *= a;
  col += mix(RED, HOT, a*.30)*pow(a,1.3)*3.5;
  col = 1. - exp(-col*1.22);
  col = pow(col, vec3(.4545));
  o = vec4(col + (hash(gl_FragCoord.xy+time)-.5)/190., 1.);
}`;

function program(gl: WebGL2RenderingContext, frag: string) {
  const made = gl.createProgram()!;
  for (const [kind, text] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, frag]] as const) {
    const shader = gl.createShader(kind)!;
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) ?? "shader");
    gl.attachShader(made, shader);
  }
  gl.bindAttribLocation(made, 0, "p");
  gl.linkProgram(made);
  if (!gl.getProgramParameter(made, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(made) ?? "link");
  return { made, at: (name: string) => gl.getUniformLocation(made, name) };
}

/** Runs the scene in `canvas` until the returned function is called. */
function start(canvas: HTMLCanvasElement, stage: HTMLElement): () => void {
  const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "high-performance" });
  if (!gl) return () => {};
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const airPass = program(gl, AIR);
  const roomPass = program(gl, ROOM);

  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

  const pageTexture = gl.createTexture();
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, pageTexture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, drawPage());
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  const sharp = gl.getExtension("EXT_texture_filter_anisotropic");
  if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);

  const airTexture = gl.createTexture();
  const airBuffer = gl.createFramebuffer();
  let airSize = [1, 1];
  let quality = 1;
  let slot = [0, 0, 1];

  const measure = () => {
    const box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const dpr = Math.min(devicePixelRatio || 1, 1.75) * (quality < 0.7 ? 0.75 : 1);
    canvas.width = Math.round(box.width * dpr);
    canvas.height = Math.round(box.height * dpr);
    airSize = [Math.max(2, Math.round(box.width * 0.5 * quality)), Math.max(2, Math.round(box.height * 0.5 * quality))];
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, airTexture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, airSize[0], airSize[1], 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    for (const [key, value] of [
      [gl.TEXTURE_MIN_FILTER, gl.LINEAR],
      [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
      [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE],
      [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
    ])
      gl.texParameteri(gl.TEXTURE_2D, key, value);
    gl.bindFramebuffer(gl.FRAMEBUFFER, airBuffer);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, airTexture, 0);
    const spot = stage.querySelector("[data-page]")?.getBoundingClientRect() ?? box;
    slot = [
      (spot.left + spot.width / 2 - box.left) / box.height,
      1 - (spot.top + spot.height / 2 - box.top) / box.height,
      spot.height / box.height,
    ];
  };

  const lamp = [0.1, 0.16];
  const aim = [0.1, 0.16];
  let steered = 0;
  const onMove = (event: PointerEvent) => {
    const box = canvas.getBoundingClientRect();
    // The lamp goes the other way, so the beams follow the pointer.
    aim[0] = 0.34 - ((event.clientX - box.left) / box.width) * 0.66;
    aim[1] = -0.18 + ((event.clientY - box.top) / box.height) * 0.56;
    steered = performance.now();
  };

  const draw = (time: number, on: number) => {
    for (const [pass, size, target] of [
      [airPass, airSize, airBuffer],
      [roomPass, [canvas.width, canvas.height], null],
    ] as const) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, target);
      gl.viewport(0, 0, size[0], size[1]);
      gl.useProgram(pass.made);
      gl.uniform1i(pass.at("page"), 0);
      if (pass === roomPass) gl.uniform1i(pass.at("air"), 1);
      gl.uniform2f(pass.at("res"), size[0], size[1]);
      gl.uniform4f(pass.at("slot"), slot[0], slot[1], slot[2], 0);
      gl.uniform2f(pass.at("lamp"), lamp[0], lamp[1]);
      gl.uniform1f(pass.at("on"), on);
      gl.uniform1f(pass.at("time"), time);
      if (pass === airPass) {
        // Reading and writing the same texture is not allowed.
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, null);
      } else {
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, airTexture);
      }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
  };

  let frame = 0;
  let seen = true;
  let began = 0;
  let last = 0;
  let slow = 0;
  const tick = (now: number) => {
    frame = 0;
    if (!seen || document.hidden) return;
    began ||= now;
    const step = now - last;
    last = now;
    // Drop detail on machines that can't keep up, once or twice, and stay there.
    slow = step > 26 && step < 200 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 24 && quality > 0.45) {
      quality *= 0.7;
      slow = 0;
      measure();
    }
    const t = (now - began) / 1000;
    if (now - steered > 4000) {
      aim[0] = 0.06 + 0.2 * Math.sin(t * 0.31);
      aim[1] = 0.14 + 0.13 * Math.sin(t * 0.23 + 1);
    }
    const ease = 1 - Math.exp(-Math.min(step, 60) / 420);
    lamp[0] += (aim[0] - lamp[0]) * ease;
    lamp[1] += (aim[1] - lamp[1]) * ease;
    const rise = Math.min(1, t / 1.6);
    draw(t, rise * rise * (3 - 2 * rise));
    wake();
  };
  const wake = () => {
    if (!still && !frame && seen && !document.hidden) frame = requestAnimationFrame(tick);
  };

  const resized = new ResizeObserver(() => {
    measure();
    if (still) draw(3, 1);
  });
  resized.observe(stage);
  const looked = new IntersectionObserver(([entry]) => {
    seen = entry.isIntersecting;
    last = performance.now();
    wake();
  });
  looked.observe(canvas);
  const onShow = () => {
    last = performance.now();
    wake();
  };
  document.addEventListener("visibilitychange", onShow);
  addEventListener("pointermove", onMove, { passive: true });
  measure();
  canvas.dataset.ready = "";
  if (still) draw(3, 1);
  else wake();
  return () => {
    cancelAnimationFrame(frame);
    seen = false;
    resized.disconnect();
    looked.disconnect();
    document.removeEventListener("visibilitychange", onShow);
    removeEventListener("pointermove", onMove);
  };
}

export function Light() {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const node = canvas.current;
    const stage = node?.closest<HTMLElement>("[data-stage]");
    if (!node || !stage) return;
    let stop = () => {};
    let gone = false;
    // The page is drawn in the paper's own typeface, so that has to be there first.
    // If it is slow, a fallback serif is better than an empty room.
    Promise.race([
      Promise.all([document.fonts.load("400 35px KaTeX_Main"), document.fonts.load("700 35px KaTeX_Main")]),
      new Promise((done) => setTimeout(done, 2500)),
    ])
      .catch(() => undefined)
      .then(() => {
        if (gone) return;
        try {
          stop = start(node, stage);
        } catch (cause) {
          // Without the picture the page is still complete.
          console.warn("The scene could not start.", cause);
        }
      });
    return () => {
      gone = true;
      stop();
    };
  }, []);
  return <canvas ref={canvas} aria-hidden className="light-scene" />;
}
