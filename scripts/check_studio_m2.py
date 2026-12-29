"""Independent acceptance of the two controlled M2 examples. No Studio or Pillow imports."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

CASES = {"soli": ((720,1280),250,[(0,63),(187,250)]),
         "orbit": ((960,540),200,[(135,200)])}


def demand(ok, message):
    if not ok:
        raise RuntimeError(message)


def tool(name):
    return shutil.which(os.getenv("STUDIO_"+name.upper(),name)) or name


def packets(path, size, n):
    args = [tool("ffprobe"),"-v","error","-f","mov","-protocol_whitelist","file","-show_packets",
            "-show_data_hash","sha256","-show_streams","-show_entries",
            "packet=pts,dts,duration,data_hash:stream=codec_type,codec_name,width,height,pix_fmt,time_base,avg_frame_rate",
            "-of","json",str(path)]
    data = json.loads(subprocess.run(args, check=True, timeout=180, capture_output=True).stdout)
    stream, = data["streams"]
    demand((stream["width"],stream["height"])==size and stream["codec_type"]=="video"
           and stream["codec_name"]=="h264" and stream["pix_fmt"]=="yuv420p", "stream spec")
    tick = Fraction(stream["time_base"])
    demand(Fraction(stream["avg_frame_rate"])==25 and len(data["packets"])==n,"stream timing")
    for i, packet in enumerate(data["packets"]):
        demand(packet["pts"]==packet["dts"] and tick*packet["pts"]==Fraction(i,25)
               and tick*packet["duration"]==Fraction(1,25),f"timestamp {i}")
    return [p["data_hash"] for p in data["packets"]]


@contextmanager
def decoded(path):
    args = [tool("ffmpeg"),"-v","error","-nostdin","-xerror","-protocol_whitelist","file","-f","mov",
            "-i",str(path),"-map","0:v:0","-fps_mode","passthrough","-pix_fmt","yuv420p","-f","rawvideo","pipe:1"]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) as proc:
        killer=threading.Timer(240,proc.kill)
        killer.start()
        try:
            yield proc.stdout
            demand(proc.wait(timeout=20)==0, "decoder exit")
        finally:
            killer.cancel()
            if proc.poll() is None:
                proc.kill()


def compare(root, size, n, locked):
    old, new = [root/"revisions"/r/"final.mp4" for r in ("r0001","r0002")]
    a,b = (packets(p,size,n) for p in (old,new))
    stride=size[0]*size[1]*3//2
    identical, packets_equal, outside = [], [], []
    with decoded(old) as left, decoded(new) as right:
        for index in range(n):
            u,v = left.read(stride), right.read(stride)
            demand(len(u)==len(v)==stride,f"incomplete frame {index}")
            if u==v:
                identical.append(index)
            if a[index]==b[index]:
                packets_equal.append(index)
            if any(lo<=index<hi for lo,hi in locked) and (u!=v or a[index]!=b[index]):
                outside.append(index)
        demand(not left.read(1) and not right.read(1),"extra frames")
    count = sum(b-a for a,b in locked)
    demand(not outside and len(identical)<n and len(packets_equal)<n,"unexpected frame differences")
    return dict(passed=True,frames=n,locked=locked,locked_frames=count,identical_total=len(identical),
                compressed_identical_total=len(packets_equal),locked_mismatches=outside,
                decoded_bytes_per_frame=stride,packet_times_checked_per_video=n,output_seconds=n/25)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True,help="existing M2 acceptance directory to read")
    folder=parser.parse_args().out.resolve()
    print(json.dumps({k:compare(folder/k,*args) for k,args in CASES.items()},indent=2))


if __name__=="__main__":
    main()
