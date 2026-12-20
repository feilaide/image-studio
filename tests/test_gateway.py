"""A0-1 网关与能力注册表离线测试：全部走临时目录 + mock，不出网。"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from agent import policy
from modules import gateway


class RegistryTest(unittest.TestCase):
    """能力注册表与产品能力地图。"""

    def test_registry_has_four_models(self):
        self.assertEqual(
            set(policy.MODELS), {"seedream-4.0", "qwen-image", "zimage", "ark-chat"}
        )
        for model_id, spec in policy.MODELS.items():
            self.assertEqual(spec.id, model_id)
            self.assertIn(spec.kind, ("image", "chat"))
            self.assertTrue(spec.env_key)
            self.assertTrue(spec.env_base)
            self.assertTrue(spec.env_model)
            self.assertGreaterEqual(spec.max_refs, 0)
            self.assertGreater(spec.unit_cost_cny, 0)
            self.assertTrue(spec.strengths)
            self.assertTrue(spec.weaknesses)

    def test_source_has_no_secret_literals(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("agent/policy.py", "modules/gateway.py"):
            text = (root / rel).read_text(encoding="utf-8")
            self.assertNotIn("sk-", text, f"{rel} 出现 sk- 字面量")
            pattern = r"(ARK_API_KEY|DASHSCOPE_API_KEY|SILICONFLOW_API_KEY)\s*=\s*[\"'][^\"']+[\"']"
            self.assertIsNone(re.search(pattern, text), f"{rel} 出现真实 key 赋值")

    def test_resolve_model_known_explicit_and_unknown(self):
        self.assertEqual(policy.resolve_model("style.transfer").id, "seedream-4.0")
        self.assertEqual(policy.resolve_model("plan.text").id, "ark-chat")
        self.assertEqual(
            policy.resolve_model("style.transfer", model="qwen-image").id, "qwen-image"
        )
        with self.assertRaises(policy.PolicyError) as ctx:
            policy.resolve_model("no.such.task")
        self.assertIn("未注册的任务类型", str(ctx.exception))
        with self.assertRaises(policy.PolicyError):
            policy.resolve_model("style.transfer", model="not-a-model")

    def test_available_models_depends_on_env(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(policy.available_models(), [])
        env = {
            "ARK_API_KEY": "placeholder",
            "ARK_BASE_URL": "https://example.invalid",
            "ARK_EP_SEEDREAM": "ep-seedream",
            "ARK_EP_VISION": "ep-vision",
        }
        with patch.dict(os.environ, env, clear=True):
            ids = policy.available_models()
        self.assertIn("seedream-4.0", ids)
        self.assertIn("ark-chat", ids)
        self.assertNotIn("qwen-image", ids)
        self.assertNotIn("zimage", ids)

    def test_model_status_fields(self):
        row = {item["id"]: item for item in policy.model_status()}["seedream-4.0"]
        self.assertEqual(row["provider"], "seedream")
        self.assertEqual(row["kind"], "image")
        self.assertEqual(row["max_refs"], 14)
        self.assertAlmostEqual(row["unit_cost_cny"], 0.12)
        self.assertIsInstance(row["strengths"], list)
        self.assertIn("available", row)

    def test_capabilities_at_least_eight_and_complete(self):
        self.assertGreaterEqual(len(policy.CAPABILITIES), 8)
        for function_id, spec in policy.CAPABILITIES.items():
            self.assertEqual(spec.id, function_id)
            self.assertTrue(spec.module)
            self.assertTrue(spec.entry)
            self.assertIn(spec.status, ("ready", "beta", "planned"))
            self.assertIsInstance(spec.limits, dict)
            self.assertTrue(spec.limits)
            self.assertTrue(spec.failure_modes)
            self.assertTrue(spec.suitable_for)

    def test_style_element_is_ready(self):
        self.assertEqual(policy.CAPABILITIES["style.element"].status, "beta")
        ids = [item["id"] for item in policy.function_status()]
        self.assertIn("style.element", ids)
        self.assertEqual(policy.resolve_model("style.element").id, "seedream-4.0")

    def test_style_transfer_failure_modes_match_reliability(self):
        modes = "，".join(policy.CAPABILITIES["style.transfer"].failure_modes)
        self.assertIn("工笔", modes)
        self.assertIn("文字", modes)
        self.assertEqual(policy.MODELS["seedream-4.0"].reliability["国风工笔"], "unreliable")

    def test_function_status_has_no_secrets(self):
        dump = json.dumps(policy.function_status(), ensure_ascii=False)
        self.assertNotIn("sk-", dump)
        self.assertNotIn("ARK_API_KEY", dump)
        self.assertNotIn("DASHSCOPE_API_KEY", dump)


class GatewayTest(unittest.TestCase):
    """预算、mock、记账、路由适配。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _run(self, **kwargs):
        kwargs.setdefault("mock", True)
        kwargs.setdefault("runs_root", self.tmp)
        return gateway.new_run("测试目标", **kwargs)

    @staticmethod
    def _rows(run):
        path = run.dir / "calls.jsonl"
        if not path.is_file():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_budget_images_exceeded_and_provider_not_called(self):
        run = gateway.new_run("预算", max_images=1, mock=False, runs_root=self.tmp)
        run.budget.spend("image", 0.0)
        with patch("modules.image_providers.generate_image") as fake:
            with self.assertRaises(gateway.BudgetExceeded) as ctx:
                gateway.generate(run, "一只猫")
            self.assertFalse(fake.called)
        self.assertIn("剩余 0 张", str(ctx.exception))

    def test_budget_cost_exceeded(self):
        run = gateway.new_run(
            "成本", max_images=5, max_cost_cny=0.1, mock=True, runs_root=self.tmp
        )
        with self.assertRaises(gateway.BudgetExceeded) as ctx:
            gateway.generate(run, "一只猫")
        self.assertIn("预算不足", str(ctx.exception))

    def test_budget_seconds_exceeded(self):
        run = self._run()
        run.budget.started_at -= 181
        with self.assertRaises(gateway.BudgetExceeded) as ctx:
            gateway.generate(run, "一只猫")
        self.assertIn("超时", str(ctx.exception))

    def test_mock_image_offline_and_deterministic(self):
        run = self._run()
        img = Image.new("RGB", (64, 64), "white")
        with patch("requests.post", side_effect=AssertionError("mock 不应出网")):
            first = gateway.stylize(run, img, "水彩")
            second = gateway.stylize(run, img, "水彩")
        self.assertEqual(first.size, (768, 768))
        self.assertEqual(first.tobytes(), second.tobytes())

    def test_mock_chat_prefix_and_no_image_quota(self):
        run = self._run()
        text = gateway.chat(run, "你是评审", "帮我规划三步")
        self.assertTrue(text.startswith("【MOCK】"))
        self.assertEqual(run.budget.images_used, 0)
        self.assertEqual(run.budget.cost_used_cny, 0.0)

    def test_ledger_append_fields(self):
        run = self._run()
        gateway.stylize(run, Image.new("RGB", (32, 32), "white"), "古典油画")
        rows = self._rows(run)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        for key in (
            "ts", "run_id", "task", "model", "provider", "kind", "refs",
            "size", "ok", "seconds", "cost_cny", "prompt_chars", "error", "mock",
        ):
            self.assertIn(key, row)
        self.assertEqual(row["run_id"], run.run_id)
        self.assertEqual(row["task"], "style.transfer")
        self.assertEqual(row["model"], "seedream-4.0")
        self.assertEqual(row["provider"], "seedream")
        self.assertEqual(row["kind"], "image")
        self.assertEqual(row["refs"], 0)
        self.assertTrue(row["ok"])
        self.assertTrue(row["mock"])
        self.assertEqual(row["error"], "")
        self.assertTrue((run.dir / "state.json").is_file())

    def test_two_runs_budget_isolated(self):
        run_a = self._run(max_images=1)
        run_b = self._run(max_images=2)
        img = Image.new("RGB", (16, 16), "white")
        gateway.stylize(run_a, img, "水彩")
        with self.assertRaises(gateway.BudgetExceeded):
            gateway.stylize(run_a, img, "水彩")
        self.assertEqual(run_b.budget.images_used, 0)
        gateway.stylize(run_b, img, "水彩")
        self.assertEqual(run_b.budget.images_used, 1)

    def test_stylize_passthrough_arguments(self):
        run = gateway.new_run("传参", mock=False, runs_root=self.tmp)
        img = Image.new("RGB", (32, 32), "white")
        out = Image.new("RGB", (32, 32), "black")
        refs = [Image.new("RGB", (16, 16), "gray")]
        with patch("modules.stylize.stylize", return_value=out) as fake:
            got = gateway.stylize(
                run, img, "水彩", extra="加一点雾", mode="彻底", style_refs=refs
            )
        self.assertIs(got, out)
        args, kwargs = fake.call_args
        self.assertEqual(args, (img, "水彩"))
        self.assertEqual(kwargs["extra"], "加一点雾")
        self.assertEqual(kwargs["mode"], "彻底")
        self.assertEqual(kwargs["style_refs"], refs)
        self.assertEqual(run.budget.images_used, 1)
        self.assertAlmostEqual(run.budget.cost_used_cny, 0.12)

    def test_generate_routes_to_seedream(self):
        run = gateway.new_run("路由", mock=False, runs_root=self.tmp)
        out = Image.new("RGB", (8, 8), "black")
        with patch("modules.image_providers.generate_image", return_value=out) as fake:
            gateway.generate(
                run, "一只猫", refs=[Image.new("RGB", (8, 8), "white")],
                size="1K", task="style.transfer",
            )
        args, kwargs = fake.call_args
        self.assertEqual(args[0], "seedream")
        self.assertEqual(args[1], "一只猫")
        self.assertEqual(kwargs["size"], "1K")
        self.assertEqual(len(kwargs["refs"]), 1)

    def test_generate_compose_route_and_ledger(self):
        run = gateway.new_run("合成", mock=True, runs_root=self.tmp)
        refs = [Image.new("RGB", (32, 32), "red"), Image.new("RGB", (32, 32), "blue")]
        out = gateway.generate(run, "把两个角色合成", refs=refs, task="workshop.compose")

        self.assertIsNotNone(out)
        self.assertEqual(run.budget.images_used, 1)

        rows = self._rows(run)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["task"], "workshop.compose")
        self.assertEqual(row["model"], "seedream-4.0")
        self.assertEqual(row["refs"], 2)
        self.assertTrue(row["mock"])
        self.assertEqual(row["cost_cny"], 0.0)

    def test_failure_recorded_without_image_quota(self):
        from modules.stylize import StylizeError

        run = gateway.new_run("失败", mock=False, runs_root=self.tmp)
        with patch("modules.stylize.stylize", side_effect=StylizeError("接口报错")):
            with self.assertRaises(StylizeError):
                gateway.stylize(run, Image.new("RGB", (8, 8), "white"), "水彩")
        rows = self._rows(run)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["ok"])
        self.assertEqual(rows[0]["error"], "接口报错")
        self.assertEqual(run.budget.images_used, 0)
        self.assertEqual(run.budget.cost_used_cny, 0.0)

    def test_stylize_rejects_non_seedream_model(self):
        run = self._run()
        with self.assertRaises(gateway.GatewayError) as ctx:
            gateway.stylize(
                run, Image.new("RGB", (8, 8), "white"), "水彩", model="qwen-image"
            )
        self.assertIn("仅支持 Seedream", str(ctx.exception))

    def test_generate_rejects_chat_model(self):
        run = self._run()
        with self.assertRaises(gateway.GatewayError):
            gateway.generate(run, "写一段规划", task="plan.text")

    def test_new_run_reads_env_defaults(self):
        env = {
            "AGENT_MAX_IMAGES": "5",
            "AGENT_MAX_COST_CNY": "2.5",
            "AGENT_MAX_SECONDS": "60",
            "IMAGE_STUDIO_MOCK": "1",
        }
        with patch.dict(os.environ, env, clear=True):
            run = gateway.new_run("env 默认", runs_root=self.tmp)
        self.assertEqual(run.budget.max_images, 5)
        self.assertAlmostEqual(run.budget.max_cost_cny, 2.5)
        self.assertEqual(run.budget.max_seconds, 60)
        self.assertTrue(run.mock)

    def test_chat_empty_response_recorded(self):
        run = gateway.new_run("空返回", mock=False, runs_root=self.tmp)
        with patch("modules.ark_chat.call_ark_chat", return_value=None):
            self.assertIsNone(gateway.chat(run, "系统", "用户"))
        rows = self._rows(run)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["ok"])
        self.assertIn("chat 返回空", rows[0]["error"])


if __name__ == "__main__":
    unittest.main()
