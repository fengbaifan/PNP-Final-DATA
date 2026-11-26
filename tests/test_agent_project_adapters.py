import tempfile
import unittest
import subprocess
import sys
import json
from pathlib import Path
from scripts.audit_repo import rule_authority_check
from scripts.audit_rule_drift import check_codex_core_layout

class CodexLayoutTests(unittest.TestCase):
    def test_audit_cli_runs_without_importing_as_package(self):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "scripts/audit_repo.py", "--summary"],
                             cwd=root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["rule_authority"]["client"], "codex")

    def make_root(self, directory):
        root = Path(directory)
        (root / ".agents/skills").mkdir(parents=True)
        (root / "AGENTS.md").write_text("Codex", encoding="utf-8")
        (root / ".agents/pipeline.md").write_text("stages", encoding="utf-8")
        return root

    def test_clean_checkout_needs_no_machine_local_adapters(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.make_root(temp)
            result = rule_authority_check(root)
            self.assertEqual(result["adapter_issues"], [])
            self.assertEqual(result["hook_status"], "not_configured")
            self.assertEqual(result["client"], "codex")

    def test_redundant_client_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.make_root(temp)
            (root / ".claude").mkdir()
            (root / ".agents/settings.json").write_text("{}", encoding="utf-8")
            self.assertEqual({f["path"] for f in check_codex_core_layout(root)}, {".claude", ".agents/settings.json"})

    def test_machine_local_client_settings_are_not_a_client_surface(self):
        """`.claude/settings.local.json` 是工具写在本机、不随仓库共享的权限设置，不构成第二套客户端入口。"""
        with tempfile.TemporaryDirectory() as temp:
            root = self.make_root(temp)
            (root / ".claude").mkdir()
            (root / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
            self.assertEqual(check_codex_core_layout(root), [])

    def test_anything_beyond_local_settings_inside_claude_dir_is_still_rejected(self):
        for extra in ("settings.json", "agents/helper.md"):   # 随仓库共享的配置，或子目录里的代理定义
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as temp:
                root = self.make_root(temp)
                (root / ".claude").mkdir()
                (root / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
                (root / ".claude" / extra).parent.mkdir(parents=True, exist_ok=True)
                (root / ".claude" / extra).write_text("{}", encoding="utf-8")
                self.assertIn(".claude", {f["path"] for f in check_codex_core_layout(root)})

    def test_missing_entry_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.make_root(temp)
            (root / "AGENTS.md").unlink()
            self.assertIn("codex_core_missing", {f["issue"] for f in check_codex_core_layout(root)})
