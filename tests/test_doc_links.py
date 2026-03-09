"""Tests for inter-document markdown link repair feature."""

import pytest
import tempfile
from pathlib import Path

from mdmanager.config import Config
from mdmanager.document import Document, DocumentStore, DocReference
from mdmanager.healer import Healer


class TestDocReferenceParsing:
    """Tests for parsing inter-document links."""

    def test_parse_simple_doc_link(self):
        """Test parsing a simple relative doc link."""
        content = "[link to other](./other.md)"
        doc = Document(path=Path("/test/doc.md"), content=content)
        # Manually parse since we're not using from_file()
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 1
        assert doc.doc_refs[0].filename == "other.md"
        assert doc.doc_refs[0].ref_path == "./other.md"
        assert doc.doc_refs[0].link_text == "link to other"

    def test_parse_parent_dir_doc_link(self):
        """Test parsing a link to parent directory."""
        content = "[parent](../parent.md)"
        doc = Document(path=Path("/test/folder/doc.md"), content=content)
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 1
        assert doc.doc_refs[0].filename == "parent.md"
        assert doc.doc_refs[0].ref_path == "../parent.md"

    def test_parse_deep_nested_doc_link(self):
        """Test parsing a deeply nested relative path."""
        content = "[deep](../../folder/sub/deep.md)"
        doc = Document(path=Path("/test/a/b/c/doc.md"), content=content)
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 1
        assert doc.doc_refs[0].filename == "deep.md"
        assert doc.doc_refs[0].ref_path == "../../folder/sub/deep.md"

    def test_parse_multiple_doc_links(self):
        """Test parsing multiple doc links in one document."""
        content = """# Doc

[link1](./a.md)
Some text.

[link2](../b.md)
"""
        doc = Document(path=Path("/test/doc.md"), content=content)
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 2
        filenames = [ref.filename for ref in doc.doc_refs]
        assert "a.md" in filenames
        assert "b.md" in filenames

    def test_ignore_external_urls(self):
        """Test that external URLs are not parsed as doc links."""
        content = "[external](https://example.com/doc.md)"
        doc = Document(path=Path("/test/doc.md"), content=content)
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 0

    def test_ignore_image_refs(self):
        """Test that image references are not parsed as doc links."""
        content = "![image](./image.png)"
        doc = Document(path=Path("/test/doc.md"), content=content)
        doc.image_refs = doc._parse_image_references()
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 0
        assert len(doc.image_refs) == 1

    def test_markdown_extension_variations(self):
        """Test both .md and .markdown extensions."""
        content = "[md](./file.md) [markdown](./other.markdown)"
        doc = Document(path=Path("/test/doc.md"), content=content)
        doc.doc_refs = doc._parse_doc_references()

        assert len(doc.doc_refs) == 2
        filenames = [ref.filename for ref in doc.doc_refs]
        assert "file.md" in filenames
        assert "other.markdown" in filenames


class TestDocLinkResolution:
    """Tests for resolving document links."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository with documents."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)

            # Create structure:
            # /folderA/doc1.md
            # /folderA/doc2.md
            # /folderB/doc3.md

            folder_a = repo_root / "folderA"
            folder_a.mkdir()
            folder_b = repo_root / "folderB"
            folder_b.mkdir()

            doc1_path = folder_a / "doc1.md"
            doc1_path.write_text("# Doc1\n")

            doc2_path = folder_a / "doc2.md"
            doc2_path.write_text("# Doc2\n")

            doc3_path = folder_b / "doc3.md"
            doc3_path.write_text("# Doc3\n")

            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            store.scan()

            yield repo_root, config, store, {
                "doc1": doc1_path,
                "doc2": doc2_path,
                "doc3": doc3_path,
            }

    def test_resolve_existing_local_link(self, temp_repo):
        """Test resolving a link to an existing file in same folder."""
        repo_root, config, store, paths = temp_repo

        # Create doc with link to doc2 in same folder
        doc = Document.from_file(paths["doc1"])
        doc.content = "[link to doc2](./doc2.md)"
        doc.doc_refs = doc._parse_doc_references()

        ref = doc.doc_refs[0]
        resolved = doc.resolve_doc_path(ref)

        assert resolved is not None
        assert resolved.exists()
        assert resolved.name == "doc2.md"

    def test_resolve_broken_link_returns_none(self, temp_repo):
        """Test that broken links return None."""
        repo_root, config, store, paths = temp_repo

        # Create doc with link to non-existent file
        doc = Document.from_file(paths["doc1"])
        doc.content = "[broken](./nonexistent.md)"
        doc.doc_refs = doc._parse_doc_references()

        ref = doc.doc_refs[0]
        resolved = doc.resolve_doc_path(ref)

        assert resolved is None

    def test_find_document_by_filename(self, temp_repo):
        """Test finding documents by filename."""
        repo_root, config, store, paths = temp_repo

        found = store.find_document_by_filename("doc2.md")
        assert found is not None
        assert found.name == "doc2.md"

        not_found = store.find_document_by_filename("nonexistent.md")
        assert not_found is None


class TestDocLinkRepair:
    """Tests for repairing broken document links."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            healer = Healer(store, config)

            yield repo_root, config, store, healer

    def test_repair_simple_broken_link(self, temp_repo):
        """Test repairing a simple broken link."""
        repo_root, config, store, healer = temp_repo

        # Create structure:
        # /folderA/doc2.md
        # /folderB/doc1.md (with broken link to doc2)

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        doc2_path = folder_a / "doc2.md"
        doc2_path.write_text("# Doc2\n")

        doc1_path = folder_b / "doc1.md"
        doc1_path.write_text("# Doc1\n\n[link to doc2](./doc2.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1

        # Verify the link was updated
        updated_content = doc1_path.read_text()
        assert "../folderA/doc2.md" in updated_content
        assert "./doc2.md" not in updated_content

    def test_repair_cross_folder_link(self, temp_repo):
        """Test repairing links across multiple folder levels."""
        repo_root, config, store, healer = temp_repo

        # Create structure:
        # /project_1/sub_1/doc1.md (with broken link)
        # /project_2/sub2/doc2.md (target)

        sub_1 = repo_root / "project_1" / "sub_1"
        sub_1.mkdir(parents=True)
        sub2 = repo_root / "project_2" / "sub2"
        sub2.mkdir(parents=True)

        doc2_path = sub2 / "doc2.md"
        doc2_path.write_text("# Doc2\n")

        doc1_path = sub_1 / "doc1.md"
        # Link with wrong path (missing underscore in project_2)
        doc1_path.write_text("# Doc1\n\n[link](../../project2/sub2/doc2.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1

        # Verify the link was updated correctly
        updated_content = doc1_path.read_text()
        assert "../../project_2/sub2/doc2.md" in updated_content
        assert "../../project2/sub2/doc2.md" not in updated_content

    def test_repair_bidirectional_links(self, temp_repo):
        """Test repairing links in both directions when files move."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        # doc1 in folderB has link to doc2 (expects it in folderB)
        doc1_path = folder_b / "doc1.md"
        doc1_path.write_text("# Doc1\n\n[link to doc2](./doc2.md)\n")

        # doc2 is actually in folderA
        doc2_path = folder_a / "doc2.md"
        doc2_path.write_text("# Doc2\n")

        # doc3 in folderA has link to doc1 (expects it in folderA)
        doc3_path = folder_a / "doc3.md"
        doc3_path.write_text("# Doc3\n\n[link to doc1](../folderA/doc1.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        # Should fix 2 broken links
        assert results["doc_links_fixed"] == 2

        # Verify doc1 link was updated
        doc1_content = doc1_path.read_text()
        assert "../folderA/doc2.md" in doc1_content

        # Verify doc3 link was updated
        doc3_content = doc3_path.read_text()
        assert "../folderB/doc1.md" in doc3_content

    def test_no_change_for_valid_links(self, temp_repo):
        """Test that valid links are not modified."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()

        doc1_path = folder_a / "doc1.md"
        doc1_path.write_text("# Doc1\n")

        doc2_path = folder_a / "doc2.md"
        doc2_path.write_text("# Doc2\n\n[valid link](./doc1.md)\n")

        original_content = doc2_path.read_text()

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        # No links should be fixed
        assert results["doc_links_fixed"] == 0

        # Content should be unchanged
        updated_content = doc2_path.read_text()
        assert updated_content == original_content

    def test_repair_preserves_link_text(self, temp_repo):
        """Test that repair preserves the link text."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        doc2_path = folder_a / "doc2.md"
        doc2_path.write_text("# Doc2\n")

        doc1_path = folder_b / "doc1.md"
        doc1_path.write_text("# Doc1\n\n[Click here for more info](./doc2.md)\n")

        # Scan and repair
        store.scan()
        healer.heal_all()

        # Verify link text is preserved
        updated_content = doc1_path.read_text()
        assert "[Click here for more info]" in updated_content
        assert "../folderA/doc2.md" in updated_content


class TestDocLinkCheck:
    """Tests for check_integrity detecting broken doc links."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            healer = Healer(store, config)

            yield repo_root, config, store, healer

    def test_check_detects_broken_link(self, temp_repo):
        """Test that check detects broken doc links."""
        repo_root, config, store, healer = temp_repo

        folder = repo_root / "folder"
        folder.mkdir()

        doc1_path = folder / "doc1.md"
        doc1_path.write_text("# Doc1\n\n[broken](./nonexistent.md)\n")

        # Scan and check
        store.scan()
        issues = healer.check_integrity()

        doc_issues = [i for i in issues if i["type"] == "missing_doc"]
        assert len(doc_issues) == 1
        assert "nonexistent.md" in doc_issues[0]["message"]

    def test_check_detects_wrong_path_link(self, temp_repo):
        """Test that check detects links with wrong paths."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        doc2_path = folder_b / "doc2.md"
        doc2_path.write_text("# Doc2\n")

        doc1_path = folder_a / "doc1.md"
        doc1_path.write_text("# Doc1\n\n[link](./doc2.md)\n")  # Wrong path

        # Scan and check
        store.scan()
        issues = healer.check_integrity()

        doc_issues = [i for i in issues if i["type"] == "broken_doc_link"]
        assert len(doc_issues) == 1
        assert doc_issues[0]["target"] == "doc2.md"

    def test_check_reports_no_issues_for_valid_links(self, temp_repo):
        """Test that check reports no issues for valid links."""
        repo_root, config, store, healer = temp_repo

        folder = repo_root / "folder"
        folder.mkdir()

        doc1_path = folder / "doc1.md"
        doc1_path.write_text("# Doc1\n")

        doc2_path = folder / "doc2.md"
        doc2_path.write_text("# Doc2\n\n[valid](./doc1.md)\n")

        # Scan and check
        store.scan()
        issues = healer.check_integrity()

        doc_issues = [i for i in issues if i["type"] in ("missing_doc", "broken_doc_link")]
        assert len(doc_issues) == 0


class TestRelativePathComputation:
    """Tests for _compute_relative_doc_path."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            healer = Healer(store, config)

            yield repo_root, healer

    def test_same_directory(self, temp_repo):
        """Test relative path for files in same directory."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "folder" / "doc1.md"
        to_doc = repo_root / "folder" / "doc2.md"

        result = healer._compute_relative_doc_path(from_doc, to_doc)
        assert result == "doc2.md"

    def test_parent_directory(self, temp_repo):
        """Test relative path to parent directory."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "folder" / "sub" / "doc1.md"
        to_doc = repo_root / "folder" / "doc2.md"

        result = healer._compute_relative_doc_path(from_doc, to_doc)
        assert result == "../doc2.md"

    def test_sibling_directory(self, temp_repo):
        """Test relative path to sibling directory."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "folderA" / "doc1.md"
        to_doc = repo_root / "folderB" / "doc2.md"

        result = healer._compute_relative_doc_path(from_doc, to_doc)
        assert result == "../folderB/doc2.md"

    def test_deep_nested_structure(self, temp_repo):
        """Test relative path in deeply nested structure."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "a" / "b" / "c" / "doc1.md"
        to_doc = repo_root / "x" / "y" / "z" / "doc2.md"

        result = healer._compute_relative_doc_path(from_doc, to_doc)
        assert result == "../../../x/y/z/doc2.md"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
