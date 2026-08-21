import tempfile
import unittest
from pathlib import Path

from database import Database
from services.business_repository import BusinessConflictError, BusinessRepository, DATA_FILE


class BusinessRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "business.db")
        self.repository = BusinessRepository(self.db, DATA_FILE)

    def tearDown(self):
        self.db.connection.close()
        self.temp.cleanup()

    def test_seed_is_idempotent_and_preserves_manual_inventory(self):
        product = self.repository.list_products()[0]
        before = self.repository.get_inventory(product.id)
        adjusted = self.repository.adjust_inventory(product.id, delta=3, expected_version=before.version, reason="盘点入库", actor="tester", actor_role="operator", request_id="req-1")
        self.repository.ensure_seeded()
        self.assertEqual(self.repository.get_inventory(product.id).available_quantity, adjusted.available_quantity)

    def test_product_optimistic_lock_and_audit(self):
        product = self.repository.list_products()[0]
        updated = self.repository.update_product(product.id, expected_version=product.version, price=product.price + 1, status=None, reason="测试调价", actor="tester", actor_role="operator", request_id="req-product")
        self.assertEqual(updated.version, product.version + 1)
        with self.assertRaises(BusinessConflictError):
            self.repository.update_product(product.id, expected_version=product.version, price=1, status=None, reason="过期版本", actor="tester", actor_role="operator", request_id="req-stale")
        audit = self.repository.list_audits()[0]
        self.assertEqual(audit.request_id, "req-product")
        self.assertEqual(audit.before["price"], product.price)
        self.assertEqual(audit.after["price"], updated.price)

    def test_inventory_cannot_be_negative(self):
        row = self.repository.list_inventory()[0]
        with self.assertRaises(BusinessConflictError):
            self.repository.adjust_inventory(row.product_id, delta=-(row.available_quantity + 1), expected_version=row.version, reason="非法扣减", actor="tester", actor_role="operator", request_id=None)

    def test_order_state_machine_and_audit(self):
        paid = next(order for order in self.repository.list_orders() if order.status == "paid")
        shipped = self.repository.transition_order(paid.id, action="ship", expected_version=paid.version, tracking_number="SF123", reason="仓库出库", actor="tester", actor_role="operator", request_id="req-ship")
        self.assertEqual(shipped.status, "shipped")
        with self.assertRaises(BusinessConflictError):
            self.repository.transition_order(shipped.id, action="cancel", expected_version=shipped.version, tracking_number=None, reason="非法取消", actor="tester", actor_role="operator", request_id=None)
        completed = self.repository.transition_order(shipped.id, action="complete", expected_version=shipped.version, tracking_number=None, reason="确认签收", actor="tester", actor_role="operator", request_id="req-complete")
        self.assertEqual(completed.status, "completed")
        self.assertEqual(len(self.repository.list_audits()), 2)


if __name__ == "__main__":
    unittest.main()
