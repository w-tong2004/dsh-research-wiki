"""Local multilingual E5 encoder and explicit one-time setup for paper discovery."""

import argparse
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request


# ONNX export of intfloat/multilingual-e5-small. Pin both model and tokenizer
# because an incompatible vector space must never be mixed into an old index.
_REPO = "Xenova/multilingual-e5-small"
_REV = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
_FILES = {
    "onnx/model_quantized.onnx": (118308185, "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"),
    "tokenizer.json": (17082730, "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
}
_ONNX_VERSION = "1.23.2" if sys.version_info[:2] == (3, 10) else "1.24.4"
_TOKENIZER_VERSION = "0.22.2"
MODEL_ID = f"{_REPO}@{_REV}:onnx-int8:e5-query-passage:masked-mean-l2:512:v1"
_ZH_QUERY = "我想查找与这个研究问题相关的论文。"
_EN_QUERY = "Find research papers relevant to this question."
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_KANA_HANGUL = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u31f0-\u31ff\uac00-\ud7af\uff66-\uff9f]")
_EN_WORDS = re.compile(r"\b(?:what|which|why|where|how|do|does|did|can|the|with|without|"
                       r"papers?|studies|research|using|after|before|find|improve|reduce|methods?)\b", re.I)


def _query_anchor(text):
    # Ambiguous short identifiers and other language prompts keep the standard E5 query.
    if _HAN.search(text) and not _KANA_HANGUL.search(text):
        return _ZH_QUERY
    if _EN_WORDS.search(text) and all(c.isascii() or not c.isalpha() for c in text):
        return _EN_QUERY
    return None


class EmbeddingUnavailable(RuntimeError):
    """Lexical discovery can continue when the local model cannot be used."""


def semantic_home():
    override = os.environ.get("DSH_RESEARCH_WIKI_SEMANTIC_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return root / "DeepSeekHarness" / "research-wiki-runtime" / "semantic"


def _private_lib(home):
    return home / f"python-{sys.implementation.cache_tag}-{_ONNX_VERSION}-{_TOKENIZER_VERSION}"


def _matches(path, size, checksum):
    if not path.is_file() or path.stat().st_size != size:
        return False
    hasher = hashlib.sha256()
    with path.open("rb") as src:
        while chunk := src.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest() == checksum


def _setup_hint():
    return f'使用插件的 Python 执行 "{Path(__file__).resolve()}" --setup，配置本地语义检索。'


class _Encoder:
    model_id = MODEL_ID
    dimension = 384

    def __init__(self, home):
        model = home / "model"
        for key, (size, checksum) in _FILES.items():
            if not _matches(model / Path(key).name, size, checksum):
                raise EmbeddingUnavailable("本地语义模型尚未就绪。 " + _setup_hint())
        private = _private_lib(home)
        if private.is_dir() and str(private) not in sys.path:
            sys.path.insert(0, str(private))
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self._np = np
        self._query_anchors = {}
        self._tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=512)
        self._tokenizer.enable_padding(pad_token="<pad>", pad_id=self._tokenizer.token_to_id("<pad>"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(model / "model_quantized.onnx"), sess_options=options,
                                             providers=["CPUExecutionProvider"])
        self._inputs = {item.name for item in self._session.get_inputs()}

    def _encode(self, texts, prefix):
        np = self._np
        vectors = []
        for offset in range(0, len(texts), 8):
            batch = self._tokenizer.encode_batch([prefix + text for text in texts[offset:offset + 8]])
            if prefix == "passage: " and any(item.overflowing for item in batch):
                raise ValueError("A paper passage exceeded the encoder token budget")
            ids = np.asarray([item.ids for item in batch], dtype=np.int64)
            mask = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
            values = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                values["token_type_ids"] = np.asarray([item.type_ids for item in batch], dtype=np.int64)
            hidden, = self._session.run(["last_hidden_state"], values)
            weights = mask[:, :, None].astype(np.float32)
            means = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
            norms = np.linalg.norm(means, axis=1, keepdims=True)
            if means.shape[1] != self.dimension or not np.isfinite(norms).all() or (norms <= 0).any():
                raise EmbeddingUnavailable("本地语义模型输出异常，请检查模型安装。")
            vectors.extend((means / norms).tolist())
        return vectors

    def encode_queries(self, texts):
        # Remove the generic "find a paper" direction, which can otherwise favor
        # unrelated same-language papers. Only queries change; stored passages stay valid.
        vectors = self._encode(texts, "query: ")
        for index, text in enumerate(texts):
            anchor = _query_anchor(text)
            if anchor is None or text.strip() == anchor:
                continue
            if anchor not in self._query_anchors:
                baseline, = self._encode([anchor], "query: ")
                self._query_anchors[anchor] = self._np.asarray(baseline)
            baseline = self._query_anchors[anchor]
            query = self._np.asarray(vectors[index])
            residual = query - self._np.dot(query, baseline) * baseline
            norm = self._np.linalg.norm(residual)
            if norm > 1e-5:
                vectors[index] = (residual / norm).tolist()
        return vectors

    def encode_passages(self, texts):
        return self._encode(texts, "passage: ")

    def passage_size(self, text):
        """Maximum usable prefix in source characters, accounting for E5 markers."""
        def fits(size):
            return not self._tokenizer.encode("passage: " + text[:size].strip()).overflowing
        if fits(len(text)):
            return len(text)
        lower, upper = 0, len(text)
        while upper - lower > 1:
            middle = (lower + upper) // 2
            if fits(middle):
                lower = middle
            else:
                upper = middle
        if not lower:
            raise ValueError("One paper character exceeded the encoder token budget")
        return lower


@lru_cache(maxsize=1)
def _load(home, file_versions):
    try:
        return _Encoder(home)
    except EmbeddingUnavailable:
        raise
    except Exception as exc:
        raise EmbeddingUnavailable("无法加载本地语义运行环境。 " + _setup_hint()) from exc


def _encoder_from(home):
    # The worker may outlive a model reinstall. Reuse this session only while
    # both files have the same identity, size and modification time.
    try:
        stats = [(home / "model" / Path(key).name).stat() for key in _FILES]
    except OSError as exc:
        raise EmbeddingUnavailable("本地语义模型尚未就绪。 " + _setup_hint()) from exc
    versions = tuple((item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns) for item in stats)
    return _load(home, versions)


def get_encoder():
    """Load only verified local assets. A search never triggers a download."""
    return _encoder_from(semantic_home())


def setup(home):
    """Publish verified weights and versioned Python wheels without changing global Python."""
    model = home / "model"
    model.mkdir(parents=True, exist_ok=True)
    for key, (size, checksum) in _FILES.items():
        destination = model / Path(key).name
        if _matches(destination, size, checksum):
            continue
        url = f"https://huggingface.co/{_REPO}/resolve/{_REV}/{key}"
        print(f"Downloading {destination.name} ({size:,} bytes)", flush=True)
        with tempfile.TemporaryDirectory(dir=model) as temp:
            pending = Path(temp) / destination.name
            with urllib.request.urlopen(url, timeout=90) as response, pending.open("wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            if not _matches(pending, size, checksum):
                raise RuntimeError(f"Model download failed its SHA-256 check: {destination.name}")
            os.replace(pending, destination)
    library = _private_lib(home)
    if not library.exists():
        with tempfile.TemporaryDirectory(dir=home) as temp:
            stage = Path(temp) / "packages"
            subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", "--no-cache-dir", "install",
                            "--only-binary=:all:", "--target", str(stage),
                            f"onnxruntime=={_ONNX_VERSION}", f"tokenizers=={_TOKENIZER_VERSION}"], check=True)
            try:
                stage.rename(library)
            except OSError:
                if not library.is_dir():
                    raise
    encoder = _encoder_from(home)
    encoder.encode_queries(["语义检索"])
    print(f"Local semantic search ready: {home}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", action="store_true", required=True,
                        help="install the local encoder, tokenizer and CPU runtime")
    parser.add_argument("--home", type=Path, help="override DSH_RESEARCH_WIKI_SEMANTIC_HOME for setup")
    args = parser.parse_args()
    setup(args.home.expanduser().resolve() if args.home else semantic_home())
