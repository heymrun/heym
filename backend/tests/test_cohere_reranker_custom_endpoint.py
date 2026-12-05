"""Cohere reranker credential with an optional custom base URL and model."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.credentials import (
    get_public_credential_fields,
    merge_credential_config_for_update,
    validate_credential_config,
)
from app.db.models import CredentialType
from app.services.k8s_credentials.secret import _validation_problem
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import rag_node
from app.services.reranker import (
    CohereRerankError,
    CohereRerankerService,
    DocumentToRerank,
    RerankResult,
)
from app.services.ssrf_guard import SsrfBlockedError
from app.services.vector_store import SearchResult

DOCS = [DocumentToRerank(id=f"d{i}", text=f"text {i}", score=0.5) for i in range(3)]


def _response(payload: object) -> MagicMock:
    response = MagicMock()
    response.json.return_value = payload
    return response


def _client(payload: object) -> MagicMock:
    client = MagicMock()
    client.__enter__.return_value = client
    client.post.return_value = _response(payload)
    return client


GOOD = {"results": [{"index": 2, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]}


class TestDefaultEndpointIsUnchanged(unittest.TestCase):
    def test_no_base_url_uses_the_plain_client_url_and_model(self) -> None:
        client = _client(GOOD)
        with (
            patch("app.services.reranker.httpx.Client", return_value=client) as plain,
            patch("app.services.reranker.build_guarded_http_client") as pinned,
            patch("app.services.reranker.guard_http_url") as guard,
        ):
            results = CohereRerankerService("key").rerank("q", DOCS, top_n=2)

        plain.assert_called_once_with(timeout=30.0)
        pinned.assert_not_called()
        guard.assert_not_called()
        url = client.post.call_args.args[0]
        self.assertEqual(url, "https://api.cohere.ai/v1/rerank")
        self.assertEqual(client.post.call_args.kwargs["json"]["model"], "rerank-v3.5")
        self.assertEqual([r.id for r in results], ["d2", "d0"])

    def test_blank_base_url_counts_as_unset(self) -> None:
        service = CohereRerankerService("key", base_url="  ", model="")
        self.assertEqual(service.base_url, "https://api.cohere.ai/v1")
        self.assertIsNone(service.model)


class TestCustomEndpoint(unittest.TestCase):
    def _rerank(self, payload: object, **kwargs: object) -> list[RerankResult]:
        client = _client(payload)
        self.client = client
        with (
            patch("app.services.reranker.httpx.Client") as plain,
            patch("app.services.reranker.build_guarded_http_client", return_value=client),
            patch("app.services.reranker.guard_http_url") as guard,
        ):
            self.guard = guard
            service = CohereRerankerService(
                "key", base_url="https://rerank.example.com/v2/", model="my-reranker"
            )
            try:
                return service.rerank("q", DOCS, top_n=2)
            finally:
                plain.assert_not_called()

    def test_goes_through_the_guard_and_pinned_client_with_the_credential_model(self) -> None:
        results = self._rerank(GOOD)

        url = "https://rerank.example.com/v2/rerank"
        self.guard.assert_called_once_with(url, "reranker endpoint")
        self.assertEqual(self.client.post.call_args.args[0], url)
        self.assertEqual(self.client.post.call_args.kwargs["json"]["model"], "my-reranker")
        self.assertEqual([r.relevance_score for r in results], [0.9, 0.1])

    def test_blocked_url_fails_as_a_reranker_error(self) -> None:
        with (
            patch(
                "app.services.reranker.guard_http_url",
                side_effect=SsrfBlockedError("reranker endpoint resolves to a non-public address"),
            ),
            patch("app.services.reranker.build_guarded_http_client") as pinned,
        ):
            with self.assertRaisesRegex(CohereRerankError, "non-public"):
                CohereRerankerService("key", base_url="http://10.0.0.5").rerank("q", DOCS)
        pinned.assert_not_called()

    def test_response_without_results_fails(self) -> None:
        for payload in ({}, {"results": "x"}, [], {"output": []}):
            with (
                self.subTest(payload=payload),
                self.assertRaisesRegex(CohereRerankError, "results"),
            ):
                self._rerank(payload)

    def test_out_of_range_or_negative_index_fails(self) -> None:
        for index in (3, -1, "1", None, True):
            with self.subTest(index=index), self.assertRaisesRegex(CohereRerankError, "index"):
                self._rerank({"results": [{"index": index, "relevance_score": 0.5}]})

    def test_repeated_index_fails_like_an_out_of_range_one(self) -> None:
        payload = {
            "results": [
                {"index": 1, "relevance_score": 0.9},
                {"index": 1, "relevance_score": 0.8},
            ]
        }
        with self.assertRaisesRegex(CohereRerankError, "index"):
            self._rerank(payload)

    def test_unsorted_results_are_sorted_by_relevance_descending(self) -> None:
        payload = {
            "results": [
                {"index": 0, "relevance_score": 0.1},
                {"index": 2, "relevance_score": 0.9},
            ]
        }
        self.assertEqual([r.id for r in self._rerank(payload)], ["d2", "d0"])

    def test_results_beyond_top_n_are_dropped(self) -> None:
        payload = {
            "results": [
                {"index": 0, "relevance_score": 0.1},
                {"index": 1, "relevance_score": 0.5},
                {"index": 2, "relevance_score": 0.9},
            ]
        }
        self.assertEqual([r.id for r in self._rerank(payload)], ["d2", "d1"])

    def test_non_numeric_score_fails(self) -> None:
        for score in ("high", None, True, float("nan")):
            with self.subTest(score=score), self.assertRaisesRegex(CohereRerankError, "score"):
                self._rerank({"results": [{"index": 0, "relevance_score": score}]})


class TestCredentialConfig(unittest.TestCase):
    def test_base_url_and_model_are_optional(self) -> None:
        validate_credential_config(CredentialType.cohere, {"api_key": "k"})
        validate_credential_config(
            CredentialType.cohere,
            {"api_key": "k", "base_url": "https://rerank.example.com/v1", "model": "m"},
        )

    def test_save_time_check_is_the_scheme_only(self) -> None:
        for url in ("http://10.0.0.5:8080/v1", "https://localhost/v1"):
            validate_credential_config(CredentialType.cohere, {"api_key": "k", "base_url": url})
        for url in ("ftp://host/v1", "rerank.example.com/v1", "file:///etc/passwd"):
            with self.subTest(url=url), self.assertRaises(HTTPException):
                validate_credential_config(CredentialType.cohere, {"api_key": "k", "base_url": url})

    def test_kubernetes_secret_runs_the_same_validation(self) -> None:
        self.assertIsNone(
            _validation_problem(
                CredentialType.cohere, {"api_key": "k", "base_url": "https://rerank.example.com"}
            )
        )
        problem = _validation_problem(
            CredentialType.cohere, {"api_key": "k", "base_url": "rerank.example.com"}
        )
        self.assertIn("http:// or https://", problem)

    def test_editing_keeps_base_url_and_model(self) -> None:
        stored = {"api_key": "old", "base_url": "https://r.example.com", "model": "m"}
        merged = merge_credential_config_for_update(
            CredentialType.cohere,
            stored,
            {"api_key": "", "base_url": "https://r.example.com", "model": "m"},
        )
        self.assertEqual(merged, stored)

    def test_rotating_the_key_never_clears_the_url_or_model(self) -> None:
        stored = {"api_key": "old", "base_url": "https://r.example.com", "model": "m"}
        merged = merge_credential_config_for_update(
            CredentialType.cohere, stored, {"api_key": "new"}
        )
        self.assertEqual(
            merged, {"api_key": "new", "base_url": "https://r.example.com", "model": "m"}
        )

    def test_a_blank_field_in_the_dialog_clears_it(self) -> None:
        stored = {"api_key": "old", "base_url": "https://r.example.com", "model": "m"}
        merged = merge_credential_config_for_update(
            CredentialType.cohere, stored, {"api_key": "", "base_url": "", "model": "m2"}
        )
        self.assertEqual(merged, {"api_key": "old", "model": "m2"})

    def test_public_fields_expose_base_url_and_model_not_the_key(self) -> None:
        fields = get_public_credential_fields(
            CredentialType.cohere,
            {"api_key": "secret", "base_url": " https://r.example.com ", "model": "m"},
        )
        self.assertEqual(fields, {"base_url": "https://r.example.com", "model": "m"})
        self.assertEqual(
            get_public_credential_fields(CredentialType.cohere, {"api_key": "secret"}),
            {"base_url": None, "model": None},
        )


class TestRagNodeUsesTheCredential(unittest.TestCase):
    def _run(self, config: dict, service: MagicMock, node_extra: dict | None = None) -> dict:
        vector = MagicMock()
        vector.search.return_value = [
            SearchResult(id="v0", text="vector 0", score=0.5, metadata={})
        ]
        executor = MagicMock()
        store = MagicMock()
        store.collection_name = "col1"
        executor._get_accessible_vector_store.return_value = store
        executor._get_vector_store_backing_credential.return_value = MagicMock(type="rag")
        executor._get_accessible_credential.return_value = MagicMock(
            encrypted_config="x", type=CredentialType.cohere
        )
        executor.evaluate_message_template.side_effect = lambda t, i, node_id=None: t
        executor._is_single_dollar_expression.return_value = False
        executor._unwrap_value.side_effect = lambda value: value
        ctx = NodeExecutionContext(
            executor=executor,
            node_id="rag_1",
            inputs={},
            allow_branch_skip=False,
            start_time=0.0,
            node={},
            node_type="rag",
            node_data={
                "vectorStoreId": "vs-1",
                "ragOperation": "search",
                "queryText": "q",
                "enableReranker": True,
                "rerankerCredentialId": "cred-1",
                "rerankerModel": "decision-only-model",
                **(node_extra or {}),
            },
            node_label="rag",
        )
        with (
            patch("app.db.session.SessionLocal", MagicMock()),
            patch("app.services.encryption.decrypt_config", return_value=config),
            patch(
                "app.services.vector_store.create_vector_store_service_for_credential",
                return_value=vector,
            ),
            patch("app.services.reranker.create_reranker_service", return_value=service) as create,
        ):
            self.create = create
            return rag_node.execute(ctx)

    def test_base_url_and_credential_model_reach_the_service(self) -> None:
        service = MagicMock()
        service.rerank.return_value = []
        self._run(
            {"api_key": "k", "base_url": "https://r.example.com/v1", "model": "cred-model"},
            service,
        )

        self.create.assert_called_once_with(
            "k", base_url="https://r.example.com/v1", model="cred-model"
        )

    def test_node_reranker_model_is_not_used_for_this_credential(self) -> None:
        service = MagicMock()
        service.rerank.return_value = []
        self._run({"api_key": "k"}, service)

        self.create.assert_called_once_with("k")

    def test_a_non_cohere_answer_fails_the_node_as_reranker_failed(self) -> None:
        service = MagicMock()
        service.rerank.side_effect = CohereRerankError(
            "the endpoint answered without a `results` list"
        )

        with self.assertRaisesRegex(ValueError, r"^Reranker failed: the endpoint answered"):
            self._run({"api_key": "k", "base_url": "https://r.example.com"}, service)


if __name__ == "__main__":
    unittest.main()
