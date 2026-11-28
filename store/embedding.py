"""Verified offline BGE-M3 hybrid encoder and optional cross-encoder reranker."""

import argparse
from functools import lru_cache
import hashlib
from importlib import metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request


if __package__:
    from .cancellation import check_cancelled
else:

    def check_cancelled():
        pass


_REPO = "gpahal/bge-m3-onnx-int8"
_REV = "2b34e84df040034d4b9eabb62383a87c18955822"
_FILES = {
    "model_quantized.onnx": (
        569958496,
        "16de7ea1146ca427e14938ec3e9abfdcaff0e6ac76434cd693ac35d761250bcb",
    ),
    "tokenizer.json": (
        17082799,
        "249df0778f236f6ece390de0de746838ef25b9d6954b68c2ee71249e0a9d8fd4",
    ),
}
_RANK_REPO = "onnx-community/bge-reranker-v2-m3-ONNX"
_RANK_REV = "6f5ff65298512715a1e669753bc754d2bc8f367b"
_RANK_FILES = {
    "onnx/model_int8.onnx": (
        570727094,
        "912fc1215c2dbff6499700534bd8d31253af01573861abbfc43afd1fab6cce5d",
    ),
    "tokenizer.json": (
        17082900,
        "8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3",
    ),
}
_ONNX_VERSION = "1.23.2" if sys.version_info[:2] == (3, 10) else "1.24.4"
_TOKENIZER_VERSION = "0.22.2"
MODEL_ID = f"{_REPO}@{_REV}:dense+sparse:int8"
RERANKER_ID = f"{_RANK_REPO}@{_RANK_REV}:int8"


class EmbeddingUnavailable(RuntimeError):
    """Keyword retrieval stays available when the local model cannot be used."""


def semantic_home():
    override = os.environ.get("DSH_RESEARCH_WIKI_SEMANTIC_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        root = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(
            os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
        )
    return root / "DeepSeekHarness" / "research-wiki-runtime" / "semantic"


def _private_lib(home):
    return (
        home
        / f"python-{sys.implementation.cache_tag}-{_ONNX_VERSION}-{_TOKENIZER_VERSION}-bge1"
    )


def _matches(path, size, checksum):
    if not path.is_file() or path.stat().st_size != size:
        return False
    hasher = hashlib.sha256()
    with path.open("rb") as src:
        while chunk := src.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest() == checksum


def _setup_hint():
    return f'使用插件配置的 Python 执行 "{Path(__file__).resolve()}" --setup。'


class _Session:
    def __init__(self, home, folder, files, max_length):
        root = home / folder
        for name, (size, digest) in files.items():
            if not _matches(root / Path(name).name, size, digest):
                raise EmbeddingUnavailable("本地模型缺失或校验失败。" + _setup_hint())
        private = _private_lib(home)
        if private.is_dir() and str(private) not in sys.path:
            sys.path.insert(0, str(private))
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=max_length)
        self.tokenizer.enable_padding(
            pad_token="<pad>", pad_id=self.tokenizer.token_to_id("<pad>")
        )
        self.excluded = {
            self.tokenizer.token_to_id(t) for t in ("<pad>", "<unk>", "<s>", "</s>")
        }
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(root / Path(next(iter(files))).name),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.names = {item.name for item in self.session.get_inputs()}

    def _run(self, texts, outputs):
        batch = self.tokenizer.encode_batch(texts)
        keys = {
            "input_ids": "ids",
            "attention_mask": "attention_mask",
            "token_type_ids": "type_ids",
        }
        inputs = {
            k: self.np.asarray(
                [getattr(t, keys[k]) for t in batch], dtype=self.np.int64
            )
            for k in self.names
        }
        try:
            values = self.session.run(outputs, inputs)
        except Exception as exc:
            raise EmbeddingUnavailable(
                "本地 ONNX 推理失败；可检查模型、CPU 运行环境和可用内存。"
            ) from exc
        return batch, values


def _token_limit():
    value = int(os.environ.get("DSH_RESEARCH_WIKI_BGE_TOKENS", "8192"))
    if not 32 <= value <= 8192:
        raise ValueError("DSH_RESEARCH_WIKI_BGE_TOKENS must be between 32 and 8192")
    return value


def default_model_id():
    return f"{MODEL_ID}:tokens={_token_limit()}"


class _Encoder(_Session):
    dimension = 1024

    def __init__(self, home):
        self.max_tokens = _token_limit()
        self.model_id = default_model_id()
        super().__init__(home, "model", _FILES, self.max_tokens)

    def encode_hybrid(self, texts):
        """Return aligned dense vectors and token ID → maximum learned weight maps."""
        dense, sparse = [], []
        # Keep long documents out of padded batches on CPU.
        for text in texts:
            check_cancelled()
            batch, (d, w) = self._run([text], ["dense_vecs", "sparse_vecs"])
            norm = self.np.linalg.norm(d[0])
            weights = w.reshape(-1)
            ids = batch[0].ids
            if (
                d.shape != (1, self.dimension)
                or not self.np.isfinite(norm)
                or norm <= 0
                or len(weights) != len(ids)
                or not self.np.isfinite(weights).all()
            ):
                raise EmbeddingUnavailable("本地 BGE-M3 输出异常。")
            per_token = {}
            for token, weight in zip(ids, weights):
                if token not in self.excluded and weight > per_token.get(token, 0):
                    per_token[token] = float(weight)
            dense.append((d[0] / norm).tolist())
            sparse.append(per_token)
        return dense, sparse

    def encode_queries(self, texts):
        return self.encode_hybrid(texts)[0]

    encode_passages = encode_queries

    def passage_size(self, text):
        batch = self.tokenizer.encode(text)
        if not batch.overflowing:
            return len(text)
        return max(end for _, end in batch.offsets)


class _Reranker(_Session):
    model_id = RERANKER_ID

    def __init__(self, home):
        super().__init__(home, "reranker", _RANK_FILES, 1024)

    def score(self, query, passages):
        logits = []
        for passage in passages:
            check_cancelled()
            _, (values,) = self._run([(query, passage)], ["logits"])
            if values.size != 1 or not self.np.isfinite(values).all():
                raise EmbeddingUnavailable("本地重排模型输出异常。")
            logits.append(float(values.item()))
        return logits


@lru_cache(maxsize=2)
def _load(home, rerank, versions):
    try:
        return _Reranker(home) if rerank else _Encoder(home)
    except EmbeddingUnavailable:
        raise
    except Exception as exc:
        raise EmbeddingUnavailable("无法加载本地推理环境。" + _setup_hint()) from exc


def _encoder_from(home, rerank=False):
    files, folder = (_RANK_FILES, "reranker") if rerank else (_FILES, "model")
    try:
        stats = [(home / folder / Path(key).name).stat() for key in files]
    except OSError as exc:
        raise EmbeddingUnavailable("本地模型尚未安装。" + _setup_hint()) from exc
    versions = tuple(
        (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns) for item in stats
    )
    return _load(home, rerank, (versions, _token_limit()))


def get_encoder():
    return _encoder_from(semantic_home())


def get_reranker():
    return _encoder_from(semantic_home(), True)


def setup(home, *, encoder_only=False, verify=False):
    groups = [("model", _REPO, _REV, _FILES)]
    if not encoder_only:
        groups.append(("reranker", _RANK_REPO, _RANK_REV, _RANK_FILES))
    if not verify:
        for folder, repo, rev, files in groups:
            model = home / folder
            model.mkdir(parents=True, exist_ok=True)
            for key, (size, checksum) in files.items():
                dest = model / Path(key).name
                if _matches(dest, size, checksum):
                    continue
                print(f"Downloading {repo}/{key} ({size:,} bytes)", flush=True)
                with tempfile.TemporaryDirectory(dir=model) as temp:
                    pending = Path(temp) / dest.name
                    url = f"https://huggingface.co/{repo}/resolve/{rev}/{key}?download=true"
                    with (
                        urllib.request.urlopen(url, timeout=90) as response,
                        pending.open("wb") as out,
                    ):
                        shutil.copyfileobj(response, out, length=1024 * 1024)
                    if not _matches(pending, size, checksum):
                        raise RuntimeError(f"SHA-256 verification failed: {dest.name}")
                    os.replace(pending, dest)
        library = _private_lib(home)
        try:
            host_ready = (
                metadata.version("onnxruntime") == _ONNX_VERSION
                and metadata.version("tokenizers") == _TOKENIZER_VERSION
            )
        except metadata.PackageNotFoundError:
            host_ready = False
        if not library.is_dir() and not host_ready:
            with tempfile.TemporaryDirectory(dir=home) as temp:
                stage = Path(temp) / "packages"
                pip = [
                    sys.executable,
                    "-m",
                    "pip",
                    "--disable-pip-version-check",
                    "install",
                    "--only-binary=:all:",
                    "--target",
                    str(stage),
                ]
                subprocess.run(
                    [
                        *pip,
                        f"onnxruntime=={_ONNX_VERSION}",
                        f"tokenizers=={_TOKENIZER_VERSION}",
                    ],
                    check=True,
                )
                # Some SQLite builds disable extension loading, and some platforms lack wheels.
                subprocess.run([*pip, "--no-deps", "sqlite-vec==0.1.6"], check=False)
                try:
                    stage.rename(library)
                except OSError:
                    if not library.is_dir():
                        raise
    dense, sparse = _encoder_from(home).encode_hybrid(["语义检索"])
    if len(dense[0]) != 1024 or not sparse[0]:
        raise RuntimeError("BGE-M3 validation failed")
    if not encoder_only:
        _encoder_from(home, True).score("语义检索", ["本地论文检索"])
    print(f"Local semantic models verified: {home}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--setup", action="store_true", help="download verified weights and CPU runtime"
    )
    mode.add_argument(
        "--verify",
        action="store_true",
        help="verify assets and run offline CPU inference",
    )
    parser.add_argument("--encoder-only", action="store_true")
    parser.add_argument("--home", type=Path)
    args = parser.parse_args()
    setup(
        args.home.expanduser().resolve() if args.home else semantic_home(),
        encoder_only=args.encoder_only,
        verify=args.verify,
    )
