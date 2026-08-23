"""
🔔 Shakti - Manual Real-Time Notification & SOS Broadcast Script (Python)
-----------------------------------------------------------------------
Use this script to manually trigger real-time notifications to:
1. 📢 ALL registered users in database (Safety Campaign, Awareness Broadcast)
2. 🚨 Real-time Emergency SOS Alert from Device 1 -> Device 2 (Friends & Guardians)
3. 💬 Real-time Chat Message Notification from Device 1 -> Device 2
4. 🔋 Critical Low Battery Alert (<15%) simulation
5. 👥 Friend / Guardian Request notification
6. ✍️ Custom High-Priority System Notification

Run with:
    python send_notification_broadcast.py
"""

import sys
import asyncio
import json
from datetime import datetime
import urllib.request
import urllib.error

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


async def get_user_connections(user_id: str):
    """Find all guardians and friends connected to this user."""
    async with AsyncSessionLocal() as session:
        # Guardians
        g_stmt = select(Guardian).where(or_(Guardian.child_id == user_id, Guardian.guardian_id == user_id))
        g_res = await session.execute(g_stmt)
        guardians = g_res.scalars().all()
        
        # Connections
        c_stmt = select(Connection).where(or_(Connection.user_id_1 == user_id, Connection.user_id_2 == user_id))
        c_res = await session.execute(c_stmt)
        connections = c_res.scalars().all()

        recipients = set()
        for g in guardians:
            other = g.guardian_id if g.child_id == user_id else g.child_id
            if other and other != user_id:
                recipients.add(other)
        for c in connections:
            other = c.user_id_2 if c.user_id_1 == user_id else c.user_id_1
            if other and other != user_id:
                recipients.add(other)
        return list(recipients)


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
        error_msg = e.read().decode("utf-8")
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
        name = u.name or u.username or "Anonymous"
        role = u.role or "user"
        print(f"  [{idx}] 👤 {name} ({role}) — UID: {uid[:12]}...")
    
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
    """Broadcast Safety Campaign to ALL users."""
    print("\n📢 [BROADCAST SAFETY CAMPAIGN TO ALL USERS]")
    title = input("Enter Notification Title [Default: 🌸 Shakti Women Safety Campaign 2026]: ").strip()
    if not title:
        title = "🌸 Shakti Women Safety Campaign 2026"

    message = input("Enter Notification Message [Default: Stand strong and protected! Activate 24/7 AI Voice Guard and Safety Shield today.]: ").strip()
    if not message:
        message = "Stand strong and protected! Activate 24/7 AI Voice Guard and Safety Shield today."

    target_ids = [u.firebase_uid or u.id for u in users if (u.firebase_uid or u.id)]
    payload = {
        "title": title,
        "message": message,
        "sender_name": "🛡️ Shakti Safety Network",
        "type": "campaign",
        "priority": "high",
        "target_user_ids": target_ids,
        "data": {
            "campaign_id": f"camp_{int(datetime.utcnow().timestamp())}",
            "action": "open_campaign"
        }
    }

    endpoint = f"{server_url}/api/notifications/broadcast"
    print(f"\n🚀 Sending broadcast to {len(target_ids)} users via {endpoint}...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")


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
    print(f"\n🚨 Dispatching Emergency SOS from '{sender_name}' to all linked friends and guardians...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")
    print("\n📱 Connected mobile phones will now pop up with Heads-Up Emergency Notification & Alarm!")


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

    msg = input(f"\nEnter message text to send to {receiver.name or receiver.username} [Default: Hey, are you safe right now?]: ").strip()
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
    print(f"\n🚀 Sending chat notification to Device 2 ({receiver_uid})...")
    res = send_http_post(endpoint, payload)
    print(f"✅ Response: {res}")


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
                print(f"  • {u.name or u.username or 'Unnamed'} | UID: {u.firebase_uid or u.id} | Email: {u.email or 'N/A'}")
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
