import { ArrowLeft, ChartScatter, Check, Crop, Download, ImagePlus, LoaderCircle, LockKeyhole, Sparkles, Trash2, Upload, X, ZoomIn } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ThreeDViewer from "../components/ThreeDViewer.jsx";
import { api, assetUrl } from "../api/client";
import {
  boxFromDrag, compressUpload, formatBytes, formatDate, pointFromEvent, selectionStyle, selectionToBbox,
} from "../utils/imageUpload.js";

const MIN_DEMO_RENDER_GENERATION_MS = 1800;

function waitForMinimum(startedAt, duration) {
  const remaining = duration - (Date.now() - startedAt);
  return remaining > 0 ? new Promise((resolve) => window.setTimeout(resolve, remaining)) : Promise.resolve();
}

export default function ProjectVisualPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const requestedSchemeId = new URLSearchParams(window.location.search).get("scheme") || "";
  const [project, setProject] = useState(null);
  const [images, setImages] = useState([]);
  const [schemes, setSchemes] = useState([]);
  const [renders, setRenders] = useState([]);
  const [styles, setStyles] = useState([]);
  const [selectedImageId, setSelectedImageId] = useState("");
  const [selectedSchemeIds, setSelectedSchemeIds] = useState([]);
  const [selection, setSelection] = useState(null);
  const [dragBox, setDragBox] = useState(null);
  const [style, setStyle] = useState("photoreal_day");
  const [quality, setQuality] = useState("draft");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [previewImage, setPreviewImage] = useState(null);
  const stageRef = useRef(null);
  const viewerRefs = useRef({});

  const selectedImage = images.find((item) => item.id === selectedImageId) || images[0] || null;
  const selectedSchemes = schemes.filter((item) => selectedSchemeIds.includes(item.scheme_id));
  const activeSelection = dragBox || selection;
  const isDemoProject = String(project?.seed_kind || "").startsWith("demo_");

  async function loadData() {
    const [bundle, schemeData] = await Promise.all([
      api.getProject(id), api.getProjectSchemes(id),
    ]);
    setProject(bundle.project);
    setSchemes(schemeData.schemes || []);
    setSelectedSchemeIds((current) => {
      if (current.length) return current;
      const requestedScheme = schemeData.schemes?.find((item) => item.scheme_id === requestedSchemeId);
      return requestedScheme ? [requestedScheme.scheme_id] : schemeData.schemes?.slice(0, 1).map((item) => item.scheme_id) || [];
    });
    try {
      const [imageData, renderData, styleData] = await Promise.all([
        api.getProjectImages(id), api.getProjectRenders(id), api.getRenderStyles(),
      ]);
      setImages(imageData.images || []);
      setRenders(renderData.renders || []);
      setStyles(styleData.styles || []);
      setSelectedImageId((current) => current || imageData.images?.[0]?.id || "");
      if (styleData.styles?.length && !styleData.styles.some((item) => item.id === style)) setStyle(styleData.styles[0].id);
    } catch (err) {
      setError(`效果图数据暂时未完全载入。${err.message}`);
    }
  }

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "pareto") {
      navigate(`/project/${id}/performance`, { replace: true });
      return undefined;
    }
    let cancelled = false;
    setError("");
    async function loadWorkspace() {
      try {
        await loadData();
      } catch (err) {
        if (cancelled) return;
        if (err.message.includes("Project not found")) {
          try {
            const projectData = await api.listProjects();
            const replacement = projectData.projects?.find((item) => String(item.seed_kind || "").startsWith("demo_"))
              || projectData.projects?.[0];
            if (replacement && replacement.project_id !== id) {
              navigate(`/project/${replacement.project_id}/visuals`, { replace: true });
              return;
            }
            navigate("/", { replace: true });
            return;
          } catch (recoveryError) {
            setError(recoveryError.message);
            return;
          }
        }
        setError(err.message);
      }
    }
    loadWorkspace();
    return () => { cancelled = true; };
  }, [id, navigate, requestedSchemeId]);

  useEffect(() => {
    if (!previewImage) return undefined;
    const closeOnEscape = (event) => { if (event.key === "Escape") setPreviewImage(null); };
    document.addEventListener("keydown", closeOnEscape);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
      document.body.style.overflow = previousOverflow;
    };
  }, [previewImage]);

  async function uploadImage(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const compressed = await compressUpload(file);
      const created = await api.createProjectImage(id, { filename: file.name, image: compressed.dataUrl });
      setImages((current) => [created, ...current]);
      setSelectedImageId(created.id);
      setSelection(null);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }

  async function deleteImage(image) {
    if (image.is_preset) return;
    if (!window.confirm(`删除底图“${image.original_filename}”吗？已生成的效果图会保留。`)) return;
    setError("");
    try {
      await api.deleteProjectImage(id, image.id);
      const next = images.filter((item) => item.id !== image.id);
      setImages(next);
      if (selectedImageId === image.id) setSelectedImageId(next[0]?.id || "");
      setSelection(null);
    } catch (err) { setError(err.message); }
  }

  function toggleScheme(schemeId) {
    setSelectedSchemeIds((current) => {
      if (current.includes(schemeId)) return current.filter((idValue) => idValue !== schemeId);
      if (current.length >= 4) { setError("一次最多比较 4 个方案。"); return current; }
      setError("");
      return [...current, schemeId];
    });
  }

  function beginSelection(event) {
    if (!selectedImage || !stageRef.current) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = pointFromEvent(event, stageRef.current, selectedImage);
    setDragBox({ x: point.x, y: point.y, width: 0, height: 0, start: point });
  }

  function updateSelection(event) {
    if (!dragBox || !stageRef.current || !selectedImage) return;
    setDragBox({ ...boxFromDrag(dragBox.start, pointFromEvent(event, stageRef.current, selectedImage)), start: dragBox.start });
  }

  function finishSelection() {
    if (!dragBox) return;
    if (dragBox.width > 12 && dragBox.height > 12) setSelection({ x: dragBox.x, y: dragBox.y, width: dragBox.width, height: dragBox.height });
    setDragBox(null);
  }

  async function generate() {
    if (!selectedImage || !selectedSchemes.length || busy) return;
    const startedAt = Date.now();
    setBusy(true);
    setError("");
    const newRenders = [];
    try {
      for (let index = 0; index < selectedSchemes.length; index += 1) {
        const scheme = selectedSchemes[index];
        setProgress(isDemoProject
          ? `正在生成示例效果图 ${index + 1}/${selectedSchemes.length}`
          : `正在生成 ${index + 1}/${selectedSchemes.length}：方案 ${scheme.scheme_label}`);
        const modelImage = isDemoProject ? null : viewerRefs.current[scheme.scheme_id]?.captureView("elevation");
        if (!isDemoProject && !modelImage) throw new Error("方案三维模型尚未准备好，请稍后重试。");
        const result = await api.renderScheme(scheme.scheme_id, {
          view_type: "elevation", style, quality, source_type: "user_image",
          model_image: modelImage, project_image_id: selectedImage.id,
          bbox: selection ? selectionToBbox(selection) : null,
        });
        newRenders.push({
          ...result,
          id: result.render_id,
          error_message: result.error || null,
          scheme_name: scheme.scheme_name,
          scheme_label: scheme.scheme_label,
          original_filename: selectedImage.original_filename,
          created_at: new Date().toISOString(),
        });
      }
      if (isDemoProject) await waitForMinimum(startedAt, MIN_DEMO_RENDER_GENERATION_MS);
      setRenders((current) => [...newRenders.reverse(), ...current]);
      const failed = newRenders.find((item) => !item.image_url);
      if (failed) setError(failed.error_message || "部分效果图未生成，请查看下方记录中的具体原因。");
    } catch (err) { setError(err.message); } finally { setBusy(false); setProgress(""); }
  }

  const imageRenders = useMemo(() => renders.filter((item) => item.source_type === "user_image"), [renders]);

  return (
    <section className="visual-workspace">
      <header className="visual-topbar">
        <Link className="visual-back" to={`/project/${id}/chat`}><ArrowLeft size={18} /> 返回项目</Link>
        <div><h1>{project?.name || "项目"}</h1><span>概念效果图</span></div>
        <Link className="secondary visual-topbar-link" to={`/project/${id}/performance`}><ChartScatter size={16} /> 性能空间</Link>
      </header>

      {error && <div className="visual-global-error">{error}</div>}
      <div className="render-workflow">
          <aside className="image-library">
            <div className="visual-panel-head"><div><span>01</span><h2>选择建筑底图</h2></div><label className="icon-upload" title="上传建筑白模或效果图"><ImagePlus size={18} /><input type="file" accept="image/jpeg,image/png,image/bmp,image/webp" onChange={uploadImage} /></label></div>
            <div className="image-library-list">
              {images.map((image) => <button key={image.id} className={selectedImage?.id === image.id ? "active" : ""} onClick={() => { setSelectedImageId(image.id); setSelection(null); }}><img src={assetUrl(image.image_url)} alt={image.original_filename} /><span><strong>{image.original_filename}</strong><small>{image.width} x {image.height} · {formatBytes(image.size_bytes)}</small></span>{image.is_preset ? <i className="preset-lock" title="课堂预设底图"><LockKeyhole size={14} /></i> : <i role="button" tabIndex="0" title="删除底图" onClick={(event) => { event.stopPropagation(); deleteImage(image); }}><Trash2 size={15} /></i>}</button>)}
              {!images.length && <label className="image-empty"><Upload size={23} /><strong>上传第一张建筑底图</strong><span>白模截图或现有效果图均可</span><input type="file" accept="image/jpeg,image/png,image/bmp,image/webp" onChange={uploadImage} /></label>}
            </div>
          </aside>

          <main className="render-stage-column">
            <div className="visual-panel-head"><div><span>02</span><h2>指定应用区域</h2></div>{selection && <button className="secondary" onClick={() => setSelection(null)}><Crop size={16} /> 使用整张图</button>}</div>
            {selectedImage ? <div className={`visual-image-stage${isDemoProject ? " preset" : ""}`} style={{ aspectRatio: selectedImage.width / selectedImage.height, width: `min(100%, ${(510 * selectedImage.width) / selectedImage.height}px)` }} ref={stageRef} onPointerDown={isDemoProject ? undefined : beginSelection} onPointerMove={isDemoProject ? undefined : updateSelection} onPointerUp={isDemoProject ? undefined : finishSelection}><img src={assetUrl(selectedImage.image_url)} alt="当前建筑底图" draggable="false" />{activeSelection && <span className="selection-box" style={selectionStyle(activeSelection, selectedImage)} />}</div> : <div className="visual-stage-empty">从左侧上传一张建筑白模截图</div>}
            <p className="stage-caption">{isDemoProject ? "选择建筑底图和遮阳方案，生成后可对比应用前后的立面效果。" : "拖动框选需要应用遮阳的立面区域；不框选则处理整张图。"}</p>
          </main>

          <aside className="scheme-picker">
            <div className="visual-panel-head"><div><span>03</span><h2>匹配遮阳方案</h2></div><em>{selectedSchemeIds.length}/4</em></div>
            <div className="scheme-picker-list">{schemes.map((scheme) => <button key={scheme.scheme_id} className={selectedSchemeIds.includes(scheme.scheme_id) ? "active" : ""} onClick={() => toggleScheme(scheme.scheme_id)}><span className="scheme-check">{selectedSchemeIds.includes(scheme.scheme_id) && <Check size={14} />}</span><span><strong>方案 {scheme.scheme_label}</strong><small>{scheme.orientation || "南"}向 · LCCE {scheme.performance?.lcce} · sDA {scheme.performance?.sda}%</small></span></button>)}{!schemes.length && <p className="visual-empty-copy">请先返回项目生成遮阳方案。</p>}</div>
            {isDemoProject ? <p className="preset-render-note">示例效果图将根据所选建筑底图与遮阳方案生成。</p> : <><label>效果风格<select value={style} onChange={(event) => setStyle(event.target.value)}>{styles.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><div className="quality-switch"><button className={quality === "draft" ? "active" : ""} onClick={() => setQuality("draft")}>快速预览</button><button className={quality === "final" ? "active" : ""} onClick={() => setQuality("final")}>最终效果</button></div></>}
            <button className="primary wide generate-visual" disabled={busy || !selectedImage || !selectedSchemes.length} onClick={generate}>{busy ? <LoaderCircle className="spin" size={18} /> : <Sparkles size={18} />}{progress || (isDemoProject ? "生成示例效果图" : `生成 ${selectedSchemes.length || ""} 张效果图`)}</button>
          </aside>
      </div>

      <section className="visual-history"><header><div><span className="chart-label">RENDER HISTORY</span><h2>方案应用记录</h2></div><em>{imageRenders.length} 张</em></header><div className="visual-history-grid">{imageRenders.map((item) => <article key={item.id}><div className="comparison-images"><figure><button className="image-preview-trigger" type="button" onClick={() => setPreviewImage({ url: item.source_image_url, alt: "建筑底图", caption: "原图" })} title="放大查看原图" aria-label="放大查看原图"><img src={assetUrl(item.source_image_url)} alt="建筑底图" /><ZoomIn size={18} /></button><figcaption>原图</figcaption></figure><figure>{item.image_url ? <button className="image-preview-trigger" type="button" onClick={() => setPreviewImage({ url: item.image_url, alt: `方案 ${item.scheme_label} 应用效果`, caption: `方案 ${item.scheme_label}` })} title="放大查看效果图" aria-label="放大查看效果图"><img src={assetUrl(item.image_url)} alt="方案应用效果" /><ZoomIn size={18} /></button> : <div className="failed-render">生成失败</div>}<figcaption>方案 {item.scheme_label}</figcaption></figure></div><footer><span>{item.original_filename ? `${item.original_filename} · ` : ""}{item.quality === "final" ? "最终效果" : "快速预览"} · {formatDate(item.created_at)}</span>{item.image_url && <a className="tool-button" href={assetUrl(item.image_url)} download title="下载效果图"><Download size={17} /></a>}</footer>{item.error_message && <p>{item.error_message}</p>}</article>)}{!imageRenders.length && <div className="visual-history-empty">生成后的对比效果会保存在这里。</div>}</div></section>

      {!isDemoProject && <div className="capture-rack" aria-hidden="true">{selectedSchemes.map((scheme) => <div key={scheme.scheme_id}><ThreeDViewer ref={(node) => { if (node) viewerRefs.current[scheme.scheme_id] = node; }} params={scheme.params} activeView="elevation" /></div>)}</div>}

      {previewImage && (
        <div className="image-lightbox" role="dialog" aria-modal="true" aria-label={previewImage.alt} onMouseDown={(event) => { if (event.target === event.currentTarget) setPreviewImage(null); }}>
          <div className="image-lightbox-content">
            <button className="image-lightbox-close" type="button" onClick={() => setPreviewImage(null)} title="关闭预览" aria-label="关闭预览"><X size={20} /></button>
            <img src={assetUrl(previewImage.url)} alt={previewImage.alt} />
            <footer><strong>{previewImage.caption}</strong><a className="secondary" href={assetUrl(previewImage.url)} download><Download size={16} /> 下载图片</a></footer>
          </div>
        </div>
      )}
    </section>
  );
}
