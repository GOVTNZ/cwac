"""Audit plugin for text analysis in web documents.

This file has 3 main functions:
 - calculates the Flesch-Kincaid Grade Level of the text
 - calculates the Simple Measure of Gobbledygook (SMOG) Grade Level of the text
 - performs sentiment analysis on the text
"""

import logging
import math
import os
from typing import Any, cast, override

import nltk  # type: ignore[import-untyped]
from bs4 import BeautifulSoup, Tag
from nltk.corpus import cmudict  # type: ignore[import-untyped]
from nltk.sentiment import SentimentIntensityAnalyzer  # type: ignore[import-untyped]

from src.audit_plugins.default_audit import DefaultAudit

# Download Natural Language Toolkit data
nltk_dir = os.getcwd() + '/nltk_data/'
nltk.data.path.append(nltk_dir)
nltk.download('punkt_tab', download_dir=nltk_dir, quiet=True)
nltk.download('cmudict', download_dir=nltk_dir, quiet=True)
nltk.download('vader_lexicon', download_dir=nltk_dir, quiet=True)
nltk.data.path.append(nltk_dir)

# Map each word to the number of syllables in its first pronunciation; we only
# need the counts, which take a fraction of the memory of the full dictionary
syllables_by_word: dict[str, int] = {}
for _word, _pronunciation in cast(list[tuple[str, list[str]]], cmudict.entries()):
  if _word not in syllables_by_word:
    syllables_by_word[_word] = sum(1 for phoneme in _pronunciation if phoneme[-1].isdigit())

logger = logging.getLogger('cwac')


class LanguageAudit(DefaultAudit):
  """Language analysis for web pages."""

  audit_type = 'LanguageAudit'

  modifies_page = False

  # Stores Readability.js and friends to prevent re-reading the files
  readability_js = ''

  @override
  def run(self) -> list[dict[str, Any]] | bool:
    """Run the audit.

    Returns:
        bool: if the audit fails
        list[dict[Any, Any]]: a list of audit result dicts
    """
    lang = self.__get_document_lang()

    if lang != 'en' and not lang.startswith('en-'):
      logger.info(
        'Test can only be run on English pages but lang for this page is %s: %s', lang, self.browser.requested_url
      )
      return True

    # Scrape main content
    content = self.scrape_main_content()

    # Split the text into sentences
    sentences: list[str] = nltk.sent_tokenize(content)

    # Split the text into words
    words: list[str] = nltk.word_tokenize(content)

    # Check if test is not applicable (i.e. not enough text)
    if self.is_test_not_applicable(sentences, words):
      logger.info('Test is not applicable: %s', self.browser.requested_url)
      return True

    # Calculate Flesch-Kincaid Grade Level
    fkgl = self.flesch_kincaid_grade_level(sentences, words)

    # Calculate SMOG Grade Level
    smog = self.simple_measure_of_gobbledygook(sentences)

    # Create output rows
    output_rows = [{**fkgl, 'smog_gl': smog}]

    # Inject helpUrl
    output_rows[0]['helpUrl'] = (
      'https://www.digital.govt.nz/standards-and-guidance/'
      'design-and-ux/content-design-guidance/writing-style/'
      'plain-language/'
    )

    # Perform sentiment analysis
    if self.config.audit_plugins['language_audit']['run_sentiment_analysis']:
      sentiment = self.sentiment_analysis(content)
      for key, value in sentiment.items():
        output_rows[0][key] = str(value)

    output_rows = [{**self._default_audit_row, **row} for row in output_rows]

    return output_rows

  def sentence_ify(self, input_text: str) -> str:
    """Convert a string into a normalised sentence.

    A sentence should have a capital letter at the start,
    and end with a period. No trailing whitespace either.

    Args:
        input_text (str): the input text

    Returns:
        str: the normalised sentence
    """
    # Remove leading and trailing whitespace
    output = input_text.strip()

    # Capitalise the first letter
    if output:
      output = output[0].upper() + output[1:]

    # If it ends with a colon, remove it
    output = output.removesuffix(':')

    # Common punctuation that ends a sentence
    end_punct = {'.', '!', '?'}

    # If the element's content doesn't end with punctuation, add a period
    if not output.endswith(tuple(end_punct)):
      output += '.'

    return output

  def filter_out_non_text(self, soup: BeautifulSoup) -> None:
    """Filter out non-text elements from the soup.

    Args:
        soup (BeautifulSoup): the soup to filter
    """
    # Remove all SVGs
    for svg in soup.find_all('svg'):
      svg.decompose()

    # Remove all tables
    for table in soup.find_all('table'):
      table.decompose()

    # Replace all img with <p> of alt text
    for img in soup.find_all('img'):
      try:
        text_for_p = img.get('alt')
        if text_for_p is not None:
          p = soup.new_tag('p')
          p.string = text_for_p
          img.replace_with(p)
          continue
      except TypeError:
        pass
      except AttributeError:
        pass
      img.decompose()

  def _load_readability(self) -> None:
    """Load Readability.js into a string."""
    if not LanguageAudit.readability_js:
      path_1 = './node_modules/@mozilla/readability/Readability.js'
      with open(path_1, encoding='utf-8-sig') as file:
        readability_js = file.read()

      path_2 = './node_modules/@mozilla/readability/Readability-readerable.js'
      with open(path_2, encoding='utf-8-sig') as file:
        readability_js += file.read()

      # JavaScript to execute Readability
      LanguageAudit.readability_js = f"""
        {readability_js}
        (() => {{
          const documentCopy = document.cloneNode(true);
          if (isProbablyReaderable(documentCopy) === false) return false;
          const reader = new Readability(documentCopy);
          const article = reader.parse();
          if (article === null) return false;
          return [article.title, article.content];
        }})();
      """

  def scrape_main_content(self) -> str:
    """Scrapes the main content out of a webpage, v2.

    Uses Mozilla's Readability library.

    Returns:
        str: the main content of the page
    """
    self._load_readability()

    content = self.browser.evaluate(LanguageAudit.readability_js)

    if content is False:
      logger.info(
        'Readability rejected the page. %s',
        self.browser.requested_url,
      )
      return ''

    # Parse the HTML
    soup = BeautifulSoup(content[1], 'html.parser')

    # Remove all SVGs
    self.filter_out_non_text(soup)

    # Accepted element types
    accepted_elements = ['p', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']

    flat_output = ''

    for element in soup.find_all(accepted_elements):
      # Skip text that is declared as being in a language other than English
      # by a lang attribute on the element or one of its ancestors
      element_lang = self.__get_element_lang(element)
      if element_lang is not None and element_lang != 'en' and not element_lang.startswith('en-'):
        continue

      flat_output += self.sentence_ify(element.text) + ' '

    # Add the title
    flat_output = self.sentence_ify(content[0]) + ' ' + flat_output

    return str(flat_output)

  def __get_element_lang(self, element: Tag) -> str | None:
    """Get the language that applies to an element.

    This is the value of the lang attribute on the element itself or, if it
    does not have one, on the nearest ancestor element that declares one.

    Args:
        element (Tag): the element to get the language of

    Returns:
        str | None: the lower-cased language code, or None if neither the
            element nor any of its ancestors declare a language
    """
    current: Tag | None = element

    while isinstance(current, Tag):
      lang = current.get('lang')
      if lang:
        return str(lang).lower()

      current = current.parent

    return None

  def __get_document_lang(self) -> str:
    return cast(str, self.browser.evaluate('document.documentElement.lang')).lower()

  def count_syllables(self, word: str) -> int:
    """Count num of syllables in a word.

    Args:
        word (str): the word to count syllables in

    Returns:
        int: the number of syllables in the word
    """
    return syllables_by_word.get(word.lower(), 1)

  def is_test_not_applicable(self, sentences: list[str], words: list[str]) -> bool:
    """Return True if the test is unlikely to produce good results.

    Some webpages have insufficient text data to perform analysis.
    This function checks if the text is likely to produce good results.

    Args:
        sentences (list[str]): the sentences to check
        words (list[str]): the words to check

    Returns:
        bool: True if the test is unlikely to produce good results
    """
    # If there are less than 10 sentences, the test is not applicable
    if len(sentences) < 10:
      return True

    # If there are less than 200 words, the test is not applicable
    if len(words) < 200:  # noqa: SIM103
      return True

    return False

  def flesch_kincaid_grade_level(self, sentences: list[str], words: list[str]) -> dict[Any, Any]:
    """Calculate the Flesch-Kincaid Grade Level.

    The Flesch-Kincaid Grade Level is a readability test that estimates
    the years of education needed to understand a text.

    Args:
        sentences (list[str]): the sentences to calculate the Flesch-Kincaid Grade Level
        words (list[str]): the words to calculate the Flesch-Kincaid Grade Level

    Returns:
        dict[Any, Any]: the Flesch-Kincaid Grade Level
    """
    # Calculate the average number of words per sentence
    words_per_sentence = len(words) / len(sentences)

    # Calculate the average number of syllables per word
    syllables_per_word = 0.0
    for word in words:
      syllables_per_word += self.count_syllables(word)
    syllables_per_word /= float(len(words))

    # Calculate the Flesch-Kincaid Grade Level
    fk_score = 0.39 * words_per_sentence + 11.8 * syllables_per_word - 15.59

    return {
      'flesch_kincaid_gl': f'{fk_score:.3f}',
      'num_sentences': len(sentences),
      'words_per_sentence': f'{words_per_sentence:.3f}',
      'syllables_per_word': f'{syllables_per_word:.3f}',
    }

  def sentiment_analysis(self, text: str) -> dict[str, float]:
    """Calculate the sentiment analysis score.

    The sentiment analysis score is a score between -1 and 1 that
    indicates the sentiment of the text.

    Args:
        text (str): the text to calculate the sentiment analysis score

    Returns:
        dict[str, float]: the sentiment analysis score
            "neg": negative sentiment
            "neu": neutral sentiment
            "pos": positive sentiment
            "compound": compound sentiment
    """
    sia = SentimentIntensityAnalyzer()
    scores: dict[str, float] = sia.polarity_scores(text)

    # Prefix keys with "sentiment_" for clarity
    scores = {f'sentiment_{k}': v for k, v in scores.items()}
    return scores

  def simple_measure_of_gobbledygook(self, sentences: list[str]) -> str:
    """Calculate the simple measure of gobbledygook (SMOG).

    SMOG is a readability test that estimates the years of education
    needed to understand a text.

    Args:
        sentences (list[str]): the sentences to calculate the SMOG

    Returns:
        str: the SMOG score as a .3f str
    """
    # Calculate the number of sentences with 3 or more syllables
    polysyllabic_words = 0
    for sentence in sentences:
      words = nltk.word_tokenize(sentence)
      for word in words:
        if self.count_syllables(word) >= 3:
          polysyllabic_words += 1
    # Calculate the SMOG
    sqrt = math.sqrt(polysyllabic_words * (30.0 / len(sentences)))
    smog = 1.043 * sqrt + 3.1291

    return f'{smog:.3f}'
