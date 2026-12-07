"""Stable bilingual-safe API error codes; internal details stay in private logs."""
class AppError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)
