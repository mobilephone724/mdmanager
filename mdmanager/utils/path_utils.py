"""Path utilities for computing shortest relative paths and normalizing paths."""

import os
from pathlib import Path
from typing import Optional


def normalize_relative_path(path: str) -> str:
    """Normalize a relative path by removing redundant segments.
    
    This function handles:
    - Redundant parent directory references (e.g., "a/../b" -> "b")
    - Current directory references (e.g., "./a" -> "a")
    - Multiple redundant segments (e.g., "../../a/b/../../c" -> "../../c")
    
    Args:
        path: A relative path string
        
    Returns:
        The normalized relative path string
        
    Examples:
        >>> normalize_relative_path("../../dir1/subdir/../../dir1/subdir/file.md")
        "../../dir1/subdir/file.md"
        >>> normalize_relative_path("./a/b/../c")
        "a/c"
    """
    if not path:
        return path
    
    # Convert to Path object for manipulation
    path_obj = Path(path)
    
    # Split path into parts
    parts = path_obj.parts
    
    if not parts:
        return path
    
    # Stack to hold normalized parts
    stack = []
    
    for part in parts:
        if part == '..':
            # Going up a directory
            if stack and stack[-1] != '..':
                # Can cancel out a previous directory
                stack.pop()
            else:
                # Can't go further up, keep the '..'
                stack.append(part)
        elif part == '.':
            # Current directory, skip
            continue
        elif part == '':
            # Empty part (from leading /), skip
            continue
        else:
            # Regular directory or file name
            stack.append(part)
    
    # Reconstruct the path
    if not stack:
        return '.'
    
    # Join parts with '/' to ensure consistent separators
    normalized = '/'.join(stack)
    
    return normalized


def has_redundant_navigation(path: str) -> bool:
    """Check if a path has redundant navigation segments that should be removed.
    
    This specifically detects patterns like:
    - "a/../b" (redundant parent/child)
    - "../../a/b/../../c" (going up and down unnecessarily)
    
    But does NOT consider simple prefix differences like "./a" vs "a" as redundant.
    
    Args:
        path: A relative path string
        
    Returns:
        True if the path has redundant navigation segments
        
    Examples:
        >>> has_redundant_navigation("../../dir1/subdir/../../dir1/subdir/file.md")
        True
        >>> has_redundant_navigation("./doc1.md")
        False
        >>> has_redundant_navigation("a/b/../c")
        True
    """
    if not path:
        return False
    
    # Convert to Path object for manipulation
    path_obj = Path(path)
    parts = path_obj.parts
    
    if not parts:
        return False
    
    # Stack to track navigation
    stack = []
    
    for part in parts:
        if part == '..':
            # Going up a directory
            if stack and stack[-1] != '..':
                # Can cancel out a previous directory - this is redundant!
                return True
            else:
                # Can't go further up, keep the '..'
                stack.append(part)
        elif part == '.':
            # Current directory, skip but not considered redundant navigation
            continue
        elif part == '':
            # Empty part, skip
            continue
        else:
            # Regular directory or file name
            stack.append(part)
    
    return False


def compute_shortest_relative_path(from_doc: Path, to_doc: Path) -> str:
    """Compute the shortest relative path from one document to another.
    
    This function computes the minimal relative path by:
    1. Getting the absolute paths of both documents (without requiring files to exist)
    2. Computing relative path using os.path.relpath
    3. Normalizing to remove any redundant segments
    4. Using proper path separators
    
    Args:
        from_doc: Path to the source document
        to_doc: Path to the target document
        
    Returns:
        The shortest relative path string from from_doc to to_doc
        
    Examples:
        >>> compute_shortest_relative_path(
        ...     Path("/repo/a/b/doc1.md"),
        ...     Path("/repo/a/b/doc2.md")
        ... )
        "doc2.md"
        
        >>> compute_shortest_relative_path(
        ...     Path("/repo/a/b/c/doc1.md"),
        ...     Path("/repo/a/x/doc2.md")
        ... )
        "../../x/doc2.md"
    """
    # Get absolute paths - use resolve with strict=False for non-existent files
    # If file doesn't exist, resolve what we can
    try:
        from_abs = from_doc.resolve()
    except (OSError, RuntimeError):
        from_abs = from_doc.absolute()
    
    try:
        to_abs = to_doc.resolve()
    except (OSError, RuntimeError):
        to_abs = to_doc.absolute()
    
    # Get directories
    from_dir = from_abs.parent
    
    try:
        # Compute relative path
        relative = os.path.relpath(to_abs, from_dir)
        
        # Normalize the relative path to remove redundant segments
        normalized = normalize_relative_path(relative)
        
        return normalized
    except Exception:
        # Fallback to filename only if computation fails
        return to_doc.name


def is_subpath(path: Path, parent: Path) -> bool:
    """Check if path is a subpath of parent.
    
    Args:
        path: The path to check
        parent: The potential parent path
        
    Returns:
        True if path is within parent, False otherwise
    """
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def get_common_ancestor(path1: Path, path2: Path) -> Optional[Path]:
    """Find the common ancestor directory of two paths.
    
    Args:
        path1: First path
        path2: Second path
        
    Returns:
        The common ancestor Path, or None if no common ancestor
    """
    # Get absolute paths
    abs1 = path1.resolve()
    abs2 = path2.resolve()
    
    # Get parent directories
    parents1 = [abs1] + list(abs1.parents)
    parents2 = set([abs2] + list(abs2.parents))
    
    # Find the first common parent
    for parent in parents1:
        if parent in parents2:
            return parent
    
    return None
