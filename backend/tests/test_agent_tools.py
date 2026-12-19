from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import database
from routers import agent_tools
from services.demand_parser import PARAMETER_DEFAULTS


class AgentToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = database.DB_PATH
        database.DB_PATH = Path(self.temp_dir.name) / "test.db"
        database.init_db()
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES ('agent-user', 1, 1)"
            )
            conn.execute(
                "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES ('other-user', 1, 1)"
            )
            conn.execute(
                "INSERT INTO projects (id, user_id, name) VALUES ('project-agent', 'agent-user', 'Agent project')"
            )
            conn.execute(
                "INSERT INTO project_info (project_id, location, building_type, orientation) "
                "VALUES ('project-agent', '广州', '办公建筑', '西')"
            )
            for index, item in enumerate(PARAMETER_DEFAULTS):
                conn.execute(
                    """
                    INSERT INTO parameter_ranges
                    (id, project_id, param_name, param_type, min_val, max_val, options,
                     fixed_val, unit, step, is_locked)
                    VALUES (?, 'project-agent', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"range-{index}",
                        item["param_name"],
                        item["param_type"],
                        item.get("min_val"),
                        item.get("max_val"),
                        None,
                        item.get("fixed_val"),
                        item.get("unit"),
                        item.get("step"),
                        int(bool(item.get("is_locked"))),
                    ),
                )
            conn.execute(
                "INSERT INTO schemes (id, project_id, scheme_name, strategy) "
                "VALUES ('scheme-agent', 'project-agent', 'Balanced', 'balanced')"
            )
            conn.execute(
                "INSERT INTO scheme_params (scheme_id) VALUES ('scheme-agent')"
            )
            conn.execute(
                "INSERT INTO scheme_performance (scheme_id, lcce, lcc, sda) "
                "VALUES ('scheme-agent', 2800, 7200, 68)"
            )

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_api_key_is_required_and_checked(self):
        with patch.dict(os.environ, {"AGENT_TOOL_API_KEY": "secret-key"}):
            agent_tools.require_agent_tool_key("Bearer secret-key")
            with self.assertRaises(HTTPException) as raised:
                agent_tools.require_agent_tool_key("Bearer wrong-key")
        self.assertEqual(raised.exception.status_code, 401)

    def test_project_context_is_scoped_and_audited(self):
        result = agent_tools.get_project_context(
            "project-agent", _key=None, user_id="agent-user"
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["project_info"]["orientation"], "西")
        self.assertEqual(result["data"]["scheme_count"], 1)
        with database.get_connection() as conn:
            audit = conn.execute(
                "SELECT tool_name, status FROM agent_tool_calls WHERE id = ?",
                (result["tool_call_id"],),
            ).fetchone()
        self.assertEqual(dict(audit), {"tool_name": "get_project_context", "status": "completed"})

        with self.assertRaises(HTTPException) as raised:
            agent_tools.get_project_context(
                "project-agent", _key=None, user_id="other-user"
            )
        self.assertEqual(raised.exception.status_code, 404)

    @patch(
        "routers.agent_tools.predict_performance",
        return_value={"lcce": 2760.0, "lcc": 7050.0, "sda": 72.5},
    )
    def test_evaluate_returns_model_provenance(self, _predict):
        request = agent_tools.EvaluateDesignRequest(
            params=agent_tools.LabParams(), orientation="西"
        )

        result = agent_tools.evaluate_design_parameters(
            "project-agent", request, _key=None, user_id="agent-user"
        )

        self.assertEqual(result["data"]["orientation"], "西")
        self.assertEqual(result["data"]["performance"]["sda"], 72.5)
        self.assertIn("XGBoost", result["data"]["provenance"]["source"])

    @patch("routers.agent_tools.parse_demand")
    def test_update_brief_preview_does_not_write(self, parse_mock):
        parse_mock.return_value = {
            "project_info": {"location": "深圳", "orientation": "南"},
            "parameter_ranges": [],
        }
        request = agent_tools.ProjectBriefRequest(
            natural_language="深圳办公建筑南向立面", confirmed=False
        )

        result = agent_tools.update_project_brief(
            "project-agent", request, _key=None, user_id="agent-user"
        )

        self.assertTrue(result["data"]["requires_confirmation"])
        with database.get_connection() as conn:
            saved = conn.execute(
                "SELECT location, orientation FROM project_info WHERE project_id = 'project-agent'"
            ).fetchone()
        self.assertEqual(dict(saved), {"location": "广州", "orientation": "西"})

    def test_generate_preview_does_not_create_scheme(self):
        request = agent_tools.GenerateSchemesRequest(
            strategies=["balanced"], num_schemes=1, confirmed=False
        )

        result = agent_tools.generate_scheme_candidates(
            "project-agent", request, _key=None, user_id="agent-user"
        )

        self.assertTrue(result["data"]["requires_confirmation"])
        with database.get_connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM schemes WHERE project_id = 'project-agent'"
            ).fetchone()["count"]
        self.assertEqual(count, 1)

    @patch("routers.projects.build_feedback")
    @patch("services.ga_optimizer.predict_performance_many")
    def test_confirmed_generation_supports_all_classroom_strategies(
        self, predict_many, build_feedback
    ):
        predict_many.side_effect = lambda params, _orientation: [
            {"lcce": 2900.0 + index, "lcc": 7000.0 + index, "sda": 65.0 + index}
            for index, _item in enumerate(params)
        ]
        build_feedback.return_value = {
            "key_conflict": "test",
            "priority": "test",
            "avoid": "test",
            "next_step": "test",
            "discussion": "test",
        }

        generated = []
        for strategy in ("single-lcce", "single-lcc", "single-sda", "balanced"):
            result = agent_tools.generate_scheme_candidates(
                "project-agent",
                agent_tools.GenerateSchemesRequest(
                    strategies=[strategy], num_schemes=1, confirmed=True
                ),
                _key=None,
                user_id="agent-user",
            )
            generated.append(result["data"]["schemes"][0]["strategy"])

        self.assertEqual(
            generated, ["single-lcce", "single-lcc", "single-sda", "balanced"]
        )
        with database.get_connection() as conn:
            saved = conn.execute(
                "SELECT strategy FROM schemes WHERE project_id = 'project-agent' "
                "AND strategy LIKE 'single-%' ORDER BY rowid"
            ).fetchall()
        self.assertEqual(
            [row["strategy"] for row in saved],
            ["single-lcce", "single-lcc", "single-sda"],
        )

    def test_openapi_document_contains_controlled_tools(self):
        schema = agent_tools.agent_tools_openapi()

        self.assertEqual(schema["openapi"], "3.0.3")
        self.assertIn(
            "/api/agent-tools/projects/{project_id}/evaluate", schema["paths"]
        )
        self.assertIn(
            "/api/agent-tools/schemes/{scheme_id}/generate-render", schema["paths"]
        )
        operation = schema["paths"][
            "/api/agent-tools/projects/{project_id}/generate-schemes"
        ]["post"]
        self.assertEqual(operation["security"], [{"AgentToolBearer": []}])


if __name__ == "__main__":
    unittest.main()
