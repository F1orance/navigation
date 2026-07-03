"""localhost.run 自动重连隧道"""
import subprocess
import re
import time

CMD = [
    "ssh", "-o", "StrictHostKeyChecking=no",
    "-o", "ServerAliveInterval=30",
    "-o", "ServerAliveCountMax=2",
    "-R", "80:localhost:5000",
    "nokey@localhost.run"
]

def start_tunnel():
    proc = subprocess.Popen(
        CMD, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1
    )
    url = None
    for line in proc.stdout:
        print(line, end="")
        m = re.search(r"https://([a-z0-9]+\.lhr\.life)", line)
        if m:
            url = m.group(0)
            print(f"\n>>> 公网地址: {url}\n")

    proc.wait()
    return url


if __name__ == "__main__":
    last_url = ""
    while True:
        print(f"[{time.strftime('%H:%M:%S')}] 正在建立隧道...")
        url = start_tunnel()
        if url and url != last_url:
            last_url = url
        print(f"[{time.strftime('%H:%M:%S')}] 隧道断开，5秒后重连...")
        time.sleep(5)
