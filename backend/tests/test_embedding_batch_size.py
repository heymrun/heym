import unittest
from typing import Any
from unittest.mock import MagicMock, patch

from app.services.embedding import BATCH_TOKEN_LIMIT, EmbeddingConfig, EmbeddingService


def _fake_create(**kwargs: Any) -> MagicMock:
    response = MagicMock()
    items = []
    for index, _ in enumerate(kwargs["input"]):
        item = MagicMock()
        item.embedding = [0.0, 0.0, 0.0]
        item.index = index
        items.append(item)
    response.data = items
    return response


class TestEmbeddingBatchSize(unittest.TestCase):
    def _service(self) -> tuple[EmbeddingService, MagicMock]:
        with patch("app.services.embedding.create_openai_client") as make_client:
            client = MagicMock()
            client.embeddings.create.side_effect = _fake_create
            make_client.return_value = client
            service = EmbeddingService(EmbeddingConfig(api_key="k", dimensions=3))
        return service, client

    def _request_sizes(self, texts: list[str]) -> list[int]:
        service, client = self._service()
        results = service.embed_texts(texts)
        self.assertEqual([r.text for r in results], texts)
        return [len(call.kwargs["input"]) for call in client.embeddings.create.call_args_list]

    def test_many_short_texts_are_split_into_requests_of_at_most_2048_inputs(self) -> None:
        """OpenAI rejects an embeddings request with more than 2048 inputs.

        A CSV upload makes one chunk per row, so short rows stay far below the
        token budget and used to end up in a single oversized request.
        """
        texts = [f"row {i}" for i in range(3000)]

        self.assertEqual(self._request_sizes(texts), [2048, 952])

    def test_exactly_2048_short_texts_go_in_a_single_request(self) -> None:
        texts = [f"row {i}" for i in range(2048)]

        self.assertEqual(self._request_sizes(texts), [2048])

    def test_2049_short_texts_go_in_two_requests(self) -> None:
        texts = [f"row {i}" for i in range(2049)]

        self.assertEqual(self._request_sizes(texts), [2048, 1])

    def test_long_texts_still_split_on_the_token_budget(self) -> None:
        service, _ = self._service()
        text = " ".join(["word"] * 180)
        texts = [text] * 1600
        per_request = BATCH_TOKEN_LIMIT // service._count_tokens(text)

        sizes = self._request_sizes(texts)

        self.assertLess(per_request, 2048)
        self.assertEqual(sizes, [per_request, 1600 - per_request])


if __name__ == "__main__":
    unittest.main()
