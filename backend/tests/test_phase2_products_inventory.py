"""Phase 2 tests: Product CRUD, InventoryTransaction audit, CSV/Excel, and Tenglish NLU."""

from __future__ import annotations

from app.agent.graph import invoke_agent
from app.database import db_session
from app.schemas.product import ProductCreate
from app.services.business_service import create_business_complete, get_or_create_user_by_telegram
from app.services.inventory_service import (
    add_stock,
    get_low_stock_items,
    get_out_of_stock_items,
    get_stock_history,
    reduce_stock,
    suggest_restocking_quantities,
)
from app.services.product_service import (
    add_product,
    export_products_csv,
    import_products_csv,
    list_products,
    search_products,
)


def _setup_biz():
    with db_session() as db:
        u = get_or_create_user_by_telegram(db, "tg_prod_1")
        biz = create_business_complete(
            db,
            u.id,
            name="Annapurna Stores",
            owner_name="Kiran",
            business_type="Grocery",
            city="Guntur",
            state="Andhra Pradesh",
        )
        return u.id, biz.id


def test_product_crud_inventory_audit_and_csv_excel(tmp_path):
    user_id, biz_id = _setup_biz()

    with db_session() as db:
        p1 = add_product(
            db,
            biz_id,
            ProductCreate(
                name="Basmati Rice",
                sku="RICE-01",
                category="Grains",
                purchase_cost=85.0,
                selling_price=120.0,
                quantity=10.0,
                unit="kg",
                low_stock_threshold=5.0,
            ),
            user_id=user_id,
        )
        p2 = add_product(
            db,
            biz_id,
            ProductCreate(
                name="Sugar",
                sku="SUG-01",
                category="Essentials",
                purchase_cost=38.0,
                selling_price=50.0,
                quantity=3.0,
                unit="kg",
                low_stock_threshold=5.0,
            ),
            user_id=user_id,
        )
        p3 = add_product(
            db,
            biz_id,
            ProductCreate(name="Turmeric", sku="TUR-01", selling_price=90.0, quantity=0.0, unit="kg"),
            user_id=user_id,
        )

        # Reduce rice by 6 -> 4 kg (becomes low stock)
        reduce_stock(db, biz_id, p1.id, 6.0, reason="Retail sale", user_id=user_id)
        add_stock(db, biz_id, p2.id, 2.0, reason="Supplier delivery", user_id=user_id)

        history = get_stock_history(db, biz_id, product_id=p1.id)
        assert len(history) == 2
        assert history[0]["transaction_type"] == "sale"
        assert history[0]["new_quantity"] == 4.0

        low = get_low_stock_items(db, biz_id)
        low_names = {x["name"] for x in low}
        assert "Basmati Rice" in low_names
        assert "Sugar" in low_names

        oos = get_out_of_stock_items(db, biz_id)
        assert [x["name"] for x in oos] == ["Turmeric"]

        suggestions = suggest_restocking_quantities(db, biz_id)
        assert len(suggestions) == 3

        below_100 = search_products(db, biz_id, max_price=100.0)
        assert {p.name for p in below_100} == {"Sugar", "Turmeric"}

        # Export CSV and XLSX, then re-import without creating duplicates
        csv_path = export_products_csv(db, biz_id, output_path=tmp_path / "cat.csv", file_format="csv")
        xlsx_path = export_products_csv(db, biz_id, output_path=tmp_path / "cat.xlsx", file_format="xlsx")
        assert csv_path.exists()
        assert xlsx_path.exists()

        imp_res = import_products_csv(db, biz_id, xlsx_path, user_id=user_id)
        assert imp_res["created"] == 0
        assert imp_res["updated"] == 3
        assert len(list_products(db, biz_id)) == 3


def test_natural_language_tenglish_and_delete_confirmation():
    user_id, biz_id = _setup_biz()
    tid = "thread-nl-1"

    r1 = invoke_agent("Add 10 kg rice at ₹60", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert r1["intent"] == "product"
    assert "Rice" in r1["reply"]

    r2 = invoke_agent("Na shop lo products chupinchu", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert r2["intent"] == "product"
    assert "Rice" in r2["reply"]

    r3 = invoke_agent("Rice stock entha undi?", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert r3["intent"] == "inventory"
    assert "10" in r3["reply"]

    # Delete requires explicit confirmation
    r4 = invoke_agent("Delete Rice", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert r4["pending_action"]["type"] == "delete_product"
    with db_session() as db:
        assert len(list_products(db, biz_id)) == 1

    r5 = invoke_agent("Yes", thread_id=tid, user_id=user_id, business_id=biz_id)
    assert r5["pending_action"] is None
    with db_session() as db:
        assert len(list_products(db, biz_id)) == 0
