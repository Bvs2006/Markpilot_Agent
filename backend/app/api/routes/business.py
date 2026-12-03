"""Business, product, inventory, pricing, marketplace, and chat API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agent.graph import invoke_agent
from app.database import get_db
from app.schemas.business import BusinessCreate, BusinessOut, BusinessUpdate
from app.schemas.pricing import PricingInput, PricingResult
from app.schemas.product import ProductCreate, ProductOut, ProductUpdate, StockAdjustmentRequest
from app.services.business_service import (
    create_business_complete,
    generate_daily_business_report,
    get_business_summary,
    get_or_create_user_by_telegram,
    update_business_profile,
)
from app.services.inventory_service import get_low_stock_items
from app.services.marketplace_service import (
    connect_shopify,
    connect_woocommerce,
    list_marketplace_connections,
)
from app.services.pricing_service import calculate_pricing
from app.services.product_service import (
    add_product,
    delete_product,
    list_products,
    update_product,
    update_product_stock,
)

router = APIRouter(prefix="/api", tags=["business"])


class ChatRequest(BaseModel):
    message: str
    thread_id: str = "api-default"
    user_id: int | None = None
    business_id: int | None = None


class ShopifyConnectRequest(BaseModel):
    store_url: str
    access_token: str


class WooCommerceConnectRequest(BaseModel):
    store_url: str
    consumer_key: str
    consumer_secret: str


@router.post("/businesses", response_model=BusinessOut)
def create_business_endpoint(
    payload: BusinessCreate,
    owner_telegram_id: str = Query("api_owner"),
    db: Session = Depends(get_db),
):
    user = get_or_create_user_by_telegram(db, owner_telegram_id, full_name=payload.owner_name)
    biz = create_business_complete(db, user.id, **payload.model_dump())
    db.commit()
    db.refresh(biz)
    return biz


@router.patch("/businesses/{business_id}", response_model=BusinessOut)
def update_business_endpoint(
    business_id: int,
    payload: BusinessUpdate,
    db: Session = Depends(get_db),
):
    try:
        biz = update_business_profile(db, business_id, payload.model_dump(exclude_unset=True))
        db.commit()
        db.refresh(biz)
        return biz
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/businesses/{business_id}/summary")
def business_summary_endpoint(business_id: int, db: Session = Depends(get_db)):
    try:
        return get_business_summary(db, business_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/businesses/{business_id}/daily-report")
def business_daily_report_endpoint(business_id: int, db: Session = Depends(get_db)):
    try:
        return generate_daily_business_report(db, business_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/businesses/{business_id}/products", response_model=list[ProductOut])
def list_products_endpoint(
    business_id: int,
    max_price: float | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
):
    return list_products(db, business_id, category=category, max_price=max_price)


@router.post("/businesses/{business_id}/products", response_model=ProductOut)
def add_product_endpoint(business_id: int, payload: ProductCreate, db: Session = Depends(get_db)):
    try:
        product = add_product(db, business_id, payload)
        db.commit()
        db.refresh(product)
        return product
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/businesses/{business_id}/products/{product_id}", response_model=ProductOut)
def update_product_endpoint(
    business_id: int, product_id: int, payload: ProductUpdate, db: Session = Depends(get_db)
):
    try:
        product = update_product(db, business_id, product_id, payload)
        db.commit()
        db.refresh(product)
        return product
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/businesses/{business_id}/products/{product_id}")
def delete_product_endpoint(business_id: int, product_id: int, db: Session = Depends(get_db)):
    try:
        product = delete_product(db, business_id, product_id)
        db.commit()
        return {"deleted": True, "product_id": product.id}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/businesses/{business_id}/products/{product_id}/stock")
def adjust_stock_endpoint(
    business_id: int,
    product_id: int,
    payload: StockAdjustmentRequest,
    db: Session = Depends(get_db),
):
    try:
        product, tx = update_product_stock(
            db,
            business_id,
            product_id,
            payload.quantity_change,
            transaction_type=payload.transaction_type,
            reason=payload.reason,
        )
        db.commit()
        return {"product_id": product.id, "new_quantity": product.quantity, "transaction_id": tx.id}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/businesses/{business_id}/inventory/low-stock")
def low_stock_endpoint(
    business_id: int,
    threshold: float | None = None,
    db: Session = Depends(get_db),
):
    return {"items": get_low_stock_items(db, business_id, threshold_override=threshold)}


@router.post("/pricing/calculate", response_model=PricingResult)
def calculate_pricing_endpoint(payload: PricingInput):
    try:
        return calculate_pricing(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/businesses/{business_id}/marketplaces")
def list_marketplaces_endpoint(business_id: int, db: Session = Depends(get_db)):
    return {"connections": list_marketplace_connections(db, business_id)}


@router.post("/businesses/{business_id}/marketplaces/shopify")
def connect_shopify_endpoint(business_id: int, payload: ShopifyConnectRequest, db: Session = Depends(get_db)):
    res = connect_shopify(db, business_id, payload.store_url, payload.access_token)
    db.commit()
    return res


@router.post("/businesses/{business_id}/marketplaces/woocommerce")
def connect_woocommerce_endpoint(
    business_id: int, payload: WooCommerceConnectRequest, db: Session = Depends(get_db)
):
    res = connect_woocommerce(
        db, business_id, payload.store_url, payload.consumer_key, payload.consumer_secret
    )
    db.commit()
    return res


@router.post("/chat")
def chat_endpoint(payload: ChatRequest):
    return invoke_agent(
        payload.message,
        thread_id=payload.thread_id,
        user_id=payload.user_id,
        business_id=payload.business_id,
    )
