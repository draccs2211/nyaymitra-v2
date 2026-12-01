import { useEffect, useRef, useState, type RefObject } from "react";
import {
  AdditiveBlending, BufferAttribute, BufferGeometry, Color, Group, LineBasicMaterial, LineSegments,
  PerspectiveCamera, Points, Quaternion, Raycaster, Scene, ShaderMaterial, Vector2, Vector3, WebGLRenderer,
} from "three";

/**
 * The law constellation: every official-text section in the corpus
 * (public/data/constellation.json, built by scripts/build_constellation.py),
 * one point per section, one cluster per Act, sections threaded in order.
 */

export interface ConstellationData {
  acts: { title: string; short: string; domain: string; sections: [string, string][] }[];
}

export interface SectionRef { act: string; section: string }   // act = full title

interface Props {
  data: ConstellationData;
  /** Act (full title) whose cluster glows, e.g. while hovering the legend. */
  activeAct?: string | null;
  /** Sections drawn as bright points (the demo's citations). */
  highlights?: SectionRef[];
  /** Draw a fine line from the first highlight to this element (inside the same positioned parent). */
  anchorRef?: RefObject<HTMLElement | null>;
  /** Name written beside the first highlight, e.g. "Industrial Relations Code 2020, s.70". */
  anchorLabel?: string;
  /** Hover label text, given the act and section. */
  describe?: (act: ConstellationData["acts"][number], section: [string, string]) => string;
  onReady?: (ok: boolean) => void;
}

/** Direction (from the sphere's centre) the cited section turns to: towards the viewer and a little up,
 *  which lands it in the open sky above the example card. */
const FOCUS_DIR = new Vector3(0.1, 0.27, 0.96).normalize();

const COLORS = {
  base: new Color("#9DB8A6"),
  activeAct: new Color("#CFAE72"),
  highlight: new Color("#F6E3B0"),
};

// Small deterministic PRNG so the layout is the same on every visit
function prng(seed: number) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Cluster centres spread evenly over a sphere (Fibonacci lattice). */
function clusterCentres(n: number, radius: number): Vector3[] {
  const out: Vector3[] = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / Math.max(1, n - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const theta = golden * i;
    out.push(new Vector3(Math.cos(theta) * r, y * 0.8, Math.sin(theta) * r).multiplyScalar(radius));
  }
  return out;
}

export interface Layout {
  positions: Float32Array;
  index: { act: number; section: number }[];     // point -> (act, section)
  actRanges: [number, number][];                  // first point, count per act
  links: Float32Array;                            // line segments between neighbouring Act clusters
  centres: Float32Array;                          // one per Act: where its glow sits
}

/** Pure layout (tested): one point per section around its Act's centre. */
export function layoutConstellation(data: ConstellationData, radius = 5.2): Layout {
  const centres = clusterCentres(data.acts.length, radius);
  const total = data.acts.reduce((n, a) => n + a.sections.length, 0);
  const positions = new Float32Array(total * 3);
  const index: Layout["index"] = [];
  const actRanges: [number, number][] = [];
  const links: number[] = [];
  let p = 0;
  data.acts.forEach((act, ai) => {
    const rand = prng(ai * 9973 + act.sections.length);
    const spread = 0.22 + Math.cbrt(act.sections.length) * 0.11;   // tight clusters: one per Act
    const start = p;
    act.sections.forEach((_, si) => {
      // points on a soft shell around the centre, denser inside
      const u = rand() * 2 - 1, phi = rand() * Math.PI * 2;
      const s = Math.sqrt(1 - u * u), r = spread * (0.35 + 0.65 * Math.cbrt(rand()));
      const c = centres[ai];
      positions.set([c.x + Math.cos(phi) * s * r, c.y + u * r, c.z + Math.sin(phi) * s * r], p * 3);
      index.push({ act: ai, section: si });
      p++;
    });
    actRanges.push([start, act.sections.length]);
  });
  // each Act's cluster joined to its two nearest neighbours: constellation lines, not a tangle
  const seen = new Set<string>();
  centres.forEach((c, i) => {
    centres.map((d, j) => [j, c.distanceTo(d)] as const).filter(([j]) => j !== i)
      .sort((a, b) => a[1] - b[1]).slice(0, 2)
      .forEach(([j]) => {
        const key = i < j ? `${i}-${j}` : `${j}-${i}`;
        if (seen.has(key)) return;
        seen.add(key);
        links.push(c.x, c.y, c.z, centres[j].x, centres[j].y, centres[j].z);
      });
  });
  const centrePositions = new Float32Array(centres.flatMap((c) => [c.x, c.y, c.z]));
  return { positions, index, actRanges, links: new Float32Array(links), centres: centrePositions };
}

const VERTEX = /* glsl */ `
  attribute float size;
  attribute vec3 color;
  varying vec3 vColor;
  varying float vAlpha;
  uniform float pixelRatio;
  void main() {
    vColor = color;
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = size * pixelRatio * (26.0 / -mv.z);
    vAlpha = clamp(1.4 - (-mv.z - 8.0) * 0.12, 0.25, 1.0);   // farther points fade
    gl_Position = projectionMatrix * mv;
  }`;
// soft halo behind each Act's cluster
const GLOW_FRAGMENT = /* glsl */ `
  varying vec3 vColor;
  varying float vAlpha;
  void main() {
    float d = length(gl_PointCoord - 0.5);
    float a = exp(-d * d * 22.0) * 0.22;
    gl_FragColor = vec4(vColor, a * vAlpha);
  }`;
const FRAGMENT = /* glsl */ `
  varying vec3 vColor;
  varying float vAlpha;
  void main() {
    float d = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.1, d);
    if (a < 0.02) discard;
    gl_FragColor = vec4(vColor, a * vAlpha);
  }`;

export function Constellation({ data, activeAct = null, highlights = [], anchorRef, anchorLabel, describe, onReady }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const lineRef = useRef<SVGPathElement>(null);
  const labelRef = useRef<SVGTextElement>(null);
  const [hover, setHover] = useState<{ text: string; x: number; y: number } | null>(null);
  const state = useRef<{ activeAct: string | null; highlights: SectionRef[]; dirty: boolean }>(
    { activeAct, highlights, dirty: true });

  // feed prop changes to the running scene without rebuilding it
  useEffect(() => {
    state.current = { activeAct, highlights, dirty: true };
  }, [activeAct, highlights]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
    } catch {
      onReady?.(false);
      return;
    }
    const reduce = (() => {
      try { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; }
    })();
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(pixelRatio);
    renderer.setClearColor(0x000000, 0);
    host.appendChild(renderer.domElement);
    renderer.domElement.setAttribute("aria-hidden", "true");

    const scene = new Scene();
    const camera = new PerspectiveCamera(40, 1, 0.1, 100);
    camera.position.set(0, 0.6, 13.5);
    const group = new Group();
    group.rotation.set(0.32, -0.6, 0);
    // wide screens: sit up and to the right, clear of the example card below it
    const place = () => {
      const wide = host.clientWidth / Math.max(1, host.clientHeight) > 1.1;
      group.position.set(wide ? 0.9 : 0, wide ? 1.0 : 0.4, 0);
    };
    scene.add(group);

    const layout = layoutConstellation(data);
    const count = layout.index.length;
    const geometry = new BufferGeometry();
    geometry.setAttribute("position", new BufferAttribute(layout.positions, 3));
    const colors = new Float32Array(count * 3);
    const sizes = new Float32Array(count);
    geometry.setAttribute("color", new BufferAttribute(colors, 3));
    geometry.setAttribute("size", new BufferAttribute(sizes, 1));
    const material = new ShaderMaterial({
      vertexShader: VERTEX, fragmentShader: FRAGMENT, transparent: true, depthWrite: false,
      blending: AdditiveBlending, uniforms: { pixelRatio: { value: pixelRatio } },
    });
    const points = new Points(geometry, material);
    group.add(points);

    const glowGeo = new BufferGeometry();
    const actCount = data.acts.length;
    const glowColors = new Float32Array(actCount * 3);
    const glowSizes = new Float32Array(actCount);
    glowGeo.setAttribute("position", new BufferAttribute(layout.centres, 3));
    glowGeo.setAttribute("color", new BufferAttribute(glowColors, 3));
    glowGeo.setAttribute("size", new BufferAttribute(glowSizes, 1));
    const glowMat = new ShaderMaterial({
      vertexShader: VERTEX, fragmentShader: GLOW_FRAGMENT, transparent: true, depthWrite: false,
      blending: AdditiveBlending, uniforms: { pixelRatio: { value: pixelRatio } },
    });
    group.add(new Points(glowGeo, glowMat));

    const threadGeo = new BufferGeometry();
    threadGeo.setAttribute("position", new BufferAttribute(layout.links, 3));
    const threadMat = new LineBasicMaterial({ color: "#CFAE72", transparent: true, opacity: 0.16, depthWrite: false });
    group.add(new LineSegments(threadGeo, threadMat));

    const titleIndex = new Map(data.acts.map((a, i) => [a.title, i]));
    const pointOf = (ref: SectionRef): number | null => {
      const ai = titleIndex.get(ref.act);
      if (ai === undefined) return null;
      const si = data.acts[ai].sections.findIndex(([n]) => n === ref.section);
      return si < 0 ? null : layout.actRanges[ai][0] + si;
    };

    let anchorPoint: number | null = null;
    let focus: Quaternion | null = null;      // turn so the cited section faces the viewer
    let userMoved = false;
    const paint = () => {
      const { activeAct: act, highlights: hl } = state.current;
      const activeIdx = act ? titleIndex.get(act) ?? -1 : -1;
      const lit = new Set(hl.map(pointOf).filter((v): v is number => v !== null));
      const nextAnchor = hl.length ? pointOf(hl[0]) : null;
      if (nextAnchor !== anchorPoint) userMoved = false;   // a new citation: steer to it again
      anchorPoint = nextAnchor;
      focus = null;
      if (anchorPoint !== null) {
        const v = new Vector3().fromArray(layout.positions, anchorPoint * 3).normalize();
        focus = new Quaternion().setFromUnitVectors(v, FOCUS_DIR);
        if (reduce) group.quaternion.copy(focus);
      }
      for (let i = 0; i < count; i++) {
        const c = lit.has(i) ? COLORS.highlight : layout.index[i].act === activeIdx ? COLORS.activeAct : COLORS.base;
        colors.set([c.r, c.g, c.b], i * 3);
        sizes[i] = lit.has(i) ? 9 : layout.index[i].act === activeIdx ? 2.8 : 2.0;
      }
      geometry.attributes.color.needsUpdate = true;
      geometry.attributes.size.needsUpdate = true;
      for (let a = 0; a < actCount; a++) {
        const c = a === activeIdx ? COLORS.activeAct : COLORS.base;
        glowColors.set([c.r, c.g, c.b], a * 3);
        glowSizes[a] = (a === activeIdx ? 70 : 46) * (0.6 + Math.cbrt(layout.actRanges[a][1]) * 0.08);
      }
      glowGeo.attributes.color.needsUpdate = true;
      glowGeo.attributes.size.needsUpdate = true;
      state.current.dirty = false;
    };

    const resize = () => {
      const { clientWidth: w, clientHeight: h } = host;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = `${w}px`;
      renderer.domElement.style.height = `${h}px`;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      place();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(host);

    // drag to rotate (the wheel is left alone so the page keeps scrolling)
    let dragging = false, lastX = 0, lastY = 0, velY = 0, velX = 0;
    const onDown = (e: PointerEvent) => {
      dragging = true; userMoved = true; lastX = e.clientX; lastY = e.clientY; host.setPointerCapture(e.pointerId);
    };
    const onUp = (e: PointerEvent) => { dragging = false; try { host.releasePointerCapture(e.pointerId); } catch { /* ignore */ } };
    const raycaster = new Raycaster();
    raycaster.params.Points = { threshold: 0.09 };
    const pointer = new Vector2();
    const onMove = (e: PointerEvent) => {
      const rect = host.getBoundingClientRect();
      if (dragging) {
        velY = (e.clientX - lastX) * 0.005; velX = (e.clientY - lastY) * 0.004;
        group.rotation.y += velY; group.rotation.x = Math.max(-0.9, Math.min(0.9, group.rotation.x + velX));
        lastX = e.clientX; lastY = e.clientY;
        setHover(null);
        return;
      }
      pointer.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      const hit = raycaster.intersectObject(points)[0];
      if (hit && hit.index !== undefined && describe) {
        const { act, section } = layout.index[hit.index];
        setHover({ text: describe(data.acts[act], data.acts[act].sections[section]),
          x: e.clientX - rect.left, y: e.clientY - rect.top });
      } else {
        setHover(null);
      }
    };
    const onLeave = () => setHover(null);
    host.addEventListener("pointerdown", onDown);
    host.addEventListener("pointerup", onUp);
    host.addEventListener("pointermove", onMove);
    host.addEventListener("pointerleave", onLeave);

    // pause while off screen
    let visible = true;
    const io = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; });
    io.observe(host);

    const projected = new Vector3();
    const drawAnchorLine = () => {
      const path = lineRef.current;
      const label = labelRef.current;
      const target = anchorRef?.current;
      if (!path) return;
      if (anchorPoint === null || !target) {
        path.setAttribute("d", "");
        label?.setAttribute("visibility", "hidden");
        return;
      }
      projected.fromArray(layout.positions, anchorPoint * 3).applyMatrix4(group.matrixWorld).project(camera);
      const hostRect = host.getBoundingClientRect();
      const x1 = (projected.x * 0.5 + 0.5) * hostRect.width;
      const y1 = (-projected.y * 0.5 + 0.5) * hostRect.height;
      const t = target.getBoundingClientRect();
      const x2 = t.left - hostRect.left + t.width * 0.5;
      const y2 = t.top - hostRect.top;
      if (label) {
        label.setAttribute("x", (x1 + 12).toFixed(1));
        label.setAttribute("y", (y1 - 10).toFixed(1));
        label.setAttribute("visibility", "visible");
      }
      const mx = (x1 + x2) / 2;
      path.setAttribute("d", `M${x1.toFixed(1)},${y1.toFixed(1)} C${mx.toFixed(1)},${y1.toFixed(1)} ${mx.toFixed(1)},${y2.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`);
    };

    let raf = 0;
    let last = performance.now();
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      if (!visible) return;
      if (state.current.dirty) paint();
      if (!reduce && !dragging) {
        if (focus && !userMoved) {
          group.quaternion.slerp(focus, 1 - Math.exp(-dt * 2.2));
        } else {
          group.rotation.y += dt * 0.045 + velY * 0.9;
          velY *= 0.92; velX *= 0.92;
        }
      }
      renderer.render(scene, camera);
      drawAnchorLine();
    };
    paint();
    raf = requestAnimationFrame(frame);
    onReady?.(true);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
      host.removeEventListener("pointerdown", onDown);
      host.removeEventListener("pointerup", onUp);
      host.removeEventListener("pointermove", onMove);
      host.removeEventListener("pointerleave", onLeave);
      geometry.dispose(); material.dispose(); threadGeo.dispose(); threadMat.dispose();
      glowGeo.dispose(); glowMat.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
    // the scene is built once per data set; props flow in through `state`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  return (
    <div className="cn" ref={hostRef}>
      <svg className="cn-line" aria-hidden="true">
        <path ref={lineRef} />
        <text ref={labelRef} className="cn-label" visibility="hidden">{anchorLabel}</text>
      </svg>
      {hover && (
        <div className="cn-tip" style={{ left: hover.x, top: hover.y }} role="status">{hover.text}</div>
      )}
    </div>
  );
}
