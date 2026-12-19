from __future__ import annotations

import tempfile
import unittest
import base64
import json
import struct
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import database
from routers import projects, schemes
from services.project_welcome import PROJECT_WELCOME_MESSAGE


class ProjectDataTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = database.DB_PATH
        self.user_id = "test-user"
        self.other_user_id = "other-user"
        database.DB_PATH = Path(self.temp_dir.name) / "test.db"
        self.original_renders_dir = schemes.RENDERS_DIR
        schemes.RENDERS_DIR = Path(self.temp_dir.name) / "renders"
        schemes.RENDERS_DIR.mkdir()
        database.init_db()
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES (?, 1, ?)",
                (self.user_id, projects.DEMO_PROJECT_VERSION),
            )
            conn.execute(
                "INSERT INTO projects (id, user_id, name) VALUES ('project-1', ?, 'Test project')",
                (self.user_id,),
            )
            conn.execute("INSERT INTO project_info (project_id) VALUES ('project-1')")
            conn.execute(
                """
                INSERT INTO schemes
                (id, project_id, scheme_name, scheme_label, strategy)
                VALUES ('scheme-1', 'project-1', 'Test scheme', 'A', 'balanced')
                """
            )
            conn.execute("INSERT INTO scheme_params (scheme_id) VALUES ('scheme-1')")
            conn.execute("INSERT INTO scheme_performance (scheme_id) VALUES ('scheme-1')")
            conn.execute("INSERT INTO teaching_feedback (scheme_id) VALUES ('scheme-1')")

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        schemes.RENDERS_DIR = self.original_renders_dir
        self.temp_dir.cleanup()

    @patch("routers.projects.respond_to_project_chat", return_value="This is project advice.")
    def test_chat_messages_are_persisted(self, _respond):
        result = projects.chat_with_project(
            "project-1",
            projects.ChatRequest(message="This is a west-facing office project."),
            user_id=self.user_id,
        )

        self.assertEqual(result["assistant_message"]["content"], "This is project advice.")
        saved = projects.list_project_messages("project-1", user_id=self.user_id)["messages"]
        self.assertEqual([item["role"] for item in saved], ["user", "assistant"])

    def test_delete_scheme_keeps_project(self):
        response = schemes.delete_scheme("scheme-1", user_id=self.user_id)

        self.assertEqual(response.status_code, 204)
        with database.get_connection() as conn:
            self.assertIsNotNone(conn.execute("SELECT id FROM projects").fetchone())
            self.assertIsNone(conn.execute("SELECT id FROM schemes").fetchone())
            self.assertIsNone(conn.execute("SELECT scheme_id FROM scheme_params").fetchone())

    def test_new_project_starts_with_facadegpt_introduction(self):
        created = projects.create_project(projects.ProjectCreate(name="New project"), user_id=self.user_id)

        saved = projects.list_project_messages(created["project_id"], user_id=self.user_id)["messages"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["role"], "assistant")
        self.assertEqual(saved[0]["content"], PROJECT_WELCOME_MESSAGE)

    def test_project_list_is_scoped_by_user(self):
        with database.get_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES (?, 1, ?)",
                (self.other_user_id, projects.DEMO_PROJECT_VERSION),
            )
            conn.execute(
                "INSERT INTO projects (id, user_id, name) VALUES ('project-other', ?, 'Other project')",
                (self.other_user_id,),
            )

        listed = projects.list_projects(user_id=self.user_id)["projects"]

        listed_ids = [item["project_id"] for item in listed]
        self.assertIn("project-1", listed_ids)
        self.assertNotIn("project-other", listed_ids)
        self.assertEqual(len([item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND]), 1)

    def test_other_user_cannot_read_project(self):
        with self.assertRaises(HTTPException) as raised:
            projects.get_project("project-1", user_id=self.other_user_id)

        self.assertEqual(raised.exception.status_code, 404)

    def test_new_users_receive_separate_seed_projects(self):
        first = projects.list_projects(user_id="new-user-a")["projects"]
        second = projects.list_projects(user_id="new-user-b")["projects"]

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0]["name"], projects.DEMO_PROJECT_NAME)
        self.assertEqual(first[0]["seed_kind"], projects.DEMO_PROJECT_SEED_KIND)
        self.assertEqual(second[0]["name"], projects.DEMO_PROJECT_NAME)
        self.assertNotEqual(first[0]["project_id"], second[0]["project_id"])

    def test_unused_starter_is_removed_but_used_starter_is_preserved(self):
        with database.get_connection() as conn:
            for user_id, project_id, seed_kind, name in (
                ("unused-starter-user", "starter-unused", "user", "我的第一个遮阳项目"),
                ("used-starter-user", "starter-used", projects.STARTER_PROJECT_SEED_KIND, projects.STARTER_PROJECT_NAME),
            ):
                conn.execute(
                    "INSERT INTO users (id, seed_project_created, demo_seed_version) VALUES (?, 1, ?)",
                    (user_id, projects.DEMO_PROJECT_VERSION),
                )
                conn.execute(
                    "INSERT INTO projects (id, user_id, name, seed_kind) VALUES (?, ?, ?, ?)",
                    (project_id, user_id, name, seed_kind),
                )
                conn.execute("INSERT INTO project_info (project_id) VALUES (?)", (project_id,))
            conn.execute(
                "INSERT INTO project_messages (id, project_id, role, content) VALUES (?, ?, 'user', '保留这个项目')",
                ("used-starter-message", "starter-used"),
            )

        unused = projects.list_projects(user_id="unused-starter-user")["projects"]
        used = projects.list_projects(user_id="used-starter-user")["projects"]

        self.assertEqual([item["seed_kind"] for item in unused], [projects.DEMO_PROJECT_SEED_KIND])
        self.assertIn("starter-used", [item["project_id"] for item in used])
        self.assertIn(projects.DEMO_PROJECT_SEED_KIND, [item["seed_kind"] for item in used])

    def test_seed_demo_project_has_messages_and_three_base_images(self):
        listed = projects.list_projects(user_id="demo-user")["projects"]
        demo_project = next(item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND)

        messages = projects.list_project_messages(demo_project["project_id"], user_id="demo-user")["messages"]
        scheme_data = projects.list_project_schemes(demo_project["project_id"], user_id="demo-user")
        images = schemes.list_project_images(demo_project["project_id"], user_id="demo-user")["images"]

        self.assertEqual(len(messages), 3)
        self.assertIn("user", [item["role"] for item in messages])
        self.assertEqual(scheme_data["schemes"], [])
        self.assertEqual(len(images), 3)
        self.assertTrue(all(item["image_url"].startswith("/demo-renders/guangzhou-west-base-") for item in images))
        self.assertTrue(all(item["is_preset"] == 1 for item in images))

    def test_demo_routes_generate_once_and_reselect_existing_scheme(self):
        listed = projects.list_projects(user_id="demo-generate-user")["projects"]
        demo_project = next(item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND)
        request = projects.GenerateRequest(num_schemes=1, strategies=["single-lcce"])

        first = projects.generate_schemes(demo_project["project_id"], request, user_id="demo-generate-user")
        second = projects.generate_schemes(demo_project["project_id"], request, user_id="demo-generate-user")
        saved = projects.list_project_schemes(demo_project["project_id"], user_id="demo-generate-user")["schemes"]
        bundle = projects.get_project(demo_project["project_id"], user_id="demo-generate-user")

        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["schemes"][0]["scheme_id"], second["schemes"][0]["scheme_id"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["strategy"], "single-lcce")
        self.assertEqual(bundle["project_info"]["weight_lcce"], 1.0)
        self.assertEqual(bundle["project_info"]["weight_lcc"], 0.0)
        self.assertEqual(bundle["project_info"]["weight_sda"], 0.0)

    def test_demo_balanced_route_uses_west_nsga_solution(self):
        listed = projects.list_projects(user_id="demo-balanced-user")["projects"]
        demo_project = next(item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND)

        result = projects.generate_schemes(
            demo_project["project_id"],
            projects.GenerateRequest(num_schemes=1, strategies=["balanced"]),
            user_id="demo-balanced-user",
        )
        scheme = result["schemes"][0]

        self.assertEqual(scheme["strategy"], "balanced")
        self.assertEqual(scheme["scheme_label"], "004")
        self.assertEqual(
            {key: scheme["performance"][key] for key in ("lcce", "lcc", "sda")},
            {"lcce": 2926.03, "lcc": 6890.22, "sda": 78.77},
        )
        self.assertEqual(scheme["params"]["wwr"], 60)
        self.assertEqual(scheme["params"]["v_rotation"], -40)

    def test_west_demo_dataset_is_nsga_and_non_dominated(self):
        data_path = Path(__file__).resolve().parents[1] / "data" / "classroom_demo_west.json"
        data = json.loads(data_path.read_text(encoding="utf-8"))

        self.assertEqual(data["orientation"], "西")
        self.assertEqual(data["source"]["algorithm"], "NSGA-III")
        self.assertEqual(data["source"]["objective_order"], ["LCCE", "-sDA", "LCC"])
        self.assertEqual(data["source"]["population"], 200)
        self.assertEqual(data["source"]["generations"], 100)
        self.assertEqual([item["strategy"] for item in data["solutions"]], [
            "single-lcce", "single-lcc", "single-sda", "balanced",
        ])

        objectives = [(point[0], point[1], -point[2]) for point in data["pareto"]]
        for index, current in enumerate(objectives):
            dominated = any(
                other_index != index
                and all(other_value <= current_value for other_value, current_value in zip(other, current))
                and any(other_value < current_value for other_value, current_value in zip(other, current))
                for other_index, other in enumerate(objectives)
            )
            self.assertFalse(dominated, f"Pareto point {index} is dominated")

    def test_demo_render_uses_precomputed_image_without_model_capture(self):
        listed = projects.list_projects(user_id="demo-render-user")["projects"]
        demo_project = next(item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND)
        generated = projects.generate_schemes(
            demo_project["project_id"],
            projects.GenerateRequest(num_schemes=1, strategies=["single-sda"]),
            user_id="demo-render-user",
        )
        base_image = next(
            item for item in schemes.list_project_images(demo_project["project_id"], user_id="demo-render-user")["images"]
            if item["image_url"].endswith("base-wide.png")
        )

        result = schemes.render_scheme(
            generated["schemes"][0]["scheme_id"],
            schemes.RenderRequest(
                view_type="elevation",
                source_type="user_image",
                project_image_id=base_image["id"],
                quality="draft",
            ),
            user_id="demo-render-user",
        )

        self.assertEqual(result["provider"], "demo-preset")
        self.assertEqual(result["image_url"], "/demo-renders/guangzhou-west-sda-wide.png")
        self.assertEqual(result["source_image_url"], base_image["image_url"])
        history = schemes.get_project_renders(demo_project["project_id"], user_id="demo-render-user")["renders"]
        self.assertEqual(history[0]["image_url"], result["image_url"])

    def test_demo_balanced_render_uses_matching_precomputed_image(self):
        listed = projects.list_projects(user_id="demo-balanced-render-user")["projects"]
        demo_project = next(item for item in listed if item["seed_kind"] == projects.DEMO_PROJECT_SEED_KIND)
        generated = projects.generate_schemes(
            demo_project["project_id"],
            projects.GenerateRequest(num_schemes=1, strategies=["balanced"]),
            user_id="demo-balanced-render-user",
        )
        base_image = next(
            item for item in schemes.list_project_images(
                demo_project["project_id"], user_id="demo-balanced-render-user"
            )["images"]
            if item["image_url"].endswith("base-elevation.png")
        )

        result = schemes.render_scheme(
            generated["schemes"][0]["scheme_id"],
            schemes.RenderRequest(
                view_type="elevation",
                source_type="user_image",
                project_image_id=base_image["id"],
                quality="draft",
            ),
            user_id="demo-balanced-render-user",
        )

        self.assertEqual(result["provider"], "demo-preset")
        self.assertEqual(result["image_url"], "/demo-renders/guangzhou-west-balanced-elevation.png")

    def test_project_image_is_saved_once_and_scoped_to_owner(self):
        png_header = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 8) + struct.pack(">II", 240, 240)
        data_url = "data:image/png;base64," + base64.b64encode(png_header).decode("ascii")

        created = schemes.create_project_image(
            "project-1", schemes.ProjectImageCreate(filename="white-model.png", image=data_url), self.user_id
        )
        listed = schemes.list_project_images("project-1", self.user_id)["images"]

        self.assertEqual(listed[0]["id"], created["id"])
        self.assertTrue((schemes.RENDERS_DIR / Path(created["image_url"]).name).is_file())
        with self.assertRaises(HTTPException):
            schemes.list_project_images("project-1", self.other_user_id)

    def test_project_orientation_is_persisted(self):
        result = projects.update_orientation(
            "project-1", projects.OrientationRequest(orientation="北向"), self.user_id
        )

        bundle = projects.get_project("project-1", self.user_id)
        self.assertEqual(result["orientation"], "北")
        self.assertEqual(bundle["project_info"]["orientation"], "北")

    @patch("routers.schemes._persist_remote_image", return_value="/renders/generated.png")
    @patch("routers.schemes.generate_facade_render")
    def test_saved_project_image_can_be_reused_for_a_scheme_render(self, generate, _persist):
        generate.return_value = {
            "image_url": "https://example.test/generated.png", "status": "completed",
            "provider": "test", "prompt": "test prompt",
        }
        png_header = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 8) + struct.pack(">II", 240, 240)
        data_url = "data:image/png;base64," + base64.b64encode(png_header).decode("ascii")
        image = schemes.create_project_image(
            "project-1", schemes.ProjectImageCreate(filename="white-model.png", image=data_url), self.user_id
        )

        result = schemes.render_scheme(
            "scheme-1",
            schemes.RenderRequest(
                view_type="elevation", source_type="user_image", model_image=data_url,
                project_image_id=image["id"], bbox=[10, 10, 200, 200], quality="draft",
            ),
            self.user_id,
        )

        self.assertEqual(result["project_image_id"], image["id"])
        self.assertEqual(result["image_url"], "/renders/generated.png")
        history = schemes.get_project_renders("project-1", self.user_id)["renders"]
        self.assertEqual(history[0]["project_image_id"], image["id"])
        self.assertEqual(history[0]["selection_json"], "[10, 10, 200, 200]")


if __name__ == "__main__":
    unittest.main()
