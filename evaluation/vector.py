"""Actual dense BGE retrieval using ONNX Runtime, not graph/lexical features.

Existing backend already includes numpy, tokenizers and onnxruntime via STT.
Only model artifacts are additional. CLS pooling + L2, exact cosine search.
"""
import hashlib
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from evaluation.common import read


class DenseRetriever:
    def __init__(self, directory):
        directory = Path(directory)
        self.manifest = read(directory / "manifest.json")
        for name, expected in self.manifest["files"].items():
            actual = hashlib.sha256((directory / name).read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError(f"Model checksum mismatch: {name}")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(str(directory / "model_quantized.onnx"),
            sess_options=options, providers=["CPUExecutionProvider"])

    def encode(self, texts, batch_size=32, *, queries=False):
        prefix = "为这个句子生成表示以用于检索相关文章：" if queries else ""
        vectors = []
        for start in range(0, len(texts), batch_size):
            tokens = self.tokenizer.encode_batch([prefix + text for text in texts[start:start + batch_size]])
            feed = {"input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
                "attention_mask": np.asarray([t.attention_mask for t in tokens], dtype=np.int64),
                "token_type_ids": np.asarray([t.type_ids for t in tokens], dtype=np.int64)}
            names = {item.name for item in self.session.get_inputs()}
            output = self.session.run(None, {k: v for k, v in feed.items() if k in names})[0]
            embeddings = output[:, 0, :] if output.ndim == 3 else output
            embeddings = embeddings / np.maximum(np.linalg.norm(embeddings, axis=1, keepdims=True), 1e-12)
            vectors.append(embeddings.astype(np.float32))
        return np.concatenate(vectors)

    @staticmethod
    def rank(query, corpus, count):
        scores = corpus @ query
        # Stable corpus order breaks equal similarities without random variation.
        return np.argsort(-scores, kind="stable")[:count].tolist()
