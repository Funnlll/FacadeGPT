from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from routers import agent_tools
from services.agent.models import AgentDecision
from services.agent.orchestrator import AgentOrchestrator
from services.agent.tools import AgentToolRegistry
from services.demand_parser import PARAMETER_DEFAULTS


class FakeAgentModel:
    def __init__(self, decisions: list[AgentDecision]):
        self.decisions = list(decisions)

    def status(self) -> dict:
        return {"provider": "fake", "model": "fake-agent", "configured": True}

    def decide(self, _state: dict, _tool_catalog: list[dict]) -> AgentDecision:
        if not self.decisions:
            return AgentDecision(action="respond", response="处理完成。")
        return self.decisions.pop(0)


class AgentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = database.DB_PATH
        database.DB_PATH = Path(self.temp_dir.name) / "agent-runtime.db"
        database.init_db()
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES ('runtime-user', 1, 1)"
            )
            conn.execute(
                "INSERT INTO projects (id, user_id, name) VALUES ('runtime-project', 'runtime-user', 'Runtime project')"
            )
            conn.execute(
                "INSERT INTO project_info (project_id, location, building_type, orientation) "
                "VALUES ('runtime-project', '广州', '办公建筑', '西')"
            )
            for index, item in enumerate(PARAMETER_DEFAULTS):
                conn.execute(
                    """
                    INSERT INTO parameter_ranges
                    (id, project_id, param_name, param_type, min_val, max_val,
                     fixed_val, unit, step, is_locked)
                    VALUES (?, 'runtime-project', ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"runtime-range-{index}",
                        item["param_name"],
                        item["param_type"],
                        item.get("min_val"),
                        item.get("max_val"),
                        item.get("fixed_val"),
                        item.get("unit"),
                        item.get("step"),
                        int(bool(item.get("is_locked"))),
                    ),
                )

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_agent_reads_context_and_returns_model_response(self):
        model = FakeAgentModel(
            [AgentDecision(action="respond", response="当前项目为广州西向办公建筑。")]
        )
        result = AgentOrchestrator(model=model).run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="这个项目是什么条件？",
            messages=[{"role": "user", "content": "这个项目是什么条件？"}],
        )

        self.assertEqual(result["message"], "当前项目为广州西向办公建筑。")
        self.assertEqual(result["tool_calls"], ["get_project_context"])
        with database.get_connection() as conn:
            run = conn.execute("SELECT status FROM agent_runs WHERE id = ?", (result["run_id"],)).fetchone()
        self.assertEqual(run["status"], "completed")

    @patch("routers.projects.build_feedback")
    @patch("services.ga_optimizer.predict_performance_many")
    def test_write_tool_previews_then_executes_exact_pending_action(self, predict_many, build_feedback):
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
        model = FakeAgentModel(
            [
                AgentDecision(
                    action="call_tool",
                    tool_name="generate_scheme_candidates",
                    arguments={"strategies": ["single-lcce"], "num_schemes": 1},
                ),
                AgentDecision(action="respond", response="已生成低碳方向方案。"),
            ]
        )
        orchestrator = AgentOrchestrator(model=model)

        preview = orchestrator.run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="生成一个 LCCE 最优方案",
            messages=[{"role": "user", "content": "生成一个 LCCE 最优方案"}],
        )
        self.assertTrue(preview["awaiting_confirmation"])
        with database.get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) AS count FROM schemes").fetchone()["count"], 0)
            pending = conn.execute("SELECT tool_name FROM agent_pending_actions").fetchone()
        self.assertEqual(pending["tool_name"], "generate_scheme_candidates")

        confirmed = orchestrator.run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="确认",
            messages=[{"role": "user", "content": "确认"}],
        )
        self.assertTrue(confirmed["mutated"])
        self.assertEqual(confirmed["message"], "已生成低碳方向方案。")
        with database.get_connection() as conn:
            scheme = conn.execute("SELECT strategy FROM schemes").fetchone()
            pending_count = conn.execute("SELECT COUNT(*) AS count FROM agent_pending_actions").fetchone()["count"]
        self.assertEqual(scheme["strategy"], "single-lcce")
        self.assertEqual(pending_count, 0)

    def test_registry_hides_internal_validation_details(self):
        result = AgentToolRegistry().execute(
            "evaluate_design_parameters",
            {"params": {"material": "wood"}},
            project_id="runtime-project",
            user_id="runtime-user",
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "INVALID_ARGUMENTS")
        self.assertNotIn("enum", result["user_message"].lower())
        self.assertNotIn("material", result["user_message"].lower())

    def test_registry_exposes_all_nine_migrated_tools(self):
        names = {item["name"] for item in AgentToolRegistry().catalog()}
        self.assertEqual(
            names,
            {
                "get_project_context",
                "search_facade_knowledge",
                "evaluate_design_parameters",
                "list_project_schemes",
                "compare_schemes",
                "update_project_brief",
                "generate_scheme_candidates",
                "list_project_assets",
                "generate_concept_render",
            },
        )

    def test_registry_rejects_unknown_tool_arguments(self):
        result = AgentToolRegistry().execute(
            "list_project_schemes",
            {"confirmed": True},
            project_id="runtime-project",
            user_id="runtime-user",
        )

        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "INVALID_ARGUMENTS")

    def test_pending_action_can_be_cancelled_without_writing(self):
        model = FakeAgentModel(
            [
                AgentDecision(
                    action="call_tool",
                    tool_name="generate_scheme_candidates",
                    arguments={"strategies": ["single-lcc"], "num_schemes": 1},
                )
            ]
        )
        orchestrator = AgentOrchestrator(model=model)
        preview = orchestrator.run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="生成一个低成本方案",
            messages=[{"role": "user", "content": "生成一个低成本方案"}],
        )
        cancelled = orchestrator.run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="取消",
            messages=[{"role": "user", "content": "取消"}],
        )

        self.assertTrue(preview["awaiting_confirmation"])
        self.assertEqual(cancelled["message"], "已取消刚才的操作，项目内容没有变化。")
        with database.get_connection() as conn:
            pending_count = conn.execute("SELECT COUNT(*) AS count FROM agent_pending_actions").fetchone()["count"]
            scheme_count = conn.execute("SELECT COUNT(*) AS count FROM schemes").fetchone()["count"]
        self.assertEqual(pending_count, 0)
        self.assertEqual(scheme_count, 0)

    def test_tool_failure_returns_safe_message_and_keeps_debug_audit(self):
        def fail():
            raise RuntimeError("secret internal failure")

        result = agent_tools._run_tool(
            "generate_scheme_candidates",
            "runtime-user",
            "runtime-project",
            {},
            fail,
        )

        self.assertFalse(result["ok"])
        self.assertNotIn("secret internal failure", result["user_message"])
        with database.get_connection() as conn:
            audit = conn.execute(
                "SELECT error_message FROM agent_tool_calls WHERE id = ?",
                (result["tool_call_id"],),
            ).fetchone()
        self.assertIn("secret internal failure", audit["error_message"])

    def test_planner_fallback_error_is_audited_but_not_shown(self):
        decision = AgentDecision(action="respond", response="当前可以继续处理项目。")
        decision.internal_error = "secret planner failure"
        result = AgentOrchestrator(model=FakeAgentModel([decision])).run(
            user_id="runtime-user",
            project_id="runtime-project",
            message="继续",
            messages=[{"role": "user", "content": "继续"}],
        )

        self.assertNotIn("secret planner failure", result["message"])
        with database.get_connection() as conn:
            run = conn.execute(
                "SELECT error_message FROM agent_runs WHERE id = ?",
                (result["run_id"],),
            ).fetchone()
        self.assertIn("secret planner failure", run["error_message"])


if __name__ == "__main__":
    unittest.main()
