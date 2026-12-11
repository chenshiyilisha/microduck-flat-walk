#!/usr/bin/env python3
"""会话内 TCP 桥：WSL 虚拟网卡 -> Windows 宿主代理。

用途：WSL2 NAT 模式下访问不到宿主 127.0.0.1:14256 的代理；
本桥只绑定 WSL gateway IP（默认 172.26.32.1），不开放到局域网。
不是系统服务，随会话结束而停。不改动系统网络配置。
"""
import argparse
import socket
import threading
import time


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(client, target):
    upstream = None
    try:
        upstream = socket.create_connection(target, timeout=15)
    except OSError as e:
        print("UPSTREAM_FAIL %s" % e, flush=True)
        client.close()
        return
    t = threading.Thread(target=pipe, args=(client, upstream), daemon=True)
    t.start()
    pipe(upstream, client)
    t.join(timeout=5)
    for sock in (client, upstream):
        try:
            sock.close()
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen-ip", default="172.26.32.1")
    ap.add_argument("--listen-port", type=int, default=14257)
    ap.add_argument("--target-ip", default="127.0.0.1")
    ap.add_argument("--target-port", type=int, default=14256)
    args = ap.parse_args()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.listen_ip, args.listen_port))
    srv.listen(128)
    print("BRIDGE_READY %s:%d -> %s:%d %s" % (
        args.listen_ip, args.listen_port, args.target_ip, args.target_port,
        time.strftime("%Y-%m-%dT%H:%M:%S")), flush=True)
    while True:
        client, addr = srv.accept()
        threading.Thread(target=handle, args=(client, (args.target_ip, args.target_port)),
                         daemon=True).start()
        print("ACCEPT %s:%d" % addr, flush=True)


if __name__ == "__main__":
    main()
