import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

class Config:
    APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
    API_DOCS_ENABLED = os.getenv("API_DOCS_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }
    CORS_ALLOWED_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ALLOWED_ORIGINS", "http://127.0.0.1:8000").split(",")
        if origin.strip()
    ]
    PUBLIC_DEMO_ENABLED = os.getenv("PUBLIC_DEMO_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }
    PUBLIC_DEMO_DAILY_IP_LIMIT = max(
        1, int(os.getenv("PUBLIC_DEMO_DAILY_IP_LIMIT", "10"))
    )
    PUBLIC_DEMO_GLOBAL_DAILY_LIMIT = max(
        1, int(os.getenv("PUBLIC_DEMO_GLOBAL_DAILY_LIMIT", "100"))
    )
    PUBLIC_DEMO_MAX_CONCURRENCY = max(
        1, int(os.getenv("PUBLIC_DEMO_MAX_CONCURRENCY", "2"))
    )
    PUBLIC_DEMO_SESSION_TTL_HOURS = max(
        1, int(os.getenv("PUBLIC_DEMO_SESSION_TTL_HOURS", "24"))
    )
    PUBLIC_DEMO_MAX_SESSION_MESSAGES = max(
        2, int(os.getenv("PUBLIC_DEMO_MAX_SESSION_MESSAGES", "20"))
    )
    PUBLIC_TRUST_PROXY_HEADERS = os.getenv(
        "PUBLIC_TRUST_PROXY_HEADERS", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}
    API_AUTH_ENABLED = os.getenv("API_AUTH_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    API_VIEWER_KEY = os.getenv("API_VIEWER_KEY")
    API_SERVICE_KEY = os.getenv("API_SERVICE_KEY")
    API_ADMIN_KEY = os.getenv("API_ADMIN_KEY")
    JWT_AUTH_ENABLED = os.getenv("JWT_AUTH_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    JWT_SECRET = os.getenv("JWT_SECRET")
    JWT_ISSUER = os.getenv("JWT_ISSUER", "ecommerce-ai-platform")
    JWT_EXPIRES_MINUTES = max(1, int(os.getenv("JWT_EXPIRES_MINUTES", "60")))
    JWT_REFRESH_EXPIRES_DAYS = max(
        1, int(os.getenv("JWT_REFRESH_EXPIRES_DAYS", "7"))
    )
    AUTH_USERS_JSON = os.getenv("AUTH_USERS_JSON", "[]")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "60"))
    CACHE_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "256"))
    LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
    LLM_MAX_ATTEMPTS = max(1, int(os.getenv("LLM_MAX_ATTEMPTS", "2")))
    LLM_RETRY_BACKOFF_SECONDS = max(
        0.0,
        float(os.getenv("LLM_RETRY_BACKOFF_SECONDS", "0.5")),
    )
    RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    RATE_LIMIT_REQUESTS = max(1, int(os.getenv("RATE_LIMIT_REQUESTS", "60")))
    RATE_LIMIT_WINDOW_SECONDS = max(
        1,
        int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
    )
    ASSET_STORAGE_DIR = os.getenv(
        "ASSET_STORAGE_DIR",
        str(Path(__file__).resolve().parent / "data" / "assets"),
    )
    ASSET_MAX_UPLOAD_MB = max(1, int(os.getenv("ASSET_MAX_UPLOAD_MB", "50")))
    FFMPEG_BINARY = os.getenv("FFMPEG_BINARY", "ffmpeg").strip() or "ffmpeg"
    FFPROBE_BINARY = os.getenv("FFPROBE_BINARY", "ffprobe").strip() or "ffprobe"
    FFMPEG_TIMEOUT_SECONDS = max(
        1.0,
        float(os.getenv("FFMPEG_TIMEOUT_SECONDS", "120")),
    )
    LIVE_CLIP_MAX_DURATION_SECONDS = max(
        1.0,
        float(os.getenv("LIVE_CLIP_MAX_DURATION_SECONDS", "300")),
    )
    ASR_PROVIDER = os.getenv("ASR_PROVIDER", "disabled").strip().lower()
    ASR_API_URL = os.getenv("ASR_API_URL", "").strip()
    ASR_API_KEY = os.getenv("ASR_API_KEY", "").strip()
    ASR_MODEL = os.getenv("ASR_MODEL", "whisper-1").strip() or "whisper-1"
    ASR_VOLC_API_KEY = os.getenv("ASR_VOLC_API_KEY", "").strip()
    ASR_VOLC_APP_ID = os.getenv("ASR_VOLC_APP_ID", "").strip()
    ASR_VOLC_ACCESS_TOKEN = os.getenv("ASR_VOLC_ACCESS_TOKEN", "").strip()
    ASR_VOLC_RESOURCE_ID = (
        os.getenv("ASR_VOLC_RESOURCE_ID", "volc.bigasr.auc_turbo").strip()
        or "volc.bigasr.auc_turbo"
    )
    ASR_VOLC_API_URL = (
        os.getenv(
            "ASR_VOLC_API_URL",
            "https://openspeech.bytedance.com/api/v3/auc/bigmodel/recognize/flash",
        ).strip()
        or "https://openspeech.bytedance.com/api/v3/auc/bigmodel/recognize/flash"
    )
    ASR_TIMEOUT_SECONDS = max(
        1.0,
        float(os.getenv("ASR_TIMEOUT_SECONDS", "180")),
    )
    METRIC_ALERT_MINIMUM_SAMPLES = max(
        1,
        int(os.getenv("METRIC_ALERT_MINIMUM_SAMPLES", "20")),
    )
    METRIC_ALERT_P95_WARNING_MS = max(
        0.0,
        float(os.getenv("METRIC_ALERT_P95_WARNING_MS", "3000")),
    )
    METRIC_ALERT_P95_CRITICAL_MS = max(
        METRIC_ALERT_P95_WARNING_MS,
        float(os.getenv("METRIC_ALERT_P95_CRITICAL_MS", "5000")),
    )
    METRIC_ALERT_ERROR_RATE_WARNING_PERCENT = max(
        0.0,
        float(os.getenv("METRIC_ALERT_ERROR_RATE_WARNING_PERCENT", "1")),
    )
    METRIC_ALERT_ERROR_RATE_CRITICAL_PERCENT = max(
        METRIC_ALERT_ERROR_RATE_WARNING_PERCENT,
        float(os.getenv("METRIC_ALERT_ERROR_RATE_CRITICAL_PERCENT", "5")),
    )
    METRIC_ALERT_IN_FLIGHT_WARNING = max(
        1,
        int(os.getenv("METRIC_ALERT_IN_FLIGHT_WARNING", "20")),
    )
    METRIC_ALERT_IN_FLIGHT_CRITICAL = max(
        METRIC_ALERT_IN_FLIGHT_WARNING,
        int(os.getenv("METRIC_ALERT_IN_FLIGHT_CRITICAL", "50")),
    )
    OPS_MAX_UPLOAD_MB = max(1, int(os.getenv("OPS_MAX_UPLOAD_MB", "5")))
    OPS_MIN_CTR = max(0.0, float(os.getenv("OPS_MIN_CTR", "0.02")))
    OPS_MIN_CVR = max(0.0, float(os.getenv("OPS_MIN_CVR", "0.015")))
    OPS_MIN_ROAS = max(0.0, float(os.getenv("OPS_MIN_ROAS", "1.5")))
    OPS_MAX_REFUND_RATE = max(
        0.0,
        float(os.getenv("OPS_MAX_REFUND_RATE", "0.10")),
    )
    OPS_MIN_INVENTORY_DAYS = max(
        0.0,
        float(os.getenv("OPS_MIN_INVENTORY_DAYS", "3")),
    )
    OPS_MAX_INVENTORY_DAYS = max(
        OPS_MIN_INVENTORY_DAYS,
        float(os.getenv("OPS_MAX_INVENTORY_DAYS", "60")),
    )
    HOTSPOT_SKILL_DIR = os.getenv("HOTSPOT_SKILL_DIR", "").strip()
    HOTSPOT_PYTHON = os.getenv("HOTSPOT_PYTHON", "").strip()
    HOTSPOT_DATA_DIR = os.getenv(
        "HOTSPOT_DATA_DIR",
        str(Path(__file__).resolve().parent / "data" / "editorial-runs"),
    )
    HOTSPOT_SCHEDULE_ENABLED = os.getenv(
        "HOTSPOT_SCHEDULE_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}
    HOTSPOT_TIMEZONE = os.getenv("HOTSPOT_TIMEZONE", "Asia/Shanghai").strip()
    HOTSPOT_SCHEDULE_SLOTS = tuple(
        slot.strip()
        for slot in os.getenv("HOTSPOT_SCHEDULE_SLOTS", "09:30,15:30").split(",")
        if slot.strip()
    )
    HOTSPOT_SCHEDULE_TOPIC = (
        os.getenv("HOTSPOT_SCHEDULE_TOPIC", "AI行业热点").strip()
        or "AI行业热点"
    )
    HOTSPOT_MIN_SCORE = max(0.0, float(os.getenv("HOTSPOT_MIN_SCORE", "55")))
    HOTSPOT_MIN_CONFIDENCE = max(
        0.0, float(os.getenv("HOTSPOT_MIN_CONFIDENCE", "40"))
    )
    HOTSPOT_OBSERVATION_MIN_SCORE = max(
        0.0, float(os.getenv("HOTSPOT_OBSERVATION_MIN_SCORE", "50"))
    )
    HOTSPOT_OBSERVATION_MIN_ITEMS = max(
        1, int(os.getenv("HOTSPOT_OBSERVATION_MIN_ITEMS", "1"))
    )
    HOTSPOT_DOUYIN_CANDIDATE_SHARE = min(
        1.0,
        max(0.0, float(os.getenv("HOTSPOT_DOUYIN_CANDIDATE_SHARE", "0.67"))),
    )
    HOTSPOT_DOUYIN_TREND_MIN_ITEMS = max(
        2, int(os.getenv("HOTSPOT_DOUYIN_TREND_MIN_ITEMS", "3"))
    )
    HOTSPOT_DOUYIN_EXPORT_DIR = os.getenv(
        "HOTSPOT_DOUYIN_EXPORT_DIR", ""
    ).strip()
    IMAGE_API_ENDPOINT = os.getenv("IMAGE_API_ENDPOINT", "").strip()
    IMAGE_API_KEY = os.getenv("IMAGE_API_KEY", "").strip()
    IMAGE_MODEL_ID = os.getenv("IMAGE_MODEL_ID", "").strip()
    IMAGE_API_TIMEOUT_SECONDS = max(
        1.0, float(os.getenv("IMAGE_API_TIMEOUT_SECONDS", "90"))
    )
    EDITORIAL_MAX_CSV_MB = max(
        1, int(os.getenv("EDITORIAL_MAX_CSV_MB", "2"))
    )

    VOLC_AK = os.getenv("VOLC_ACCESS_KEY")
    VOLC_SK = os.getenv("VOLC_SECRET_KEY")
    ARK_ENDPOINT_ID = os.getenv("ARK_ENDPOINT_ID")
    ARK_API_KEY = os.getenv("ARK_API_KEY")

    RTC_APP_ID = os.getenv("RTC_APP_ID")
    RTC_APP_KEY = os.getenv("RTC_APP_KEY")
    RTC_ROOM_ID = os.getenv("RTC_ROOM_ID", "ChatRoom01")
    RTC_USER_ID = os.getenv("RTC_USER_ID", "Huoshan01")
    RTC_TOKEN = os.getenv("RTC_TOKEN")

    VOICE_CHAT_TASK_ID = os.getenv("VOICE_CHAT_TASK_ID", "ChatTask01")
    AGENT_USER_ID = os.getenv("AGENT_USER_ID", "ChatBot01")
    AGENT_WELCOME_MESSAGE = os.getenv(
        "AGENT_WELCOME_MESSAGE",
        "你好，我是小懒，有什么需要帮忙的吗？",
    )

    # RTC 实时 ASR 的应用 ID；与上面的直播回放批量 ASR 配置不是同一接口。
    ASR_APP_ID = os.getenv("ASR_APP_ID")
    TTS_APP_ID = os.getenv("TTS_APP_ID")
    
    SERVER_URL = os.getenv("SERVER_URL")

    KB_COLLECTION_NAME = os.getenv("KB_COLLECTION_NAME", "dw_ai")
    KB_PROJECT_NAME = os.getenv("KB_PROJECT_NAME", "default")
    VOLC_ACCOUNT_ID = os.getenv("VOLC_ACCOUNT_ID")
    KB_MIN_RELEVANCE_SCORE = float(os.getenv("KB_MIN_RELEVANCE_SCORE", "0.22"))
    KB_MAX_CONTEXT_CHARS = int(os.getenv("KB_MAX_CONTEXT_CHARS", "500"))

settings = Config()
