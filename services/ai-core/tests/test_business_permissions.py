import unittest

from fastapi.testclient import TestClient

from app.core.security import Principal, Role, authenticate
from main import app


class BusinessPermissionTests(unittest.TestCase):
    def tearDown(self):
        app.dependency_overrides.clear()

    def as_role(self, role: Role):
        app.dependency_overrides[authenticate] = lambda: Principal(name=f"test-{role.value}", role=role)
        return TestClient(app)

    def test_customer_service_can_read_orders_but_not_mutate_products(self):
        client = self.as_role(Role.CUSTOMER_SERVICE)
        self.assertEqual(client.get("/api/v1/backoffice/orders").status_code, 200)
        response = client.patch("/api/v1/backoffice/products/UNKNOWN", json={"expected_version": 1, "price": 1, "reason": "越权测试"})
        self.assertEqual(response.status_code, 403)

    def test_operator_can_enter_business_mutation_dependency_but_not_self_check(self):
        client = self.as_role(Role.OPERATOR)
        allowed = client.patch("/api/v1/backoffice/products/UNKNOWN", json={"expected_version": 1, "price": 1, "reason": "权限测试"})
        self.assertEqual(allowed.status_code, 404)
        self.assertEqual(client.post("/api/v1/system/self-check/runs").status_code, 403)

    def test_authenticated_system_admin_has_read_only_business_access(self):
        client = self.as_role(Role.SYSTEM_ADMIN)
        self.assertEqual(client.get("/api/v1/backoffice/products").status_code, 200)
        response = client.patch("/api/v1/backoffice/products/UNKNOWN", json={"expected_version": 1, "price": 1, "reason": "只读测试"})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
