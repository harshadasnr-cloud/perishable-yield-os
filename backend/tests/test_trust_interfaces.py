"""Contract tests use local fakes only; no PostgreSQL is opened."""

from app.services.trust_interfaces import (
    LegacyInventoryReport,
    LegacyInventoryScope,
    RevisionFloorDecision,
    RevisionFloorRequest,
    RevisionFloorResult,
)


def test_inventory_report_certifiable_only_with_complete_zero_unresolved_counts() -> None:
    scope = LegacyInventoryScope("test", "synthetic-db", "schema-r1", "snapshot-r1", "policy-r1")
    clean = LegacyInventoryReport(scope, True, 4, 4, 0, 0, 0, 0, 0)
    unresolved = LegacyInventoryReport(scope, True, 4, 3, 1, 0, 0, 0, 0)
    incomplete = LegacyInventoryReport(scope, False, 4, 4, 0, 0, 0, 0, 0)
    assert clean.certifiable is True
    assert unresolved.certifiable is False
    assert incomplete.certifiable is False


class FakeRevisionFloor:
    """Small in-memory contract fake; not a production persistence guarantee."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], tuple[int, str]] = {}

    async def compare_and_advance(self, _session: object, request: RevisionFloorRequest) -> RevisionFloorResult:
        key = (request.issuer, request.audience)
        existing = self.rows.get(key)
        if existing is None or request.revision > existing[0]:
            self.rows[key] = (request.revision, request.payload_digest)
            return RevisionFloorResult(RevisionFloorDecision.ADVANCED, request.revision, request.payload_digest)
        revision, digest = existing
        if request.revision < revision:
            decision = RevisionFloorDecision.ROLLBACK
        elif request.payload_digest != digest:
            decision = RevisionFloorDecision.EQUIVOCATION
        else:
            decision = RevisionFloorDecision.UNCHANGED
        return RevisionFloorResult(decision, revision, digest)


async def test_fake_revision_floor_exercises_monotonic_decisions() -> None:
    floor = FakeRevisionFloor()
    first = RevisionFloorRequest("issuer", "aud", 1, "a" * 64)
    assert (await floor.compare_and_advance(None, first)).decision is RevisionFloorDecision.ADVANCED
    assert (await floor.compare_and_advance(None, first)).decision is RevisionFloorDecision.UNCHANGED
    assert (
        await floor.compare_and_advance(None, RevisionFloorRequest("issuer", "aud", 1, "b" * 64))
    ).decision is RevisionFloorDecision.EQUIVOCATION
    assert (
        await floor.compare_and_advance(None, RevisionFloorRequest("issuer", "aud", 0, "a" * 64))
    ).decision is RevisionFloorDecision.ROLLBACK
    assert (
        await floor.compare_and_advance(None, RevisionFloorRequest("issuer", "aud", 2, "c" * 64))
    ).decision is RevisionFloorDecision.ADVANCED
