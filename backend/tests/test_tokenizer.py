from types import SimpleNamespace

from app.chunking.tokenizer import BgeTokenCodec


def test_hard_split_rechecks_shared_offset_boundary() -> None:
    codec = BgeTokenCodec.__new__(BgeTokenCodec)

    def encode(text: str):
        token_count = 4 if text == "abc" else len(text)
        offsets = [
            (index, min(index + 1, len(text)))
            for index in range(token_count)
        ]
        return SimpleNamespace(
            ids=list(range(token_count)),
            offsets=offsets,
        )

    codec._encode = encode

    parts = codec.split("abcd", max_tokens=3)

    assert parts == ["ab", "cd"]
    assert all(codec.count(part) <= 3 for part in parts)
