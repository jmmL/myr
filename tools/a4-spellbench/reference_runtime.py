"""Local macOS launchers for the pinned Spellbench Foundations engine and bots."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback


MAD = "xmage-mad7-fair-s5"
GNN = "draftzero-fdn-gnn-100-fair"
GNN_VERSION = "draftzero-gnn-pimc-v1-3e26617002b1bb4f22610696"
ENGINE = "mage.player.spellbench.server.EngineServer"
WEIGHT_FILES = {
    "draftzero-gnn-model": "model.safetensors",
    "draftzero-gnn-vocab": "vocab.json",
    "draftzero-gnn-config": "config.json",
    "draftzero-gnn-graph-net": "graph_net.py",
    "draftzero-gnn-loader": "gnn_release.py",
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def python_paths(reference, *, host=False):
    source = reference / ("spellbench" if host else "combined-src") / "python"
    return [str(source), str(source / "tools"), str(reference / "python-deps")]


def java_command(ref, main, *, heap="1g", components=("kit",), graph=False):
    paths = [ref / "local-classes", *(ref / "model-build" / name for name in components),
             ref / "engine/lib/*"]
    if graph:
        paths.append(ref / "model-inputs/commons-math3-3.6.1.jar")
    return [str(ref / "jdk/bin/java"), "-XX:ActiveProcessorCount=1", "-XX:+UseSerialGC",
            f"-Xmx{heap}", "-Dspellbench.stackText=true", "-cp", os.pathsep.join(map(str, paths)), main]


def copy_database(ref, directory):
    dest = directory / "db"
    dest.mkdir()
    subprocess.run(["/bin/cp", "-c", str(ref / "cards.h2.mv.db"), str(dest)], check=True)


def prepare(ref):
    from xmage_gnn_runtime import identity
    from xmage_neural_runtime import checked_tree
    from xmage_verified_entry import verify_build

    manifest = ref / "engine/BUILD-MANIFEST.json"
    verify_build(manifest.parent, manifest, sha(manifest))
    build = ref / "model-build/BUILD.json"
    model_build = json.loads(build.read_bytes())
    if not model_build["current_overlay_compiled"] or len(model_build["class_files_sha256"]) != 383:
        raise ValueError("combined build does not match the published overlay and class count")
    checked_tree(build.parent, model_build["class_files_sha256"])
    checked_tree(build.parent / "kit", model_build["resource_files_sha256"])
    release = (ref / "combined-src/engines/xmage/releases.json").read_bytes()
    descriptor = identity(simulations=100, manifest_bytes=release,
                          build_sha256="28be0895824cb39ef4da844229565ff8a9eab193dfcd7fd9e1ddece44469ad68",
                          image="sha256:4c480570ea09ce62c14a76f272f47bd90c0b98f67c1eb9444c5e321083547463")
    if descriptor["version"] != GNN_VERSION:
        raise ValueError("published DraftZero source identity differs")
    assets = {asset["id"]: asset for asset in json.loads(release)["assets"]}
    model = ref / "native-model"
    model.mkdir(exist_ok=True)
    for name, filename in WEIGHT_FILES.items():
        original = ref / "gnn-weights" / assets[name]["filename"]
        if sha(original) != assets[name]["sha256"]:
            raise ValueError(f"DraftZero release hash differs for {name}")
        target = model / filename
        if not target.exists():
            target.symlink_to(original)
        if sha(target) != assets[name]["sha256"]:
            raise ValueError(f"native model path differs for {name}")
    if not (ref / "cards.h2.mv.db").exists():
        with tempfile.TemporaryDirectory(prefix="gen-db-", dir=ref) as tmp:
            subprocess.run(java_command(ref, ENGINE), cwd=tmp, stdin=subprocess.DEVNULL,
                           stdout=sys.stderr, check=True, timeout=300)
            (Path(tmp) / "db/cards.h2.mv.db").replace(ref / "cards.h2.mv.db")

    import torch

    paths = [manifest, build, ref / "cards.h2.mv.db", ref / "jdk/bin/java", ref / "local-classes/mage/cards/repository/DatabaseUtils.class"]
    provenance = {"sha256": {str(p.relative_to(ref)): sha(p) for p in paths},
                  "published_gnn_source_version": descriptor["version"], "torch": torch.__version__,
                  "torch_device": "cpu", "torch_dtype": "float32"}
    (ref / "local-runtime.json").write_text(json.dumps(provenance, indent=2) + "\n")


class NativeGraphInference:
    architecture = "draftzero-gnn"
    checkpoint = "draftzero-gnn-model"
    input_field = "graph"

    def __init__(self, model):
        import torch

        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
        torch.use_deterministic_algorithms(True)
        sys.path.insert(0, str(model))
        import gnn_release

        self.release = gnn_release
        self.model, self.leaves, self.edges, _ = self.release.load(model)

    def score(self, graph, *, timeout_s):
        from xmage_gnn_model import validate_graph, validate_heads

        start = time.monotonic()
        nodes = validate_graph(graph)
        scored = self.release.evaluate(self.model, [graph], self.leaves, self.edges)[0]
        heads = {name: [float(x) if math.isfinite(x) else None for x in scored[name]]
                 for name in ("priority", "target")}
        heads.update(use=scored["use"].tolist(), value=scored["value"])
        validate_heads(heads, nodes)
        if time.monotonic() - start >= timeout_s:
            raise TimeoutError("native DraftZero inference exceeded its clock")
        return heads

    def close(self):
        pass


def graph_bot(ref):
    from spellbench import wire
    from spellbench.bot import serve
    from xmage_gnn_search import BridgeSession, GraphAgent, played_settings

    def factory():
        model = NativeGraphInference(ref / "native-model")
        command = java_command(ref, "spellbench.kit.xmage.GnnBridgeMain",
                              components=("model", "core", "kit"), graph=True)
        return BridgeSession(wire.SubprocessPeer(command, timeout_s=90), model)

    def audit(event):
        print(json.dumps(event, separators=(",", ":"), allow_nan=False), file=sys.stderr, flush=True)

    bot = GraphAgent(factory, checkpoint="draftzero-gnn-model", settings=played_settings(100), audit=audit)

    def diagnose(operation):
        def run(request):
            try:
                return operation(request)
            except Exception:
                traceback.print_exc()
                raise
        return run

    try:
        return serve(diagnose(bot.choose), on_game_start=diagnose(bot.on_game_start), on_game_over=bot.on_game_over,
                     name=GNN, version=GNN_VERSION + "-macos", requires_observation=("passed_seats", "keywords"))
    finally:
        bot.close()


def launch(mode, ref, work):
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"{mode}-", dir=work) as tmp:
        directory = Path(tmp)
        copy_database(ref, directory)
        if mode == "engine":
            return subprocess.call(java_command(ref, ENGINE), cwd=directory)
        if mode == "mad":
            front = java_command(ref, "spellbench.kit.core.Front", heap="128m", components=("core",))
            child = java_command(ref, "spellbench.kit.xmage.Runner", heap="1536m", components=("core", "kit"))
            evidence = work.parent / "mad-evidence" / directory.name
            evidence.mkdir(parents=True)
            return subprocess.call([*front, "--entry", "mad7-s5", "--work", tmp, "--work-root", str(work),
                                    "--cleanup-work", "1", "--log", str(evidence / "front.jsonl"),
                                    "--runner-log", str(evidence / "runner-stderr.log"), "--", *child], cwd=directory)
        previous = Path.cwd()
        os.chdir(directory)
        try:
            return graph_bot(ref)
        finally:
            os.chdir(previous)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "engine", "mad", "gnn"))
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    ref = args.reference.resolve()
    sys.path[:0] = python_paths(ref)
    for name in ("CLASSPATH", "JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS"):
        os.environ.pop(name, None)
    return prepare(ref) if args.mode == "prepare" else launch(args.mode, ref, args.work.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
