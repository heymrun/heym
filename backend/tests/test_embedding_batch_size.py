import unittest
from unittest.mock import MagicMock, patch

from app.services.embedding import EmbeddingConfig, EmbeddingService


def _fake_create(**kwargs):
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

    def test_many_short_texts_are_split_into_requests_of_at_most_2048_inputs(self):
        """OpenAI rejects an embeddings request with more than 2048 inputs.

        A CSV upload makes one chunk per row, so short rows stay far below the
        token budget and used to end up in a single oversized request.
        """
        service, client = self._service()
        texts = [f"row {i}" for i in range(3000)]

        results = service.embed_texts(texts)

        sizes = [len(call.kwargs["input"]) for call in client.embeddings.create.call_args_list]
        self.assertTrue(all(size <= 2048 for size in sizes), sizes)
        self.assertEqual(sum(sizes), 3000)
        self.assertEqual([r.text for r in results], texts)


if __name__ == "__main__":
    unittest.main()
