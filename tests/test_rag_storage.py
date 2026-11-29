import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import Base, MaterialChunk, User
from backend.rag_engine import get_all_chunks_by_type, index_chunks, retrieve_context


class SupabaseCompatibleRagStorageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        db = self.session_factory()
        user = User(email="rag-test@example.com", password="hashed", name="RAG Test")
        other_user = User(
            email="rag-other@example.com",
            password="hashed",
            name="Other Student",
        )
        db.add_all([user, other_user])
        db.flush()
        self.user_id = user.id
        self.other_user_id = other_user.id
        db.add_all([
            MaterialChunk(
                user_id=self.user_id,
                content="Electrostatics notes",
                doc_type="notes",
                source_filename="physics.pdf",
                page_number=2,
                embedding=[1.0, 0.0],
            ),
            MaterialChunk(
                user_id=self.other_user_id,
                content="Private notes",
                doc_type="notes",
                source_filename="private.pdf",
                page_number=1,
                embedding=[0.0, 1.0],
            ),
        ])
        db.commit()
        db.close()

        self.session_patch = patch(
            "backend.rag_engine.SessionLocal",
            side_effect=self.session_factory,
        )
        self.session_patch.start()
        self.addCleanup(self.session_patch.stop)

    def tearDown(self):
        self.engine.dispose()

    def test_retrieval_uses_relevant_user_scoped_chunks_and_citations(self):
        with patch(
            "backend.rag_engine._embed_texts",
            return_value=[[1.0, 0.0]],
        ):
            result = retrieve_context(self.user_id, "electric field")

        self.assertEqual(
            result,
            [{
                "content": "Electrostatics notes",
                "citation": "physics.pdf, Page 2",
            }],
        )

    def test_topic_map_reads_only_the_requested_document_type(self):
        self.assertEqual(
            get_all_chunks_by_type(self.user_id, "notes"),
            ["Electrostatics notes"],
        )
        self.assertEqual(get_all_chunks_by_type(self.user_id, "syllabus"), [])

    def test_rag_reads_reuse_the_request_database_session(self):
        with self.session_factory() as db:
            with patch(
                "backend.rag_engine.SessionLocal",
                side_effect=AssertionError(
                    "RAG read opened an extra database session"
                ),
            ), patch(
                "backend.rag_engine._embed_texts",
                return_value=[[1.0, 0.0]],
            ):
                self.assertEqual(
                    get_all_chunks_by_type(self.user_id, "notes", db=db),
                    ["Electrostatics notes"],
                )
                result = retrieve_context(
                    self.user_id,
                    "electric field",
                    db=db,
                )

        self.assertEqual(result[0]["content"], "Electrostatics notes")

    def test_index_chunks_persists_embedding_and_source(self):
        db = self.session_factory()
        chunk = {
            "text": "Potential difference study notes",
            "metadata": {
                "doc_type": "notes",
                "filename": "electricity.txt",
                "page": 3,
            },
        }
        with patch(
            "backend.rag_engine._embed_texts",
            return_value=[[0.0, 1.0]],
        ):
            indexed = index_chunks(self.user_id, [chunk], db=db)
        db.commit()
        db.close()

        self.assertEqual(indexed, 1)
        with patch(
            "backend.rag_engine._embed_texts",
            return_value=[[0.0, 1.0]],
        ):
            result = retrieve_context(self.user_id, "potential", top_k=1)

        self.assertEqual(
            result,
            [{
                "content": "Potential difference study notes",
                "citation": "electricity.txt, Page 3",
            }],
        )

    def test_postgres_schema_uses_supabase_vector_extension(self):
        ddl = str(
            CreateTable(MaterialChunk.__table__).compile(
                dialect=postgresql.dialect(),
            )
        )

        self.assertIn("extensions.vector(768)", ddl)


if __name__ == "__main__":
    unittest.main()
