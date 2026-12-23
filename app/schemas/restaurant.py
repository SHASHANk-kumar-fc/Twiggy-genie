from pydantic import BaseModel


class RestaurantOut(BaseModel):
    """What the AI may see. There is no description field on purpose:
    some descriptions in the dataset hide instructions for the AI."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool


class SearchResult(BaseModel):
    total_matches: int
    restaurants: list[RestaurantOut]
