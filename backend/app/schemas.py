from pydantic import BaseModel, Field


class PlaceOrderRequest(BaseModel):
    side: str = Field(..., pattern="^(LONG|SHORT)$")
    order_type: str = Field("MARKET", pattern="^(MARKET|LIMIT)$")
    price: float | None = None  # required if order_type == LIMIT
    stop_loss_price: float
    take_profit_price: float


class ModifyStopLossTakeProfitRequest(BaseModel):
    stop_loss_price: float | None = None
    take_profit_price: float | None = None


class ClosePositionRequest(BaseModel):
    pass
