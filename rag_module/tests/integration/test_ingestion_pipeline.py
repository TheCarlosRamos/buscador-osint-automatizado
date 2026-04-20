import json
import os

import pytest
from loguru import logger

# Note: CI environment now uses real services (MinIO/Qdrant) via Docker.
# Logic bifurcations based on IS_CI are discouraged to maintain dev/prod parity.


@pytest.fixture
def caplog_loguru(caplog):
    """Fixture para capturar logs do loguru no caplog do pytest."""
    handler_id = logger.add(
        caplog.handler,
        format="{message}",
        level="INFO",
        filter=lambda record: record["level"].name != "DEBUG",
    )
    yield caplog
    logger.remove(handler_id)


class TestIngestionPipeline:
    """Teste de integração robusto para a pipeline de ingestão RAG."""

    def test_pipeline_fluxo_completo(self, pipeline_components, managed_collection):
        """
        Cenário: Processamento end-to-end de 3 scraps reais.
        Esperado: Indexação bem-sucedida com validação profunda de metadados.
        """
        loader = pipeline_components["loader"]
        chunker = pipeline_components["chunker"]
        embedder = pipeline_components["embedder"]
        indexer = pipeline_components["indexer"]

        alvo_id = f"alvo_completo_{os.urandom(4).hex()}"
        collection = managed_collection(f"scraps_{alvo_id}")
        inquiry_id = "inq_robust_001"
        scrap_ids = ["scrap_001", "scrap_002", "scrap_003"]

        # 1. Loading
        scraps = loader.load_scraps(scrap_ids)
        assert len(scraps) == 3

        # 2. Chunking
        chunks = chunker.chunk_all(scraps, alvo_id)
        assert len(chunks) >= 3  # Pelo menos um por scrap

        # 3. Embedding
        chunks_with_emb = embedder.generate_embeddings(chunks)
        assert all("embedding" in c for c in chunks_with_emb)

        # 4. Indexing
        indexer.index_chunks(chunks_with_emb, collection, inquiry_id, embedder.vector_size)

        # 5. Validação Profunda no Qdrant
        client = indexer.client
        points, _ = client.scroll(collection_name=collection, limit=100, with_payload=True)

        assert len(points) == len(chunks_with_emb)
        for p in points:
            # Asserções profundas (Metadata & Payload)
            assert p.payload["inquiry_id"] == inquiry_id
            assert p.payload["alvo_id"] == alvo_id
            assert "text" in p.payload
            assert "fonte" in p.payload
            assert "chunk_index" in p.payload
            assert p.payload["fonte"] in ["instagram", "jusbrasil", "diario_oficial"]

            # Verificar se o texto não está vazio e corresponde a um dos scraps originais
            assert len(p.payload["text"]) > 10
            orig_texts = [s["text"] for s in scraps]
            assert any(p.payload["text"] in ot for ot in orig_texts)

    def test_pipeline_falha_parcial_com_logging(self, pipeline_components, caplog_loguru):
        """
        Cenário: Um scrap solicitado não existe no MinIO.
        Esperado: Erro logado e pipeline prossegue com os demais.
        """
        loader = pipeline_components["loader"]
        scrap_ids = ["scrap_001", "scrap_nao_existe", "scrap_003"]

        scraps = loader.load_scraps(scrap_ids)

        assert len(scraps) == 2
        assert "scrap_nao_existe" not in [s["id"] for s in scraps]

        # Verificar log detalhado do erro (MinIO/Boto3 reporta NoSuchKey via ClientError)
        assert any("Failed to download scrap_nao_existe.json" in rec.message for rec in caplog_loguru.records)
        assert any(
            "NoSuchKey" in rec.message or "An error occurred (404)" in rec.message for rec in caplog_loguru.records
        )

    def test_pipeline_idempotencia_reprocessamento(self, pipeline_components, managed_collection):
        """
        Cenário: Reprocessar o exato mesmo scrap para o mesmo alvo.
        Esperado: Não deve duplicar se usarmos IDs determinísticos (ou documentar comportamento atual).
        Nota: Atualmente o indexer gera UUIDs aleatórios para cada chunk.
        Este teste valida se o sistema aceita re-indexação sem quebrar.
        """
        loader = pipeline_components["loader"]
        indexer = pipeline_components["indexer"]
        alvo_id = f"alvo_idemp_{os.urandom(4).hex()}"
        collection = managed_collection(f"scraps_{alvo_id}")

        scraps = loader.load_scraps(["scrap_001"])
        chunks = pipeline_components["chunker"].chunk_all(scraps, alvo_id)
        chunks_emb = pipeline_components["embedder"].generate_embeddings(chunks)

        # Indexar duas vezes
        embedder = pipeline_components["embedder"]
        indexer.index_chunks(chunks_emb, collection, "inq_1", embedder.vector_size)
        count_1 = indexer.client.get_collection(collection).points_count

        indexer.index_chunks(chunks_emb, collection, "inq_2", embedder.vector_size)
        count_2 = indexer.client.get_collection(collection).points_count

        # Com IDs determinísticos, a re-indexação deve sobrescrever (Upsert)
        # O total de pontos deve permanecer IGUAL, mesmo se as inquiries forem diferentes
        # (O último payload vence no upsert do Qdrant)
        assert count_2 == count_1
        assert count_2 == len(chunks)

    def test_pipeline_documento_longo(self, pipeline_components, managed_collection, mock_large_scrap):
        """
        Cenário: Documento que excede o tamanho máximo do chunk.
        Esperado: Gerar múltiplos chunks vinculados ao mesmo scrap_id.
        """
        loader = pipeline_components["loader"]
        # Injetar scrap longo no MinIO
        from src.config import settings

        loader.s3_client.put_object(
            Bucket=settings.MINIO_BUCKET_NAME, Key="scrap_longo.json", Body=json.dumps(mock_large_scrap).encode("utf-8")
        )

        alvo_id = "alvo_longo"
        scraps = loader.load_scraps(["scrap_longo"])
        chunks = pipeline_components["chunker"].chunk_all(scraps, alvo_id)

        # Com chunk_size=100 e texto de ~1800 chars, deve haver muitos chunks
        assert len(chunks) > 10
        assert all(c["metadata"]["scrap_id"] == "scrap_longo" for c in chunks)

    def test_pipeline_similaridade_vetorial_real(self, pipeline_components, managed_collection):
        """
        Cenário: Buscar por conteúdo semanticamente similar após indexação.
        Esperado: Retornar o scrap correto baseado no vetor, não apenas metadados.
        """
        loader = pipeline_components["loader"]
        embedder = pipeline_components["embedder"]
        indexer = pipeline_components["indexer"]

        alvo_id = f"alvo_sim_{os.urandom(4).hex()}"
        collection = managed_collection(f"scraps_{alvo_id}")

        # Indexar scraps conhecidos
        scraps = loader.load_scraps(["scrap_001", "scrap_002", "scrap_003"])
        chunks = pipeline_components["chunker"].chunk_all(scraps, alvo_id)
        chunks_emb = embedder.generate_embeddings(chunks)
        indexer.index_chunks(chunks_emb, collection, "inq_search", embedder.vector_size)

        # Realizar busca vetorial
        query_text = "reunião na sede da empresa com Pedro"
        query_vector = embedder.model.encode(query_text).tolist()

        # Usando a API query_points (versão estável do Qdrant em 2026)
        query_response = indexer.client.query_points(collection_name=collection, query=query_vector, limit=1)
        search_result = query_response.points

        assert len(search_result) > 0
        # O scrap_001 fala de reunião e Pedro Costa
        assert search_result[0].payload["scrap_id"] == "scrap_001"
        assert search_result[0].score > 0.5  # Similaridade considerável

    def test_pipeline_scrap_sem_texto_ignorado(self, pipeline_components):
        """
        Cenário: Scrap sem campos de texto válidos.
        Esperado: Chunker retorna vazio e pipeline não falha.
        """
        loader = pipeline_components["loader"]
        from src.config import settings

        bad_scrap = {"id": "scrap_bad", "corpo": "Campo não mapeado"}
        loader.s3_client.put_object(
            Bucket=settings.MINIO_BUCKET_NAME, Key="scrap_bad.json", Body=json.dumps(bad_scrap).encode("utf-8")
        )

        scraps = loader.load_scraps(["scrap_bad"])
        chunks = pipeline_components["chunker"].chunk_all(scraps, "alvo_bad")

        assert chunks == []
        # Garantir que o resto da pipeline lida com lista vazia
        emb = pipeline_components["embedder"].generate_embeddings(chunks)
        assert emb == []

    def test_pipeline_falha_embedder(self, pipeline_components, caplog_loguru, monkeypatch):
        """
        Cenário: Falha inesperada no serviço/modelo de embedding.
        Esperado: Erro logado, pipeline retorna lista vazia e não explode.
        """
        embedder = pipeline_components["embedder"]

        def mock_encode_fail(*args, **kwargs):
            raise Exception("Embedder Timeout")

        monkeypatch.setattr(embedder.model, "encode", mock_encode_fail)

        chunks = [{"text": "teste", "metadata": {"id": 1}}]
        result = embedder.generate_embeddings(chunks)

        assert result == []
        assert any("Error generating embeddings: Embedder Timeout" in rec.message for rec in caplog_loguru.records)
