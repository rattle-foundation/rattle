"""Compiles each NAME.mlir of a folder with XLA, runs it, and compares with NAME.json.

    python run.py FOLDER [cpu|tpu]

The folder is written by the `stablehlo` program (src/main.rs).
"""

import json
import pathlib
import sys

import jax
import numpy as np
from jaxlib import xla_client


def run(client, device, text, args):
    options = xla_client.CompileOptions()
    if hasattr(client, "compile_and_load"):
        executable = client.compile_and_load(text, xla_client.DeviceList((device,)), options)
    else:
        executable = client.compile(text, xla_client.DeviceList((device,)), options)
    buffers = [jax.device_put(arg, device) for arg in args]
    return np.asarray(executable.execute(buffers)[0])


def main():
    folder = pathlib.Path(sys.argv[1])
    platform = sys.argv[2] if len(sys.argv) > 2 else "cpu"
    device = jax.devices(platform)[0]
    cases = sorted(folder.glob("*.mlir"))
    if not cases:
        sys.exit(f"no .mlir file in {folder}")
    failed = 0
    for path in cases:
        data = json.loads(path.with_suffix(".json").read_text())
        args = [np.array(a["values"], np.float32).reshape(a["shape"]) for a in data["args"]]
        want = np.array(data["want"]["values"], np.float64).reshape(data["want"]["shape"])
        text = path.read_text()
        got = run(device.client, device, text, args)
        # exp, log and tanh are approximations: a TPU v5e was off by 1.3e-5 (relative) on log then tanh.
        functions = ("stablehlo.exponential", "stablehlo.log", "stablehlo.tanh")
        rtol = 1e-4 if any(name in text for name in functions) else 1e-5
        same = got.shape == want.shape and np.allclose(got, want, rtol=rtol, atol=1e-6)
        failed += not same
        # printed also when it passes, so that a growing difference is seen before it fails
        if got.shape == want.shape:
            off = np.max(np.abs(got - want) / np.maximum(np.abs(want), 1e-6 / rtol), initial=0.0)
            note = f"largest difference {off:.1e} of {rtol:.0e} allowed"
        else:
            note = "wrong shape"
        print(f"{'ok  ' if same else 'FAIL'} {path.stem} on {device.device_kind}: {note}")
        if not same:
            print(f"  got  {got}\n  want {want}")
    print(f"{len(cases) - failed} of {len(cases)} agree, jax {jax.__version__}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
