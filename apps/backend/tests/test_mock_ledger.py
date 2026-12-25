import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from apps.backend.errors import ApiError
from apps.backend.mock_ledger import MockLedgerGateway
from contracts.models import Source


class MockLedgerTests(unittest.TestCase):
    def test_only_one_concurrent_update_can_use_the_same_previous_version(self):
        ledger = MockLedgerGateway()
        source = Source("公告", None)
        ledger.publish(
            "notice",
            operation_id="create",
            expected_version=None,
            content_hash="a" * 64,
            source=source,
            depends_on=(),
        )
        barrier = Barrier(2)

        def update(operation_id):
            barrier.wait(timeout=5)
            try:
                return ledger.publish(
                    "notice",
                    operation_id=operation_id,
                    expected_version=1,
                    content_hash="b" * 64,
                    source=source,
                    depends_on=(),
                ).event.revision
            except ApiError as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(update, ("one", "two")))
        self.assertCountEqual(outcomes, [2, "VERSION_CONFLICT"])
        self.assertEqual([item.revision for item in ledger.history("notice").events], [1, 2])
