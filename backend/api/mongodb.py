"""
Legacy MongoDB sync utility.
PostgreSQL (production) / SQLite (local dev) via Django ORM is the single source of truth.
This module is disabled by default and only used when explicitly invoked with ENABLE_LEGACY_MONGO_SYNC=True.
"""

import os

ENABLE_LEGACY_MONGO_SYNC = os.getenv("ENABLE_LEGACY_MONGO_SYNC", "False").strip().lower() in ("1", "true", "yes")


def get_mongo_client():
    if not ENABLE_LEGACY_MONGO_SYNC:
        return None
    from pymongo import MongoClient

    mongo_uri = os.getenv("MONGO_URI", "")
    if not mongo_uri:
        return None
    return MongoClient(mongo_uri, serverSelectionTimeoutMS=4000)


def get_mongo_db():
    client = get_mongo_client()
    if not client:
        return None
    return client[os.getenv("MONGO_DB_NAME", "rentozi_db")]


def get_collection(name: str):
    db = get_mongo_db()
    if db is not None:
        return db[name]
    return None


def sync_document(collection_name: str, doc_id: str, data: dict):
    """No-op unless ENABLE_LEGACY_MONGO_SYNC=True; SQL database is the single source of truth."""
    return None
