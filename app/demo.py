"""Start the local, single-worker review server."""

import argparse
from secrets import token_urlsafe

import uvicorn

from .main import create_app


def main():
    parser = argparse.ArgumentParser(description="启动 PolyGate 本地评审服务")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    token = token_urlsafe(24)
    print(f"评审页面 http://127.0.0.1:{args.port}/", flush=True)
    print(f"本次模拟运维令牌（用于推进时间和重置）: {token}", flush=True)
    uvicorn.run(create_app(dev_mode=True, operator_token=token), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
