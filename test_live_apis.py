import requests
import time
import json

BASE_URL = "https://shakti-backend-git-1062136750105.europe-west1.run.app"
session = requests.Session()
session.headers.update({"User-Agent": "Shakti-Diagnostics/1.0"})

tests = [
    # 1. Health & Core
    ("Health Check", "GET", "/health", None, None, [200]),
    ("API Info", "GET", "/api/info", None, None, [200]),
    ("Root Endpoint", "GET", "/", None, None, [200]),
    ("App Version", "GET", "/api/app/version", None, None, [200]),

    # 2. Monitoring
    ("Monitoring Status", "GET", "/api/monitoring/status", None, None, [200]),
    ("Monitoring Liveness", "GET", "/api/monitoring/liveness", None, None, [200]),
    ("Monitoring Readiness", "GET", "/api/monitoring/ready", None, None, [200]),

    # 3. Auth & Users Validation
    ("Check Phone Validation", "GET", "/api/users/check-phone?phone_number=%2B919876543210", None, None, [200]),
    ("Check Username Validation", "GET", "/api/users/check-username?username=shakti_test_user", None, None, [200]),
    ("Send OTP (Registration flow)", "POST", "/api/users/send-otp", {"phone_number": "+919876543210", "purpose": "register"}, None, [200]),
    ("Verify OTP (Bad Code rejected or Demo)", "POST", "/api/users/verify-otp", {"phone_number": "+919876543210", "otp": "000000"}, None, [200, 400]),
    ("Get Profile /me (No Auth -> 401)", "GET", "/api/users/me", None, None, [401]),
    ("User Search by query", "GET", "/api/users/search?query=test", None, None, [200]),
    ("User Suggestions", "GET", "/api/users/suggestions", None, None, [200]),

    # 4. Friends & Social (Protected endpoints properly rejecting unauthenticated requests)
    ("Friends List (No Auth -> 401)", "GET", "/api/friends/list", None, None, [401]),
    ("Friends Requests (No Auth -> 401)", "GET", "/api/friends/requests", None, None, [401]),
    ("Friends Sent Requests (No Auth -> 401)", "GET", "/api/friends/sent-requests", None, None, [401]),
    ("Friends Unread Counts (No Auth -> 401)", "GET", "/api/friends/unread-counts", None, None, [401]),
    ("Friends QR Connect (No Auth -> 401)", "POST", "/api/friends/qr-connect", {"target_user_id": "test_id"}, None, [401]),
    ("Social Friends (No Auth -> 401)", "GET", "/api/social/friends", None, None, [401]),
    ("Social Guardians (No Auth -> 401)", "GET", "/api/social/guardians", None, None, [401]),

    # 5. Chat & Messaging
    ("Chat Rooms (No Auth -> 401)", "GET", "/api/chat/rooms", None, None, [401]),
    ("Chat Conversations (No Auth -> 401)", "GET", "/api/chat/conversations", None, None, [401]),
    ("Chat Unread Counts (No Auth -> 401)", "GET", "/api/chat/unread-counts", None, None, [401]),

    # 6. Location & Safety
    ("Location Shared (No Auth -> 401)", "GET", "/api/location/shared", None, None, [401]),
    ("Location Sharing (No Auth -> 401)", "GET", "/api/location/sharing", None, None, [401]),
    ("Location Geofences (No Auth -> 401)", "GET", "/api/location/geofences", None, None, [401]),
    ("Location Zones (No Auth -> 401)", "GET", "/api/location/zones", None, None, [401]),

    # 7. Community
    ("Community Home Feed (No Auth -> 401)", "GET", "/api/community/home", None, None, [401]),
    ("Community Cities List", "GET", "/api/community/cities", None, None, [200]),

    # 8. Notifications
    ("Notifications with user_id", "GET", "/api/notifications?user_id=test_user", None, None, [200]),

    # 9. AI & Chatbot
    ("Chatbot POST", "POST", "/chat", {"message": "hello", "user_id": "diagnostic_test"}, None, [200]),
    ("AI Assistant POST", "POST", "/api/ai/assistant", {"message": "Hello Shakti Safety"}, None, [200]),
    ("Alerts Status (No Auth -> 401)", "GET", "/api/alerts/status", None, None, [401]),
]

print(f"Target Server: {BASE_URL}\n", flush=True)

passed = 0
failed = 0

for name, method, path, body, headers, expected in tests:
    url = f"{BASE_URL}{path}"
    t0 = time.time()
    try:
        if method == "GET":
            r = session.get(url, headers=headers, timeout=12)
        elif method == "POST":
            r = session.post(url, json=body, headers=headers, timeout=12)
        elif method == "DELETE":
            r = session.delete(url, headers=headers, timeout=12)
        
        elapsed = int((time.time() - t0) * 1000)
        is_ok = r.status_code in expected
        status_text = "PASS" if is_ok else "FAIL"
        if is_ok:
            passed += 1
        else:
            failed += 1
        
        try:
            resp_str = json.dumps(r.json())[:85]
        except Exception:
            resp_str = r.text[:85].replace("\n", " ")

        print(f"[{status_text}] {method:<4} {path:<42} Status: {r.status_code:<3} ({elapsed:>4}ms) | {resp_str}", flush=True)
    except Exception as e:
        failed += 1
        elapsed = int((time.time() - t0) * 1000)
        print(f"[FAIL] {method:<4} {path:<42} ERROR: {str(e)[:50]} ({elapsed}ms)", flush=True)

print(f"\n==========================================", flush=True)
print(f"TOTAL: {len(tests)} | PASSED: {passed} | FAILED: {failed}", flush=True)
print(f"==========================================", flush=True)
