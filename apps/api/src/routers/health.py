from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health():
    """Liveness only: does not check MongoDB or Redis, whose outages a restart cannot fix."""
    return {"status": "healthy"}
