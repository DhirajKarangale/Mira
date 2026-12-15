"""One-time script to build a standalone, offline, hf_alpha-only Paradee bundle.

Build-time dependencies: onnx, numpy, onnxruntime.
Runtime dependencies:    numpy, onnxruntime only.
"""
import argparse
import gzip
import json
import pathlib
import shutil

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
import onnxruntime as ort

VOICE_NAME = "hf_alpha"


def find_cached_snapshot() -> pathlib.Path:
    base = (
        pathlib.Path.home()
        / ".cache"
        / "huggingface"
        / "hub"
        / "models--sahilmahendrakar--Paradee-8M-v1.3"
        / "snapshots"
    )
    if not base.exists():
        raise FileNotFoundError(
            f"Cached Paradee v1.3 snapshot not found at {base}. "
            "Pass --onnx and --config explicitly."
        )
    snaps = sorted(p for p in base.iterdir() if p.is_dir())
    if not snaps:
        raise FileNotFoundError(f"No snapshot folders inside {base}.")
    return snaps[-1]


def build_bundle(
    src_onnx: pathlib.Path,
    src_config: pathlib.Path,
    src_g2p_dir: pathlib.Path,
    out_dir: pathlib.Path,
    include_timestamps: bool = False,
    verify: bool = True,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extract voice index (4 for hf_alpha) and vocab dictionary
    cfg = json.loads(src_config.read_text(encoding="utf-8"))
    voice_idx = cfg["voices"].index(VOICE_NAME)
    vocab = cfg["vocab"]
    print(f"Voice '{VOICE_NAME}' is row {voice_idx} in {cfg['voices']}")

    vocab_path = out_dir / "vocab.json"
    vocab_path.write_text(
        json.dumps(vocab, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # 2. Slice ts.style_16 (8,32)->(1,32) and vd.style_16 (8,16)->(1,16)
    model = onnx.load(str(src_onnx))
    sliced_count = 0
    for init in model.graph.initializer:
        if init.name in ("ts.style_16", "vd.style_16"):
            arr = numpy_helper.to_array(init)
            sliced = arr[voice_idx : voice_idx + 1].copy()
            init.CopyFrom(numpy_helper.from_array(sliced, init.name))
            print(f"  Sliced {init.name}: {arr.shape} -> {sliced.shape}")
            sliced_count += 1
    if sliced_count != 2:
        raise RuntimeError(f"Expected 2 style tables, sliced {sliced_count}")

    # 3. Bake index [0] into both Gather nodes and remove 'voice' graph input
    model.graph.initializer.append(
        numpy_helper.from_array(np.array([0], dtype=np.int64), "hf_alpha_row")
    )
    rewired = 0
    for node in model.graph.node:
        if node.op_type == "Gather":
            for i, inp in enumerate(node.input):
                if inp == "voice":
                    node.input[i] = "hf_alpha_row"
                    rewired += 1
    if rewired != 2:
        raise RuntimeError(f"Expected to rewire 2 Gather nodes, rewired {rewired}")

    for inp in list(model.graph.input):
        if inp.name == "voice":
            model.graph.input.remove(inp)

    # 4. Optional: expose /Clip_output_0 (1D shape ['tokens'] — NOT [1, 'tokens'])
    if include_timestamps and not any(o.name == "/Clip_output_0" for o in model.graph.output):
        model.graph.output.append(
            helper.make_tensor_value_info("/Clip_output_0", TensorProto.FLOAT, ["tokens"])
        )

    onnx.checker.check_model(model)
    dst_onnx = out_dir / "paradee_hf_alpha_int8.onnx"
    onnx.save(model, str(dst_onnx))

    # 5. Copy shared CTC G2P neural model
    dst_g2p_onnx = out_dir / "g2p.onnx"
    shutil.copy2(src_g2p_dir / "g2p.onnx", dst_g2p_onnx)

    # 6. Build strictly English (en-us) lexicon using misaki's Apache-2.0 gold/silver dicts
    #    while keeping g2p.onnx's vocab['in'] & vocab['out'] completely untouched.
    with gzip.open(src_g2p_dir / "g2p.json.gz", "rt", encoding="utf-8") as f:
        gdata = json.load(f)

    import misaki

    mdir = pathlib.Path(misaki.__file__).parent / "data"
    us_gold = json.loads((mdir / "us_gold.json").read_text(encoding="utf-8"))
    us_silver = json.loads((mdir / "us_silver.json").read_text(encoding="utf-8"))

    def _flatten(raw_dict):
        out = {}
        for k, v in raw_dict.items():
            if isinstance(v, str) and v:
                out[k] = v
            elif isinstance(v, dict):
                s = v.get("DEFAULT")
                if isinstance(s, str) and s:
                    out[k] = s
        return out

    en_merged = {}
    en_merged.update(_flatten(us_silver))
    en_merged.update(_flatten(us_gold))
    en_merged["a"] = "ə"
    en_merged["US"] = "jˌuˈɛs"

    en_only = {
        "vocab": gdata["vocab"],
        "en": en_merged,
    }
    dst_g2p_json = out_dir / "g2p_en.json.gz"
    en_raw = json.dumps(en_only, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    dst_g2p_json.write_bytes(gzip.compress(en_raw, compresslevel=9))

    # 7. Print size summary
    print("\nBuilt offline hf_alpha bundle:")
    total = 0
    for p in (dst_onnx, dst_g2p_onnx, dst_g2p_json, vocab_path):
        sz = p.stat().st_size
        total += sz
        print(f"  {p.name:<28} {sz:>10,} bytes ({sz / 1024 / 1024:.3f} MiB)")
    print(f"  {'TOTAL':<28} {total:>10,} bytes ({total / 1024 / 1024:.3f} MiB)")

    # 8. Verify bit-identical audio output
    if verify:
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        s_orig = ort.InferenceSession(str(src_onnx), so, providers=["CPUExecutionProvider"])
        s_new = ort.InferenceSession(str(dst_onnx), so, providers=["CPUExecutionProvider"])

        ids = np.array([[0, 56, 44, 55, 62, 0]], dtype=np.int64)
        speed = np.array([1.0], dtype=np.float32)
        w_orig = s_orig.run(
            None,
            {"input_ids": ids, "speed": speed, "voice": np.array([voice_idx], dtype=np.int64)},
        )[0]
        w_new = s_new.run(None, {"input_ids": ids, "speed": speed})[0]
        diff = float(np.max(np.abs(w_orig - w_new)))
        assert w_orig.shape == w_new.shape and diff == 0.0, f"Mismatch: {diff}"
        print(f"\nVerification PASSED: max_abs_diff = {diff:.2e} (bit-identical)")


def main() -> None:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Build standalone offline hf_alpha bundle.")
    ap.add_argument("--onnx", type=pathlib.Path)
    ap.add_argument("--config", type=pathlib.Path)
    ap.add_argument(
        "--g2p-dir",
        type=pathlib.Path,
        default=pathlib.Path(r"E:\FullStack\paradee\paradee\data"),
    )
    ap.add_argument(
        "--out",
        type=pathlib.Path,
        default=repo_root / "Engine" / "voice_tts" / "assets",
    )
    ap.add_argument("--timestamps", action="store_true", help="Expose /Clip_output_0")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    if args.onnx and args.config:
        src_onnx, src_config = args.onnx, args.config
    else:
        snap = find_cached_snapshot()
        src_onnx = args.onnx or (snap / "onnx" / "paradee_int8.onnx")
        src_config = args.config or (snap / "config.json")

    build_bundle(src_onnx, src_config, args.g2p_dir, args.out, args.timestamps, not args.no_verify)


if __name__ == "__main__":
    main()
