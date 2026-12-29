"""Offline ISS comparison following CelesTrak's tutorial. See EVALUATION.md."""
import argparse
import hashlib
import json
from datetime import timedelta
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spg.propagate import SGP4Propagator
from spg.tle import load_tle_file

URL = "https://celestrak.org/software/SGP4/satellite.js"
DIGEST = "48c444c7e07893429e559ec2c93ab555c5a36799b7b2a268d100bd4fb34b2366"
JS = """
const satellite = require(process.argv[1]);
const record = satellite.twoline2satrec(process.argv[2],process.argv[3]);
const points = Array.from({length:1441}, (_,i) => {
    const state = satellite.sgp4(record, i);
    if (record.error || !state.position) throw Error("Propagation failed at minute " + i);
    return [state.position.x, state.position.y, state.position.z];
});
console.log(JSON.stringify(points));
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT/".work"/"satellite.js")
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("iss.json"))
    args = parser.parse_args()
    library = args.library.resolve()
    if hashlib.sha256(library.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Expected the pinned CelesTrak satellite-js v4.1.4 file")
    iss = load_tle_file(str(ROOT/"data"/"tle"/"iss.tle"))[0]
    raw = subprocess.check_output(["node","--permission",f"--allow-fs-read={library}",
                                   "-e",JS,str(library),iss.line1,iss.line2],timeout=30)
    # The tutorial library prints epoch diagnostics before the final JSON line.
    ref = np.array(json.loads(raw.splitlines()[-1]))
    if ref.shape != (1441, 3) or not np.isfinite(ref).all():
        raise ValueError("Invalid reference trajectory")
    prop = SGP4Propagator(iss)
    test = np.array([prop.propagate_strict(iss.epoch + timedelta(minutes=i)).position_km
                     for i in range(1441)])
    delta = np.linalg.norm(test-ref,axis=1)*1000
    result = dict(source=URL, sha256=DIGEST, epoch=iss.epoch.isoformat(), n=len(delta),
                  max_m=float(delta.max()), p95_m=float(np.percentile(delta,95)),
                  mean_m=float(delta.mean()), max_minute=int(np.argmax(delta)))
    if delta.max() >= 1:
        raise ValueError(result)
    print(result)
    args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
