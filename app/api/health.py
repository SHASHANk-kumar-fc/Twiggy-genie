from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    # Does not touch the database, so a regular ping costs nothing.
    return {"status": "ok"}
