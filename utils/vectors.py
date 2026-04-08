import hashlib

import numpy as np

EMBEDDING_DIM = 128


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------


def embed(text: str, embedding_dim: int = EMBEDDING_DIM) -> np.ndarray:
    """
    Mock embedding: deterministic unit vector (derived from text hash).
    """
    # 1. Mock embedding using text hash
    seed = int(hashlib.md5(text.encode()).hexdigest(), 16) % (2**32)
    rng = np.random.default_rng(seed)
    embedding = rng.standard_normal(embedding_dim).astype(float)

    # 2. Normalise to unit vector
    normalised = embedding / np.linalg.norm(embedding)

    # 3. Return the normalised vector.
    return normalised

    """
    NOTE: TO SWAP IN REAL EMBEDDINGS — replace this function body with:
    import openai

    # 1. Embed with OpenAI API (or any other embedding provider).
    response = openai.embeddings.create(
        model="text-embedding-3-small",
        input=text,
        dimensions=embedding_dim,
    )
    embedding = np.array(response.data[0].embedding, dtype=float)

    # 2. Normalise to unit vector.
    normalised = embedding / np.linalg.norm(embedding)

    # 3. Return the normalised vector.
    return normalised
    """


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """
    Cosine similarity between two vectors.
    NOTE: both inputs must be unit-normalised.
    """
    # Both vectors are already unit-normalised in _embed, so dot = cosine.
    return float(np.dot(a, b))
