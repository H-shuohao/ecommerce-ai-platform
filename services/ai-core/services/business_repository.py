import json
from datetime import datetime, timezone
from pathlib import Path

from app.schemas.backoffice import (
    BackofficeOrder,
    BackofficeOrderItem,
    BackofficeProduct,
    BusinessAuditLog,
    InventoryBalance,
    InventoryMovement,
)
from database import Database, database


DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "commerce.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class BusinessConflictError(ValueError):
    pass


class BusinessRepository:
    def __init__(self, db: Database = database, seed_file: Path = DATA_FILE) -> None:
        self.db = db
        self.seed_file = seed_file
        self.ensure_seeded()

    def ensure_seeded(self) -> None:
        with self.db.lock:
            count = self.db.connection.execute("SELECT COUNT(*) FROM business_products").fetchone()[0]
            active = self.db.connection.execute(
                "SELECT snapshot_json FROM data_releases WHERE dataset = 'commerce' "
                "AND status = 'published' AND is_active = 1 ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        if count:
            return
        raw = json.loads(active["snapshot_json"]) if active else json.loads(self.seed_file.read_text(encoding="utf-8"))
        self.sync_snapshot(raw, preserve_existing=True)

    def sync_snapshot(self, raw: dict, preserve_existing: bool = True) -> None:
        now = utc_now()
        products = raw.get("products", [])
        inventory = raw.get("inventory", {})
        orders = raw.get("orders", [])
        with self.db.lock, self.db.connection:
            for product in products:
                self.db.connection.execute(
                    """INSERT INTO business_products
                    (id,name,category,brand,price,description,tags_json,status,version,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,'active',1,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                      name=excluded.name, category=excluded.category, brand=excluded.brand,
                      price=CASE WHEN ? THEN business_products.price ELSE excluded.price END,
                      description=excluded.description, tags_json=excluded.tags_json,
                      updated_at=excluded.updated_at""",
                    (product["id"], product["name"], product["category"], product["brand"],
                     product["price"], product["description"], json.dumps(product.get("tags", []), ensure_ascii=False),
                     now, now, int(preserve_existing)),
                )
                self.db.connection.execute(
                    """INSERT INTO inventory_balances
                    (product_id,available_quantity,reserved_quantity,safety_stock,version,updated_at)
                    VALUES (?,?,0,5,1,?) ON CONFLICT(product_id) DO NOTHING""",
                    (product["id"], max(0, int(inventory.get(product["id"], 0))), now),
                )
            for order in orders:
                self.db.connection.execute(
                    """INSERT INTO business_orders
                    (id,customer_id,status,total_amount,tracking_number,version,created_at,updated_at)
                    VALUES (?,?,?,?,?,1,?,?) ON CONFLICT(id) DO NOTHING""",
                    (order["id"], order["user_id"], order["status"], order["total_amount"],
                     order.get("tracking_number"), now, now),
                )
                product_ids = order.get("product_ids", [])
                unit_price = float(order["total_amount"]) / max(1, len(product_ids))
                for line_no, product_id in enumerate(product_ids, 1):
                    self.db.connection.execute(
                        "INSERT OR IGNORE INTO business_order_items (order_id,line_no,product_id,quantity,unit_price) VALUES (?,?,?,1,?)",
                        (order["id"], line_no, product_id, unit_price),
                    )

    @staticmethod
    def _product(row) -> BackofficeProduct:
        return BackofficeProduct(
            id=row["id"], name=row["name"], category=row["category"], brand=row["brand"],
            price=row["price"], description=row["description"], tags=json.loads(row["tags_json"]),
            status=row["status"], version=row["version"], created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def list_products(self, keyword: str | None = None, status: str | None = None, category: str | None = None) -> list[BackofficeProduct]:
        clauses, values = [], []
        if keyword:
            clauses.append("(name LIKE ? OR brand LIKE ? OR id LIKE ?)")
            token = f"%{keyword.strip()}%"; values.extend([token, token, token])
        if status:
            clauses.append("status = ?"); values.append(status)
        if category:
            clauses.append("category = ?"); values.append(category)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db.lock:
            rows = self.db.connection.execute("SELECT * FROM business_products" + where + " ORDER BY updated_at DESC", values).fetchall()
        return [self._product(row) for row in rows]

    def get_product(self, product_id: str) -> BackofficeProduct | None:
        with self.db.lock:
            row = self.db.connection.execute("SELECT * FROM business_products WHERE id = ?", (product_id,)).fetchone()
        return self._product(row) if row else None

    def _audit(self, *, actor: str, actor_role: str, action: str, entity_type: str, entity_id: str, reason: str, before: dict, after: dict, request_id: str | None) -> None:
        self.db.connection.execute(
            "INSERT INTO business_audit_logs (actor,actor_role,action,entity_type,entity_id,reason,before_json,after_json,request_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (actor, actor_role, action, entity_type, entity_id, reason,
             json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False), request_id, utc_now()),
        )

    def update_product(self, product_id: str, *, expected_version: int, price: float | None, status: str | None, reason: str, actor: str, actor_role: str, request_id: str | None) -> BackofficeProduct:
        before = self.get_product(product_id)
        if before is None:
            raise KeyError("商品不存在")
        now = utc_now(); next_price = before.price if price is None else price; next_status = before.status if status is None else status
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE business_products SET price=?,status=?,version=version+1,updated_at=? WHERE id=? AND version=?",
                (next_price, next_status, now, product_id, expected_version),
            )
            if cursor.rowcount != 1:
                raise BusinessConflictError("商品已被其他操作更新，请刷新后重试")
            after = self._product(self.db.connection.execute("SELECT * FROM business_products WHERE id=?", (product_id,)).fetchone())
            self._audit(actor=actor, actor_role=actor_role, action="product.update", entity_type="product", entity_id=product_id, reason=reason, before=before.model_dump(), after=after.model_dump(), request_id=request_id)
        return after

    @staticmethod
    def _inventory(row) -> InventoryBalance:
        return InventoryBalance(product_id=row["product_id"], product_name=row["product_name"], available_quantity=row["available_quantity"], reserved_quantity=row["reserved_quantity"], safety_stock=row["safety_stock"], low_stock=row["available_quantity"] <= row["safety_stock"], version=row["version"], updated_at=row["updated_at"])

    def list_inventory(self, low_stock: bool | None = None) -> list[InventoryBalance]:
        sql = "SELECT i.*,p.name AS product_name FROM inventory_balances i JOIN business_products p ON p.id=i.product_id"
        if low_stock is True: sql += " WHERE i.available_quantity <= i.safety_stock"
        if low_stock is False: sql += " WHERE i.available_quantity > i.safety_stock"
        sql += " ORDER BY (i.available_quantity <= i.safety_stock) DESC,p.name"
        with self.db.lock: rows = self.db.connection.execute(sql).fetchall()
        return [self._inventory(row) for row in rows]

    def get_inventory(self, product_id: str) -> InventoryBalance | None:
        with self.db.lock:
            row = self.db.connection.execute("SELECT i.*,p.name AS product_name FROM inventory_balances i JOIN business_products p ON p.id=i.product_id WHERE i.product_id=?", (product_id,)).fetchone()
        return self._inventory(row) if row else None

    def adjust_inventory(self, product_id: str, *, delta: int, expected_version: int, reason: str, actor: str, actor_role: str, request_id: str | None) -> InventoryBalance:
        before = self.get_inventory(product_id)
        if before is None: raise KeyError("商品库存不存在")
        after_quantity = before.available_quantity + delta
        if after_quantity < 0: raise BusinessConflictError("库存调整后不能小于 0")
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute("UPDATE inventory_balances SET available_quantity=?,version=version+1,updated_at=? WHERE product_id=? AND version=?", (after_quantity, now, product_id, expected_version))
            if cursor.rowcount != 1: raise BusinessConflictError("库存已被其他操作更新，请刷新后重试")
            self.db.connection.execute("INSERT INTO inventory_movements (product_id,delta,balance_after,reason,operator,created_at) VALUES (?,?,?,?,?,?)", (product_id, delta, after_quantity, reason, actor, now))
            after = self._inventory(self.db.connection.execute("SELECT i.*,p.name AS product_name FROM inventory_balances i JOIN business_products p ON p.id=i.product_id WHERE i.product_id=?", (product_id,)).fetchone())
            self._audit(actor=actor, actor_role=actor_role, action="inventory.adjust", entity_type="inventory", entity_id=product_id, reason=reason, before=before.model_dump(), after=after.model_dump(), request_id=request_id)
        return after

    def list_movements(self, product_id: str | None = None, limit: int = 100) -> list[InventoryMovement]:
        sql="SELECT * FROM inventory_movements"; values=[]
        if product_id: sql += " WHERE product_id=?"; values.append(product_id)
        sql += " ORDER BY created_at DESC LIMIT ?"; values.append(limit)
        with self.db.lock: rows=self.db.connection.execute(sql, values).fetchall()
        return [InventoryMovement(**dict(row)) for row in rows]

    def _order(self, row) -> BackofficeOrder:
        items = self.db.connection.execute("SELECT oi.product_id,p.name AS product_name,oi.quantity,oi.unit_price FROM business_order_items oi JOIN business_products p ON p.id=oi.product_id WHERE oi.order_id=? ORDER BY oi.line_no", (row["id"],)).fetchall()
        return BackofficeOrder(id=row["id"], customer_id=row["customer_id"], status=row["status"], total_amount=row["total_amount"], tracking_number=row["tracking_number"], version=row["version"], items=[BackofficeOrderItem(**dict(item)) for item in items], created_at=row["created_at"], updated_at=row["updated_at"])

    def list_orders(self, status: str | None = None, keyword: str | None = None) -> list[BackofficeOrder]:
        clauses=[]; values=[]
        if status: clauses.append("status=?"); values.append(status)
        if keyword: clauses.append("(id LIKE ? OR customer_id LIKE ? OR tracking_number LIKE ?)"); token=f"%{keyword.strip()}%"; values.extend([token,token,token])
        where=" WHERE "+" AND ".join(clauses) if clauses else ""
        with self.db.lock:
            rows=self.db.connection.execute("SELECT * FROM business_orders"+where+" ORDER BY created_at DESC", values).fetchall()
            return [self._order(row) for row in rows]

    def get_order(self, order_id: str) -> BackofficeOrder | None:
        with self.db.lock:
            row=self.db.connection.execute("SELECT * FROM business_orders WHERE id=?", (order_id,)).fetchone()
            return self._order(row) if row else None

    def transition_order(self, order_id: str, *, action: str, expected_version: int, tracking_number: str | None, reason: str, actor: str, actor_role: str, request_id: str | None) -> BackofficeOrder:
        before=self.get_order(order_id)
        if before is None: raise KeyError("订单不存在")
        transitions={"paid":{"ship":"shipped","cancel":"cancelled"},"shipped":{"complete":"completed"}}
        next_status=transitions.get(before.status,{}).get(action)
        if not next_status: raise BusinessConflictError(f"订单状态 {before.status} 不允许执行 {action}")
        next_tracking=(tracking_number or "").strip() if action == "ship" else before.tracking_number
        if action == "ship" and not next_tracking: raise BusinessConflictError("发货必须填写物流单号")
        now=utc_now()
        with self.db.lock, self.db.connection:
            cursor=self.db.connection.execute("UPDATE business_orders SET status=?,tracking_number=?,version=version+1,updated_at=? WHERE id=? AND version=?", (next_status,next_tracking,now,order_id,expected_version))
            if cursor.rowcount != 1: raise BusinessConflictError("订单已被其他操作更新，请刷新后重试")
            self.db.connection.execute("INSERT INTO business_order_events (order_id,from_status,to_status,reason,operator,created_at) VALUES (?,?,?,?,?,?)", (order_id,before.status,next_status,reason,actor,now))
            after=self._order(self.db.connection.execute("SELECT * FROM business_orders WHERE id=?", (order_id,)).fetchone())
            self._audit(actor=actor,actor_role=actor_role,action=f"order.{action}",entity_type="order",entity_id=order_id,reason=reason,before=before.model_dump(),after=after.model_dump(),request_id=request_id)
        return after

    def list_audits(self, limit: int = 100) -> list[BusinessAuditLog]:
        with self.db.lock: rows=self.db.connection.execute("SELECT * FROM business_audit_logs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [BusinessAuditLog(id=row["id"],actor=row["actor"],actor_role=row["actor_role"],action=row["action"],entity_type=row["entity_type"],entity_id=row["entity_id"],reason=row["reason"],before=json.loads(row["before_json"]),after=json.loads(row["after_json"]),request_id=row["request_id"],created_at=row["created_at"]) for row in rows]


business_repository = BusinessRepository()
