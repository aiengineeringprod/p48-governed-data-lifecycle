"""The unknown-outcome signal.

Raised when a write timed out, or failed with a connection error, after its retries ran out.
The write may or may not have been applied. The caller must not report success or failure. The
guard records the operation in the ledger first, so a reconciliation step can resolve it.
"""


class UnknownOutcome(Exception):
    def __init__(self, *, operation_id: str, operation: str, operation_key: str, attempts: int):
        self.operation_id = operation_id
        self.operation = operation
        self.operation_key = operation_key
        self.attempts = attempts
        super().__init__(f"unknown outcome for {operation} ({operation_id})")
