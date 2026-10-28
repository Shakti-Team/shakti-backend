"""
Shakti Chat Scale Benchmark (Phase K Load Testing Tool)
Simulates concurrent users sending messages, receiving real-time events,
and delivering ACKs to measure p50, p95, and p99 latencies under load.
"""
import asyncio
import time
import statistics
import argparse
import logging
from typing import List, Dict, Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ChatBenchmark")

async def run_chat_benchmark(
    base_url: str = "http://localhost:8000",
    num_users: int = 100,
    messages_per_user: int = 5,
    concurrency_batch: int = 25
):
    import socketio

    latencies_send_to_ack: List[float] = []
    latencies_delivery: List[float] = []
    errors: int = 0
    duplicates: int = 0

    logger.info(f"🚀 Starting benchmark with {num_users} users, {messages_per_user} msgs each at {base_url}...")

    # Pair users: user_0 chats with user_1, user_2 chats with user_3, etc.
    sio_clients: Dict[str, socketio.AsyncClient] = {}

    async def connect_client(user_id: str) -> socketio.AsyncClient:
        s = socketio.AsyncClient(reconnection=False)
        try:
            await s.connect(
                base_url,
                auth={"user_id": user_id, "token": f"mock_token_{user_id}"},
                transports=["websocket", "polling"],
                wait_timeout=5
            )
            return s
        except Exception as e:
            logger.warning(f"Connection failed for {user_id}: {e}")
            return None

    # Connect in batches
    logger.info(f"Connecting {num_users} client sessions...")
    for i in range(0, num_users, concurrency_batch):
        batch = [connect_client(f"bench_user_{u}") for u in range(i, min(i + concurrency_batch, num_users))]
        results = await asyncio.gather(*batch)
        for u_idx, client in enumerate(results):
            if client and client.connected:
                sio_clients[f"bench_user_{i + u_idx}"] = client

    connected_count = len(sio_clients)
    logger.info(f"✅ Successfully connected {connected_count}/{num_users} clients.")
    if connected_count < 2:
        logger.error("Not enough connected clients to run chat exchange benchmark.")
        return

    # Simulate message exchanges
    total_messages = (connected_count // 2) * messages_per_user
    logger.info(f"📨 Transmitting {total_messages} messages across active rooms...")
    start_time = time.time()

    async def send_and_measure(sender_id: str, receiver_id: str, msg_num: int):
        nonlocal errors, duplicates
        s_client = sio_clients.get(sender_id)
        if not s_client or not s_client.connected:
            return

        room_id = f"dm_{min(sender_id, receiver_id)}_{max(sender_id, receiver_id)}"
        client_msg_id = f"bench_{sender_id}_{msg_num}_{int(time.time()*1000)}"

        t0 = time.time()
        try:
            ack_future = asyncio.get_event_loop().create_future()

            def ack_callback(data):
                if not ack_future.done():
                    ack_future.set_result(data)

            await s_client.emit(
                "send_message",
                {
                    "room_id": room_id,
                    "sender_id": sender_id,
                    "recipient_id": receiver_id,
                    "client_message_id": client_msg_id,
                    "content": f"Benchmark payload {msg_num}",
                    "message_type": "text"
                },
                callback=ack_callback
            )

            res = await asyncio.wait_for(ack_future, timeout=3.0)
            elapsed_ms = (time.time() - t0) * 1000.0
            latencies_send_to_ack.append(elapsed_ms)

            if isinstance(res, dict) and res.get("idempotent"):
                duplicates += 1
        except Exception:
            errors += 1

    tasks = []
    for pair_idx in range(0, connected_count - 1, 2):
        u1 = f"bench_user_{pair_idx}"
        u2 = f"bench_user_{pair_idx + 1}"
        for m in range(messages_per_user):
            tasks.append(send_and_measure(u1, u2, m))

    await asyncio.gather(*tasks)
    total_duration = time.time() - start_time

    # Disconnect all clients
    for c in sio_clients.values():
        try:
            await c.disconnect()
        except Exception:
            pass

    # Compute metrics
    throughput = len(latencies_send_to_ack) / max(total_duration, 0.001)
    p50 = statistics.median(latencies_send_to_ack) if latencies_send_to_ack else 0
    p95 = (
        statistics.quantiles(latencies_send_to_ack, n=20)[18]
        if len(latencies_send_to_ack) >= 20
        else (max(latencies_send_to_ack) if latencies_send_to_ack else 0)
    )
    p99 = (
        statistics.quantiles(latencies_send_to_ack, n=100)[98]
        if len(latencies_send_to_ack) >= 100
        else (max(latencies_send_to_ack) if latencies_send_to_ack else 0)
    )

    print("\n" + "="*50)
    print("       SHAKTI CHAT LOAD BENCHMARK RESULTS       ")
    print("="*50)
    print(f"Total Connections Target  : {num_users}")
    print(f"Active Connected Clients  : {connected_count}")
    print(f"Total Sent Successfully   : {len(latencies_send_to_ack)}")
    print(f"Errors / Timeouts         : {errors}")
    print(f"Idempotent Duplicates     : {duplicates}")
    print(f"Total Duration (seconds)  : {total_duration:.2f}s")
    print(f"Throughput                : {throughput:.1f} msgs/sec")
    print(f"Send-to-Server-ACK p50    : {p50:.2f} ms")
    print(f"Send-to-Server-ACK p95    : {p95:.2f} ms")
    print(f"Send-to-Server-ACK p99    : {p99:.2f} ms")
    print("="*50 + "\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Shakti Chat Scale Benchmark")
    parser.add_argument("--url", default="http://localhost:8000", help="Backend base URL")
    parser.add_argument("--users", type=int, default=100, help="Number of concurrent users")
    parser.add_argument("--msgs", type=int, default=5, help="Messages per user")
    parser.add_argument("--batch", type=int, default=25, help="Connection batch size")
    args = parser.parse_args()

    asyncio.run(run_chat_benchmark(
        base_url=args.url,
        num_users=args.users,
        messages_per_user=args.msgs,
        concurrency_batch=args.batch
    ))
