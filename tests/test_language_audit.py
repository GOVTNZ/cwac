"""Tests the behaviour of the LanguageAudit plugin."""

from collections.abc import Iterator
from typing import cast
from unittest.mock import Mock

import pytest

from config import SiteData
from src.audit_plugins.language_audit import LanguageAudit


@pytest.fixture
def audit() -> Iterator[LanguageAudit]:
  """Create a LanguageAudit whose browser returns canned Readability output."""
  instance = LanguageAudit(
    config=Mock(),
    browser=Mock(),
    site_data=cast(SiteData, {'url': 'https://example.com', 'columns': {}}),
    audit_id='audit-id',
    page_id='page-id',
  )

  # Prevent the plugin from trying to read Readability.js from disk;
  # scrape_main_content only checks that the loaded string is non-empty
  original_readability_js = LanguageAudit.readability_js
  LanguageAudit.readability_js = 'readability'
  yield instance
  LanguageAudit.readability_js = original_readability_js


def scrape(audit: LanguageAudit, content_html: str) -> str:
  """Run scrape_main_content against the given article HTML."""
  audit.browser.evaluate.return_value = ['Page title', content_html]
  return audit.scrape_main_content()


def test_scrape_main_content_includes_all_text_when_no_lang_attributes(audit: LanguageAudit) -> None:
  result = scrape(audit, '<p>Hello world</p><p>Another paragraph</p>')

  assert 'Hello world' in result
  assert 'Another paragraph' in result


def test_scrape_main_content_excludes_text_with_non_english_lang_attribute(audit: LanguageAudit) -> None:
  result = scrape(audit, '<p>Hello world</p><p lang="mi">Kia ora te ao</p>')

  assert 'Hello world' in result
  assert 'Kia ora' not in result


def test_scrape_main_content_excludes_text_inheriting_non_english_lang_from_ancestor(
  audit: LanguageAudit,
) -> None:
  result = scrape(audit, '<p>Hello world</p><div lang="mi"><p>Kia ora te ao</p></div>')

  assert 'Hello world' in result
  assert 'Kia ora' not in result


def test_scrape_main_content_includes_text_whose_own_lang_attribute_overrides_ancestor(
  audit: LanguageAudit,
) -> None:
  result = scrape(audit, '<div lang="mi"><p lang="en">Hello world</p></div>')

  assert 'Hello world' in result


def test_scrape_main_content_includes_text_with_regional_english_lang_attribute(
  audit: LanguageAudit,
) -> None:
  result = scrape(audit, '<p lang="en-NZ">Hello world</p>')

  assert 'Hello world' in result


def test_scrape_main_content_matches_lang_attribute_case_insensitively(audit: LanguageAudit) -> None:
  result = scrape(audit, '<p>Hello world</p><p lang="FR">Bonjour le monde</p>')

  assert 'Hello world' in result
  assert 'Bonjour' not in result
