class ConversionError(ValueError):
    """A document could not be validated or converted."""


class WordConversionError(ConversionError):
    """A Word or text document could not be converted."""


class SpreadsheetConversionError(ConversionError):
    """A spreadsheet or structured-data document could not be converted."""
