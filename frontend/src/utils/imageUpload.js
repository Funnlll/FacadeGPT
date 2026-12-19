const MAX_IMAGE_BYTES = 20 * 1024 * 1024;
const MIN_SIDE = 240;
const MAX_SIDE = 8000;
const COMPRESSED_MAX_SIDE = 2048;
const VALID_TYPES = new Set(["image/jpeg", "image/png", "image/bmp", "image/webp"]);

export async function compressUpload(file) {
  if (!VALID_TYPES.has(file.type)) throw new Error("仅支持 JPEG、PNG、BMP 或 WEBP 图像。");
  const image = await loadImage(file);
  validateShape(image.naturalWidth, image.naturalHeight);
  const scale = Math.min(1, COMPRESSED_MAX_SIDE / Math.max(image.naturalWidth, image.naturalHeight));
  const width = Math.round(image.naturalWidth * scale);
  const height = Math.round(image.naturalHeight * scale);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, width, height);
  context.drawImage(image, 0, 0, width, height);
  let quality = 0.88;
  let dataUrl = canvas.toDataURL("image/jpeg", quality);
  while (dataUrlBytes(dataUrl) > MAX_IMAGE_BYTES && quality > 0.55) {
    quality -= 0.08;
    dataUrl = canvas.toDataURL("image/jpeg", quality);
  }
  const size = dataUrlBytes(dataUrl);
  if (size > MAX_IMAGE_BYTES) throw new Error("压缩后仍超过 20MB，请换一张更小的图像。");
  return { dataUrl, width, height, name: file.name, size };
}

export function pointFromEvent(event, element, sourceImage) {
  const rect = element.getBoundingClientRect();
  return {
    x: clamp(((event.clientX - rect.left) / rect.width) * sourceImage.width, 0, sourceImage.width),
    y: clamp(((event.clientY - rect.top) / rect.height) * sourceImage.height, 0, sourceImage.height),
  };
}

export function boxFromDrag(start, current) {
  return {
    x: Math.min(start.x, current.x),
    y: Math.min(start.y, current.y),
    width: Math.abs(current.x - start.x),
    height: Math.abs(current.y - start.y),
  };
}

export function selectionToBbox(box) {
  return [Math.round(box.x), Math.round(box.y), Math.round(box.x + box.width), Math.round(box.y + box.height)];
}

export function selectionStyle(box, image) {
  return {
    left: `${(box.x / image.width) * 100}%`, top: `${(box.y / image.height) * 100}%`,
    width: `${(box.width / image.width) * 100}%`, height: `${(box.height / image.height) * 100}%`,
  };
}

export function formatBytes(bytes) {
  return bytes ? `${(bytes / 1024 / 1024).toFixed(2)}MB` : "0MB";
}

export function formatDate(value) {
  const date = new Date(value);
  return !value || Number.isNaN(date.getTime())
    ? "刚刚"
    : date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
    image.onerror = () => { URL.revokeObjectURL(url); reject(new Error("无法读取这张图像。")); };
    image.src = url;
  });
}

function validateShape(width, height) {
  if (width < MIN_SIDE || height < MIN_SIDE || width > MAX_SIDE || height > MAX_SIDE) {
    throw new Error("图像宽高需要在 240 到 8000 像素之间。");
  }
  const aspect = width / height;
  if (aspect < 1 / 8 || aspect > 8) throw new Error("图像宽高比需要在 1:8 到 8:1 之间。");
}

function dataUrlBytes(dataUrl) {
  return Math.floor(((dataUrl.split(",", 2)[1] || "").length * 3) / 4);
}

function clamp(value, min, max) { return Math.min(max, Math.max(min, value)); }
