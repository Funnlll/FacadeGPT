import * as echarts from "echarts";
import { Info, RotateCcw } from "lucide-react";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";

const MODES = [
  { id: "3d", label: "三维" },
  { id: "lcce-lcc", label: "碳-成本" },
  { id: "lcce-sda", label: "碳-采光" },
  { id: "lcc-sda", label: "成本-采光" },
];
const METRICS = [
  { label: "LCCE", unit: "kgCO2/m2", direction: "down", hint: "越低越好" },
  { label: "LCC", unit: "yuan/m2", direction: "down", hint: "越低越好" },
  { label: "-sDA", unit: "%", direction: "down", hint: "越低越好" },
];
const COLORS = ["#f26b3a", "#2878d0", "#8b5cc7", "#c58212"];
const WORLD = { x: 3.2, y: 2.15, z: 2.8 };
const SCHEME_NAMES = {
  "single-lcce": "LCCE 最优",
  "single-lcc": "LCC 最优",
  "single-sda": "sDA 最优",
  balanced: "多目标综合平衡",
};

export default function ParetoSpaceChart({ schemes = [], dataUrl = "/data/pareto-space.json", isDemoProject = false }) {
  const [data, setData] = useState(null);
  const [mode, setMode] = useState("3d");
  const [viewKey, setViewKey] = useState(0);
  const [error, setError] = useState("");
  const chartRef = useRef(null);

  useEffect(() => {
    setData(null);
    setError("");
    fetch(dataUrl)
      .then((response) => { if (!response.ok) throw new Error("性能空间数据载入失败"); return response.json(); })
      .then(setData)
      .catch((err) => setError(err.message));
  }, [dataUrl]);

  const schemePoints = useMemo(() => schemes
    .filter((item) => item.performance)
    .map((item) => ({
      id: item.scheme_id,
      name: SCHEME_NAMES[item.strategy] || `方案 ${item.scheme_label}`,
      value: [Number(item.performance.lcce), Number(item.performance.lcc), Number(item.performance.sda)],
    }))
    .filter((point) => point.value.every(Number.isFinite)), [schemes]);

  useEffect(() => {
    if (!data || !chartRef.current) return undefined;
    if (mode === "3d") return renderThreeScene(chartRef.current, data, schemePoints);
    return renderTwoDimensional(chartRef.current, data, schemePoints, mode);
  }, [data, mode, schemePoints, viewKey]);

  const summary = data && schemePoints.length === 1
    ? summarizePoint(schemePoints[0], data.all)
    : data && schemePoints.length > 1
      ? `已叠加 ${schemePoints.length} 个项目方案，可旋转或切换二维视图比较其性能位置。`
      : null;

  return (
    <section className="pareto-space">
      <header className="pareto-head">
        <div>
          <span className="chart-label">{isDemoProject ? "WEST-FACING NSGA-III PERFORMANCE SPACE" : "GENERIC PERFORMANCE SPACE"}</span>
          <h2>{isDemoProject ? "广州西向遮阳设计性能空间" : "通用遮阳设计性能空间"}</h2>
          <p>{isDemoProject ? "基于广州西向 NSGA-III 优化结果，比较不同方案在碳排放、成本和采光之间的取舍。" : "比较不同遮阳方案在碳排放、成本和采光之间的取舍。"}</p>
        </div>
        <div className="visual-segments" role="tablist" aria-label="性能图维度">
          {MODES.map((item) => <button key={item.id} className={mode === item.id ? "active" : ""} onClick={() => setMode(item.id)}>{item.label}</button>)}
        </div>
      </header>

      <div className="pareto-explainer">
        <Info size={18} aria-hidden="true" />
        <div><strong>什么是帕累托最优解？</strong><p>当一个方案无法在不牺牲其他指标的情况下继续改善某项性能时，它就是一个帕累托最优解。</p></div>
        <div><strong>如何理解这张图？</strong><p>绿色点组成帕累托最优解集，彩色点是当前项目方案。为统一为“越低越好”，图中以 -sDA 表示采光目标；-sDA 越低，原始 sDA 越高。</p></div>
      </div>

      <div className="pareto-directions" aria-label="性能指标优选方向">
        {METRICS.map((metric) => (
          <div key={metric.label} className="lower">
            <strong>{metric.label}</strong>
            <span>{metric.hint}</span>
            <b aria-hidden="true">↓</b>
          </div>
        ))}
      </div>

      <div className="pareto-chart-frame">
        {error ? <div className="workspace-error">{error}</div> : <div className="pareto-canvas" ref={chartRef} />}
        {mode === "3d" && !error && (
          <button className="pareto-reset" type="button" title="恢复默认视角" aria-label="恢复默认视角" onClick={() => setViewKey((value) => value + 1)}>
            <RotateCcw size={16} />
          </button>
        )}
      </div>

      <div className="pareto-footer">
        <div className="pareto-legend">
          <span className="all">普通方案</span>
          <span className="front">帕累托最优解集</span>
          {schemePoints.map((point, index) => <span key={point.id} style={{ "--legend-color": COLORS[index % COLORS.length] }}>{point.name}</span>)}
        </div>
        <p>{summary || "当前项目暂无已保存方案。生成或保存遮阳方案后，其预测位置会自动叠加到性能空间中。"}</p>
      </div>
    </section>
  );
}

function renderThreeScene(element, data, schemePoints) {
  element.innerHTML = "";
  const width = Math.max(320, element.clientWidth);
  const height = Math.max(360, element.clientHeight);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf7faf8);
  scene.fog = new THREE.Fog(0xf7faf8, 18, 35);

  const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 100);
  const framingScale = Math.min(1.55, Math.max(1, 1.05 / (width / height)));
  camera.position.set(8.6 * framingScale, 6.5 * framingScale, 9.2 * framingScale);
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(width, height);
  element.appendChild(renderer.domElement);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.target.set(0, 0, 0);
  controls.minDistance = 7;
  controls.maxDistance = 26;
  controls.maxPolarAngle = Math.PI * 0.88;

  const allObjective = data.all.map(toObjectivePoint);
  const paretoObjective = data.pareto.map(toObjectivePoint);
  const schemeObjective = schemePoints.map((point) => ({ ...point, value: toObjectivePoint(point.value) }));
  const densePareto = fitParetoSurface(paretoObjective);
  const bounds = robustPointBounds(allObjective, densePareto, schemeObjective.map((point) => point.value));
  const visibleAll = allObjective.filter((point) => pointWithinBounds(point, bounds));
  const pointTexture = makePointTexture();

  const floor = new THREE.GridHelper(WORLD.x * 2, 8, 0xb7c3bd, 0xdfe6e2);
  floor.position.y = -WORLD.y;
  floor.material.transparent = true;
  floor.material.opacity = 0.72;
  scene.add(floor);
  addAxes(scene);
  scene.add(makePoints(visibleAll, bounds, 0x7f8f87, 0.055, 0.3, pointTexture));
  scene.add(makePoints(densePareto, bounds, 0x27ad87, 0.082, 0.7, pointTexture));
  scene.add(makePoints(paretoObjective, bounds, 0x057b5d, 0.115, 0.98, pointTexture));

  const pointLabels = document.createElement("div");
  pointLabels.className = "pareto-point-labels";
  element.appendChild(pointLabels);
  const labelEntries = [];
  schemeObjective.forEach((point, index) => {
    const color = COLORS[index % COLORS.length];
    const position = mapPoint(point.value, bounds);
    const marker = makeSchemeMarker(position, color);
    scene.add(marker);
    const label = document.createElement("span");
    label.textContent = point.name;
    label.style.setProperty("--point-color", color);
    pointLabels.appendChild(label);
    labelEntries.push({ label, position, offset: index * 18 });
  });

  const axisLabelLayer = document.createElement("div");
  axisLabelLayer.className = "pareto-axis-labels";
  element.appendChild(axisLabelLayer);
  const axisLabelEntries = [
    { text: "LCCE (kgCO2/m2)", color: "#d45b34", position: new THREE.Vector3(WORLD.x, -WORLD.y, -WORLD.z) },
    { text: "-sDA (%)", color: "#13936f", position: new THREE.Vector3(-WORLD.x, WORLD.y, -WORLD.z) },
    { text: "LCC (yuan/m2)", color: "#2878d0", position: new THREE.Vector3(-WORLD.x, -WORLD.y, WORLD.z) },
  ].map((entry) => {
    const label = document.createElement("span");
    label.textContent = entry.text;
    label.style.setProperty("--axis-color", entry.color);
    axisLabelLayer.appendChild(label);
    return { ...entry, label };
  });

  const interactionHint = document.createElement("small");
  interactionHint.className = "pareto-interaction-hint";
  interactionHint.textContent = "拖动旋转 · 滚轮缩放";
  element.appendChild(interactionHint);

  const updateLabels = () => {
    const currentWidth = Math.max(320, element.clientWidth);
    const currentHeight = Math.max(360, element.clientHeight);
    labelEntries.forEach(({ label, position, offset }) => placeLabel(label, position, camera, currentWidth, currentHeight, offset));
    axisLabelEntries.forEach(({ label, position }) => placeLabel(label, position, camera, currentWidth, currentHeight, -8));
  };

  let frame = 0;
  const draw = () => {
    controls.update();
    updateLabels();
    renderer.render(scene, camera);
    frame = requestAnimationFrame(draw);
  };
  draw();

  const resize = () => {
    const nextWidth = Math.max(320, element.clientWidth);
    const nextHeight = Math.max(360, element.clientHeight);
    camera.aspect = nextWidth / nextHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(nextWidth, nextHeight);
  };
  const observer = new ResizeObserver(resize);
  observer.observe(element);
  return () => {
    cancelAnimationFrame(frame);
    observer.disconnect();
    controls.dispose();
    renderer.dispose();
    pointTexture.dispose();
    element.innerHTML = "";
  };
}

function addAxes(scene) {
  const origin = new THREE.Vector3(-WORLD.x, -WORLD.y, -WORLD.z);
  const axes = [
    { direction: new THREE.Vector3(1, 0, 0), length: WORLD.x * 2 + 0.35, color: 0xd45b34 },
    { direction: new THREE.Vector3(0, 1, 0), length: WORLD.y * 2 + 0.35, color: 0x13936f },
    { direction: new THREE.Vector3(0, 0, 1), length: WORLD.z * 2 + 0.35, color: 0x2878d0 },
  ];
  axes.forEach(({ direction, length, color }) => {
    scene.add(new THREE.ArrowHelper(direction, origin, length, color, 0.22, 0.12));
  });
}

function makeSchemeMarker(position, color) {
  const group = new THREE.Group();
  const halo = new THREE.Mesh(
    new THREE.SphereGeometry(0.17, 20, 20),
    new THREE.MeshBasicMaterial({ color: 0xffffff }),
  );
  const dot = new THREE.Mesh(
    new THREE.SphereGeometry(0.115, 20, 20),
    new THREE.MeshBasicMaterial({ color }),
  );
  group.add(halo, dot);
  group.position.copy(position);
  return group;
}

function makePointTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64;
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.beginPath();
  context.arc(32, 32, 28, 0, Math.PI * 2);
  context.fill();
  return new THREE.CanvasTexture(canvas);
}

function makePoints(points, bounds, color, size, opacity, texture) {
  const values = [];
  points.forEach((point) => {
    const position = mapPoint(point, bounds);
    values.push(position.x, position.y, position.z);
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(values, 3));
  return new THREE.Points(geometry, new THREE.PointsMaterial({
    color,
    size,
    map: texture,
    alphaTest: 0.25,
    transparent: true,
    opacity,
    sizeAttenuation: true,
  }));
}

function mapPoint([lcce, lcc, sda], bounds) {
  return new THREE.Vector3(
    scale(lcce, bounds.min[0], bounds.max[0], -WORLD.x, WORLD.x),
    scale(sda, bounds.min[2], bounds.max[2], -WORLD.y, WORLD.y),
    scale(lcc, bounds.min[1], bounds.max[1], -WORLD.z, WORLD.z),
  );
}

function placeLabel(label, position, camera, width, height, offset = 0) {
  const projected = position.clone().project(camera);
  const visible = projected.z > -1 && projected.z < 1 && Math.abs(projected.x) < 1.08 && Math.abs(projected.y) < 1.08;
  label.style.display = visible ? "block" : "none";
  if (!visible) return;
  const left = (projected.x * 0.5 + 0.5) * width;
  const top = (-projected.y * 0.5 + 0.5) * height + offset;
  const halfWidth = Math.max(30, label.offsetWidth / 2);
  const labelHeight = Math.max(20, label.offsetHeight);
  label.style.left = `${Math.min(width - halfWidth - 4, Math.max(halfWidth + 4, left))}px`;
  label.style.top = `${Math.min(height - 8, Math.max(labelHeight + 4, top))}px`;
}

function renderTwoDimensional(element, data, schemePoints, mode) {
  element.innerHTML = "";
  const chart = echarts.init(element);
  const indexes = mode === "lcce-lcc" ? [0, 1] : mode === "lcce-sda" ? [0, 2] : [1, 2];
  const labels = METRICS.map((metric) => `${metric.label} (${metric.unit})`);
  const allObjective = data.all.map(toObjectivePoint);
  const paretoObjective = data.pareto.map(toObjectivePoint);
  const schemeObjective = schemePoints.map((point) => ({ ...point, value: toObjectivePoint(point.value) }));
  const densePareto = fitParetoSurface(paretoObjective);
  const map = (points) => points.map((point) => [point[indexes[0]], point[indexes[1]]]);
  const bounds = robustPointBounds(allObjective, densePareto, schemeObjective.map((point) => point.value));
  const visibleAll = allObjective.filter((point) => pointWithinBounds(point, bounds));
  const axis = (index, nameGap) => ({
    type: "value",
    name: `${labels[index]}  ${METRICS[index].direction === "up" ? "↑" : "↓"} ${METRICS[index].hint}`,
    nameLocation: "middle",
    nameGap,
    min: bounds.min[index],
    max: bounds.max[index],
    scale: true,
    splitNumber: 6,
    axisLine: { show: true, lineStyle: { color: "#7e8d85" } },
    axisLabel: { color: "#526159", formatter: (value) => formatMetric(value, index) },
    nameTextStyle: { color: "#33433b", fontWeight: 700 },
    splitLine: { lineStyle: { color: "#e3e9e6" } },
  });

  chart.setOption({
    animationDuration: 400,
    grid: { left: 82, right: 34, top: 34, bottom: 68, containLabel: false },
    tooltip: {
      trigger: "item",
      backgroundColor: "rgba(24, 34, 29, .94)",
      borderWidth: 0,
      textStyle: { color: "#fff", fontSize: 12 },
      formatter: (item) => `${item.seriesName}<br>${labels[indexes[0]]}: ${formatTooltipMetric(item.value[0], indexes[0])}<br>${labels[indexes[1]]}: ${formatTooltipMetric(item.value[1], indexes[1])}`,
    },
    xAxis: axis(indexes[0], 44),
    yAxis: axis(indexes[1], 62),
    series: [
      { name: "普通方案", type: "scatter", data: map(visibleAll), symbolSize: 5, itemStyle: { color: "#7f8f87", opacity: 0.25 }, large: true, z: 1 },
      { name: "帕累托最优解集（拟合）", type: "scatter", data: map(densePareto), symbolSize: 5, itemStyle: { color: "#27ad87", opacity: 0.58 }, large: true, z: 2 },
      { name: "帕累托最优解", type: "scatter", data: map(paretoObjective), symbolSize: 9, itemStyle: { color: "#057b5d", opacity: 0.96 }, z: 3 },
      ...schemeObjective.map((point, index) => ({
        name: point.name,
        type: "scatter",
        data: map([point.value]),
        symbolSize: 18,
        itemStyle: { color: COLORS[index % COLORS.length], borderColor: "#fff", borderWidth: 3 },
        label: { show: true, formatter: point.name, position: "top", distance: 8, color: "#26352e", fontSize: 11, fontWeight: 700 },
        z: 5,
      })),
    ],
  });
  const observer = new ResizeObserver(() => chart.resize());
  observer.observe(element);
  return () => { observer.disconnect(); chart.dispose(); element.innerHTML = ""; };
}

function toObjectivePoint([lcce, lcc, sda]) {
  // NSGA minimizes every objective, so daylight is represented as negative sDA.
  return [Number(lcce), Number(lcc), -Math.abs(Number(sda))];
}

function fitParetoSurface(points, columns = 44, rows = 36) {
  if (points.length < 3) return points;
  const xValues = points.map((point) => point[0]);
  const zValues = points.map((point) => point[1]);
  const xMin = Math.min(...xValues);
  const xMax = Math.max(...xValues);
  const zMin = Math.min(...zValues);
  const zMax = Math.max(...zValues);
  const xRange = Math.max(xMax - xMin, 1);
  const zRange = Math.max(zMax - zMin, 1);
  const sites = points.map((point) => ({
    x: (point[0] - xMin) / xRange,
    y: (point[1] - zMin) / zRange,
    value: point[2],
  }));
  const hull = convexHull(sites);
  if (hull.length < 3) return points;

  const fitted = [];
  for (let row = 0; row < rows; row += 1) {
    const v = row / (rows - 1);
    for (let column = 0; column < columns; column += 1) {
      const u = column / (columns - 1);
      if (!pointInPolygon({ x: u, y: v }, hull)) continue;
      const nearest = sites
        .map((site) => ({ site, distance: Math.hypot(site.x - u, site.y - v) }))
        .sort((left, right) => left.distance - right.distance)
        .slice(0, 8);
      let weightedValue = 0;
      let totalWeight = 0;
      nearest.forEach(({ site, distance }) => {
        const weight = 1 / (distance * distance + 0.0025);
        weightedValue += site.value * weight;
        totalWeight += weight;
      });
      fitted.push([
        xMin + u * xRange,
        zMin + v * zRange,
        weightedValue / totalWeight,
      ]);
    }
  }
  return fitted;
}

function convexHull(points) {
  const unique = [...new Map(points.map((point) => [`${point.x.toFixed(6)}:${point.y.toFixed(6)}`, point])).values()]
    .sort((left, right) => left.x - right.x || left.y - right.y);
  if (unique.length <= 2) return unique;
  const cross = (origin, left, right) => (left.x - origin.x) * (right.y - origin.y) - (left.y - origin.y) * (right.x - origin.x);
  const lower = [];
  unique.forEach((point) => {
    while (lower.length >= 2 && cross(lower.at(-2), lower.at(-1), point) <= 0) lower.pop();
    lower.push(point);
  });
  const upper = [];
  [...unique].reverse().forEach((point) => {
    while (upper.length >= 2 && cross(upper.at(-2), upper.at(-1), point) <= 0) upper.pop();
    upper.push(point);
  });
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

function pointInPolygon(point, polygon) {
  let inside = false;
  for (let current = 0, previous = polygon.length - 1; current < polygon.length; previous = current, current += 1) {
    const a = polygon[current];
    const b = polygon[previous];
    const intersects = ((a.y > point.y) !== (b.y > point.y))
      && point.x < ((b.x - a.x) * (point.y - a.y)) / (b.y - a.y) + a.x;
    if (intersects) inside = !inside;
  }
  return inside;
}

function robustPointBounds(allPoints, paretoPoints = [], schemePoints = []) {
  const min = [0, 1, 2].map((index) => quantile(allPoints.map((point) => point[index]), 0.01));
  const max = [0, 1, 2].map((index) => quantile(allPoints.map((point) => point[index]), 0.99));
  [...paretoPoints, ...schemePoints].forEach((point) => {
    point.forEach((value, index) => {
      if (!Number.isFinite(value)) return;
      min[index] = Math.min(min[index], value);
      max[index] = Math.max(max[index], value);
    });
  });
  min.forEach((value, index) => {
    const padding = Math.max((max[index] - value) * 0.06, index === 2 ? 2 : 1);
    min[index] = value - padding;
    max[index] += padding;
  });
  return { min, max };
}

function pointWithinBounds(point, bounds) {
  return point.every((value, index) => value >= bounds.min[index] && value <= bounds.max[index]);
}

function quantile(values, percentile) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return 0;
  const index = (sorted.length - 1) * percentile;
  const lower = Math.floor(index);
  const fraction = index - lower;
  return sorted[lower] + ((sorted[lower + 1] ?? sorted[lower]) - sorted[lower]) * fraction;
}

function formatMetric(value, index) {
  return index === 2 ? `${Number(value).toFixed(0)}%` : Number(value).toFixed(0);
}

function formatTooltipMetric(value, index) {
  if (index !== 2) return formatMetric(value, index);
  return `${Number(value).toFixed(0)}%（实际 sDA ${Math.abs(Number(value)).toFixed(0)}%）`;
}

function scale(value, min, max, outMin, outMax) {
  const bounded = Math.min(max, Math.max(min, value));
  return outMin + ((bounded - min) / Math.max(max - min, 1)) * (outMax - outMin);
}

function summarizePoint(point, all) {
  const [lcce, lcc, sda] = point.value;
  const percent = (value, index, higherIsBetter = false) => {
    const better = all.filter((item) => higherIsBetter ? item[index] <= value : item[index] >= value).length;
    return Math.round((better / all.length) * 100);
  };
  return `${point.name}的低碳、低成本和采光表现约优于普通方案中的 ${percent(lcce, 0)}%、${percent(lcc, 1)}% 和 ${percent(sda, 2, true)}%。`;
}
