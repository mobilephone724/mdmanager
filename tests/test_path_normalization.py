"""Tests for path normalization and complex relative path handling."""

import pytest
import tempfile
from pathlib import Path

from mdmanager.config import Config
from mdmanager.document import Document, DocumentStore
from mdmanager.healer import Healer
from mdmanager.utils.path_utils import compute_shortest_relative_path, normalize_relative_path


class TestPathNormalization:
    """Tests for path normalization functions."""

    def test_normalize_simple_path(self):
        """Test normalizing a simple relative path."""
        path = "../../dir1/subdir/file.md"
        result = normalize_relative_path(path)
        assert result == "../../dir1/subdir/file.md"

    def test_normalize_redundant_parent_dirs(self):
        """Test normalizing path with redundant parent directory segments."""
        path = "../../dir1/subdir/../../dir1/subdir/file.md"
        result = normalize_relative_path(path)
        assert result == "../../dir1/subdir/file.md"

    def test_normalize_deep_redundant_structure(self):
        """Test normalizing deeply nested redundant paths."""
        path = "../../a/b/c/../../../x/y/file.md"
        result = normalize_relative_path(path)
        assert result == "../../x/y/file.md"

    def test_normalize_multiple_redundant_segments(self):
        """Test normalizing multiple redundant segments."""
        path = "../../dir1/subdir/../../dir2/other/../../dir1/subdir/file.md"
        result = normalize_relative_path(path)
        assert result == "../../dir1/subdir/file.md"

    def test_normalize_with_current_dir(self):
        """Test normalizing path with ./ segments."""
        path = "././dir1/./subdir/./file.md"
        result = normalize_relative_path(path)
        assert result == "dir1/subdir/file.md"

    def test_normalize_mixed_current_and_parent(self):
        """Test normalizing path with mixed ./ and ../ segments."""
        path = "./.././dir1/.././dir2/file.md"
        result = normalize_relative_path(path)
        assert result == "../dir2/file.md"


class TestShortestRelativePathComputation:
    """Tests for computing the shortest relative path between documents."""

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

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "doc2.md"

    def test_parent_directory(self, temp_repo):
        """Test relative path to parent directory."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "folder" / "sub" / "doc1.md"
        to_doc = repo_root / "folder" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../doc2.md"

    def test_sibling_directory(self, temp_repo):
        """Test relative path to sibling directory."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "folderA" / "doc1.md"
        to_doc = repo_root / "folderB" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../folderB/doc2.md"

    def test_deep_nested_structure(self, temp_repo):
        """Test relative path in deeply nested structure."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "a" / "b" / "c" / "doc1.md"
        to_doc = repo_root / "x" / "y" / "z" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../../../x/y/z/doc2.md"

    def test_complex_nested_navigation(self, temp_repo):
        """Test path computation with complex navigation pattern."""
        repo_root, healer = temp_repo

        # From: /a/b/c/doc1.md
        # To: /a/d/e/doc2.md
        from_doc = repo_root / "a" / "b" / "c" / "doc1.md"
        to_doc = repo_root / "a" / "d" / "e" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../../d/e/doc2.md"

    def test_very_deep_nesting(self, temp_repo):
        """Test with very deep directory nesting."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "level1" / "level2" / "level3" / "level4" / "level5" / "doc1.md"
        to_doc = repo_root / "level1" / "level2" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../../../doc2.md"

    def test_go_up_then_down_different_branch(self, temp_repo):
        """Test going up multiple levels then down different branch."""
        repo_root, healer = temp_repo

        from_doc = repo_root / "projects" / "python" / "src" / "utils" / "doc1.md"
        to_doc = repo_root / "projects" / "javascript" / "docs" / "doc2.md"

        result = compute_shortest_relative_path(from_doc, to_doc)
        assert result == "../../../javascript/docs/doc2.md"


class TestComplexLinkRepairScenarios:
    """Tests for complex link repair scenarios with redundant paths."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            healer = Healer(store, config)

            yield repo_root, config, store, healer

    def test_repair_removes_redundant_path_segments(self, temp_repo):
        """Test that repair normalizes redundant path segments."""
        repo_root, config, store, healer = temp_repo

        # Create structure:
        # /dir1/subdir/target.md
        # /dir2/doc.md (with redundant path to target)

        dir1_subdir = repo_root / "dir1" / "subdir"
        dir1_subdir.mkdir(parents=True)
        dir2 = repo_root / "dir2"
        dir2.mkdir()

        target_path = dir1_subdir / "target.md"
        target_path.write_text("# Target\n")

        doc_path = dir2 / "doc.md"
        # Create a link with redundant path segments
        doc_path.write_text("# Doc\n\n[link](../../dir1/subdir/../../dir1/subdir/target.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        # Should fix the broken link
        assert results["doc_links_fixed"] == 1

        # Verify the link was normalized
        updated_content = doc_path.read_text()
        assert "../dir1/subdir/target.md" in updated_content
        # Should not contain the redundant segments
        assert "../../dir1/subdir/../../dir1/subdir/target.md" not in updated_content

    def test_repair_deeply_nested_complex_path(self, temp_repo):
        """Test repair with deeply nested complex path."""
        repo_root, config, store, healer = temp_repo

        # Create structure:
        # /a/b/c/target.md
        # /x/y/z/doc.md (with complex redundant path)

        target_dir = repo_root / "a" / "b" / "c"
        target_dir.mkdir(parents=True)
        doc_dir = repo_root / "x" / "y" / "z"
        doc_dir.mkdir(parents=True)

        target_path = target_dir / "target.md"
        target_path.write_text("# Target\n")

        doc_path = doc_dir / "doc.md"
        # Complex path with redundant segments
        doc_path.write_text("# Doc\n\n[link](../../../a/b/c/../../../a/b/c/../../../x/y/z/../../../a/b/c/target.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1

        updated_content = doc_path.read_text()
        # Should have shortest path
        assert "../../../a/b/c/target.md" in updated_content

    def test_repair_preserves_shortest_valid_path(self, temp_repo):
        """Test that repair finds the shortest valid path, not just any path."""
        repo_root, config, store, healer = temp_repo

        # Create structure with multiple ways to reach the target
        # /level1/level2/target.md
        # /level1/doc.md (should use level2/target.md, not ./level2/../level2/target.md)

        target_dir = repo_root / "level1" / "level2"
        target_dir.mkdir(parents=True)

        target_path = target_dir / "target.md"
        target_path.write_text("# Target\n")

        doc_path = repo_root / "level1" / "doc.md"
        # Path with unnecessary navigation
        doc_path.write_text("# Doc\n\n[link](./level2/../level2/../level2/target.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1

        updated_content = doc_path.read_text()
        # Should be normalized to shortest form
        assert "level2/target.md" in updated_content
        assert "./level2/../level2/../level2/target.md" not in updated_content

    def test_repair_with_url_encoded_paths(self, temp_repo):
        """Test repair handles URL-encoded paths correctly."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folder A"  # Space in name
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        # File with spaces and special characters
        target_path = folder_a / "file with spaces.md"
        target_path.write_text("# Target\n")

        doc_path = folder_b / "doc.md"
        # Wrong path - should be in folderB but targets folder A with wrong relative path
        doc_path.write_text("# Doc\n\n[link](./file%20with%20spaces.md)\n")

        # Scan and repair
        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1

        updated_content = doc_path.read_text()
        # Should use proper relative path (URL-encoded)
        assert "../folder%20A/file%20with%20spaces.md" in updated_content or "../folder A/file with spaces.md" in updated_content


class TestPathEdgeCases:
    """Tests for edge cases in path handling."""

    @pytest.fixture
    def temp_repo(self):
        """Create a temporary repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            config = Config(repo_root=repo_root)
            store = DocumentStore(repo_root)
            healer = Healer(store, config)

            yield repo_root, config, store, healer

    def test_repair_with_trailing_dots(self, temp_repo):
        """Test repair handles paths with extra dots in filename."""
        repo_root, config, store, healer = temp_repo

        folder = repo_root / "folder"
        folder.mkdir()
        subfolder = folder / "sub"
        subfolder.mkdir()

        # File with dots in name (valid)
        target_path = folder / "target.md"
        target_path.write_text("# Target\n")

        doc_path = subfolder / "doc.md"
        # Path with redundant navigation that resolves to same file
        doc_path.write_text("# Doc\n\n[link](../sub/../target.md)\n")

        store.scan()
        results = healer.heal_all()

        # Should fix the redundant path
        assert results["doc_links_fixed"] == 1
        updated_content = doc_path.read_text()
        assert "../target.md" in updated_content
        assert "../sub/../target.md" not in updated_content

    def test_repair_with_double_slashes(self, temp_repo):
        """Test repair handles paths with redundant segments."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()

        target_path = folder_a / "target.md"
        target_path.write_text("# Target\n")

        doc_path = folder_b / "doc.md"
        # Path with redundant parent navigation
        doc_path.write_text("# Doc\n\n[link](../folderA/../folderA/target.md)\n")

        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1
        updated_content = doc_path.read_text()
        # Redundant segments should be normalized
        assert "../folderA/../folderA/target.md" not in updated_content
        assert "../folderA/target.md" in updated_content

    def test_repair_when_target_moved(self, temp_repo):
        """Test repair when target has been moved to different location."""
        repo_root, config, store, healer = temp_repo

        # Target was moved from folderA to folderB
        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()
        subfolder = folder_a / "sub"
        subfolder.mkdir()

        # Target is now in folderB
        target_path = folder_b / "moved.md"
        target_path.write_text("# Moved\n")

        # Doc still references old location
        doc_path = subfolder / "doc.md"
        doc_path.write_text("# Doc\n\n[link](../../folderA/moved.md)\n")

        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 1
        updated_content = doc_path.read_text()
        assert "../../folderB/moved.md" in updated_content
        assert "../../folderA/moved.md" not in updated_content

    def test_multiple_broken_links_same_doc(self, temp_repo):
        """Test repairing multiple broken links in same document."""
        repo_root, config, store, healer = temp_repo

        folder_a = repo_root / "folderA"
        folder_a.mkdir()
        folder_b = repo_root / "folderB"
        folder_b.mkdir()
        folder_c = repo_root / "folderC"
        folder_c.mkdir()

        target1 = folder_a / "target1.md"
        target1.write_text("# Target 1\n")

        target2 = folder_b / "target2.md"
        target2.write_text("# Target 2\n")

        doc_path = folder_c / "doc.md"
        doc_path.write_text("""# Doc

[link1](../wrong_folder/target1.md)
[link2](../another_wrong/target2.md)
""")

        store.scan()
        results = healer.heal_all()

        assert results["doc_links_fixed"] == 2

        updated_content = doc_path.read_text()
        assert "../folderA/target1.md" in updated_content
        assert "../folderB/target2.md" in updated_content


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
