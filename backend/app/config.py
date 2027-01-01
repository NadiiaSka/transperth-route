from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql://transperth:transperth@localhost:5432/transperth"
    osrm_url: str = "http://localhost:5001"
    valhalla_url: str = "http://localhost:8002"
    valhalla_bypass_secret: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.1-flash-lite"
    timetable_version: str = ""
    cors_allowed_origins: str = (
        "http://localhost:5173,"
        "http://127.0.0.1:5173,"
        "https://transperth-route.vercel.app"
    )
    matched_length_tolerance_ratio: float = 0.03
    max_matched_geometry_deviation_m: float = 30.0
    station_access_lane_max_m: float = 100.0
    min_road_segment_m: float = 25.0
    turn_angle_degrees: float = 35.0
    turn_lookaround_m: float = 25.0
    # Smallest bend that counts as a turn when leaving a road that carries on.
    min_gentle_turn_degrees: float = 10.0
    shape_search_window_m: float = 100.0


settings = Settings()
