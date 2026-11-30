"""Default audit plugin.

This plugin returns basic page information.
"""

import urllib.parse
from typing import Any, ReadOnly, TypedDict, Unpack

from config import Config, SiteData
from src.browser import Browser


class AuditKwargs(TypedDict, closed=True):
  """Arguments that get passed to all audits."""

  site_data: ReadOnly[SiteData]
  audit_id: ReadOnly[str]
  page_id: ReadOnly[str]


class DefaultAudit:
  """An audit that returns basic page info.

  It retrieves things such as the page title, viewport size, and base url.

  All audit plugins must subclass this, and are loaded by
  Crawler.load_audit_plugins().
  """

  modifies_page = True
  """Indicates that the audit modifies the page, meaning the page should be reloaded after running."""

  def __init__(self, config: Config, browser: Browser, **kwargs: Unpack[AuditKwargs]):
    """Init variables."""
    self.config = config
    self.browser = browser
    self.site_data: SiteData = kwargs['site_data']
    self.audit_id = kwargs['audit_id']
    self.page_id = kwargs['page_id']

  @property
  def _default_audit_row(self) -> dict[str, Any]:
    # If we are not crawling pages for additional links, then
    # use the subdomain + domain as the base_url
    base_url: str = self.site_data['url']
    if self.config.max_links_per_domain == 1:
      # Parse the url to get the subdomain and domain using urlparse
      # and then rejoin them to get the base_url
      parsed_url = urllib.parse.urlparse(base_url)
      base_url = parsed_url.scheme + '://' + parsed_url.netloc

    return {
      **self.site_data['columns'],
      'page_title': self.browser.driver.title,
      'base_url': base_url,
      'url': self.browser.requested_url,
      'viewport_size': self.browser.driver.get_window_size(),
      'audit_id': self.audit_id,
      'page_id': self.page_id,
    }

  def run(self) -> list[dict[str, Any]] | bool:
    """Run the audit.

    Returns:
        list[dict[Any, Any]]: a list of audit result dicts, which form CSV data rows
        bool: True if the audit is not applicable to the page, False if the audit failed
    """
    return [self._default_audit_row]
