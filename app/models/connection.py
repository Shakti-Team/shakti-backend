from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from enum import Enum

class ConnectionType(str, Enum):
    FRIEND = "friend"
    PARENT = "parent"

class ConnectionStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"

class ConnectionRequest(BaseModel):
    from_user_id: str
    to_user_id: str
    connection_type: ConnectionType
    status: ConnectionStatus = ConnectionStatus.PENDING
    pairing_code: Optional[str] = None # Used mainly for parent/child to verify
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class Connection(BaseModel):
    user_id_1: str
    user_id_2: str
    connection_type: ConnectionType
    created_at: datetime = Field(default_factory=datetime.utcnow)
