class IngestionError(Exception):
    """A file could not be turned into text. The message is written for the
    end user - it is shown under the file's status on the Files page."""
