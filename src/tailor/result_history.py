"""File-backed worksheet history for large analysis output columns."""

import pickle
from tempfile import TemporaryFile


class ResultHistory:
    """Keep only the affected column values in a private temporary file."""

    def __init__(self, before, after):
        self.file = TemporaryFile()
        try:
            pickle.dump(before, self.file, protocol=pickle.HIGHEST_PROTOCOL)
            self.after_offset = self.file.tell()
            pickle.dump(after, self.file, protocol=pickle.HIGHEST_PROTOCOL)
            self.file.flush()
        except BaseException:
            self.file.close()
            raise

    def read(self, after):
        self.file.seek(self.after_offset if after else 0)
        # This file is private to this object and populated only by Curve.
        return pickle.load(self.file)
