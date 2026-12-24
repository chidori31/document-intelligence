import json
import subprocess
import time
from unittest.mock import patch

import isolated

run = isolated.run_bounded


def inspect_parser(cmd, raw, timeout):
    name = cmd[cmd.index("--name") + 1]
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as proc:
        try:
            for _ in range(40):
                time.sleep(0.15)
                info = subprocess.run(["docker", "inspect", name], capture_output=True)
                if (
                    info.returncode == 0
                    and json.loads(info.stdout)[0]["State"]["Running"]
                ):
                    break
            else:
                raise RuntimeError("Parser not running")
            container = json.loads(info.stdout)[0]
            config = container["HostConfig"]
            limits = {
                k: config[k]
                for k in (
                    "NetworkMode",
                    "ReadonlyRootfs",
                    "Memory",
                    "MemorySwap",
                    "NanoCpus",
                    "PidsLimit",
                    "CapDrop",
                    "SecurityOpt",
                    "Tmpfs",
                )
            }
            limits.update(user=container["Config"]["User"], binds=config["Binds"])
            assert limits["NetworkMode"] == "none" and limits["ReadonlyRootfs"]
            assert limits["Memory"] == limits["MemorySwap"] == 512 * 1024**2
            assert limits["NanoCpus"] == 10**9 and limits["PidsLimit"] == 32
            assert limits["user"] == "65534:65534" and not limits["binds"]
            assert (
                "ALL" in limits["CapDrop"]
                and "no-new-privileges" in limits["SecurityOpt"]
            )
            out, err = proc.communicate(input=raw, timeout=10)
            assert proc.returncode == 0
            print(json.dumps(limits, indent=2))
            return subprocess.CompletedProcess(cmd, proc.returncode, out)
        finally:
            if proc.poll() is None:
                proc.kill()


with patch.object(isolated, "run_bounded", inspect_parser):
    assert isolated.parse_upload(b"ok", "txt") == [["line:1", "ok"]]
