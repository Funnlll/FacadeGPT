import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";

export default function LegacySchemeRedirect() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    api.getScheme(id)
      .then(({ scheme }) => {
        if (!cancelled) navigate(`/project/${scheme.project_id}/chat?scheme=${scheme.scheme_id}`, { replace: true });
      })
      .catch((err) => {
        if (!cancelled) setError(err.message);
      });
    return () => { cancelled = true; };
  }, [id, navigate]);

  return <div className="workspace-entry">{error ? <p>{error}</p> : <strong>正在打开方案…</strong>}</div>;
}
