"""Entry point for StressTerm."""

from __future__ import annotations

import argparse
from stressterm.ui import run_app


def main() -> None:
    parser = argparse.ArgumentParser(description="StressTerm - 自动化脚本与串口压测终端")
    parser.add_argument("--cmd", default="", help="启动时预填的命令")
    parser.add_argument("--cwd", default="", help="启动时预填的工作目录")
    parser.add_argument("--autorun", action="store_true", help="启动后自动开始运行命令")
    parser.add_argument("--mode", choices=["script", "serial"], default="", help="启动默认模式 (script 或 serial)")
    parser.add_argument("--port", default="", help="串口模式下预填串口号 (如 COM11)")
    args = parser.parse_args()
    run_app(
        initial_cmd=args.cmd,
        initial_cwd=args.cwd,
        autorun=args.autorun,
        initial_mode=args.mode,
        initial_port=args.port,
    )


if __name__ == "__main__":
    main()
