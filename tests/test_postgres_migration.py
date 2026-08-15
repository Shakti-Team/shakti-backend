import pytest
import pytest_asyncio
from app.database import connect_to_postgres, close_postgres_connection, fetch_one, fetch_all, execute, generate_id

@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    await connect_to_postgres()
    yield
    await close_postgres_connection()

@pytest.mark.asyncio
async def test_postgres_connection_and_schema():
    tables = await fetch_all("SELECT table_name FROM information_schema.tables WHERE table_schema='public'")
    table_names = [t["table_name"] for t in tables]

    assert "users" in table_names
    assert "chat_sessions" in table_names
    assert "chat_messages" in table_names
    assert "community_posts" in table_names
    assert "live_locations" in table_names
    assert "evidence_logs" in table_names
    assert "geofences" in table_names
    assert "geofence_states" in table_names
    assert "active_trips" in table_names
    assert "monitoring_events" in table_names
    assert "notification_preferences" in table_names

@pytest.mark.asyncio
async def test_postgres_user_operations():
    test_uid = f"test_fb_{generate_id()[:8]}"
    test_id = generate_id()

    await execute(
        "INSERT INTO users (id, firebase_uid, name, username, is_profile_complete) VALUES ($1, $2, $3, $4, TRUE)",
        test_id, test_uid, "Test User", f"user_{test_id[:8]}"
    )

    user = await fetch_one("SELECT * FROM users WHERE id = $1", test_id)
    assert user is not None
    assert user["firebase_uid"] == test_uid
    assert user["name"] == "Test User"

    await execute("DELETE FROM users WHERE id = $1", test_id)
    deleted_user = await fetch_one("SELECT * FROM users WHERE id = $1", test_id)
    assert deleted_user is None

@pytest.mark.asyncio
async def test_postgres_chatbot_operations():
    session_id = f"sess_{generate_id()[:8]}"
    user_id = f"user_{generate_id()[:8]}"
    doc_id = generate_id()

    await execute(
        "INSERT INTO chat_sessions (id, user_id, session_id, messages) VALUES ($1, $2, $3, '[]'::jsonb)",
        doc_id, user_id, session_id
    )

    sess = await fetch_one("SELECT * FROM chat_sessions WHERE user_id = $1 AND session_id = $2", user_id, session_id)
    assert sess is not None
    assert sess["session_id"] == session_id

    await execute("DELETE FROM chat_sessions WHERE id = $1", doc_id)
