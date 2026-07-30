from __future__ import annotations

import os
from collections.abc import Iterable

EXPECTED_OSS_MUTATIONS = frozenset(
    {
        "add_owners",
        "add_structured_properties",
        "add_tags",
        "add_terms",
        "remove_domains",
        "remove_owners",
        "remove_structured_properties",
        "remove_tags",
        "remove_terms",
        "save_document",
        "set_domains",
        "update_description",
    }
)

EXPECTED_ABSENT_TOOLS = frozenset(
    {
        "accept_or_reject_proposals",
        "create_glossary_term",
        "list_pending_proposals",
        "propose_lifecycle_stage",
        "raise_incident",
    }
)


def installed_oss_tool_names() -> frozenset[str]:
    os.environ["TOOLS_IS_MUTATION_ENABLED"] = "true"
    os.environ["SAVE_DOCUMENT_TOOL_ENABLED"] = "true"

    from mcp_server_datahub.mcp_server import (  # noqa: PLC0415
        get_valid_tools_from_mcp,
        register_all_tools,
    )

    register_all_tools(is_oss=True)
    return frozenset(tool.name for tool in get_valid_tools_from_mcp())


def missing_tools(actual: Iterable[str]) -> frozenset[str]:
    return EXPECTED_OSS_MUTATIONS - frozenset(actual)


def unexpectedly_present_tools(actual: Iterable[str]) -> frozenset[str]:
    return EXPECTED_ABSENT_TOOLS & frozenset(actual)


def main() -> None:
    actual = installed_oss_tool_names()
    missing = missing_tools(actual)
    unexpected = unexpectedly_present_tools(actual)

    print("\n".join(sorted(actual)))
    if missing or unexpected:
        raise SystemExit(
            f"MCP contract mismatch: missing={sorted(missing)}, "
            f"unexpectedly_present={sorted(unexpected)}"
        )
    print("MCP OSS mutation contract passed.")


if __name__ == "__main__":
    main()
