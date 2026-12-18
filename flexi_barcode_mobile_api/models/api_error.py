# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.


class ApiError(Exception):
    """Stable API failure. The message is safe to return to the client."""

    def __init__(self, code, message, status, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.data = data
