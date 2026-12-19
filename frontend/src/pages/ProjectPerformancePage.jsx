import { ArrowLeft, ImagePlus } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ParetoSpaceChart from "../components/ParetoSpaceChart.jsx";
import { api } from "../api/client";

export default function ProjectPerformancePage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [project, setProject] = useState(null);
  const [schemes, setSchemes] = useState([]);
  const [error, setError] = useState("");
  const isDemoProject = String(project?.seed_kind || "").startsWith("demo_");

  useEffect(() => {
    let cancelled = false;
    setError("");
    Promise.all([api.getProject(id), api.getProjectSchemes(id)])
      .then(([bundle, schemeData]) => {
        if (cancelled) return;
        setProject(bundle.project);
        setSchemes(schemeData.schemes || []);
      })
      .catch(async (err) => {
        if (cancelled) return;
        if (err.message.includes("Project not found")) {
          try {
            const projectData = await api.listProjects();
            const replacement = projectData.projects?.find((item) => String(item.seed_kind || "").startsWith("demo_"))
              || projectData.projects?.[0];
            navigate(replacement ? `/project/${replacement.project_id}/performance` : "/", { replace: true });
          } catch (recoveryError) {
            setError(recoveryError.message);
          }
          return;
        }
        setError(err.message);
      });
    return () => { cancelled = true; };
  }, [id, navigate]);

  return (
    <section className="visual-workspace performance-workspace">
      <header className="visual-topbar">
        <Link className="visual-back" to={`/project/${id}/chat`}><ArrowLeft size={18} /> 返回项目</Link>
        <div><h1>{project?.name || "项目"}</h1><span>性能空间</span></div>
        <Link className="secondary visual-topbar-link" to={`/project/${id}/visuals`}><ImagePlus size={16} /> 效果图</Link>
      </header>
      {error && <div className="visual-global-error">{error}</div>}
      <ParetoSpaceChart
        schemes={schemes}
        dataUrl={isDemoProject ? "/data/pareto-space-west.json" : "/data/pareto-space.json"}
        isDemoProject={isDemoProject}
      />
    </section>
  );
}
