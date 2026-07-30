from traceguard.mcp_contract import (
    EXPECTED_ABSENT_TOOLS,
    EXPECTED_OSS_MUTATIONS,
    missing_tools,
    unexpectedly_present_tools,
)


def test_expected_oss_mutation_contract_is_stable() -> None:
    actual = EXPECTED_OSS_MUTATIONS | {"search", "get_lineage"}

    assert not missing_tools(actual)
    assert not unexpectedly_present_tools(actual)


def test_cloud_and_non_mcp_capabilities_are_rejected() -> None:
    actual = EXPECTED_OSS_MUTATIONS | EXPECTED_ABSENT_TOOLS

    assert unexpectedly_present_tools(actual) == EXPECTED_ABSENT_TOOLS
