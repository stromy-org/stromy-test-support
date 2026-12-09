"""Smoke test — exercises module import and version."""

import pytest

import stromy_test_support


@pytest.mark.unit
def test_module_imports() -> None:
    assert stromy_test_support.__name__ == "stromy_test_support"


@pytest.mark.unit
def test_module_has_version() -> None:
    assert hasattr(stromy_test_support, "__version__")
    assert isinstance(stromy_test_support.__version__, str)
