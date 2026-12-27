"""Embedding 服务 - 双通道设计
通道1：Ollama embedding（需 bge-m3 模型，语义效果好）
通道2：本地 TF-IDF 向量（无需下载模型，纯离线，百份级足够）
自动检测，无缝降级。
"""
import json
import requests
import numpy as np
from typing import List
from app.core.config import OLLAMA_BASE_URL, EMBEDDING_MODEL
from app.utils.text import normalize_text


class EmbeddingService:
    def __init__(self):
        self.base_url = OLLAMA_BASE_URL.rstrip("/")
        self.model = EMBEDDING_MODEL
        self._ollama_available = None
        self._tfidf_vectorizer = None
        self._tfidf_fitted_texts = None

    def use_ollama(self) -> bool:
        """检测 Ollama embedding 模型是否可用（缓存结果）"""
        if self._ollama_available is not None:
            return self._ollama_available
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=3)
            if resp.status_code == 200:
                models = [m["name"] for m in resp.json().get("models", [])]
                self._ollama_available = any(self.model.split(":")[0] in m for m in models)
            else:
                self._ollama_available = False
        except requests.RequestException:
            self._ollama_available = False
        return self._ollama_available

    def backend_name(self) -> str:
        return "ollama-embedding" if self.use_ollama() else "tf-idf"

    def embed(self, texts: List[str]) -> np.ndarray:
        """将文本列表转为向量矩阵 (n, dim)"""
        if not texts:
            return np.array([])
        if self.use_ollama():
            try:
                return self._embed_ollama(texts)
            except Exception:
                # 运行时失败则降级
                self._ollama_available = False
        return self._embed_tfidf(texts)

    def _embed_ollama(self, texts: List[str]) -> np.ndarray:
        """Ollama embedding 通道"""
        vectors = []
        for text in texts:
            resp = requests.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": text[:8000]},
                timeout=60,
            )
            resp.raise_for_status()
            vectors.append(resp.json()["embeddings"][0])
        return np.array(vectors, dtype=np.float32)

    def _embed_tfidf(self, texts: List[str]) -> np.ndarray:
        """TF-IDF 降级通道 - 中文按字符 n-gram，无需分词库"""
        from sklearn.feature_extraction.text import TfidfVectorizer

        normalized = [normalize_text(t) for t in texts]
        self._tfidf_vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(1, 2), min_df=1)
        matrix = self._tfidf_vectorizer.fit_transform(normalized)
        self._tfidf_fitted_texts = normalized
        return matrix.toarray().astype(np.float32)

    def embed_pair(self, query: str, documents: List[str]) -> tuple:
        """联合向量化查询与文档，保证 TF-IDF 词表一致（关键！）
        返回 (query_vector, document_vectors)
        """
        all_texts = [query] + documents
        vectors = self.embed(all_texts)  # 同一次 fit，维度一致
        return vectors[0:1], vectors[1:]

    def embed_to_store(self, text: str) -> List[float]:
        """单条文本转向量（用于入库存储）"""
        return self.embed([text])[0].tolist()

    @staticmethod
    def cosine_similarity_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """计算两个向量矩阵的余弦相似度矩阵 (n_a, n_b)"""
        if a.size == 0 or b.size == 0:
            return np.array([])
        # 归一化
        a_norm = a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-8)
        b_norm = b / (np.linalg.norm(b, axis=1, keepdims=True) + 1e-8)
        return np.dot(a_norm, b_norm.T)


# 全局单例
embedding_service = EmbeddingService()
