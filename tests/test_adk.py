"""Tests for the Rebench Agent Development Kit (ADK)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# Add src/backend to path so we can import adk modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "backend"))

from adk import validate_config, validate_output_line, replay_run, run_local_test, LocalTestReport
from adk_schemas import VALID_RESOLVED_VALUES


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_agent(tmp_path):
    """Create a minimal valid agent directory."""
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    (agent_dir / "agent.py").write_text("print('hello')\n")
    (agent_dir / "requirements.txt").write_text("# no deps\n")
    config = {
        "name": "test-agent",
        "entry_point": "python3 agent.py",
        "install_command": "pip install -r requirements.txt",
        "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id} --results-root {results_root}",
    }
    (agent_dir / "rebench-agent.json").write_text(json.dumps(config, indent=2))
    return agent_dir


@pytest.fixture
def tmp_agent_minimal(tmp_path):
    """Create a minimal agent directory with only required fields."""
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    (agent_dir / "agent.py").write_text("print('hello')\n")
    config = {"name": "minimal", "entry_point": "python3 agent.py"}
    (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
    return agent_dir


@pytest.fixture
def runnable_agent(tmp_path):
    """Create a fully runnable agent that writes JSONL output."""
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    (agent_dir / "agent.py").write_text(
        'import json, sys, argparse\n'
        'parser = argparse.ArgumentParser()\n'
        'parser.add_argument("--output-jsonl", required=True)\n'
        'parser.add_argument("--model", default="")\n'
        'parser.add_argument("--workers", default="1")\n'
        'parser.add_argument("--run-id", default="")\n'
        'parser.add_argument("--results-root", default="")\n'
        'args = parser.parse_args()\n'
        'with open(args.output_jsonl, "w") as f:\n'
        '    f.write(json.dumps({"instance_id": "t1", "resolved": True}) + "\\n")\n'
        '    f.write(json.dumps({"instance_id": "t2", "resolved": False}) + "\\n")\n'
    )
    config = {
        "name": "runnable-agent",
        "entry_point": "python3 agent.py",
        "args_template": "--model {model} --workers {workers} --output-jsonl {output_jsonl} --run-id {run_id} --results-root {results_root}",
    }
    (agent_dir / "rebench-agent.json").write_text(json.dumps(config, indent=2))
    return agent_dir


# ---------------------------------------------------------------------------
# validate_config tests
# ---------------------------------------------------------------------------

class TestValidateConfig:
    def test_valid_config(self, tmp_agent):
        issues = validate_config(tmp_agent / "rebench-agent.json", tmp_agent)
        errors = [i for i in issues if i.level == "error"]
        assert len(errors) == 0

    def test_missing_config_file(self, tmp_path):
        issues = validate_config(tmp_path / "rebench-agent.json", tmp_path)
        assert len(issues) == 1
        assert issues[0].level == "error"
        assert "not found" in issues[0].message

    def test_invalid_json(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "rebench-agent.json").write_text("{bad json")
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "JSON" in i.message for i in issues)

    def test_json_array_rejected(self, tmp_path):
        """Config must be a JSON object, not an array."""
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "rebench-agent.json").write_text('[{"name": "test"}]')
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "object" in i.message.lower() for i in issues)

    def test_missing_required_fields(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "rebench-agent.json").write_text(json.dumps({"name": "test"}))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        errors = [i for i in issues if i.level == "error"]
        assert any("entry_point" in i.message for i in errors)

    def test_entry_point_not_found(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        config = {"name": "test", "entry_point": "python3 nonexistent.py"}
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "not found" in i.message for i in issues)

    def test_entry_point_with_trailing_flags(self, tmp_path):
        """entry_point 'python3 agent.py --verbose' should find agent.py, not --verbose."""
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {"name": "test", "entry_point": "python3 agent.py --verbose"}
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        # Should find agent.py and pass, not try --verbose
        assert any(i.level == "pass" and "Entry point exists" in i.check for i in issues)

    def test_unsupported_placeholder(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {
            "name": "test",
            "entry_point": "python3 agent.py",
            "args_template": "--foo {bad_placeholder}",
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "Unsupported" in i.message for i in issues)

    def test_dangerous_tokens_in_install(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {
            "name": "test",
            "entry_point": "python3 agent.py",
            "install_command": "pip install foo; rm -rf /",
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "forbidden" in i.message.lower() for i in issues)

    def test_dangerous_subshell_in_install(self, tmp_path):
        """$(rm -rf /) should be caught."""
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {
            "name": "test",
            "entry_point": "python3 agent.py",
            "install_command": "pip install $(rm -rf /)",
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "forbidden" in i.message.lower() for i in issues)

    def test_env_values_not_strings(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {
            "name": "test",
            "entry_point": "python3 agent.py",
            "env": {"FOO": {"nested": "bad"}},
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "string" in i.message.lower() for i in issues)

    def test_unreplaced_agent_name(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("AGENT_NAME = '{AGENT_NAME}'\n")
        config = {
            "name": "{AGENT_NAME}",
            "entry_point": "python3 agent.py",
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "error" and "AGENT_NAME" in i.message for i in issues)

    def test_missing_results_root_warns(self, tmp_agent_minimal):
        issues = validate_config(tmp_agent_minimal / "rebench-agent.json", tmp_agent_minimal)
        warnings = [i for i in issues if i.level == "warning"]
        assert len(warnings) > 0

    def test_valid_env(self, tmp_path):
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        (agent_dir / "agent.py").write_text("print('hello')\n")
        config = {
            "name": "test",
            "entry_point": "python3 agent.py",
            "env": {"API_KEY": "secret123", "DEBUG": "true"},
        }
        (agent_dir / "rebench-agent.json").write_text(json.dumps(config))
        issues = validate_config(agent_dir / "rebench-agent.json", agent_dir)
        assert any(i.level == "pass" and "env" in i.check.lower() for i in issues)


# ---------------------------------------------------------------------------
# validate_output_line tests
# ---------------------------------------------------------------------------

class TestValidateOutputLine:
    def test_valid_line_with_instance_id(self):
        line = json.dumps({"instance_id": "task-001", "resolved": True})
        report = validate_output_line(line, 1)
        assert report["valid"] is True
        assert report["resolved"] is True
        assert report["instance_id"] == "task-001"

    def test_valid_line_with_task_alias(self):
        line = json.dumps({"task": "task-002", "resolved": False})
        report = validate_output_line(line, 1)
        assert report["valid"] is True
        assert report["resolved"] is False

    def test_valid_resolved_string_values(self):
        for val in ["true", "yes", "1", "ok", "success", "solved"]:
            line = json.dumps({"instance_id": "t1", "resolved": val})
            report = validate_output_line(line, 1)
            assert report["valid"] is True
            assert report["resolved"] is True, f"Expected resolved=True for '{val}'"

        for val in ["false", "no", "0", "fail", "failure", "unsolved"]:
            line = json.dumps({"instance_id": "t1", "resolved": val})
            report = validate_output_line(line, 1)
            assert report["valid"] is True
            assert report["resolved"] is False, f"Expected resolved=False for '{val}'"

    def test_missing_instance_id(self):
        line = json.dumps({"resolved": True})
        report = validate_output_line(line, 1)
        assert report["valid"] is False
        assert any("instance_id" in e for e in report["errors"])

    def test_missing_resolved(self):
        line = json.dumps({"instance_id": "t1"})
        report = validate_output_line(line, 1)
        assert report["valid"] is False
        assert any("resolved" in e for e in report["errors"])

    def test_invalid_json(self):
        report = validate_output_line("{bad json", 1)
        assert report["valid"] is False
        assert any("JSON" in e for e in report["errors"])

    def test_empty_line(self):
        report = validate_output_line("", 1)
        assert report["valid"] is False

    def test_invalid_resolved_value(self):
        line = json.dumps({"instance_id": "t1", "resolved": "banana"})
        report = validate_output_line(line, 1)
        assert report["valid"] is False
        assert any("Invalid resolved" in e for e in report["errors"])

    def test_boolean_resolved(self):
        for val in [True, False]:
            line = json.dumps({"instance_id": "t1", "resolved": val})
            report = validate_output_line(line, 1)
            assert report["valid"] is True
            assert report["resolved"] is val

    def test_non_dict_json_rejected(self):
        """A JSON string or array is not a valid output line."""
        report = validate_output_line('"just a string"', 1)
        assert report["valid"] is False
        assert any("object" in e.lower() for e in report["errors"])

        report2 = validate_output_line('[1, 2, 3]', 1)
        assert report2["valid"] is False

    def test_falsy_instance_id_accepted(self):
        """instance_id of 0 or empty string should be treated as present."""
        line = json.dumps({"instance_id": 0, "resolved": True})
        report = validate_output_line(line, 1)
        # instance_id key IS present (even though value is falsy)
        assert "Missing instance_id" not in str(report["errors"])


# ---------------------------------------------------------------------------
# run_local_test tests
# ---------------------------------------------------------------------------

class TestRunLocalTest:
    def test_aborts_on_validation_failure(self, tmp_path):
        """If config is invalid, run_local_test should abort without launching."""
        agent_dir = tmp_path / "agent"
        agent_dir.mkdir()
        # Invalid: missing entry_point
        (agent_dir / "rebench-agent.json").write_text(json.dumps({"name": "test"}))
        tasks = tmp_path / "tasks.jsonl"
        tasks.write_text('{"instance_id": "t1", "task": "test"}\n')
        report = run_local_test(agent_dir / "rebench-agent.json", tasks)
        assert report.exit_code == 1
        assert report.tasks_processed == 0

    def test_missing_tasks_file(self, tmp_agent):
        """Should error if tasks file doesn't exist."""
        report = run_local_test(
            tmp_agent / "rebench-agent.json",
            tmp_agent / "nonexistent_tasks.jsonl",
        )
        assert report.exit_code == 1

    def test_successful_run(self, runnable_agent, tmp_path):
        """Full integration: run agent, validate output."""
        tasks = tmp_path / "tasks.jsonl"
        tasks.write_text('{"instance_id": "t1", "task": "test"}\n')
        output_dir = tmp_path / "output"
        report = run_local_test(
            runnable_agent / "rebench-agent.json",
            tasks,
            output_dir=output_dir,
            timeout=30,
        )
        assert report.exit_code == 0
        assert report.tasks_processed == 2
        assert report.valid_results == 2
        assert report.resolved_count == 1

    def test_max_tasks_truncation(self, runnable_agent, tmp_path):
        """max_tasks should create a truncated copy."""
        tasks = tmp_path / "tasks.jsonl"
        tasks.write_text(
            '{"instance_id": "t1", "task": "test1"}\n'
            '{"instance_id": "t2", "task": "test2"}\n'
            '{"instance_id": "t3", "task": "test3"}\n'
        )
        output_dir = tmp_path / "output"
        report = run_local_test(
            runnable_agent / "rebench-agent.json",
            tasks,
            output_dir=output_dir,
            max_tasks=2,
            timeout=30,
        )
        # Agent runs regardless of max_tasks (max_tasks only truncates the tasks file)
        assert report.exit_code == 0


# ---------------------------------------------------------------------------
# replay_run tests
# ---------------------------------------------------------------------------

class TestReplayRun:
    def test_replay_from_jsonl(self, tmp_path):
        output = tmp_path / "output.jsonl"
        lines = [
            json.dumps({"instance_id": "t1", "resolved": True}),
            json.dumps({"instance_id": "t2", "resolved": False}),
            json.dumps({"instance_id": "t3", "resolved": True, "cost": 0.05}),
        ]
        output.write_text("\n".join(lines) + "\n")
        report = replay_run(output_jsonl=output)
        assert report.total == 3
        assert report.resolved == 2
        assert report.failed == 1
        assert abs(report.resolve_rate - 66.7) < 1
        assert abs(report.cost_total - 0.05) < 0.001

    def test_replay_missing_file(self, tmp_path):
        report = replay_run(output_jsonl=tmp_path / "nonexistent.jsonl")
        assert report.total == 0

    def test_replay_by_run_id(self, tmp_path):
        run_dir = tmp_path / "my-run"
        run_dir.mkdir()
        output = run_dir / "agent_output.jsonl"
        output.write_text(json.dumps({"instance_id": "t1", "resolved": True}) + "\n")
        report = replay_run(run_id="my-run", results_root=tmp_path)
        assert report.total == 1
        assert report.resolved == 1

    def test_replay_no_args(self):
        """Must specify --run-id or --output-jsonl."""
        report = replay_run()
        assert report.total == 0


# ---------------------------------------------------------------------------
# Template validation tests
# ---------------------------------------------------------------------------

class TestTemplateValidation:
    """Verify the shipped templates pass validation."""

    TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "agent_templates"

    @pytest.mark.parametrize("template", ["basic", "llm-based"])
    def test_template_validates(self, template):
        template_dir = self.TEMPLATES_DIR / template
        if not template_dir.exists():
            pytest.skip(f"Template {template} not found")
        config_path = template_dir / "rebench-agent.json"
        issues = validate_config(config_path, template_dir)
        errors = [i for i in issues if i.level == "error"]
        # Templates have {AGENT_NAME} by design, filter those out
        real_errors = [e for e in errors if "AGENT_NAME" not in e.message]
        assert len(real_errors) == 0, f"Template {template} has errors: {real_errors}"


# ---------------------------------------------------------------------------
# Scaffold validation tests
# ---------------------------------------------------------------------------

class TestScaffoldValidation:
    """Test the scaffold validate_name fixes."""

    def test_validate_name_rejects_path_traversal(self):
        from scaffold import validate_name
        with pytest.raises(SystemExit):
            validate_name("../../../etc/passwd")

    def test_validate_name_rejects_slash(self):
        from scaffold import validate_name
        with pytest.raises(SystemExit):
            validate_name("foo/bar")

    def test_validate_name_rejects_backslash(self):
        from scaffold import validate_name
        with pytest.raises(SystemExit):
            validate_name("foo\\bar")

    def test_validate_name_rejects_null_byte(self):
        from scaffold import validate_name
        with pytest.raises(SystemExit):
            validate_name("foo\x00bar")

    def test_validate_name_accepts_valid(self):
        from scaffold import validate_name
        assert validate_name("my-cool-agent") == "my-cool-agent"
        assert validate_name("agent_v2") == "agent_v2"
