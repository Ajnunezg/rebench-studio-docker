#!/usr/bin/env python3
"""Scaffold a new Rebench Studio agent from a template.

Usage:
    python3 scaffold.py --template basic --name my-agent --output ./my-agent-code/
    python3 scaffold.py --template llm-based --name smart-agent --output ./my-agent-code/
    python3 scaffold.py --list-templates

Templates:
    basic     - Minimal agent that iterates tasks and writes JSONL results.
    llm-based - Agent using the Anthropic Claude API with tool use and structured output.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path


TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "agent_templates"
AGENT_CONFIG_FILENAME = "rebench-agent.json"
PLACEHOLDER = "{AGENT_NAME}"

AVAILABLE_TEMPLATES = {
    "basic": "Minimal agent that iterates tasks and writes JSONL results.",
    "llm-based": "Agent using the Anthropic Claude API with tool use and structured output.",
}


def find_templates_dir() -> Path:
    """Locate the agent_templates directory relative to this script."""
    candidates = [
        TEMPLATES_DIR,
        Path(__file__).resolve().parent / "agent_templates",
        Path.cwd() / "agent_templates",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return TEMPLATES_DIR


def list_templates(templates_dir: Path) -> None:
    """Print available templates and exit."""
    print("Available templates:\n")
    for name, description in sorted(AVAILABLE_TEMPLATES.items()):
        template_path = templates_dir / name
        exists = "(ready)" if template_path.is_dir() else "(missing)"
        print(f"  {name:12s} {exists}  {description}")
    print(f"\nTemplates directory: {templates_dir}")


def validate_name(name: str) -> str:
    """Validate and normalize the agent name."""
    name = name.strip()
    if not name:
        print("Error: --name cannot be empty.", file=sys.stderr)
        sys.exit(1)
    if len(name) > 64:
        print("Error: --name must be 64 characters or fewer.", file=sys.stderr)
        sys.exit(1)
    # Reject path-traversal characters
    if any(c in name for c in ("../", "..\\", "/", "\\", "\x00")):
        print("Error: --name must not contain path separators or traversal characters.", file=sys.stderr)
        sys.exit(1)
    return name


def validate_output(output_dir: Path) -> None:
    """Check the output directory does not already have a config."""
    config_path = output_dir / AGENT_CONFIG_FILENAME
    if config_path.exists():
        print(
            f"Error: {config_path} already exists.\n"
            f"Remove it first or choose a different --output directory.",
            file=sys.stderr,
        )
        sys.exit(1)


def copy_template(template_dir: Path, output_dir: Path, agent_name: str) -> list[str]:
    """Copy template files to output, replacing {AGENT_NAME} placeholders.

    Returns list of created file paths (relative to output_dir).
    """
    created: list[str] = []
    output_dir.mkdir(parents=True, exist_ok=True)

    for src_path in sorted(template_dir.rglob("*")):
        if src_path.is_dir():
            continue
        if src_path.name.startswith("."):
            continue

        relative = src_path.relative_to(template_dir)
        dest_path = output_dir / relative
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        # For text files, perform placeholder replacement
        if src_path.suffix in (".py", ".json", ".txt", ".md", ".toml", ".cfg", ".ini", ".yaml", ".yml", ".sh", ".env", ".html", ".j2"):
            try:
                content = src_path.read_text(encoding="utf-8")
                content = content.replace(PLACEHOLDER, agent_name)
                dest_path.write_text(content, encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                # Fall back to binary copy
                shutil.copy2(src_path, dest_path)
        else:
            shutil.copy2(src_path, dest_path)

        created.append(str(relative))

    return created


def print_next_steps(agent_name: str, output_dir: Path, template_name: str) -> None:
    """Print instructions for the user after scaffolding."""
    print()
    print("=" * 60)
    print(f"  Agent '{agent_name}' scaffolded successfully!")
    print("=" * 60)
    print()
    print(f"  Template:  {template_name}")
    print(f"  Location:  {output_dir.resolve()}")
    print()
    print("  Next steps:")
    print()
    print(f"  1. Review the generated files in {output_dir}/")
    print(f"  2. Edit agent.py to implement your agent logic.")
    print(f"  3. Update rebench-agent.json if you need different arguments.")
    if template_name == "llm-based":
        print(f"  4. Set ANTHROPIC_API_KEY in your .env file.")
        print(f"  5. Launch the studio:")
    else:
        print(f"  4. Launch the studio:")
    print()
    print(f"     ./start-studio.sh")
    print()
    print(f"  6. Click '+ New Run', select 'Custom Agent', and launch.")
    print()
    print("  Documentation:")
    print("    docs/getting-started.md       Quick start guide")
    print("    docs/agent-api-reference.md   Config schema and JSONL format")
    print("    docs/architecture.md          System design overview")
    print("    docs/troubleshooting.md       Common issues and fixes")
    print()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--template",
        choices=list(AVAILABLE_TEMPLATES.keys()),
        help="Template to scaffold from.",
    )
    parser.add_argument(
        "--name",
        default="",
        help="Human-readable name for your agent (used in config and code).",
    )
    parser.add_argument(
        "--output",
        default="./my-agent-code",
        help="Output directory for scaffolded files (default: ./my-agent-code/).",
    )
    parser.add_argument(
        "--list-templates",
        action="store_true",
        help="List available templates and exit.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing rebench-agent.json if present.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    templates_dir = find_templates_dir()

    if args.list_templates:
        list_templates(templates_dir)
        return 0

    if not args.template:
        print("Error: --template is required. Use --list-templates to see options.", file=sys.stderr)
        return 1

    if not args.name:
        print("Error: --name is required.", file=sys.stderr)
        return 1

    template_name = args.template
    agent_name = validate_name(args.name)
    output_dir = Path(args.output).expanduser()

    template_dir = templates_dir / template_name
    if not template_dir.is_dir():
        print(
            f"Error: Template directory not found: {template_dir}\n"
            f"Expected templates at: {templates_dir}",
            file=sys.stderr,
        )
        return 1

    if not args.force:
        validate_output(output_dir)

    print(f"Scaffolding '{agent_name}' from template '{template_name}'...")
    created = copy_template(template_dir, output_dir, agent_name)

    if not created:
        print("Warning: No files were created. Template may be empty.", file=sys.stderr)
        return 1

    print(f"\nCreated {len(created)} file(s):")
    for path in created:
        print(f"  {output_dir / path}")

    print_next_steps(agent_name, output_dir, template_name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
