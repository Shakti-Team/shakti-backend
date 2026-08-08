from pymongo import MongoClient
import uuid

def seed_users():
    client = MongoClient("mongodb://localhost:27017")
    db = client["shakti_db"]

    demo_users = [
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_parent_123",
            "name": "Demo Parent",
            "is_profile_complete": True,
            "gender": "Female"
        },
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_child_456",
            "name": "Demo Child",
            "is_profile_complete": True,
            "gender": "Male"
        },
        {
            "firebase_uid": str(uuid.uuid4()),
            "username": "demo_friend_789",
            "name": "Demo Friend",
            "is_profile_complete": True,
            "gender": "Non-Binary"
        }
    ]

    for user in demo_users:
        existing = db.users.find_one({"username": user["username"]})
        if not existing:
            db.users.insert_one(user)
            print(f"Inserted: {user['username']}")
        else:
            print(f"Already exists: {user['username']}")

if __name__ == "__main__":
    seed_users()
