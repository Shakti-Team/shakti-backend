"""
🔔 Shakti - Manual Real-Time Notification & SOS Broadcast Script (Python)
-----------------------------------------------------------------------
Use this script to manually trigger real-time notifications to:
1. 📢 ALL registered users in database (Safety Campaign, Awareness Broadcast)
2. 🚨 Real-time Emergency SOS Alert from Device 1 -> Device 2 (Friends & Guardians)
3. 💬 Real-time Chat Message Notification from Device 1 -> Device 2
4. 🔋 Critical Low Battery Alert (<15%) simulation
5. 👥 Friend / Guardian Request notification
6. 📋 View all registered users in database

Run with:
    python send_notification_broadcast.py
"""

import sys
import asyncio
import json
from datetime import datetime, timezone
import urllib.request
import urllib.error

# Ensure UTF-8 output on Windows PowerShell / CMD
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Database imports
from sqlalchemy import select, or_
from app.database import AsyncSessionLocal, close_db
from app.models.sql_models import User, Connection, Guardian

# Default Render Backend URL
DEFAULT_SERVER_URL = "https://shakti-backend-j8am.onrender.com"
LOCAL_SERVER_URL = "http://127.0.0.1:8000"


def print_banner():
    print("\n" + "=" * 68)
    print("  🛡️  SHAKTI - REAL-TIME NOTIFICATION & EMERGENCY SOS DISPATCHER")
    print("=" * 68)


async def get_all_users():
    """Fetch all registered users from DB."""
    async with AsyncSessionLocal() as session:
        stmt = select(User).order_by(User.created_at.desc())
        res = await session.execute(stmt)
        users = res.scalars().all()
        return users


def send_http_post(url: str, payload: dict) -> dict:
    """Send HTTP POST request to Shakti Backend."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "Shakti-Notifier/1.0"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except urllib.error.HTTPError as e:
        try:
            error_msg = e.read().decode("utf-8")
        except Exception:
            error_msg = str(e)
        return {"status": "error", "code": e.code, "message": error_msg}
    except Exception as e:
        return {"status": "error", "message": str(e)}


async def select_user_prompt(users, prompt_text="Select User:"):
    if not users:
        print("❌ No users found in database.")
        return None
    print(f"\n{prompt_text}")
    for idx, u in enumerate(users, start=1):
        uid = u.firebase_uid or u.id
        name = u.name or u.username or f"{u.first_name} {u.last_name}".strip() or "User"
        uname = u.username or "N/A"
        print(f"  [{idx}] 👤 {name} (@{uname}) — UID: {uid[:12]}...")
    
    choice = input(f"\nEnter number (1-{len(users)}): ").strip()
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(users):
            return users[idx]
    except ValueError:
        pass
    print("⚠️ Invalid selection. Using first user by default.")
    return users[0]


async def broadcast_campaign(server_url: str, users):
    """Broadcast Safety Campaign to ALL users in DB using standard /send endpoint for 100% compatibility."""
    print("\n📢 [BROADCAST SAFETY CAMPAIGN TO ALL USERS]")
    title = input("Enter Notification Title [Default: 🌸 Shakti Women Safety Campaign]: ").strip()
    if not title:
        title = "🌸 Shakti Women Safety Campaign"

    message = input("Enter Notification Message [Default: Stand strong and protected! Activate 24/7 AI Voice Guard today.]: ").strip()
    if not message:
        message = "Stand strong and protected! Activate 24/7 AI Voice Guard today."

    target_users = [u for u in users if (u.firebase_uid or u.id)]
    if not target_users:
        print("❌ No users found in database.")
        return

    print(f"\n🚀 Broadcasting to {len(target_users)} registered users...")
    success_count = 0

    send_endpoint = f"{server_url}/api/notifications/send"

    for u in target_users:
        uid = u.firebase_uid or u.id
        name = u.name or u.username or "User"
        payload = {
            "user_id": uid,
            "sender_id": "shakti_campaign",
            "sender_name": "🛡️ Shakti Safety Network",
            "title": title,
            "message": message,
            "type": "campaign",
            "priority": "high",
            "data": {
                "campaign_id": f"camp_{int(datetime.now(timezone.utc).timestamp())}",
                "action": "open_campaign"
            }
        }
        res = send_http_post(send_endpoint, payload)
        if res.get("status") == "success" or res.get("notification"):
            success_count += 1
            print(f"  ✅ Sent to {name} ({uid[:10]}...)")
        else:
            print(f"  ⚠️ Failed for {name}: {res.get('message') or res}")

    print(f"\n🎉 Broadcast Finished! Successfully delivered to {success_count}/{len(target_users)} users.")
    print("📱 All connected mobile devices have received the Real-Time Heads-Up Notification!")


async def trigger_emergency_sos(server_url: str, users):
    """Simulate Emergency SOS from User 1 to their Guardians & Friends."""
    print("\n🚨 [SIMULATE REAL-TIME EMERGENCY SOS ALERT]")
    sender_user = await select_user_prompt(users, "Select SENDER (Woman/Victim triggering SOS):")
    if not sender_user:
        return

    sender_uid = sender_user.firebase_uid or sender_user.id
    sender_name = sender_user.name or sender_user.username or "Shakti User"

    reason = input("\nEnter Emergency Reason [Default: 🚨 1-Tap Emergency SOS Alert Triggered!]: ").strip()
    if not reason:
        reason = "🚨 1-Tap Emergency SOS Alert Triggered!"

    # Default coordinates (India / New Delhi or simulated)
    lat = 28.6139
    lng = 77.2090
    maps_link = f"https://maps.google.com/?q={lat},{lng}"

    payload = {
        "user_id": sender_uid,
        "sender_name": sender_name,
        "latitude": lat,
        "longitude": lng,
        "reason": reason,
        "maps_link": maps_link
    }

    endpoint = f"{server_url}/api/notifications/sos"
    print(f"\n🚨 Dispatching Emergency SOS from '{sender_name}' ({sender_uid}) to all linked friends and guardians...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Server Response: {res}")
    if res.get("status") == "success":
        print(f"🎉 SOS Dispatched to {res.get('guardians_notified', 'all')} emergency contacts!")
        print("📱 Device 2 will now ring with loud alarm + Red Heads-up Emergency Notification!")


async def send_chat_notification(server_url: str, users):
    """Send test real-time chat notification."""
    print("\n💬 [SEND REAL-TIME CHAT MESSAGE NOTIFICATION]")
    if len(users) < 2:
        print("⚠️ Need at least 2 users in database to test direct chat.")
        return

    sender = await select_user_prompt(users, "Select SENDER (Device 1):")
    receiver = await select_user_prompt(users, "Select RECIPIENT (Device 2):")

    sender_uid = sender.firebase_uid or sender.id
    receiver_uid = receiver.firebase_uid or receiver.id
    sender_name = sender.name or sender.username or "Friend"
    receiver_name = receiver.name or receiver.username or "Friend"

    msg = input(f"\nEnter message to send to {receiver_name} [Default: Hey, are you safe right now?]: ").strip()
    if not msg:
        msg = "Hey, are you safe right now?"

    pair = sorted([sender_uid, receiver_uid])
    room_id = f"dm_{pair[0]}_{pair[1]}"

    payload = {
        "user_id": receiver_uid,
        "sender_id": sender_uid,
        "sender_name": sender_name,
        "title": f"💬 Message from {sender_name}",
        "message": msg,
        "type": "chat",
        "priority": "high",
        "data": {
            "room_id": room_id,
            "sender_id": sender_uid,
            "sender_name": sender_name
        }
    }

    endpoint = f"{server_url}/api/notifications/send"
    print(f"\n🚀 Sending chat notification from '{sender_name}' to '{receiver_name}' ({receiver_uid})...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")
    if res.get("status") == "success":
        print(f"📱 Notification dropped in {receiver_name}'s mobile notification tray!")


async def trigger_low_battery_alert(server_url: str, users):
    """Simulate Low Battery alert to guardians."""
    print("\n🔋 [SIMULATE LOW BATTERY ALERT (<15%)]")
    sender_user = await select_user_prompt(users, "Select Child/User whose battery dropped:")
    if not sender_user:
        return

    sender_uid = sender_user.firebase_uid or sender_user.id
    sender_name = sender_user.name or sender_user.username or "Monitored User"

    bat_input = input("Enter battery percentage (e.g. 9 for critical, 14 for low) [Default: 9]: ").strip()
    battery = int(bat_input) if bat_input.isdigit() else 9

    payload = {
        "user_id": sender_uid,
        "sender_name": sender_name,
        "battery": battery,
        "latitude": 28.6139,
        "longitude": 77.2090
    }

    endpoint = f"{server_url}/api/notifications/battery"
    print(f"\n🔋 Dispatching low battery warning ({battery}%) to guardians...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")


async def send_friend_request_notification(server_url: str, users):
    """Send friend / guardian connection request notification."""
    print("\n👥 [SEND GUARDIAN / FRIEND REQUEST NOTIFICATION]")
    if len(users) < 2:
        print("⚠️ Need at least 2 users in database.")
        return

    sender = await select_user_prompt(users, "Select SENDER:")
    receiver = await select_user_prompt(users, "Select RECIPIENT:")

    sender_uid = sender.firebase_uid or sender.id
    receiver_uid = receiver.firebase_uid or receiver.id
    sender_name = sender.name or sender.username or "Family Member"

    is_parent = input("Is this a Parent/Guardian request? (y/n) [Default: y]: ").strip().lower() != 'n'

    payload = {
        "user_id": receiver_uid,
        "sender_id": sender_uid,
        "sender_name": sender_name,
        "title": "🛡️ New Guardian Link Request" if is_parent else "👥 New Friend Request",
        "message": f"{sender_name} wants to connect with you as a {'guardian' if is_parent else 'friend'}.",
        "type": "request",
        "priority": "high",
        "data": {
            "from_username": sender_name,
            "connection_type": "parent" if is_parent else "friend",
            "from_user_id": sender_uid
        }
    }

    endpoint = f"{server_url}/api/notifications/send"
    print(f"\n🚀 Sending connection request notification to {receiver_uid}...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")


async def main():
    print_banner()

    # Step 1: Choose Server Endpoint
    print("\nSelect Target Backend Server:")
    print(f"  [1] 🌐 Live Render Cloud Backend ({DEFAULT_SERVER_URL}) [Recommended]")
    print(f"  [2] 💻 Local Backend ({LOCAL_SERVER_URL})")
    print(f"  [3] ✍️ Custom Backend URL")
    
    choice = input("\nEnter choice [Default: 1]: ").strip()
    if choice == "2":
        server_url = LOCAL_SERVER_URL
    elif choice == "3":
        server_url = input("Enter custom server URL: ").strip().rstrip("/")
    else:
        server_url = DEFAULT_SERVER_URL

    print(f"\n🎯 Active Server: {server_url}")

    # Fetch users from DB
    try:
        users = await get_all_users()
        print(f"📦 Successfully connected to Database. Found {len(users)} registered users.")
    except Exception as e:
        print(f"⚠️ Warning: Could not connect to local DB: {e}")
        users = []

    while True:
        print("\n" + "-" * 68)
        print("  NOTIFICATION DISPATCH MENU")
        print("-" * 68)
        print("  [1] 📢 Broadcast Safety Campaign to ALL Users in DB")
        print("  [2] 🚨 Trigger Real-Time Emergency SOS Alert (Device 1 ➔ Guardians)")
        print("  [3] 💬 Send Real-Time Chat Message (Device 1 ➔ Device 2)")
        print("  [4] 🔋 Simulate Critical Low Battery (<15%) Alert to Guardians")
        print("  [5] 👥 Send Friend / Guardian Request Notification")
        print("  [6] 📋 View All Registered Users in Database")
        print("  [0] ❌ Exit")
        print("-" * 68)

        opt = input("\nEnter Option Number (0-6): ").strip()
        if opt == "1":
            await broadcast_campaign(server_url, users)
        elif opt == "2":
            await trigger_emergency_sos(server_url, users)
        elif opt == "3":
            await send_chat_notification(server_url, users)
        elif opt == "4":
            await trigger_low_battery_alert(server_url, users)
        elif opt == "5":
            await send_friend_request_notification(server_url, users)
        elif opt == "6":
            print("\n👥 Registered Users in Database:")
            for u in users:
                name = u.name or u.username or f"{u.first_name} {u.last_name}".strip() or "User"
                print(f"  • {name} | Username: @{u.username or 'N/A'} | UID: {u.firebase_uid or u.id}")
        elif opt == "0":
            print("\n👋 Exiting Shakti Notification Dispatcher.")
            break
        else:
            print("⚠️ Invalid option, please choose between 0 and 6.")

    await close_db()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Script terminated.")
