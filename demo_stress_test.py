"""Demo stress-test script to showcase StressTerm features."""

import random
import sys
import time


def main() -> None:
    total = 30
    print("初始化自动化压测环境... target=ECU_CAN_NODE_01", flush=True)
    time.sleep(0.3)

    for i in range(1, total + 1):
        latency = round(random.uniform(18.0, 65.0), 1)
        qps = random.randint(1150, 1550)
        temp = round(random.uniform(52.0, 74.0), 1)

        if i in (9, 22):
            latency = round(random.uniform(165.0, 240.0), 1)

        print(
            f"[{i}/{total}] PASS tx_ok=128 latency={latency}ms qps={qps} temp={temp}C",
            flush=True,
        )

        if i % 3 == 0:
            print(f"[DEBUG] heartbeat alive seq={i} mem_free=482KB", flush=True)

        if i == 8:
            print("ERROR: UART frame CRC mismatch at packet_id=804", file=sys.stderr, flush=True)
        elif i == 16:
            print("TIMEOUT: wait ACK from slave 0x1A timed out after 500ms", flush=True)
        elif i == 25:
            print("Traceback (most recent call last):", file=sys.stderr, flush=True)
            print('  File "demo_stress_test.py", line 29, in main', file=sys.stderr, flush=True)
            print("    raise RuntimeError('Simulated bus arbitration lost')", file=sys.stderr, flush=True)
            print("RuntimeError: Simulated bus arbitration lost", file=sys.stderr, flush=True)

        time.sleep(0.18)

    print("压测脚本执行完成 summary=OK", flush=True)


if __name__ == "__main__":
    main()
